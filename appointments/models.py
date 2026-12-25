from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class EstadoCita(models.TextChoices):
    PENDIENTE_PAGO = 'PENDIENTE_PAGO', 'Pendiente de pago'
    AGENDADA = 'AGENDADA', 'Agendada'
    CONFIRMADA = 'CONFIRMADA', 'Confirmada'
    COMPLETADA = 'COMPLETADA', 'Completada'
    CANCELADA = 'CANCELADA', 'Cancelada'
    NO_ASISTIO = 'NO_ASISTIO', 'No Asistió'


class Tecnologo(models.Model):
    sucursal = models.ForeignKey('core.Sucursal', on_delete=models.CASCADE, related_name='tecnologos', db_index=True)
    nombre = models.CharField('Nombre completo', max_length=150)
    rut = models.CharField('RUT', max_length=12, unique=True)
    especialidad = models.CharField('Especialidad', max_length=100)
    activo = models.BooleanField('Activo', default=True)

    class Meta:
        verbose_name = 'Tecnólogo'
        verbose_name_plural = 'Tecnólogos'
        ordering = ['nombre']

    @staticmethod
    def normalizar_rut(rut):
        if not rut:
            return rut
        return rut.strip().upper().replace('.', '').replace('-', '').replace(' ', '')

    def clean(self):
        super().clean()
        self.rut = self.normalizar_rut(self.rut)

    def save(self, *args, **kwargs):
        self.rut = self.normalizar_rut(self.rut)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nombre


class BloqueHorario(models.Model):
    tecnologo = models.ForeignKey(Tecnologo, on_delete=models.CASCADE, related_name='bloques')
    fecha = models.DateField('Fecha', db_index=True)
    hora_inicio = models.TimeField('Hora de inicio')
    hora_fin = models.TimeField('Hora de fin')
    disponible = models.BooleanField('Disponible', default=True, db_index=True)

    class Meta:
        verbose_name = 'Bloque horario'
        verbose_name_plural = 'Bloques horarios'
        ordering = ['fecha', 'hora_inicio']
        constraints = [
            models.UniqueConstraint(fields=['tecnologo', 'fecha', 'hora_inicio'], name='bloque_unico_tecnologo_fecha_inicio')
        ]

    def clean(self):
        super().clean()
        if self.hora_inicio and self.hora_fin and self.hora_inicio >= self.hora_fin:
            raise ValidationError('La hora de inicio debe ser anterior a la hora de fin.')
        if self.tecnologo_id and self.fecha and self.hora_inicio and self.hora_fin:
            solapados = BloqueHorario.objects.filter(
                tecnologo=self.tecnologo, fecha=self.fecha,
                hora_inicio__lt=self.hora_fin, hora_fin__gt=self.hora_inicio,
            )
            if self.pk:
                solapados = solapados.exclude(pk=self.pk)
            if solapados.exists():
                raise ValidationError('Este bloque se solapa con otro ya existente del mismo tecnólogo.')

    def __str__(self):
        return f"{self.fecha} {self.hora_inicio}-{self.hora_fin} | {self.tecnologo.nombre}"


class CitaMedica(models.Model):
    Estado = EstadoCita
    cliente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='citas')
    bloque = models.ForeignKey(BloqueHorario, on_delete=models.PROTECT, related_name='citas')
    estado = models.CharField('Estado', max_length=20, choices=EstadoCita.choices, default=EstadoCita.PENDIENTE_PAGO, db_index=True)
    monto_consulta = models.DecimalField('Monto consulta (CLP)', max_digits=10, decimal_places=2, default=Decimal('7000'))
    pagada = models.BooleanField('Pagada vía Transbank', default=False, db_index=True)
    fecha_pago = models.DateTimeField('Fecha de pago', null=True, blank=True)
    expira_pago_en = models.DateTimeField('Expira reserva temporal', null=True, blank=True, db_index=True)
    descuento_aplicado = models.BooleanField('Crédito aplicado en compra de lentes', default=False, db_index=True)
    orden_descuento = models.ForeignKey(
        'orders.Orden',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='citas_descontadas',
    )
    fecha_reserva = models.DateTimeField('Fecha de reserva', auto_now_add=True)

    class Meta:
        verbose_name = 'Cita médica'
        verbose_name_plural = 'Citas médicas'
        ordering = ['-fecha_reserva']
        constraints = [
            models.CheckConstraint(condition=models.Q(estado__in=EstadoCita.values), name='cita_estado_valido'),
            models.UniqueConstraint(
                fields=['bloque'],
                condition=models.Q(estado__in=['PENDIENTE_PAGO', 'AGENDADA', 'CONFIRMADA', 'COMPLETADA']),
                name='unique_cita_activa_por_bloque',
            ),
        ]

    @property
    def tiene_credito_lentes(self):
        return (
            self.pagada
            and not self.descuento_aplicado
            and self.estado in (EstadoCita.AGENDADA, EstadoCita.CONFIRMADA, EstadoCita.COMPLETADA)
        )

    def __str__(self):
        return f"Cita #{self.id}: {self.cliente.email} - {self.bloque}"

    def save(self, *args, **kwargs):
        if self.pk:
            self._prev_estado = CitaMedica.objects.filter(pk=self.pk).values_list('estado', flat=True).first()
        super().save(*args, **kwargs)

    def cancelar(self):
        if self.estado == EstadoCita.COMPLETADA:
            raise ValidationError('No se puede cancelar una cita ya completada.')
        if self.estado == EstadoCita.CANCELADA:
            return
        self.estado = EstadoCita.CANCELADA
        self.expira_pago_en = None
        self.save(update_fields=['estado', 'expira_pago_en'])
        bloque = self.bloque
        if not CitaMedica.objects.filter(
            bloque=bloque,
            estado__in=[EstadoCita.PENDIENTE_PAGO, EstadoCita.AGENDADA, EstadoCita.CONFIRMADA, EstadoCita.COMPLETADA],
        ).exists():
            bloque.disponible = True
            bloque.save(update_fields=['disponible'])


