from rest_framework import serializers

from .models import LogPago, TransaccionWebpay


class TransaccionWebpaySerializer(serializers.ModelSerializer):
    class Meta:
        model = TransaccionWebpay
        fields = ['id', 'orden', 'cita', 'buy_order', 'session_id', 'token', 'amount', 'status']
        read_only_fields = fields


class LogPagoSerializer(serializers.ModelSerializer):
    class Meta:
        model = LogPago
        fields = ['id', 'transaccion', 'raw_response', 'fecha_registro']
        read_only_fields = fields


class WebpayCreateSerializer(serializers.Serializer):
    orden_id = serializers.IntegerField(required=False, allow_null=True)
    cita_id = serializers.IntegerField(required=False, allow_null=True)

    def validate(self, attrs):
        orden_id = attrs.get('orden_id')
        cita_id = attrs.get('cita_id')
        if bool(orden_id) == bool(cita_id):
            raise serializers.ValidationError('Debes indicar exactamente uno de "orden_id" o "cita_id".')
        return attrs


class WebpayReturnSerializer(serializers.Serializer):
    token_ws = serializers.CharField(max_length=255, required=False, allow_blank=True, default='')
    tbk_token = serializers.CharField(max_length=255, required=False, allow_blank=True, default='')

    def validate(self, attrs):
        if not attrs.get('token_ws') and not attrs.get('tbk_token'):
            raise serializers.ValidationError('Debes proporcionar "token_ws" o "tbk_token".')
        return attrs
