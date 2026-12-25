import logging
import uuid

from decouple import config
from django.db import transaction
from django.utils import timezone
from requests import RequestException
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

import requests

from appointments.models import CitaMedica, EstadoCita, liberar_citas_pendientes_expiradas
from orders.models import HistorialEstado, Orden

from .models import EstadoTransaccion, LogPago, TransaccionWebpay
from .serializers import (
    TransaccionWebpaySerializer,
    WebpayCreateSerializer,
    WebpayReturnSerializer,
)


logger = logging.getLogger(__name__)


TBK_BASE = {
    'integration': 'https://webpay3gint.transbank.cl',
    'integracion': 'https://webpay3gint.transbank.cl',
    'test':        'https://webpay3gint.transbank.cl',
    'production':  'https://webpay3g.transbank.cl',
    'produccion':  'https://webpay3g.transbank.cl',
    'prod':        'https://webpay3g.transbank.cl',
}
TBK_PATH = '/rswebpaytransaction/api/webpay/v1.3/transactions'


def _tbk_base():
    env = str(config('WEBPAY_ENVIRONMENT', default='integration')).strip().lower()
    return TBK_BASE.get(env, TBK_BASE['integration'])


def _tbk_headers():
    commerce_code = config('WEBPAY_COMMERCE_CODE', default='')
    api_key = config('WEBPAY_API_KEY', default='')
    if not commerce_code or not api_key:
        raise ValueError('WEBPAY_COMMERCE_CODE / WEBPAY_API_KEY no configurados.')
    return {
        'Tbk-Api-Key-Id': commerce_code,
        'Tbk-Api-Key-Secret': api_key,
        'Content-Type': 'application/json',
    }


