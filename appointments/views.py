from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import (
    BloqueHorario,
    CitaMedica,
    EstadoCita,
    Tecnologo,
    autocancelar_citas_vencidas,
    liberar_citas_pendientes_expiradas,
)
from .serializers import BloqueHorarioSerializer, CitaMedicaSerializer, TecnologoSerializer


class TecnologoViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Tecnologo.objects.select_related('sucursal').all()
    serializer_class = TecnologoSerializer
    permission_classes = [AllowAny]


class BloqueHorarioViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = BloqueHorarioSerializer
    permission_classes = [AllowAny]

    def get_queryset(self):
        liberar_citas_pendientes_expiradas()
        qs = BloqueHorario.objects.filter(disponible=True, fecha__gte=date.today()).select_related('tecnologo__sucursal')
        s = self.request.query_params.get('sucursal')
        f = self.request.query_params.get('fecha')
        if s:
            qs = qs.filter(tecnologo__sucursal_id=s)
        if f:
            qs = qs.filter(fecha=f)
        return qs


class CitaMedicaViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = CitaMedicaSerializer
    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        return [IsAuthenticated()]

    def get_queryset(self):
        autocancelar_citas_vencidas()
        qs = CitaMedica.objects.select_related('cliente', 'bloque__tecnologo__sucursal', 'orden_descuento')
        if not self.request.user.is_authenticated:
            return qs.none()
        if self.request.user.role == 'CLIENTE':
            return qs.filter(cliente=self.request.user)
        return qs

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        liberar_citas_pendientes_expiradas()

        user = request.user
        created_tokens = None

        if not user.is_authenticated:
            # Flujo de agendamiento para usuario invitado (guest)
            guest_nombre = (request.data.get('guest_nombre') or '').strip()
            guest_rut = (request.data.get('guest_rut') or '').strip()
            guest_email = (request.data.get('guest_email') or '').strip().lower()
            guest_telefono = (request.data.get('guest_telefono') or '').strip()
            consiente_salud = bool(request.data.get('consiente_salud'))

            if not guest_nombre:
                return Response({'error': 'Debes ingresar tu nombre completo.'}, status=status.HTTP_400_BAD_REQUEST)
            if not guest_rut:
                return Response({'error': 'Debes ingresar tu RUT.'}, status=status.HTTP_400_BAD_REQUEST)
            if not guest_email:
                return Response({'error': 'Debes ingresar tu correo electrónico.'}, status=status.HTTP_400_BAD_REQUEST)
            if not guest_telefono:
                return Response({'error': 'Debes ingresar un teléfono o WhatsApp de contacto.'}, status=status.HTTP_400_BAD_REQUEST)
            if not consiente_salud:
                return Response({'error': 'Debes autorizar el tratamiento de datos de salud visual para agendar la cita.'}, status=status.HTTP_400_BAD_REQUEST)

            from django.core.validators import validate_email
            from django.core.exceptions import ValidationError as DjangoValidationError
            from accounts.serializers import normalizar_rut, rut_tiene_dv_valido, normalizar_telefono
            from accounts.models import CustomUser, PerfilCliente
            from accounts.consent import sellar_salud, sellar_terminos

            try:
                validate_email(guest_email)
            except DjangoValidationError:
                return Response({'error': 'El correo electrónico no es válido.'}, status=status.HTTP_400_BAD_REQUEST)

            rut_norm = normalizar_rut(guest_rut)
            if not rut_tiene_dv_valido(rut_norm):
                return Response({'error': 'El RUT ingresado no es válido (verifica dígitos y dígito verificador).'}, status=status.HTTP_400_BAD_REQUEST)

            try:
                tel_norm = normalizar_telefono(guest_telefono)
            except Exception:
                tel_norm = guest_telefono

            partes = guest_nombre.split(' ', 1)
            f_name = partes[0]
            l_name = partes[1] if len(partes) > 1 else ''

            existing = CustomUser.objects.filter(email=guest_email).first()
            if existing:
                user = existing
                if not user.first_name:
                    user.first_name = f_name
                if not user.last_name and l_name:
                    user.last_name = l_name
                if not user.telefono:
                    user.telefono = tel_norm or guest_telefono
            else:
                user = CustomUser.objects.create_guest(
                    email=guest_email,
                    first_name=f_name,
                    last_name=l_name,
                    telefono=tel_norm or guest_telefono,
                )

            sellar_salud(user, request=request)
            sellar_terminos(user, request=request)
            user.save()

            perfil = PerfilCliente.objects.filter(user=user).first()
            if not perfil:
                rut_conflict = PerfilCliente.objects.filter(rut=rut_norm).exclude(user=user).first()
                if rut_conflict:
                    return Response({'error': f'El RUT {guest_rut} ya se encuentra registrado con otra cuenta. Inicia sesión para continuar.'}, status=status.HTTP_409_CONFLICT)
                perfil = PerfilCliente.objects.create(
                    user=user,
                    rut=rut_norm,
                    telefono=tel_norm or guest_telefono,
                )
            else:
                if not perfil.rut:
                    rut_conflict = PerfilCliente.objects.filter(rut=rut_norm).exclude(user=user).first()
                    if not rut_conflict:
                        perfil.rut = rut_norm
                if not perfil.telefono:
                    perfil.telefono = tel_norm or guest_telefono
                perfil.save()

            from rest_framework_simplejwt.tokens import RefreshToken
            token = RefreshToken.for_user(user)
            created_tokens = {
                'access': str(token.access_token),
                'refresh': str(token),
                'is_guest': getattr(user, 'is_guest', True),
                'email': user.email,
                'nombre': user.get_full_name() or user.email,
            }
        else:
            from accounts.consent import requiere_salud, ERROR_CONSENTIMIENTO_SALUD
            if not requiere_salud(user):
                return Response(
                    {'code': ERROR_CONSENTIMIENTO_SALUD, 'error': 'Debes autorizar el tratamiento de tus datos de salud visual para agendar una cita.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

        bloque_id = request.data.get('bloque')
        if not bloque_id:
            return Response({'error': 'Debes seleccionar un bloque horario.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            bloque = BloqueHorario.objects.select_for_update().select_related('tecnologo__sucursal').get(id=bloque_id, disponible=True)
        except BloqueHorario.DoesNotExist:
            return Response({'error': 'El bloque seleccionado ya no esta disponible.'}, status=status.HTTP_400_BAD_REQUEST)

        if bloque.fecha < date.today() or (bloque.fecha == date.today() and bloque.hora_inicio <= timezone.localtime().time()):
            return Response({'error': 'No se puede agendar en una fecha pasada.'}, status=status.HTTP_400_BAD_REQUEST)

        monto_consulta = Decimal(str(getattr(settings, 'CITA_PRECIO_CLP', 7000)))
        hold_minutos = int(getattr(settings, 'CITA_HOLD_MINUTOS', 10))
        expira_pago_en = timezone.now() + timedelta(minutes=hold_minutos)

        try:
            cita = CitaMedica.objects.create(
                cliente=user,
                bloque=bloque,
                estado=EstadoCita.PENDIENTE_PAGO,
                monto_consulta=monto_consulta,
                pagada=False,
                expira_pago_en=expira_pago_en,
            )
        except IntegrityError:
            return Response({'error': 'Este bloque ya fue reservado por otro paciente.'}, status=status.HTTP_400_BAD_REQUEST)

        bloque.disponible = False
        bloque.save(update_fields=['disponible'])
        cita = CitaMedica.objects.select_related('cliente', 'bloque__tecnologo__sucursal', 'orden_descuento').get(pk=cita.pk)

        res_data = self.get_serializer(cita).data
        if created_tokens:
            res_data['tokens'] = created_tokens

        return Response(res_data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='cancelar')
    def cancelar(self, request, pk=None):
        cita = self.get_object()
        if request.user.role == 'CLIENTE' and cita.cliente_id != request.user.id:
            return Response({'error': 'No puedes cancelar una cita que no es tuya.'}, status=status.HTTP_403_FORBIDDEN)
        with transaction.atomic():
            cita = CitaMedica.objects.select_for_update().select_related('bloque').get(pk=cita.pk)
            if cita.estado == EstadoCita.CANCELADA:
                return Response(self.get_serializer(cita).data)
            if cita.estado in (EstadoCita.COMPLETADA, EstadoCita.NO_ASISTIO):
                return Response({'error': 'No se puede cancelar una cita ya atendida.'}, status=status.HTTP_400_BAD_REQUEST)
            cita.cancelar()
        cita = CitaMedica.objects.select_related('cliente', 'bloque__tecnologo__sucursal', 'orden_descuento').get(pk=cita.pk)
        return Response(self.get_serializer(cita).data)

    @action(detail=True, methods=['post'], url_path='reagendar')
    def reagendar(self, request, pk=None):
        """Traslada la MISMA cita a un bloque nuevo de forma atomica: libera el
        viejo y reserva el nuevo. Si el nuevo ya no esta libre -> rollback y el
        turno actual NO se pierde. NO crea una cita nueva ni borra la vieja."""
        liberar_citas_pendientes_expiradas()
        nuevo_id = request.data.get('bloque')
        if not nuevo_id:
            return Response({'error': 'Debes indicar el nuevo bloque.'}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            try:
                cita = CitaMedica.objects.select_for_update().select_related('bloque').get(pk=pk)
            except CitaMedica.DoesNotExist:
                return Response({'error': 'Cita no encontrada.'}, status=status.HTTP_404_NOT_FOUND)
            if request.user.role == 'CLIENTE' and cita.cliente_id != request.user.id:
                return Response({'error': 'No puedes reagendar una cita que no es tuya.'}, status=status.HTTP_403_FORBIDDEN)
            if cita.estado not in (EstadoCita.AGENDADA, EstadoCita.CONFIRMADA):
                return Response({'error': 'Solo se puede reagendar una cita agendada y pagada.'}, status=status.HTTP_400_BAD_REQUEST)
            viejo = cita.bloque
            if str(viejo.id) == str(nuevo_id):
                return Response(self.get_serializer(cita).data)
            try:
                nuevo = BloqueHorario.objects.select_for_update().select_related('tecnologo__sucursal').get(pk=nuevo_id, disponible=True)
            except BloqueHorario.DoesNotExist:
                return Response({'error': 'El nuevo bloque ya no esta disponible.'}, status=status.HTTP_400_BAD_REQUEST)
            if nuevo.fecha < date.today() or (nuevo.fecha == date.today() and nuevo.hora_inicio <= timezone.localtime().time()):
                return Response({'error': 'No se puede reagendar a una fecha pasada.'}, status=status.HTTP_400_BAD_REQUEST)
            cita.bloque = nuevo
            cita.estado = EstadoCita.AGENDADA
            cita.save(update_fields=['bloque', 'estado'])
            if not CitaMedica.objects.filter(
                bloque=viejo,
                estado__in=[EstadoCita.PENDIENTE_PAGO, EstadoCita.AGENDADA, EstadoCita.CONFIRMADA, EstadoCita.COMPLETADA],
            ).exists():
                viejo.disponible = True
                viejo.save(update_fields=['disponible'])
            nuevo.disponible = False
            nuevo.save(update_fields=['disponible'])
        cita = CitaMedica.objects.select_related('cliente', 'bloque__tecnologo__sucursal', 'orden_descuento').get(pk=pk)
        from django.db import transaction as _tx
        from core.notifications import notify_cita
        cid = cita.pk
        _tx.on_commit(lambda: notify_cita(
            CitaMedica.objects.select_related('cliente', 'bloque__tecnologo__sucursal').get(pk=cid), 'reagendada'))
        return Response(self.get_serializer(cita).data)

    @action(detail=True, methods=['patch'], url_path='marcar')
    def marcar(self, request, pk=None):
        if request.user.role not in ('VENDEDOR', 'ADMIN'):
            return Response({'error': 'Solo vendedores o administradores.'}, status=status.HTTP_403_FORBIDDEN)
        nuevo = request.data.get('estado')
        if nuevo not in (EstadoCita.COMPLETADA, EstadoCita.NO_ASISTIO, EstadoCita.CANCELADA):
            return Response({'error': 'Estado invalido.'}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            cita = CitaMedica.objects.select_for_update().select_related('bloque').get(pk=pk)
            if cita.estado == nuevo:
                return Response(self.get_serializer(cita).data)
            if cita.estado in (EstadoCita.COMPLETADA, EstadoCita.NO_ASISTIO) and nuevo == EstadoCita.CANCELADA:
                return Response({'error': 'No se puede cancelar una cita ya atendida.'}, status=status.HTTP_400_BAD_REQUEST)
            if nuevo == EstadoCita.CANCELADA:
                cita.cancelar()
            else:
                cita.estado = nuevo
                cita.save(update_fields=['estado'])
        cita = CitaMedica.objects.select_related('cliente', 'bloque__tecnologo__sucursal', 'orden_descuento').get(pk=pk)
        return Response(self.get_serializer(cita).data)

    @action(detail=True, methods=['post'], url_path='completar')
    def completar(self, request, pk=None):
        if request.user.role not in ('VENDEDOR', 'ADMIN'):
            return Response({'error': 'Solo vendedores o administradores.'}, status=status.HTTP_403_FORBIDDEN)
        cita = self.get_object()
        if cita.estado == EstadoCita.CANCELADA:
            return Response({'error': 'No se puede completar una cita cancelada.'}, status=status.HTTP_400_BAD_REQUEST)
        cita.estado = EstadoCita.COMPLETADA
        cita.save(update_fields=['estado'])
        return Response(self.get_serializer(cita).data)
