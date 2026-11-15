from django.core.management.base import BaseCommand
from appointments.models import autocancelar_citas_vencidas


class Command(BaseCommand):
    help = 'Cancela automáticamente todas las citas médicas cuya fecha u horario ya expiró y no fueron atendidas.'

    def handle(self, *args, **options):
        total = autocancelar_citas_vencidas()
        self.stdout.write(self.style.SUCCESS(f'Proceso completado: {total} citas vencidas fueron canceladas exitosamente.'))
