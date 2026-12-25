from datetime import date, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.consent import sellar_salud, sellar_terminos
from appointments.models import BloqueHorario, CitaMedica, EstadoCita, Tecnologo
from core.models import Sucursal
from payments.models import EstadoTransaccion, TransaccionWebpay

User = get_user_model()


class WebpayCitaPaymentsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email='paciente_tbk@matizvision.cl',
            password='Password123!',
            role='CLIENTE',
        )
        sellar_salud(self.user)
        sellar_terminos(self.user)
        self.user.save()

        self.sucursal = Sucursal.objects.create(
            nombre='Sucursal Norte',
            direccion='Av. Norte 200',
            telefono='+56987654321',
        )
        self.tecnologo = Tecnologo.objects.create(
            sucursal=self.sucursal,
            nombre='Dr. Carlos Méndez',
            rut='98765432-1',
            especialidad='Oftalmología',
        )
        self.bloque = BloqueHorario.objects.create(
            tecnologo=self.tecnologo,
            fecha=date.today() + timedelta(days=2),
            hora_inicio=time(11, 0),
            hora_fin=time(11, 30),
            disponible=False,
        )
        self.cita = CitaMedica.objects.create(
            cliente=self.user,
            bloque=self.bloque,
            estado=EstadoCita.PENDIENTE_PAGO,
            monto_consulta=Decimal('7000'),
            pagada=False,
            expira_pago_en=timezone.now() + timedelta(minutes=10),
        )

    @patch('payments.views._tbk_commit')
    @patch('payments.views._tbk_create')
    def test_flujo_completo_pago_cita_7000_autorizado(self, mock_create, mock_commit):
        mock_create.return_value = {
            'token': 'tbk-ws-token-cita-ok',
            'url': 'https://webpay3gint.transbank.cl/webpayserver/initTransaction',
        }
        mock_commit.return_value = {
            'status': 'AUTHORIZED',
            'response_code': 0,
            'authorization_code': '1213',
            'payment_type_code': 'VD',
            'amount': 7000,
        }

        self.client.force_authenticate(user=self.user)
        res_create = self.client.post('/api/payments/webpay/create/', {'cita_id': self.cita.id}, format='json')
        self.assertEqual(res_create.status_code, 201)
        self.assertEqual(res_create.data['token'], 'tbk-ws-token-cita-ok')
        mock_create.assert_called_once()
        self.assertEqual(mock_create.call_args[0][2], 7000)

        with self.captureOnCommitCallbacks(execute=True):
            res_return = self.client.post('/api/payments/webpay/return/', {'token_ws': 'tbk-ws-token-cita-ok'}, format='json')
        self.assertEqual(res_return.status_code, 200)
        self.assertEqual(res_return.data['status'], 'AUTHORIZED')
        self.assertEqual(res_return.data['tipo'], 'cita')
        # Debe enviarse exactamente 1 correo de confirmación (sin duplicados)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('7,000', mail.outbox[0].body)

        self.cita.refresh_from_db()
        self.bloque.refresh_from_db()
        self.assertEqual(self.cita.estado, EstadoCita.AGENDADA)
        self.assertTrue(self.cita.pagada)
        self.assertIsNotNone(self.cita.fecha_pago)
        self.assertIsNone(self.cita.expira_pago_en)
        self.assertFalse(self.bloque.disponible)

    @patch('payments.views._tbk_commit')
    def test_pago_cita_rechazado_libera_bloque_horario(self, mock_commit):
        tx = TransaccionWebpay.objects.create(
            cita=self.cita,
            buy_order=f'CIT-{self.cita.id}-fail',
            session_id='SESS-FAIL',
            token='tbk-ws-token-cita-fail',
            amount=Decimal('7000'),
            status=EstadoTransaccion.INICIADA,
        )
        mock_commit.return_value = {
            'status': 'FAILED',
            'response_code': -1,
        }

        res_return = self.client.post('/api/payments/webpay/return/', {'token_ws': tx.token}, format='json')
        self.assertEqual(res_return.status_code, 200)
        self.assertEqual(res_return.data['tipo'], 'cita')

        self.cita.refresh_from_db()
        self.bloque.refresh_from_db()
        self.assertEqual(self.cita.estado, EstadoCita.CANCELADA)
        self.assertFalse(self.cita.pagada)
        self.assertTrue(self.bloque.disponible)

    def test_pago_cita_anulado_con_tbk_token_libera_bloque_horario(self):
        tx = TransaccionWebpay.objects.create(
            cita=self.cita,
            buy_order=f'CIT-{self.cita.id}-abort',
            session_id='SESS-ABORT',
            token='tbk-token-abort-123',
            amount=Decimal('7000'),
            status=EstadoTransaccion.INICIADA,
        )

        res_return = self.client.post('/api/payments/webpay/return/', {'tbk_token': tx.token}, format='json')
        self.assertEqual(res_return.status_code, 200)
        self.assertEqual(res_return.data['status'], EstadoTransaccion.ANULADA)
        self.assertEqual(res_return.data['tipo'], 'cita')

        self.cita.refresh_from_db()
        self.bloque.refresh_from_db()
        self.assertEqual(self.cita.estado, EstadoCita.CANCELADA)
        self.assertTrue(self.bloque.disponible)
