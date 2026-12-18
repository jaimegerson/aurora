"""
Faturação preparada e desligada por configuração (billing_enabled).
- Direitos de acesso (entitlements): as funcionalidades perguntam "tem direito?" e nunca verificam o plano diretamente.
- Modo sombra: com a cobrança desligada, regista consumo e custo simulado sem bloquear nem cobrar.
- Carteira com livro-razão imutável.
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.utils import timezone

from core import flags
from core.constants import SHADOW_PRICES

from .models import (Coupon, CouponRedemption, Entitlement, Invoice, InvoiceItem, LedgerEntry, Payment,
                     PaymentEvent, Plan, Subscription, UsageEvent, Wallet)


class BillingError(Exception):
    pass


def _city_of(user):
    if user.type == 'provider' and hasattr(user, 'profile'):
        return user.profile.city_id
    if user.type == 'venue':
        v = user.venues.first()
        return v.city_id if v else None
    return None


def enabled(user) -> bool:
    city = _city_of(user)
    if not flags.on('billing_enabled', city, user.type):
        return False
    start = flags.get('billing_start_date', city, user.type)
    if start:
        try:
            return timezone.now().date().isoformat() >= start
        except Exception:
            return True
    return True


def current_subscription(user):
    return user.subscriptions.select_related('plan').order_by('-id').first()


def start_trial(user, grant_credits=True) -> Subscription:
    days = flags.as_int('trial_days')
    now = timezone.now()
    sub = Subscription.objects.create(user=user, state='trial', starts_at=now, trial_ends_at=now + timedelta(days=days), ends_at=now + timedelta(days=days))
    Wallet.objects.get_or_create(user=user)
    credits = flags.as_int('trial_credits')
    if grant_credits and user.type == 'client' and credits > 0:
        credit(user, credits, 'Créditos de boas-vindas (trial)', 'trial')
    return sub


def used_since(user, feature, since) -> int:
    qs = UsageEvent.objects.filter(user=user, feature=feature)
    if since:
        qs = qs.filter(created_at__gte=since)
    return qs.aggregate(s=Sum('units'))['s'] or 0


def check(user, feature) -> tuple[bool, str | None]:
    """(permitido, via) — via: shadow | plan | trial | credit."""
    if not enabled(user):
        return True, 'shadow'
    sub = current_subscription(user)
    if sub and sub.state in ('active', 'grace') and sub.plan:
        ent = sub.plan.entitlements.filter(feature=feature).first()
        if ent and (ent.limit is None or used_since(user, feature, sub.starts_at) < ent.limit):
            return True, 'plan'
    in_trial = bool(sub and sub.state == 'trial' and sub.trial_ends_at and sub.trial_ends_at > timezone.now())
    if in_trial and feature not in ('provider.highlight', 'venue.highlight'):
        cap = flags.as_int('trial_conversations') if feature == 'chat.start' else 0
        if cap == 0 or used_since(user, feature, sub.starts_at) < cap:
            return True, 'trial'
    if feature == 'chat.start':
        w = Wallet.objects.filter(user=user).first()
        if w and w.balance >= 1:
            return True, 'credit'
    return False, None


def can(user, feature) -> bool:
    return check(user, feature)[0]


@transaction.atomic
def consume(user, feature, units=1) -> bool:
    ok, via = check(user, feature)
    if not ok:
        return False
    if via == 'credit':
        debit(user, units, f'Uso: {feature}', feature)
    UsageEvent.objects.create(user=user, feature=feature, units=units, shadow_cost_mzn=SHADOW_PRICES.get(feature, 0) * units, charged=via in ('credit', 'plan'))
    return True


# ---- Carteira / livro-razão ----
@transaction.atomic
def credit(user, amount, reason, ref='', admin=None, type='credit'):
    w, _ = Wallet.objects.select_for_update().get_or_create(user=user)
    w.balance += amount
    w.save(update_fields=['balance'])
    LedgerEntry.objects.create(user=user, type=type, amount=amount, reason=reason, reference=ref or '', admin=admin)


@transaction.atomic
def debit(user, amount, reason, ref='', admin=None, type='debit'):
    w = Wallet.objects.select_for_update().filter(user=user).first()
    if not w or w.balance < amount:
        raise BillingError('Saldo insuficiente.')
    w.balance -= amount
    w.save(update_fields=['balance'])
    LedgerEntry.objects.create(user=user, type=type, amount=-amount, reason=reason, reference=ref or '', admin=admin)


# ---- Cupões ----
@transaction.atomic
def redeem(user, code) -> str:
    c = Coupon.objects.select_for_update().filter(code=code.strip().upper()).first()
    if not c or not c.active:
        raise BillingError('Cupão inválido.')
    if c.valid_until and c.valid_until < timezone.now():
        raise BillingError('Cupão expirado.')
    if c.max_uses is not None and c.used >= c.max_uses:
        raise BillingError('Cupão esgotado.')
    if CouponRedemption.objects.filter(coupon=c, user=user).exists():
        raise BillingError('Já usou este cupão.')
    CouponRedemption.objects.create(coupon=c, user=user)
    c.used += 1
    c.save(update_fields=['used'])
    if c.credits:
        credit(user, c.credits, f'Cupão {c.code}', c.code)
    sub = current_subscription(user)
    if c.trial_extra_days and sub:
        now = timezone.now()
        sub.trial_ends_at = max(sub.trial_ends_at or now, now) + timedelta(days=c.trial_extra_days)
        sub.ends_at = max(sub.ends_at or now, now) + timedelta(days=c.trial_extra_days)
        sub.save(update_fields=['trial_ends_at', 'ends_at'])
    extra = f' e +{c.trial_extra_days} dias de trial' if c.trial_extra_days else ''
    return f'Cupão aplicado: {c.credits} crédito(s){extra}.'


# ---- Subscrições / pagamentos ----
def activate_plan(user, plan: Plan) -> Subscription:
    now = timezone.now()
    sub = Subscription.objects.create(user=user, plan=plan, state='active', starts_at=now, ends_at=now + timedelta(days=plan.period_days))
    if plan.credits:
        credit(user, plan.credits, f'Pacote: {plan.name}', f'plan:{plan.pk}')
    return sub


def handle_payment_event(provider, event_id, external_ref, status, payload=None) -> str:
    """Idempotente: o mesmo event_id recebido duas vezes nunca cobra nem credita duas vezes."""
    try:
        with transaction.atomic():
            event = PaymentEvent.objects.create(provider=provider, event_id=event_id, payload=payload or {})
    except IntegrityError:
        return 'duplicate'
    with transaction.atomic():
        p = Payment.objects.select_for_update().filter(external_ref=external_ref).first()
        if not p:
            return 'unknown_payment'
        if status == 'paid' and p.status != 'paid':
            p.status = 'paid'
            p.save(update_fields=['status'])
            if p.plan:
                activate_plan(p.user, p.plan)
                issue_invoice(p, p.plan)
        elif status == 'failed' and p.status == 'pending':
            p.status = 'failed'
            p.save(update_fields=['status'])
        event.processed_at = timezone.now()
        event.save(update_fields=['processed_at'])
    return 'processed'


def issue_invoice(payment: Payment, plan: Plan) -> Invoice:
    number = (Invoice.objects.order_by('-number').values_list('number', flat=True).first() or 0) + 1  # sequencial
    inv = Invoice.objects.create(number=number, user=payment.user, total_mzn=payment.amount_mzn)
    InvoiceItem.objects.create(invoice=inv, description=plan.name, amount_mzn=payment.amount_mzn)
    return inv


def shadow_revenue():
    return list(UsageEvent.objects.values('feature').annotate(units=Sum('units'), cost=Sum('shadow_cost_mzn')))
