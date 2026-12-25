from rest_framework import serializers
from .models import Tecnologo, BloqueHorario, CitaMedica


class TecnologoSerializer(serializers.ModelSerializer):
    sucursal_nombre = serializers.ReadOnlyField(source='sucursal.nombre')

    class Meta:
        model = Tecnologo
        fields = ['id', 'nombre', 'especialidad', 'sucursal', 'sucursal_nombre']


class BloqueHorarioSerializer(serializers.ModelSerializer):
    tecnologo_nombre = serializers.ReadOnlyField(source='tecnologo.nombre')

    class Meta:
        model = BloqueHorario
        fields = ['id', 'tecnologo', 'tecnologo_nombre', 'fecha', 'hora_inicio', 'hora_fin', 'disponible']


class CitaMedicaSerializer(serializers.ModelSerializer):
    cliente_email = serializers.ReadOnlyField(source='cliente.email')
    cliente_nombre = serializers.SerializerMethodField()
    cliente_rut = serializers.SerializerMethodField()
    cliente_telefono = serializers.SerializerMethodField()
    bloque_fecha = serializers.ReadOnlyField(source='bloque.fecha')
    bloque_hora_inicio = serializers.ReadOnlyField(source='bloque.hora_inicio')
    bloque_hora_fin = serializers.ReadOnlyField(source='bloque.hora_fin')
    tecnologo_nombre = serializers.ReadOnlyField(source='bloque.tecnologo.nombre')
    sucursal_nombre = serializers.ReadOnlyField(source='bloque.tecnologo.sucursal.nombre')
    orden_descuento_codigo = serializers.ReadOnlyField(source='orden_descuento.codigo')
    tiene_credito_lentes = serializers.ReadOnlyField()

    class Meta:
        model = CitaMedica
        fields = [
            'id', 'cliente', 'cliente_email', 'cliente_nombre', 'cliente_rut', 'cliente_telefono',
            'bloque', 'bloque_fecha', 'bloque_hora_inicio',
            'bloque_hora_fin', 'tecnologo_nombre', 'sucursal_nombre',
            'estado', 'monto_consulta', 'pagada', 'fecha_pago', 'expira_pago_en',
            'descuento_aplicado', 'orden_descuento', 'orden_descuento_codigo', 'tiene_credito_lentes',
            'fecha_reserva',
        ]
        read_only_fields = [
            'id', 'cliente', 'cliente_email', 'cliente_nombre', 'cliente_rut', 'cliente_telefono',
            'bloque_fecha', 'bloque_hora_inicio',
            'bloque_hora_fin', 'tecnologo_nombre', 'sucursal_nombre',
            'estado', 'monto_consulta', 'pagada', 'fecha_pago', 'expira_pago_en',
            'descuento_aplicado', 'orden_descuento', 'orden_descuento_codigo', 'tiene_credito_lentes',
            'fecha_reserva',
        ]

    def get_cliente_nombre(self, obj):
        if not obj.cliente:
            return ''
        full = obj.cliente.get_full_name()
        return full if full else obj.cliente.email

    def get_cliente_rut(self, obj):
        if not obj.cliente:
            return ''
        perfil = getattr(obj.cliente, 'perfil_cliente', None)
        return getattr(perfil, 'rut', '') or ''

    def get_cliente_telefono(self, obj):
        if not obj.cliente:
            return ''
        if obj.cliente.telefono:
            return obj.cliente.telefono
        perfil = getattr(obj.cliente, 'perfil_cliente', None)
        return getattr(perfil, 'telefono', '') or ''
