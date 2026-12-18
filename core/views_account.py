from django.contrib import messages
from django.contrib.auth import logout
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from billing import services as billing
from billing.models import LedgerEntry, Plan, Wallet

from . import files
from .decorators import adult_required
from .models import Block, Conversation, Media, ProviderPrivate, Venue


@adult_required
def account(request):
    u = request.user
    return render(request, 'account/index.html', {'blocked': Block.objects.filter(user=u).select_related('blocked'), 'notices': u.notices.all()[:20]})


@adult_required
@require_POST
def notices_read(request):
    request.user.notices.filter(read_at__isnull=True).update(read_at=timezone.now())
    return redirect(request.META.get('HTTP_REFERER') or 'account')


@adult_required
@require_POST
def privacy(request):
    if not request.user.is_provider:
        return HttpResponseForbidden()
    v = request.POST.get('who_can_contact')
    if v in ('all', 'verified'):
        request.user.profile.who_can_contact = v
        request.user.profile.save(update_fields=['who_can_contact'])
        messages.success(request, 'Preferências guardadas.')
    return redirect('account')


@adult_required
@require_POST
def block(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target.pk == request.user.pk or target.is_admin:
        return HttpResponseForbidden()
    Block.objects.get_or_create(user=request.user, blocked=target)
    Conversation.objects.filter(Q(client=request.user, provider=target) | Q(client=target, provider=request.user)).update(status='closed')
    messages.success(request, 'Utilizador bloqueado. Pode denunciá-lo se necessário.')
    return redirect('conv_list')


@adult_required
@require_POST
def unblock(request, pk):
    Block.objects.filter(user=request.user, blocked_id=pk).delete()
    messages.success(request, 'Bloqueio removido.')
    return redirect('account')


@adult_required
@require_POST
def account_delete(request):
    """Direito de apagamento: remove conta, perfil, fotos e documentos. Denúncias abertas são preservadas."""
    u = request.user
    if request.POST.get('confirm') != 'APAGAR':
        messages.error(request, 'Escreva APAGAR para confirmar.')
        return redirect('account')
    from core.erasure import erase_user
    logout(request)
    erase_user(u)
    messages.success(request, 'A sua conta e os seus dados foram apagados.')
    return redirect('home')


@adult_required
def plans(request):
    u = request.user
    return render(request, 'account/plans.html', {
        'sub': billing.current_subscription(u), 'wallet': Wallet.objects.filter(user=u).first(), 'billing_on': billing.enabled(u),
        'ledger': LedgerEntry.objects.filter(user=u)[:15],
        'plans': Plan.objects.filter(active=True, audience=u.type if u.type in ('client', 'venue') else 'provider').prefetch_related('entitlements')})


@adult_required
@require_POST
def coupon(request):
    try:
        messages.success(request, billing.redeem(request.user, request.POST.get('code', '')))
    except billing.BillingError as e:
        messages.error(request, str(e))
    return redirect('plans')