def _tbk_create(buy_order, session_id, amount, return_url):
    resp = requests.post(
        _tbk_base() + TBK_PATH,
        headers=_tbk_headers(),
        json={
            'buy_order': buy_order,
            'session_id': session_id,
            'amount': amount,
            'return_url': return_url,
        },
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def _tbk_commit(token_ws):
    resp = requests.put(
        _tbk_base() + TBK_PATH + '/' + token_ws,
        headers=_tbk_headers(),
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def _revertir_stock(orden):
    orden.revertir_stock()


def _cita_payload(cita):
    b = cita.bloque
    return {
        'id': cita.id,
        'estado': cita.estado,
        'pagada': cita.pagada,
        'monto_consulta': int(cita.monto_consulta or 0),
        'fecha': b.fecha.isoformat() if b else '',
        'hora_inicio': str(b.hora_inicio)[:5] if b else '',
        'hora_fin': str(b.hora_fin)[:5] if b else '',
        'tecnologo': b.tecnologo.nombre if b and b.tecnologo else '',
        'sucursal': b.tecnologo.sucursal.nombre if b and b.tecnologo and b.tecnologo.sucursal else '',
    }


class WebpayCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):
        serializer = WebpayCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        orden_id = serializer.validated_data.get('orden_id')
        cita_id = serializer.validated_data.get('cita_id')

        return_url = config('WEBPAY_RETURN_URL', default='')
        if not return_url:
            return Response({'error': 'WEBPAY_RETURN_URL no está configurada.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        orden = None
        cita = None

        if orden_id:
            try:
                orden = Orden.objects.get(id=orden_id, cliente=request.user, estado='PENDIENTE')
            except Orden.DoesNotExist:
                return Response({'error': 'Orden no encontrada o no está en estado PENDIENTE.'}, status=status.HTTP_404_NOT_FOUND)

            if orden.total <= 0:
                return Response({'error': 'La orden no tiene un monto válido para pagar.'}, status=status.HTTP_400_BAD_REQUEST)

            buy_order = 'ORD-' + str(orden.id) + '-' + uuid.uuid4().hex[:8]
            session_id = 'SESS-' + str(request.user.id) + '-' + str(orden.id) + '-' + uuid.uuid4().hex[:8]
            # Si la orden es con ABONO, Webpay cobra solo el abono (50%); el saldo se paga en tienda
            amount = int(orden.monto_abonado) if getattr(orden, 'modo_pago', 'COMPLETO') == 'ABONO' else int(orden.total)
        else:
            liberar_citas_pendientes_expiradas()
            try:
                cita = CitaMedica.objects.select_related('bloque__tecnologo__sucursal').get(
                    id=cita_id,
                    cliente=request.user,
                    estado=EstadoCita.PENDIENTE_PAGO,
                )
            except CitaMedica.DoesNotExist:
                return Response({'error': 'Cita no encontrada o no está pendiente de pago.'}, status=status.HTTP_404_NOT_FOUND)

            if cita.expira_pago_en and cita.expira_pago_en <= timezone.now():
                cita.cancelar()
                return Response({'error': 'Tu reserva temporal expiró. Por favor vuelve a seleccionar el bloque horario.'}, status=status.HTTP_400_BAD_REQUEST)

            amount = int(cita.monto_consulta or 0)
            if amount <= 0:
                return Response({'error': 'La cita no tiene un monto válido para cobrar.'}, status=status.HTTP_400_BAD_REQUEST)

            buy_order = 'CIT-' + str(cita.id) + '-' + uuid.uuid4().hex[:8]
            session_id = 'SESS-C-' + str(request.user.id) + '-' + str(cita.id) + '-' + uuid.uuid4().hex[:8]

        try:
            data = _tbk_create(buy_order, session_id, amount, return_url)
        except (RequestException, ValueError) as error:
            logger.error('Error creando transacción Webpay: %s', error)
            if cita is not None and cita.estado == EstadoCita.PENDIENTE_PAGO:
                cita.cancelar()
            return Response({'error': 'No se pudo iniciar la transacción en Transbank.'}, status=status.HTTP_502_BAD_GATEWAY)

        token = data.get('token')
        url = data.get('url')
        if not token or not url:
            logger.error('Respuesta inválida de Transbank: %s', data)
            if cita is not None and cita.estado == EstadoCita.PENDIENTE_PAGO:
                cita.cancelar()
            return Response({'error': 'Respuesta inválida de Transbank.'}, status=status.HTTP_502_BAD_GATEWAY)

        transaccion = TransaccionWebpay.objects.create(
            orden=orden,
            cita=cita,
            buy_order=buy_order,
            session_id=session_id,
            token=token,
            amount=amount,
            status=EstadoTransaccion.INICIADA,
        )
        LogPago.objects.create(transaccion=transaccion, evento=LogPago.Evento.CREATE, raw_response=data)

        return Response({
            'url': url,
            'token': token,
            'transaccion': TransaccionWebpaySerializer(transaccion).data,
        }, status=status.HTTP_201_CREATED)


class WebpayReturnView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        data_in = request.data if request.data else request.query_params
        serializer = WebpayReturnSerializer(data=data_in)
        serializer.is_valid(raise_exception=True)
        token_ws = (serializer.validated_data.get('token_ws') or '').strip()
        tbk_token = (serializer.validated_data.get('tbk_token') or '').strip()

        # Caso 1: Usuario anuló la compra en el formulario Webpay (Transbank retorna TBK_TOKEN sin token_ws)
        if not token_ws and tbk_token:
            try:
                transaccion = (
                    TransaccionWebpay.objects.select_for_update(of=('self',))
                    .select_related('orden', 'cita__bloque__tecnologo__sucursal')
                    .get(token=tbk_token)
                )
            except TransaccionWebpay.DoesNotExist:
                return Response({'error': 'Transacción no encontrada.'}, status=status.HTTP_404_NOT_FOUND)

            tipo = 'cita' if transaccion.cita_id else 'orden'
            if transaccion.status == EstadoTransaccion.INICIADA:
                transaccion.status = EstadoTransaccion.ANULADA
                transaccion.save(update_fields=['status', 'actualizado_en'])
                LogPago.objects.create(
                    transaccion=transaccion,
                    evento=LogPago.Evento.RETURN,
                    raw_response={'aborted': True, 'tbk_token': tbk_token},
                )
                if transaccion.orden and transaccion.orden.estado == 'PENDIENTE':
                    orden = transaccion.orden
                    HistorialEstado.objects.create(orden=orden, estado_anterior=orden.estado, estado_nuevo='FALLIDA')
                    orden.estado = 'FALLIDA'
                    orden.save()
                    _revertir_stock(orden)
                if transaccion.cita and transaccion.cita.estado == EstadoCita.PENDIENTE_PAGO:
                    transaccion.cita.cancelar()

            payload = {
                'message': 'Pago anulado por el usuario.',
                'tipo': tipo,
                'status': transaccion.status,
            }
            if transaccion.orden_id:
                payload['orden_id'] = transaccion.orden_id
            if transaccion.cita_id:
                payload['cita_id'] = transaccion.cita_id
                payload['cita'] = _cita_payload(transaccion.cita)
            return Response(payload, status=status.HTTP_200_OK)

        # Caso 2: Retorno normal con token_ws
        try:
            transaccion = (
                TransaccionWebpay.objects.select_for_update(of=('self',))
                .select_related('orden', 'cita__bloque__tecnologo__sucursal', 'cita__cliente')
                .get(token=token_ws)
            )
        except TransaccionWebpay.DoesNotExist:
            return Response({'error': 'Transacción no encontrada.'}, status=status.HTTP_404_NOT_FOUND)

        orden = transaccion.orden
        cita = transaccion.cita
        tipo = 'cita' if cita is not None else 'orden'

        if transaccion.status != EstadoTransaccion.INICIADA:
            resp = {
                'message': 'Transacción ya procesada previamente.',
                'tipo': tipo,
                'status': transaccion.status,
            }
            if orden is not None:
                resp['orden_id'] = orden.id
            if cita is not None:
                resp['cita_id'] = cita.id
                resp['cita'] = _cita_payload(cita)
            return Response(resp, status=status.HTTP_200_OK)

        try:
            data = _tbk_commit(token_ws)
        except (RequestException, ValueError) as error:
            logger.error('Error confirmando pago Webpay: %s', error)
            LogPago.objects.create(transaccion=transaccion, evento=LogPago.Evento.ERROR, raw_response={'error': str(error)})
            transaccion.status = EstadoTransaccion.ERROR
            transaccion.save(update_fields=['status', 'actualizado_en'])
            if cita is not None and cita.estado == EstadoCita.PENDIENTE_PAGO:
                cita.cancelar()
            return Response({'error': 'No se pudo confirmar el pago en Transbank.', 'tipo': tipo}, status=status.HTTP_502_BAD_GATEWAY)

        LogPago.objects.create(transaccion=transaccion, evento=LogPago.Evento.COMMIT, raw_response=data)

        status_tbk = data.get('status')
        response_code = data.get('response_code')
        transaccion.response_code = response_code
        transaccion.authorization_code = str(data.get('authorization_code') or '')
        transaccion.payment_type_code = str(data.get('payment_type_code') or '')
        transaccion.installments_number = data.get('installments_number')
        transaccion.installments_amount = data.get('installments_amount')

        if status_tbk == 'AUTHORIZED' and response_code == 0:
            transaccion.status = EstadoTransaccion.AUTHORIZED
            transaccion.save()

            if orden is not None:
                if orden.estado == 'PENDIENTE':
                    HistorialEstado.objects.create(orden=orden, estado_anterior=orden.estado, estado_nuevo='PAGADA')
                    orden.estado = 'PAGADA'
                    orden.save()
                return Response({
                    'message': 'Pago exitoso.',
                    'tipo': 'orden',
                    'orden_id': orden.id,
                    'status': 'AUTHORIZED',
                }, status=status.HTTP_200_OK)

            if cita is not None:
                cita.estado = EstadoCita.AGENDADA
                cita.pagada = True
                cita.fecha_pago = timezone.now()
                cita.expira_pago_en = None
                cita.save(update_fields=['estado', 'pagada', 'fecha_pago', 'expira_pago_en'])
                if cita.bloque.disponible:
                    cita.bloque.disponible = False
                    cita.bloque.save(update_fields=['disponible'])

                return Response({
                    'message': 'Pago exitoso. Tu cita clínica ha sido confirmada.',
                    'tipo': 'cita',
                    'cita_id': cita.id,
                    'status': 'AUTHORIZED',
                    'cita': _cita_payload(cita),
                }, status=status.HTTP_200_OK)

        transaccion.status = status_tbk or EstadoTransaccion.RECHAZADA
        transaccion.save()

        if orden is not None:
            if orden.estado == 'PENDIENTE':
                HistorialEstado.objects.create(orden=orden, estado_anterior=orden.estado, estado_nuevo='FALLIDA')
                orden.estado = 'FALLIDA'
                orden.save()
                _revertir_stock(orden)
            return Response({
                'message': 'Pago rechazado o fallido.',
                'tipo': 'orden',
                'orden_id': orden.id,
                'status': transaccion.status,
            }, status=status.HTTP_200_OK)

        if cita is not None:
            if cita.estado == EstadoCita.PENDIENTE_PAGO:
                cita.cancelar()
            return Response({
                'message': 'Pago rechazado o fallido. El horario seleccionado fue liberado.',
                'tipo': 'cita',
                'cita_id': cita.id,
                'status': transaccion.status,
                'cita': _cita_payload(cita),
            }, status=status.HTTP_200_OK)

        return Response({'message': 'Pago rechazado o fallido.', 'status': transaccion.status}, status=status.HTTP_200_OK)
