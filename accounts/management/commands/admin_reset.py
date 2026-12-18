import getpass

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User
from accounts.utils import normalize_phone


class Command(BaseCommand):
    help = ('Cria ou repõe o super-admin directamente no servidor (sem 2FA). '
            'Uso: python manage.py admin_reset --email eu@exemplo.com --phone 845036325')

    def add_arguments(self, p):
        p.add_argument('--email', required=True)
        p.add_argument('--phone', required=True, help='Telemóvel que recebe o código 2FA (84 123 4567)')
        p.add_argument('--password', help='Se omitir, é pedida no terminal (não aparece enquanto escreve)')

    def handle(self, *a, email, phone, password=None, **k):
        db = settings.DATABASES['default']['NAME']
        self.stdout.write(f'Base de dados em uso: {db}')
        ph = normalize_phone(phone)
        if not ph:
            raise CommandError('Telemóvel inválido. Use o formato 84 123 4567 ou +258841234567.')
        if not password:
            password = getpass.getpass('Nova palavra-passe: ')
            if password != getpass.getpass('Repita a palavra-passe: '):
                raise CommandError('As palavras-passe não coincidem.')
        if len(password) < 10:
            raise CommandError('Use pelo menos 10 caracteres.')
        email = email.strip().lower()
        u = User.objects.filter(type='admin').filter(email__iexact=email).first() or User.objects.filter(phone=ph, type='admin').first()
        created = u is None
        if created:
            if User.objects.filter(phone=ph).exists():
                raise CommandError('Esse telemóvel já pertence a uma conta que não é de administrador. Use outro número.')
            u = User(phone=ph)
        now = timezone.now()
        u.email, u.phone, u.type, u.admin_role, u.status = email, ph, 'admin', 'super_admin', 'active'
        u.name = u.name or 'Administrador'
        u.phone_verified_at = u.phone_verified_at or now
        u.age_confirmed_at = u.age_confirmed_at or now
        u.terms_accepted_at = u.terms_accepted_at or now
        u.otp_sent_at = None  # liberta o limite de reenvio de códigos
        u.set_password(password)
        u.save()
        self.stdout.write(self.style.SUCCESS(f'{"Criado" if created else "Actualizado"}: {email} · {ph} · super_admin'))
