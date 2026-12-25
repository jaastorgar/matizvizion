from django.core.management.base import BaseCommand
from appointments.models import autocancelar_citas_vencidas, liberar_citas_pendientes_expiradas


class Command(BaseCommand):
    help = 'Cancela citas vencidas y libera reservas temporales de pago expiradas.'

    def handle(self, *args, **options):
        expiradas = liberar_citas_pendientes_expiradas()
        total = autocancelar_citas_vencidas()
        self.stdout.write(self.style.SUCCESS(
            f'Proceso completado: {expiradas} reservas pendientes liberadas y {total} citas vencidas canceladas.'
        ))
