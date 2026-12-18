from django.conf import settings
from django.db import models


class Plan(models.Model):
    AUDIENCES = [('client', 'Cliente'), ('venue', 'Guest house'), ('provider', 'Prestadora')]
    name = models.CharField(max_length=80)
    audience = models.CharField(max_length=10, choices=AUDIENCES)
    price_mzn = models.PositiveIntegerField(default=0)
    period_days = models.PositiveSmallIntegerField(default=30)
    credits = models.PositiveIntegerField(default=0)  # pacote de créditos (0 = subscrição pura)
    active = models.BooleanField(default=True)

    def __str__(self): return self.name


class Entitlement(models.Model):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name='entitlements')
    feature = models.CharField(max_length=40)
    limit = models.PositiveIntegerField(null=True, blank=True)  # null = ilimitado


class Subscription(models.Model):
    STATES = [('trial', 'Trial'), ('active', 'Ativa'), ('grace', 'Em tolerância'), ('expired', 'Expirada'), ('cancelled', 'Cancelada')]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='subscriptions')
    plan = models.ForeignKey(Plan, null=True, blank=True, on_delete=models.SET_NULL)
    state = models.CharField(max_length=10, choices=STATES, default='trial')
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    last_warning = models.PositiveSmallIntegerField(null=True, blank=True)  # 7 | 3 | 1
    created_at = models.DateTimeField(auto_now_add=True)


class Wallet(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='wallet')
    balance = models.IntegerField(default=0)


class LedgerEntry(models.Model):
    """Livro-razão: nunca se edita nem se apaga."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    type = models.CharField(max_length=12)  # credit | debit | refund | adjustment
    amount = models.IntegerField()
    reason = models.CharField(max_length=200)
    reference = models.CharField(max_length=80, blank=True)
    admin = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']

    def save(self, *a, **k):
        if self.pk:
            raise RuntimeError('Movimentos do livro-razão são imutáveis.')
        super().save(*a, **k)

    def delete(self, *a, **k):
        raise RuntimeError('Movimentos do livro-razão são imutáveis.')


class UsageEvent(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    feature = models.CharField(max_length=40)
    units = models.PositiveIntegerField(default=1)
    shadow_cost_mzn = models.PositiveIntegerField(default=0)
    charged = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['user', 'feature'])]


class Invoice(models.Model):
    number = models.PositiveBigIntegerField(unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    total_mzn = models.PositiveIntegerField()
    currency = models.CharField(max_length=3, default='MZN')
    status = models.CharField(max_length=10, default='issued')
    created_at = models.DateTimeField(auto_now_add=True)


class InvoiceItem(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='items')
    description = models.CharField(max_length=200)
    amount_mzn = models.PositiveIntegerField()


class Payment(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    plan = models.ForeignKey(Plan, null=True, blank=True, on_delete=models.SET_NULL)
    provider = models.CharField(max_length=30)
    external_ref = models.CharField(max_length=80, null=True, blank=True, unique=True)
    amount_mzn = models.PositiveIntegerField()
    status = models.CharField(max_length=10, default='pending')  # pending | paid | failed | refunded
    created_at = models.DateTimeField(auto_now_add=True)


class PaymentEvent(models.Model):
    provider = models.CharField(max_length=30)
    event_id = models.CharField(max_length=100, unique=True)
    payload = models.JSONField(default=dict, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Coupon(models.Model):
    code = models.CharField(max_length=30, unique=True)
    credits = models.PositiveIntegerField(default=0)
    trial_extra_days = models.PositiveSmallIntegerField(default=0)
    valid_until = models.DateTimeField(null=True, blank=True)
    max_uses = models.PositiveIntegerField(null=True, blank=True)
    used = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)


class CouponRedemption(models.Model):
    coupon = models.ForeignKey(Coupon, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta:
        unique_together = [('coupon', 'user')]
