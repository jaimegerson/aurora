import secrets

from django.conf import settings
from django.core.management.base import BaseCommand

from accounts.models import SmsDevice
from accounts.sms_api import hash_token


class Command(BaseCommand):
    help = 'Regista um telemóvel para enviar SMS e mostra o token (só aparece agora). Uso: python manage.py sms_device_new "Telemóvel 1"'

    def add_arguments(self, p):
        p.add_argument('name', nargs='?', default='Telemóvel 1')

    def handle(self, *a, name, **k):
        self.stdout.write(f'Base de dados em uso: {settings.DATABASES["default"]["NAME"]}')
        token = secrets.token_urlsafe(32)
        SmsDevice.objects.create(name=name[:60], token_hash=hash_token(token))
        self.stdout.write(self.style.SUCCESS(f'Telemóvel "{name}" criado.'))
        self.stdout.write('\nTOKEN (copie agora; não volta a aparecer):\n')
        self.stdout.write(token + '\n')
