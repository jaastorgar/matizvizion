from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone
from django.db.models import F
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from accounts.permissions import IsVendedorUser
from appointments.models import CitaMedica, EstadoCita
from store.models import Producto

from .models import Carrito, HistorialEstado, ItemCarrito, ItemOrden, Orden


def es_item_lentes(item):
    """Determina si un item corresponde a lentes/armazones (elegible para descontar la cita)."""
    if getattr(item, 'tipo_lente', ''):
        return True
    prod = getattr(item, 'producto', None)
    if not prod:
        return False
    if getattr(prod, 'configurable_lente', False):
        return True
    cat = getattr(prod, 'categoria', None)
    nombre_cat = (getattr(cat, 'nombre', '') or '').lower()
    slug_cat = (getattr(cat, 'slug', '') or '').lower()
    return any(k in nombre_cat or k in slug_cat for k in ('armaz', 'lente', 'cristal', 'optic', 'óptic', 'sol'))


def obtener_cita_credito_disponible(user, lock=False):
    """Retorna la cita médica pagada más antigua del cliente cuyo abono de $7.000 aún no se haya descontado."""
    qs = CitaMedica.objects.filter(
        cliente=user,
        pagada=True,
        descuento_aplicado=False,
        estado__in=[EstadoCita.AGENDADA, EstadoCita.CONFIRMADA, EstadoCita.COMPLETADA],
    ).select_related('bloque__tecnologo__sucursal').order_by('fecha_pago', 'id')
    if lock:
        qs = qs.select_for_update()
    return qs.first()
from .serializers import (
    ItemCarritoSerializer,
    OrdenSerializer,
    SeguimientoPublicoSerializer,
)

# Para el cliente, una "compra" es una orden que ya paso del intento/abandono
ESTADOS_COMPRA_CLIENTE = [
    Orden.Estado.PAGADA,
    Orden.Estado.EN_PREPARACION,
    Orden.Estado.LISTO_PARA_RETIRO,
    Orden.Estado.ENVIADA,
    Orden.Estado.ENTREGADA,
    Orden.Estado.DEVUELTA,
    Orden.Estado.CANCELADA,
]