def liberar_citas_pendientes_expiradas():
    """
    Libera automáticamente las reservas temporales en estado PENDIENTE_PAGO
    cuyo plazo de pago (por defecto 10 minutos) ya expiró.
    """
    from django.db import transaction
    from django.utils import timezone
    from payments.models import EstadoTransaccion, TransaccionWebpay

    ahora = timezone.now()
    expiradas_ids = list(
        CitaMedica.objects.filter(
            estado=EstadoCita.PENDIENTE_PAGO,
            expira_pago_en__isnull=False,
            expira_pago_en__lte=ahora,
        ).values_list('id', flat=True)
    )
    if not expiradas_ids:
        return 0

    liberadas = 0
    with transaction.atomic():
        citas = list(
            CitaMedica.objects.select_for_update()
            .select_related('bloque')
            .filter(id__in=expiradas_ids, estado=EstadoCita.PENDIENTE_PAGO)
        )
        for c in citas:
            c.estado = EstadoCita.CANCELADA
            c.expira_pago_en = None
            c.save(update_fields=['estado', 'expira_pago_en'])
            TransaccionWebpay.objects.filter(
                cita=c, status=EstadoTransaccion.INICIADA
            ).update(status=EstadoTransaccion.EXPIRADA)
            if not CitaMedica.objects.filter(
                bloque=c.bloque,
                estado__in=[EstadoCita.PENDIENTE_PAGO, EstadoCita.AGENDADA, EstadoCita.CONFIRMADA, EstadoCita.COMPLETADA],
            ).exists():
                c.bloque.disponible = True
                c.bloque.save(update_fields=['disponible'])
            liberadas += 1
    return liberadas


def autocancelar_citas_vencidas():
    """
    Cancela automáticamente todas las citas médicas cuya fecha u horario ya expiró
    y que quedaron en estado 'AGENDADA' o 'CONFIRMADA' sin haber sido atendidas,
    y libera también reservas temporales de pago expiradas.
    """
    liberar_citas_pendientes_expiradas()

    from django.utils import timezone
    ahora = timezone.localtime()
    hoy = ahora.date()
    hora_actual = ahora.time()

    from django.db.models import Q
    condicion_pasada = (
        Q(bloque__fecha__lt=hoy) |
        Q(bloque__fecha=hoy, bloque__hora_fin__lt=hora_actual)
    )

    citas_vencidas = CitaMedica.objects.filter(
        condicion_pasada,
        estado__in=[EstadoCita.AGENDADA, EstadoCita.CONFIRMADA]
    )

    ids = list(citas_vencidas.values_list('id', flat=True))
    if ids:
        CitaMedica.objects.filter(id__in=ids).update(estado=EstadoCita.CANCELADA)
    return len(ids)


# ---- Signal: mail en alta/confirmación de pago (agendada) y en cambios de estado (cancelada/completada) ----
from django.db import transaction as _tx
from django.db.models.signals import post_save as _post_save_cita
from django.dispatch import receiver as _receiver_cita


def _enviar_mail_cita(cita_id, evento):
    from core.notifications import notify_cita
    try:
        c = CitaMedica.objects.select_related('cliente', 'bloque__tecnologo__sucursal').get(pk=cita_id)
        notify_cita(c, evento)
    except CitaMedica.DoesNotExist:
        pass


@_receiver_cita(_post_save_cita, sender=CitaMedica)
def _cita_mail(sender, instance, created, **kwargs):
    if created:
        if instance.estado == EstadoCita.PENDIENTE_PAGO:
            return
        evento = 'agendada'
    else:
        prev = getattr(instance, '_prev_estado', None)
        if prev is None or prev == instance.estado:
            return
        if prev == EstadoCita.PENDIENTE_PAGO and instance.estado == EstadoCita.AGENDADA:
            evento = 'agendada'
        elif prev == EstadoCita.PENDIENTE_PAGO and instance.estado == EstadoCita.CANCELADA:
            # Expiró o fue rechazada antes de pagarse: no enviar correo de cancelación de cita confirmada
            return
        else:
            evento = {'CANCELADA': 'cancelada', 'COMPLETADA': 'completada'}.get(instance.estado)
        if not evento:
            return
    cid = instance.pk
    _tx.on_commit(lambda: _enviar_mail_cita(cid, evento))

# ---- Guard: consentimiento de salud para CREAR citas (Ley 21.719) ----
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models.signals import pre_save as _pre_save_cita
from django.dispatch import receiver as _receiver_cita


@_receiver_cita(_pre_save_cita, sender=CitaMedica)
def _requerir_consentimiento_salud(sender, instance, **kwargs):
    # Solo al CREAR la cita; los cambios de estado del panel no se ven afectados
    if not instance._state.adding:
        return
    from accounts.consent import requiere_salud
    cliente = getattr(instance, 'cliente', None)
    user = getattr(cliente, 'user', None)
    if user is not None and not requiere_salud(user):
        raise DjangoValidationError({
            'code': 'CONSENTIMIENTO_SALUD_REQUERIDO',
            'detail': 'Debes autorizar el tratamiento de tus datos de salud visual para agendar una cita.',
        })