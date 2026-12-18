import secrets

from cryptography.fernet import Fernet
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Gera chaves seguras para colar nas variáveis de ambiente do cPanel.'

    def handle(self, *a, **k):
        self.stdout.write('\nCopie cada valor para a variável indicada (sem espaços):\n')
        self.stdout.write(f'AURORA_SECRET_KEY = {secrets.token_urlsafe(60)}')
        self.stdout.write(f'AURORA_FILE_KEY   = {Fernet.generate_key().decode()}')
        self.stdout.write(f'ADMIN_PASSWORD    = {secrets.token_urlsafe(14)}   (sugestão; pode escolher a sua)\n')
        self.stdout.write('GUARDE estas chaves num gestor de palavras-passe. Sem a AURORA_FILE_KEY os documentos de identidade ficam ilegíveis.')