class CarritoViewSet(viewsets.ModelViewSet):
    serializer_class = ItemCarritoSerializer
    permission_classes = [IsAuthenticated]

    def get_carrito(self):
        carrito, _ = Carrito.objects.get_or_create(cliente=self.request.user)
        return carrito

    def get_queryset(self):
        return ItemCarrito.objects.filter(
            carrito=self.get_carrito()
        ).select_related('producto')

    def create(self, request, *args, **kwargs):
        carrito = self.get_carrito()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        producto = serializer.validated_data['producto']
        cantidad = serializer.validated_data.get('cantidad', 1)
        with transaction.atomic():
            producto = Producto.objects.select_for_update().get(pk=producto.pk)
            if producto.stock < cantidad:
                raise ValidationError({'cantidad': f'Stock insuficiente para {producto.nombre}.'})
            item = serializer.save(carrito=carrito, producto=producto)
        return Response(self.get_serializer(item).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            producto = serializer.validated_data.get('producto', instance.producto)
            producto = Producto.objects.select_for_update().get(pk=producto.pk)
            cantidad = serializer.validated_data.get('cantidad', instance.cantidad)
            if producto.stock < cantidad:
                raise ValidationError({'cantidad': f'Stock insuficiente para {producto.nombre}.'})
            item = serializer.save(producto=producto)
        return Response(self.get_serializer(item).data)


class OrdenViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = OrdenSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = Orden.objects.filter(cliente=self.request.user).select_related(
            'cliente'
        ).prefetch_related('items__producto', 'historial', 'citas_descontadas__bloque').order_by('-creado_en')
        # El cliente solo ve sus COMPRAS reales (no reservas pendientes ni intentos fallidos)
        if self.request.user.role == 'CLIENTE':
            qs = qs.filter(estado__in=ESTADOS_COMPRA_CLIENTE)
        return qs

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        carrito = Carrito.objects.filter(
            cliente=request.user
        ).prefetch_related('items__producto__categoria').first()
        if not carrito or not carrito.items.exists():
            raise ValidationError({'carrito': 'El carrito esta vacio.'})
        items = list(carrito.items.select_related('producto__categoria').all())
        cantidades = defaultdict(int)
        for item in items:
            cantidades[item.producto_id] += item.cantidad
        productos = {
            p.pk: p
            for p in Producto.objects.select_for_update().filter(pk__in=cantidades.keys())
        }
        for pid, cant in cantidades.items():
            prod = productos.get(pid)
            if not prod:
                raise ValidationError({'producto': 'Uno de los productos del carrito ya no existe.'})
            if cant <= 0:
                raise ValidationError({'cantidad': 'La cantidad debe ser mayor que cero.'})
            if prod.stock < cant:
                raise ValidationError({'stock': f'Stock insuficiente para {prod.nombre}.'})
        subtotal_productos = sum(
            (productos[pid].precio * c for pid, c in cantidades.items()),
            Decimal('0'),
        )

        # Regla de negocio: si el cliente compra sus lentes y tiene una cita pagada ($7.000),
        # ese valor se descuenta del total de la compra (la cita queda gratis).
        incluye_lentes = any(es_item_lentes(it) for it in items)
        cita_credito = obtener_cita_credito_disponible(request.user, lock=True) if incluye_lentes else None
        descuento_cita = Decimal('0')
        if cita_credito is not None:
            descuento_cita = min(cita_credito.monto_consulta or Decimal('7000'), subtotal_productos)
        total = max(Decimal('0'), subtotal_productos - descuento_cita)

        modo_pago = (request.data.get('modo_pago') or 'COMPLETO').upper()
        if modo_pago not in ('COMPLETO', 'ABONO'):
            raise ValidationError({'modo_pago': 'Modalidad de pago invalida.'})
        monto_abonado = Decimal('0')
        if modo_pago == 'ABONO':
            monto_abonado = (total / 2).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        orden = Orden.objects.create(
            cliente=request.user,
            subtotal_productos=subtotal_productos,
            descuento_cita=descuento_cita,
            total=total,
            estado=Orden.Estado.PENDIENTE,
            modo_pago=modo_pago,
            monto_abonado=monto_abonado,
        )
        if cita_credito is not None and descuento_cita > 0:
            cita_credito.descuento_aplicado = True
            cita_credito.orden_descuento = orden
            cita_credito.save(update_fields=['descuento_aplicado', 'orden_descuento'])
        HistorialEstado.objects.create(
            orden=orden, estado_anterior='', estado_nuevo=Orden.Estado.PENDIENTE, usuario=request.user
        )
        # Cada linea de la orden conserva la configuracion optica elegida en el catalogo
        for item in items:
            prod = productos[item.producto_id]
            ItemOrden.objects.create(
                orden=orden, producto=prod, precio_unitario=prod.precio,
                cantidad=item.cantidad, tipo_lente=item.tipo_lente, uso_lente=item.uso_lente,
            )
            prod.stock = F('stock') - item.cantidad
            prod.save(update_fields=['stock'])
        carrito.items.all().delete()

        # Si el crédito de $7.000 cubre el 100% del total (total == 0), no requiere Transbank: pasa directo a PAGADA.
        if total == Decimal('0'):
            orden.cambiar_estado(Orden.Estado.PAGADA, usuario=request.user)

        return Response(self.get_serializer(orden).data, status=status.HTTP_201_CREATED)

class OperacionOrdenViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = OrdenSerializer
    permission_classes = [IsVendedorUser]

    def get_queryset(self):
        # Incluye LISTO_PARA_RETIRO para el flujo de retiro en tienda
        return Orden.objects.filter(
            estado__in=[
                Orden.Estado.PAGADA,
                Orden.Estado.EN_PREPARACION,
                Orden.Estado.LISTO_PARA_RETIRO,
                Orden.Estado.ENVIADA,
            ]
        ).select_related('cliente').prefetch_related(
            'items__producto', 'historial'
        ).order_by('creado_en')

    @action(detail=True, methods=['patch'], url_path='actualizar-entrega')
    def actualizar_entrega(self, request, pk=None):
        nuevo_estado = request.data.get('estado')
        if not nuevo_estado:
            return Response(
                {'error': 'Debes enviar el campo "estado".'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        orden = self.get_object()
        try:
            with transaction.atomic():
                orden = Orden.objects.select_for_update().get(pk=orden.pk)
                # Si se cancela una orden que ya habia descontado stock,
                # el inventario vuelve al estante (retiro en tienda: el producto no salio del local).
                if nuevo_estado == 'CANCELADA' and orden.estado not in ('CANCELADA', 'FALLIDA'):
                    orden.revertir_stock()
            if nuevo_estado == Orden.Estado.ENTREGADA and getattr(orden, 'modo_pago', 'COMPLETO') == 'ABONO' and not orden.saldo_cancelado:
                return Response({'error': 'Registra el pago del saldo en tienda antes de marcar entregada.'}, status=status.HTTP_400_BAD_REQUEST)
            orden.cambiar_estado(nuevo_estado=nuevo_estado, usuario=request.user)
        except ValueError as error:
            return Response({'error': str(error)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(orden).data)


    @action(detail=True, methods=['post'], url_path='confirmar-saldo')
    def confirmar_saldo(self, request, pk=None):
        orden = self.get_object()
        if getattr(orden, 'modo_pago', 'COMPLETO') != 'ABONO':
            return Response({'error': 'La orden es de pago completo; no tiene saldo.'}, status=status.HTTP_400_BAD_REQUEST)
        if orden.saldo_cancelado:
            return Response({'message': 'El saldo ya estaba cancelado.', 'saldo_cancelado': True}, status=status.HTTP_200_OK)
        orden.saldo_cancelado = True
        orden.saldo_cancelado_en = timezone.now()
        orden.save(update_fields=['saldo_cancelado', 'saldo_cancelado_en', 'actualizado_en'])
        return Response(self.get_serializer(orden).data)


    @action(detail=True, methods=['post'], url_path='cancelar-quiebre', permission_classes=[IsVendedorUser])
    def cancelar_quiebre(self, request, pk=None):
        orden = self.get_object()
        if orden.estado not in ('PAGADA', 'EN_PREPARACION', 'LISTO_PARA_RETIRO'):
            return Response({'error': 'Solo puedes cancelar ordenes pagadas o en preparacion.'}, status=status.HTTP_400_BAD_REQUEST)
        motivo = (request.data.get('motivo') or 'Quiebre de stock').strip()
        previo = orden.estado
        with transaction.atomic():
            orden.estado = 'CANCELADA'
            orden.motivo_cancelacion = motivo
            orden.save(update_fields=['estado', 'motivo_cancelacion'])
            orden.revertir_stock()
            HistorialEstado.objects.create(orden=orden, estado_anterior=previo, estado_nuevo='CANCELADA', usuario=request.user)
        return Response({'ok': True, 'codigo': orden.codigo})

class CreditoCitaView(APIView):
    """
    Informa si el usuario autenticado posee una cita médica pagada ($7.000)
    disponible para descontar al comprar lentes (cita gratis al comprar lentes).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        cita = obtener_cita_credito_disponible(request.user, lock=False)
        carrito = Carrito.objects.filter(cliente=request.user).prefetch_related('items__producto__categoria').first()
        items = list(carrito.items.all()) if carrito else []
        incluye_lentes = any(es_item_lentes(it) for it in items)
        subtotal = sum((it.subtotal for it in items), Decimal('0'))
        monto_credito = int(cita.monto_consulta or 0) if cita else 0
        descuento_aplicable = int(min(Decimal(monto_credito), subtotal)) if (cita and incluye_lentes) else 0

        return Response({
            'tiene_credito': bool(cita),
            'monto_descuento': monto_credito,
            'cita_id': cita.id if cita else None,
            'cita_fecha': cita.bloque.fecha.isoformat() if (cita and cita.bloque) else None,
            'cita_hora': str(cita.bloque.hora_inicio)[:5] if (cita and cita.bloque) else None,
            'sucursal': cita.bloque.tecnologo.sucursal.nombre if (cita and cita.bloque and cita.bloque.tecnologo and cita.bloque.tecnologo.sucursal) else '',
            'carrito_incluye_lentes': incluye_lentes,
            'descuento_aplicable': descuento_aplicable,
        })


class TrackOrdenView(APIView):
    """
    Buscador PUBLICO de seguimiento por codigo de pedido.
    Seguro por diseno: el codigo no es secuencial (no se puede enumerar) y
    NUNCA se exponen email, RUT ni direccion (SeguimientoPublicoSerializer).
    """
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AnonRateThrottle]

    def get(self, request, *args, **kwargs):
        codigo = (request.query_params.get('codigo') or '').strip().upper()
        if not codigo:
            return Response(
                {'error': 'Debes indicar el codigo de pedido.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            orden = Orden.objects.prefetch_related('items__producto').get(codigo__iexact=codigo)
        except Orden.DoesNotExist:
            # Mensaje generico: no revelamos si el codigo "casi" existe
            return Response(
                {'error': 'No encontramos un pedido con ese codigo.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(SeguimientoPublicoSerializer(orden).data)


