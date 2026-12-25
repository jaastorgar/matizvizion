from datetime import date, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.consent import sellar_salud, sellar_terminos
from appointments.models import BloqueHorario, CitaMedica, EstadoCita, Tecnologo, liberar_citas_pendientes_expiradas
from core.models import Sucursal
from payments.models import EstadoTransaccion, TransaccionWebpay

User = get_user_model()


class AppointmentReservationHoldTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email='paciente@matizvision.cl',
            password='Password123!',
            role='CLIENTE',
        )
        sellar_salud(self.user)
        sellar_terminos(self.user)
        self.user.save()

        self.sucursal = Sucursal.objects.create(
            nombre='Sucursal Centro',
            direccion='Av. Principal 100',
            telefono='+56912345678',
        )
        self.tecnologo = Tecnologo.objects.create(
            sucursal=self.sucursal,
            nombre='Dra. Sofía Lagos',
            rut='12345678-5',
            especialidad='Optometría',
        )
        self.manana = date.today() + timedelta(days=1)
        self.bloque = BloqueHorario.objects.create(
            tecnologo=self.tecnologo,
            fecha=self.manana,
            hora_inicio=time(10, 0),
            hora_fin=time(10, 30),
            disponible=True,
        )

    def test_crear_cita_queda_pendiente_pago_7000_y_reserva_bloque_10_min(self):
        self.client.force_authenticate(user=self.user)
        resp = self.client.post('/api/appointments/citas/', {'bloque': self.bloque.id}, format='json')
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data['estado'], EstadoCita.PENDIENTE_PAGO)
        self.assertEqual(Decimal(str(resp.data['monto_consulta'])), Decimal('7000.00'))
        self.assertFalse(resp.data['pagada'])
        self.assertIsNotNone(resp.data['expira_pago_en'])

        self.bloque.refresh_from_db()
        self.assertFalse(self.bloque.disponible)
        # No debe enviar mail de cita confirmada mientras no pague en Transbank
        self.assertEqual(len(mail.outbox), 0)

    def test_expiracion_de_reserva_temporal_libera_bloque_y_permite_nuevo_agendamiento(self):
        cita_expirada = CitaMedica.objects.create(
            cliente=self.user,
            bloque=self.bloque,
            estado=EstadoCita.PENDIENTE_PAGO,
            monto_consulta=Decimal('7000'),
            pagada=False,
            expira_pago_en=timezone.now() - timedelta(minutes=1),
        )
        self.bloque.disponible = False
        self.bloque.save(update_fields=['disponible'])

        TransaccionWebpay.objects.create(
            cita=cita_expirada,
            buy_order=f'CIT-{cita_expirada.id}-test',
            session_id='SESS-TEST',
            token='tok-expirado-123',
            amount=Decimal('7000'),
            status=EstadoTransaccion.INICIADA,
        )

        # Al consultar bloques disponibles, debe liberarse automáticamente
        resp_bloques = self.client.get(f'/api/appointments/bloques/?sucursal={self.sucursal.id}&fecha={self.manana.isoformat()}')
        self.assertEqual(resp_bloques.status_code, 200)
        self.assertEqual(len(resp_bloques.data), 1)
        self.assertEqual(resp_bloques.data[0]['id'], self.bloque.id)

        cita_expirada.refresh_from_db()
        self.assertEqual(cita_expirada.estado, EstadoCita.CANCELADA)
        self.assertEqual(cita_expirada.transacciones.first().status, EstadoTransaccion.EXPIRADA)

        # Otro paciente puede reservar el mismo bloque liberado sin IntegrityError
        otro = User.objects.create_user(email='otro@matizvision.cl', password='Password123!', role='CLIENTE')
        sellar_salud(otro)
        sellar_terminos(otro)
        otro.save()
        self.client.force_authenticate(user=otro)
        resp2 = self.client.post('/api/appointments/citas/', {'bloque': self.bloque.id}, format='json')
        self.assertEqual(resp2.status_code, 201)
        self.assertEqual(resp2.data['estado'], EstadoCita.PENDIENTE_PAGO)
