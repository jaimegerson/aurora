from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone

from core.roles import ROLE_PERMS


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone, password=None, **extra):
        user = self.model(phone=phone, **extra)
        user.set_password(password) if password else user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password=None, **extra):
        extra.setdefault('type', 'admin')
        extra.setdefault('admin_role', 'super_admin')
        extra.setdefault('phone_verified_at', timezone.now())
        extra.setdefault('age_confirmed_at', timezone.now())
        extra.setdefault('terms_accepted_at', timezone.now())
        return self.create_user(phone, password, **extra)


class User(AbstractBaseUser):
    TYPES = [('client', 'Cliente'), ('provider', 'Prestadora'), ('venue', 'Guest house'), ('admin', 'Administrador')]
    STATUS = [('active', 'Ativo'), ('suspended', 'Suspenso'), ('banned', 'Banido')]

    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, unique=True, null=True, blank=True)
    email = models.EmailField(unique=True, null=True, blank=True)
    type = models.CharField(max_length=10, choices=TYPES, db_index=True)
    admin_role = models.CharField(max_length=20, blank=True, default='')
    status = models.CharField(max_length=10, choices=STATUS, default='active', db_index=True)
    verified_client = models.BooleanField(default=False)
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    age_confirmed_at = models.DateTimeField(null=True, blank=True)
    terms_accepted_at = models.DateTimeField(null=True, blank=True)
    device_hash = models.CharField(max_length=64, blank=True, default='', db_index=True)
    otp_hash = models.CharField(max_length=64, blank=True, default='')
    otp_expires_at = models.DateTimeField(null=True, blank=True)
    otp_attempts = models.PositiveSmallIntegerField(default=0)
    otp_sent_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = 'phone'
    REQUIRED_FIELDS = ['name']
    objects = UserManager()

    def __str__(self):
        return f'{self.name} ({self.phone})'

    # atalhos de tipo
    @property
    def is_admin(self): return self.type == 'admin'
    @property
    def is_client(self): return self.type == 'client'
    @property
    def is_provider(self): return self.type == 'provider'
    @property
    def is_venue_owner(self): return self.type == 'venue'
    @property
    def is_active_status(self): return self.status == 'active'

    def can(self, perm: str) -> bool:
        """RBAC do painel: super_admin tem '*'."""
        if not self.is_admin or not self.admin_role:
            return False
        perms = ROLE_PERMS.get(self.admin_role, [])
        return '*' in perms or perm in perms

    def blocked_ids(self) -> set:
        from core.models import Block
        a = set(Block.objects.filter(user=self).values_list('blocked_id', flat=True))
        b = set(Block.objects.filter(blocked=self).values_list('user_id', flat=True))
        return a | b

    def favorite_keys(self) -> set:
        from core.models import Favorite
        return {f'{t}:{i}' for t, i in Favorite.objects.filter(user=self).values_list('target_type', 'target_id')}


class SmsDevice(models.Model):
    """Telemóvel autorizado a enviar SMS. O token só é mostrado uma vez; guarda-se apenas o hash."""
    name = models.CharField(max_length=60)
    token_hash = models.CharField(max_length=64, unique=True)
    active = models.BooleanField(default=True)
    last_seen = models.DateTimeField(null=True, blank=True)
    sent_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def online(self):
        from django.utils import timezone
        return bool(self.active and self.last_seen and (timezone.now() - self.last_seen).total_seconds() < 60)

    def __str__(self):
        return self.name


class SmsOutbox(models.Model):
    """Fila de SMS. O telemóvel vai buscar os pendentes; o texto é apagado assim que é enviado."""
    PENDING, SENDING, SENT, FAILED, EXPIRED = 'pending', 'sending', 'sent', 'failed', 'expired'
    STATUS = [(PENDING, 'Pendente'), (SENDING, 'A enviar'), (SENT, 'Enviado'), (FAILED, 'Falhou'), (EXPIRED, 'Expirado')]
    phone = models.CharField(max_length=30)
    body = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=PENDING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    device = models.ForeignKey(SmsDevice, null=True, blank=True, on_delete=models.SET_NULL)
    locked_until = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['id']
