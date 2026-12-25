from datetime import date, time, timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from appointments.models import BloqueHorario, CitaMedica, EstadoCita, Tecnologo
from core.models import Sucursal
from store.models import Categoria, Producto
from orders.models import Carrito, EstadoOrden, ItemCarrito, ItemOrden, Orden, ResolucionDevolucion, SolicitudDevolucion

User = get_user_model()


class StockAutomaticoRestorationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='test@matizvision.cl',
            password='Password123!',
            role='CLIENTE'
        )
        self.categoria = Categoria.objects.create(nombre='Armazones')
        self.producto = Producto.objects.create(
            categoria=self.categoria,
            nombre='Armazón Titanio',
            sku='ARM-TIT-01',
            precio=Decimal('50000.00'),
            stock=10,
        )

    def _crear_orden(self, cantidad=2, estado=EstadoOrden.PENDIENTE):
        # Descuenta stock como lo hace el checkout real
        self.producto.stock -= cantidad
        self.producto.save(update_fields=['stock'])

        orden = Orden.objects.create(
            cliente=self.user,
            total=Decimal('50000.00') * cantidad,
            estado=estado,
        )
        ItemOrden.objects.create(
            orden=orden,
            producto=self.producto,
            precio_unitario=Decimal('50000.00'),
            cantidad=cantidad,
        )
        return orden

    def test_cancelacion_via_cambiar_estado_repone_stock(self):
        orden = self._crear_orden(cantidad=3)
        self.assertEqual(self.producto.stock, 7)
        self.assertFalse(orden.stock_revertido)

        orden.cambiar_estado(EstadoOrden.CANCELADA)
        orden.refresh_from_db()
        self.producto.refresh_from_db()

        self.assertTrue(orden.stock_revertido)
        self.assertEqual(self.producto.stock, 10)

    def test_cancelacion_via_save_directo_repone_stock(self):
        # Simula cambio directo en Django Admin dropdown
        orden = self._crear_orden(cantidad=2)
        self.assertEqual(self.producto.stock, 8)

        orden.estado = EstadoOrden.CANCELADA
        orden.save()
        orden.refresh_from_db()
        self.producto.refresh_from_db()

        self.assertTrue(orden.stock_revertido)
        self.assertEqual(self.producto.stock, 10)

    def test_fallida_repone_stock(self):
        # Simula fallo en Webpay / pasarela de pagos
        orden = self._crear_orden(cantidad=4)
        self.assertEqual(self.producto.stock, 6)

        orden.cambiar_estado(EstadoOrden.FALLIDA)
        orden.refresh_from_db()
        self.producto.refresh_from_db()

        self.assertTrue(orden.stock_revertido)
        self.assertEqual(self.producto.stock, 10)

    def test_devolucion_directa_repone_stock(self):
        # Orden entregada que el admin/vendedor pasa a DEVUELTA
        orden = self._crear_orden(cantidad=2, estado=EstadoOrden.ENTREGADA)
        self.assertEqual(self.producto.stock, 8)

        orden.cambiar_estado(EstadoOrden.DEVUELTA)
        orden.refresh_from_db()
        self.producto.refresh_from_db()

        self.assertTrue(orden.stock_revertido)
        self.assertEqual(self.producto.stock, 10)

    def test_idempotencia_revertir_stock(self):
        # Múltiples ejecuciones nunca deben duplicar stock
        orden = self._crear_orden(cantidad=3)
        self.assertEqual(self.producto.stock, 7)

        unidades_1 = orden.revertir_stock()
        self.assertEqual(unidades_1, 3)
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 10)

        # Segunda llamada directa no debe añadir nada
        unidades_2 = orden.revertir_stock()
        self.assertEqual(unidades_2, 0)
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 10)

        # Tercera llamada vía save tampoco
        orden.save()
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 10)

    def test_solicitud_devolucion_parcial_y_total_sin_duplicar(self):
        # Orden con 2 unidades
        orden = self._crear_orden(cantidad=2, estado=EstadoOrden.ENTREGADA)
        item = orden.items.first()
        self.assertEqual(self.producto.stock, 8)

        # 1. Devolución de 1 unidad
        sol1 = SolicitudDevolucion.objects.create(
            orden=orden,
            cliente=self.user,
            motivo='No me gustó el color',
            cantidades={str(item.id): 1},
        )
        sol1.items.add(item)
        sol1.revertir_stock_items()
        sol1.estado = 'APROBADA'
        sol1.resolucion = ResolucionDevolucion.DEVOLUCION
        sol1.save()

        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 9)  # 8 + 1 = 9

        # 2. Devolución de la 2da unidad restante
        sol2 = SolicitudDevolucion.objects.create(
            orden=orden,
            cliente=self.user,
            motivo='Devolución del resto',
            cantidades={str(item.id): 1},
        )
        sol2.items.add(item)
        sol2.revertir_stock_items()
        sol2.estado = 'APROBADA'
        sol2.resolucion = ResolucionDevolucion.DEVOLUCION
        sol2.save()

        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 10)  # 9 + 1 = 10

        # Ahora la orden pasa formalmente a DEVUELTA
        orden.cambiar_estado(EstadoOrden.DEVUELTA)
        orden.refresh_from_db()
        self.producto.refresh_from_db()

        # El stock NO se debe haber incrementado de nuevo (debe mantenerse en 10)
        self.assertEqual(self.producto.stock, 10)
        self.assertTrue(orden.stock_revertido)

    def test_eliminacion_de_orden_activa_restituye_stock(self):
        # Si una orden activa es borrada, su stock reservado debe ser restituido
        orden = self._crear_orden(cantidad=2, estado=EstadoOrden.PAGADA)
        self.assertEqual(self.producto.stock, 8)

        orden.delete()
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 10)


class DescuentoCitaPorCompraLentesTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email='comprador_cita@matizvision.cl',
            password='Password123!',
            role='CLIENTE',
        )
        self.cat_armazon = Categoria.objects.create(nombre='Armazón')
        self.cat_accesorio = Categoria.objects.create(nombre='Accesorios')
        self.lente = Producto.objects.create(
            categoria=self.cat_armazon,
            nombre='Armazón Clásico',
            sku='ARM-CLA-01',
            precio=Decimal('60000.00'),
            stock=10,
            configurable_lente=True,
        )
        self.accesorio = Producto.objects.create(
            categoria=self.cat_accesorio,
            nombre='Paño Microfibra',
            sku='ACC-PAN-01',
            precio=Decimal('10000.00'),
            stock=10,
            configurable_lente=False,
        )
        self.sucursal = Sucursal.objects.create(
            nombre='Sucursal Central',
            direccion='Av. Central 500',
            telefono='+56911112222',
        )
        self.tecnologo = Tecnologo.objects.create(
            sucursal=self.sucursal,
            nombre='Dra. Ana Pérez',
            rut='11222333-9',
            especialidad='Optometría',
        )
        self.bloque = BloqueHorario.objects.create(
            tecnologo=self.tecnologo,
            fecha=date.today() + timedelta(days=3),
            hora_inicio=time(15, 0),
            hora_fin=time(15, 30),
            disponible=False,
        )
        self.cita = CitaMedica.objects.create(
            cliente=self.user,
            bloque=self.bloque,
            estado=EstadoCita.AGENDADA,
            monto_consulta=Decimal('7000.00'),
            pagada=True,
            fecha_pago=timezone.now(),
        )
        self.carrito = Carrito.objects.create(cliente=self.user)

    def test_compra_lentes_descuenta_7000_de_cita_pagada_una_sola_vez(self):
        ItemCarrito.objects.create(carrito=self.carrito, producto=self.lente, cantidad=1, tipo_lente='MONOFOCAL', uso_lente='LEJOS')
        self.client.force_authenticate(user=self.user)

        res_cred = self.client.get('/api/orders/credito-cita/')
        self.assertEqual(res_cred.status_code, 200)
        self.assertTrue(res_cred.data['tiene_credito'])
        self.assertTrue(res_cred.data['carrito_incluye_lentes'])
        self.assertEqual(res_cred.data['descuento_aplicable'], 7000)

        res_ord = self.client.post('/api/orders/ordenes/', {'modo_pago': 'COMPLETO'}, format='json')
        self.assertEqual(res_ord.status_code, 201)
        self.assertEqual(Decimal(str(res_ord.data['subtotal_productos'])), Decimal('60000.00'))
        self.assertEqual(Decimal(str(res_ord.data['descuento_cita'])), Decimal('7000.00'))
        self.assertEqual(Decimal(str(res_ord.data['total'])), Decimal('53000.00'))

        self.cita.refresh_from_db()
        self.assertTrue(self.cita.descuento_aplicado)
        self.assertEqual(self.cita.orden_descuento_id, res_ord.data['id'])

        # Segunda compra de lentes no vuelve a descontar la misma cita
        ItemCarrito.objects.create(carrito=self.carrito, producto=self.lente, cantidad=1, tipo_lente='MONOFOCAL', uso_lente='LEJOS')
        res_ord2 = self.client.post('/api/orders/ordenes/', {'modo_pago': 'COMPLETO'}, format='json')
        self.assertEqual(res_ord2.status_code, 201)
        self.assertEqual(Decimal(str(res_ord2.data['descuento_cita'])), Decimal('0.00'))
        self.assertEqual(Decimal(str(res_ord2.data['total'])), Decimal('60000.00'))

    def test_compra_solo_accesorio_no_consume_credito_cita(self):
        ItemCarrito.objects.create(carrito=self.carrito, producto=self.accesorio, cantidad=1)
        self.client.force_authenticate(user=self.user)

        res_cred = self.client.get('/api/orders/credito-cita/')
        self.assertEqual(res_cred.status_code, 200)
        self.assertTrue(res_cred.data['tiene_credito'])
        self.assertFalse(res_cred.data['carrito_incluye_lentes'])
        self.assertEqual(res_cred.data['descuento_aplicable'], 0)

        res_ord = self.client.post('/api/orders/ordenes/', {'modo_pago': 'COMPLETO'}, format='json')
        self.assertEqual(res_ord.status_code, 201)
        self.assertEqual(Decimal(str(res_ord.data['descuento_cita'])), Decimal('0.00'))
        self.assertEqual(Decimal(str(res_ord.data['total'])), Decimal('10000.00'))

        self.cita.refresh_from_db()
        self.assertFalse(self.cita.descuento_aplicado)

    def test_orden_fallida_restituye_credito_cita(self):
        ItemCarrito.objects.create(carrito=self.carrito, producto=self.lente, cantidad=1, tipo_lente='MONOFOCAL', uso_lente='LEJOS')
        self.client.force_authenticate(user=self.user)

        res_ord = self.client.post('/api/orders/ordenes/', {'modo_pago': 'ABONO'}, format='json')
        self.assertEqual(res_ord.status_code, 201)
        # 50% de 53000 = 26500
        self.assertEqual(Decimal(str(res_ord.data['monto_abonado'])), Decimal('26500.00'))

        orden = Orden.objects.get(pk=res_ord.data['id'])
        self.cita.refresh_from_db()
        self.assertTrue(self.cita.descuento_aplicado)

        orden.cambiar_estado(EstadoOrden.FALLIDA)
        self.cita.refresh_from_db()
        self.assertFalse(self.cita.descuento_aplicado)
        self.assertIsNone(self.cita.orden_descuento)

    def test_lente_cubierto_al_100_por_cita_pasa_a_pagada_sin_webpay(self):
        lente_economico = Producto.objects.create(
            categoria=self.cat_armazon,
            nombre='Armazón Promo',
            sku='ARM-PRO-01',
            precio=Decimal('6000.00'),
            stock=5,
            configurable_lente=True,
        )
        ItemCarrito.objects.create(carrito=self.carrito, producto=lente_economico, cantidad=1, tipo_lente='MONOFOCAL', uso_lente='CERCA')
        self.client.force_authenticate(user=self.user)

        res_ord = self.client.post('/api/orders/ordenes/', {'modo_pago': 'COMPLETO'}, format='json')
        self.assertEqual(res_ord.status_code, 201)
        self.assertEqual(Decimal(str(res_ord.data['descuento_cita'])), Decimal('6000.00'))
        self.assertEqual(Decimal(str(res_ord.data['total'])), Decimal('0.00'))
        self.assertEqual(res_ord.data['estado'], EstadoOrden.PAGADA)
