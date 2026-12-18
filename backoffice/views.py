import functools
import mimetypes
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login, logout
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts import otp
from accounts.models import User
from billing import services as billing
from billing.models import Coupon, Entitlement, Payment, Plan, UsageEvent
from core import audit, files, flags, ratings
from core.constants import FEATURES, FLAG_DEFAULTS, SHADOW_PRICES
from core.decorators import throttle
from core.models import (Amenity, AuditLog, City, Faq, LegalText, Media, Notice, ProviderProfile, ProviderPrivate, Report,
                         Review, Service, SupportContact, Venue, Zone)
from core.roles import ROLE_LABELS


def perm(name):
    def deco(view):
        @functools.wraps(view)
        def wrapper(request, *a, **k):
            u = request.user
            if not u.is_authenticated or not u.is_admin:
                return redirect('admin_login')
            if not request.session.get('admin_2fa_ok'):
                return redirect('admin_2fa')
            if not u.is_active_status:
                logout(request)
                return redirect('admin_login')
            if name and not u.can(name):
                return HttpResponseForbidden('Sem permissão para esta área.')
            return view(request, *a, **k)
        return wrapper
    return deco


# ---------- Autenticação (email + palavra-passe + código 2FA) ----------
@throttle('admin_login', 10)
def login_view(request):
    error = None
    if request.method == 'POST':
        email, pw = request.POST.get('email', '').strip().lower(), request.POST.get('password', '')
        u = User.objects.filter(email__iexact=email, type='admin', status='active').first()
        if u and u.check_password(pw):
            request.session['admin_pending'] = u.pk
            try:
                code = otp.issue(u)
            except otp.OtpError as e:
                code = None
                messages.error(request, str(e))
            if code:
                request.session['dev_code'] = code
            return redirect('admin_2fa')
        error = 'Credenciais inválidas.'
    return render(request, 'admin/login.html', {'error': error})


@throttle('admin_2fa', 10)
def twofa(request):
    pk = request.session.get('admin_pending')
    u = User.objects.filter(pk=pk, type='admin').first() if pk else None
    if not u:
        return redirect('admin_login')
    error = None
    if request.method == 'POST':
        if otp.verify(u, request.POST.get('code', '')):
            login(request, u)
            request.session['admin_2fa_ok'] = True
            request.session.pop('admin_pending', None)
            request.session.pop('dev_code', None)
            audit.log(u, 'admin.login')
            return redirect('admin_dashboard')
        error = 'Código inválido ou expirado.'
    return render(request, 'admin/2fa.html', {'error': error, 'dev_code': request.session.get('dev_code')})


@require_POST
def logout_view(request):
    logout(request)
    return redirect('admin_login')


# ---------- Dashboard ----------
@perm(None)
def dashboard(request):
    now = timezone.now()
    sla_v = flags.as_int('sla_verification_hours') or 24
    sla_p = flags.as_int('sla_photo_hours') or 12
    stats = [
        ('Prestadoras ativas', ProviderProfile.objects.filter(status='active').count()),
        ('Guest houses ativas', Venue.objects.filter(status='active').count()),
        ('Clientes', User.objects.filter(type='client').count()),
        ('Verificações pendentes', ProviderPrivate.objects.filter(decision='pending', submitted_at__isnull=False).count() + Venue.objects.filter(status='in_verification').count()),
        ('Fotos por moderar', Media.objects.filter(moderation_state='pending').count()),
        ('Denúncias abertas', Report.objects.filter(status__in=['open', 'in_review']).count()),
        ('Denúncias urgentes', Report.objects.filter(status__in=['open', 'in_review'], priority=1).count()),
        ('Avaliações pendentes', Review.objects.filter(status='pending').count()),
    ]
    late_v = ProviderPrivate.objects.filter(decision='pending', submitted_at__lt=now - timedelta(hours=sla_v)).count()
    late_p = Media.objects.filter(moderation_state='pending', created_at__lt=now - timedelta(hours=sla_p)).count()
    return render(request, 'admin/dashboard.html', {'stats': stats, 'late_v': late_v, 'late_p': late_p, 'sla_v': sla_v, 'sla_p': sla_p,
                                                    'recent': AuditLog.objects.select_related('admin').order_by('-id')[:8]})


# ---------- Verificação ----------
@perm('verification')
def verif_index(request):
    providers = ProviderPrivate.objects.filter(decision='pending', submitted_at__isnull=False).select_related('user__profile').order_by('submitted_at')
    venues = Venue.objects.filter(status='in_verification').order_by('submitted_at')
    return render(request, 'admin/verif_index.html', {'providers': providers, 'venues': venues, 'now': timezone.now()})


def _verif_obj(kind, pk):
    if kind == 'provider':
        return get_object_or_404(ProviderPrivate.objects.select_related('user__profile'), pk=pk)
    return get_object_or_404(Venue, pk=pk)


@perm('verification')
def verif_show(request, kind, pk):
    obj = _verif_obj(kind, pk)
    profile = obj.user.profile if kind == 'provider' else obj
    return render(request, 'admin/verif_show.html', {'kind': kind, 'obj': obj, 'profile': profile, 'media': profile.media.all()})


@perm('verification')
def verif_file(request, kind, pk, which):
    obj = _verif_obj(kind, pk)
    path = {'doc': getattr(obj, 'doc_path', ''), 'selfie': getattr(obj, 'selfie_path', ''), 'business': getattr(obj, 'business_doc_path', '')}.get(which)
    if not path:
        raise Http404()
    audit.log(request.user, 'verification.file_view', kind, obj.pk, {'file': which})
    data, mime = files.read_encrypted(path)
    r = HttpResponse(data, content_type=mime)
    r['Cache-Control'] = 'no-store'
    return r


@perm('verification')
@require_POST
def verif_decide(request, kind, pk):
    obj = _verif_obj(kind, pk)
    d, note = request.POST.get('decision'), request.POST.get('note', '').strip()
    if d not in ('approve', 'reject', 'more_info'):
        raise Http404()
    if d != 'approve' and not note:
        messages.error(request, 'Indique o motivo ou a informação em falta.')
        return redirect('admin_verif_show', kind, pk)
    if kind == 'provider':
        p = obj.user.profile
        if d == 'approve':
            if p.media.filter(moderation_state='approved').count() < 2:
                messages.error(request, 'Aprove primeiro pelo menos 2 fotos do perfil.')
                return redirect('admin_verif_show', kind, pk)
            obj.decision, p.verified, p.status, p.activated_at = 'approved', True, 'active', p.activated_at or timezone.now()
        else:
            obj.decision, p.verified = ('rejected' if d == 'reject' else 'more_info'), False
            p.status = 'draft'
        obj.decision_note, obj.reviewed_by, obj.reviewed_at = note, request.user, timezone.now()
        obj.save()
        p.save()
        subject = obj.user
        sid = obj.pk
    else:
        if d == 'approve':
            obj.verified, obj.status = True, 'active'
        else:
            obj.verified, obj.status = False, 'draft'
        obj.decision_note, obj.reviewed_by = note, request.user
        obj.save()
        subject, sid = obj.owner, obj.pk
    msg = {'approve': 'O seu perfil foi verificado e já está visível.', 'reject': f'A verificação foi recusada: {note}', 'more_info': f'Precisamos de mais informação: {note}'}[d]
    Notice.objects.create(user=subject, title='Verificação', body=msg)
    audit.log(request.user, f'verification.{d}', kind, sid, {'note': note})
    messages.success(request, 'Decisão registada.')
    return redirect('admin_verif_index')


# ---------- Perfis ----------
@perm('profiles')
def profiles(request):
    q = request.GET.get('q', '').strip()
    ps = ProviderProfile.objects.select_related('user').order_by('-id')
    vs = Venue.objects.order_by('-id')
    if q:
        ps = ps.filter(Q(display_name__icontains=q) | Q(user__phone__icontains=q))
        vs = vs.filter(Q(name__icontains=q))
    return render(request, 'admin/profiles.html', {'providers': ps[:50], 'venues': vs[:50], 'q': q})


@perm('profiles')
@require_POST
def profiles_act(request, kind, pk):
    obj = get_object_or_404(ProviderProfile if kind == 'provider' else Venue, pk=pk)
    a, note = request.POST.get('action'), request.POST.get('note', '')
    new = {'suspend': 'suspended', 'reactivate': 'active', 'archive': 'archived'}.get(a)
    if not new:
        raise Http404()
    obj.status = new
    obj.save(update_fields=['status'])
    audit.log(request.user, f'profile.{a}', kind, obj.pk, {'note': note})
    messages.success(request, 'Perfil atualizado.')
    return redirect('admin_profiles')


# ---------- Clientes ----------
@perm('clients')
def clients(request):
    q = request.GET.get('q', '').strip()
    qs = User.objects.filter(type='client').order_by('-id')
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(phone__icontains=q))
    return render(request, 'admin/clients.html', {'page': Paginator(qs, 30).get_page(request.GET.get('page')), 'q': q})


@perm('clients')
@require_POST
def clients_act(request, pk):
    u = get_object_or_404(User, pk=pk, type='client')
    a = request.POST.get('action')
    if a == 'verify':
        u.verified_client = True
    elif a == 'suspend':
        u.status = 'suspended'
    elif a == 'ban':
        u.status = 'banned'
    elif a == 'reactivate':
        u.status = 'active'
    else:
        raise Http404()
    u.save()
    audit.log(request.user, f'client.{a}', 'user', u.pk, {'note': request.POST.get('note', '')})
    messages.success(request, 'Cliente atualizado.')
    return redirect('admin_clients')


@perm('config')
@require_POST
def user_delete(request, pk):
    """Apagamento definitivo (só super-admin). Contas banidas não se apagam: perder-se-ia o bloqueio do telemóvel."""
    from core.erasure import erase_user
    u = get_object_or_404(User, pk=pk)
    back = request.POST.get('next') if request.POST.get('next') in ('admin_clients', 'admin_profiles') else 'admin_clients'
    if u.is_admin or u.pk == request.user.pk:
        messages.error(request, 'Contas de administrador não se apagam aqui.')
    elif u.status == 'banned':
        messages.error(request, 'Conta banida: mantenha-a para o bloqueio do telemóvel/dispositivo continuar activo.')
    elif request.POST.get('confirm') != 'APAGAR':
        messages.error(request, 'Escreva APAGAR para confirmar.')
    else:
        label, kind = u.name, u.type
        audit.log(request.user, 'user.delete', 'user', u.pk, {'name': label, 'type': kind})
        erase_user(u)
        messages.success(request, f'Utilizador "{label}" apagado definitivamente.')
    return redirect(back)


# ---------- Moderação de fotos ----------
@perm('moderation')
def moderation(request):
    items = Media.objects.filter(moderation_state='pending').select_related('profile', 'venue').order_by('created_at')[:40]
    return render(request, 'admin/moderation.html', {'items': items})


@perm('moderation')
@require_POST
def moderation_decide(request, pk):
    m = get_object_or_404(Media, pk=pk)
    d = request.POST.get('decision')
    if d not in ('approved', 'rejected'):
        raise Http404()
    m.moderation_state, m.moderated_by, m.moderated_at, m.note = d, request.user, timezone.now(), request.POST.get('note', '')[:200]
    m.save()
    audit.log(request.user, f'media.{d}', 'media', m.pk)
    if d == 'rejected':
        Notice.objects.create(user=m.user, title='Foto recusada', body=m.note or 'Uma das suas fotos não cumpre as regras e foi recusada.')
    return redirect('admin_moderation')


# ---------- Denúncias ----------
@perm('reports')
def reports(request):
    st = request.GET.get('status', 'open')
    qs = Report.objects.select_related('author').order_by('priority', 'created_at')
    qs = qs.filter(status__in=['open', 'in_review']) if st == 'open' else qs.filter(status__in=['resolved', 'dismissed'])
    return render(request, 'admin/reports.html', {'page': Paginator(qs, 30).get_page(request.GET.get('page')), 'st': st})


@perm('reports')
def report_show(request, pk):
    r = get_object_or_404(Report, pk=pk)
    return render(request, 'admin/report_show.html', {'r': r})


@perm('reports')
@require_POST
def report_act(request, pk):
    r = get_object_or_404(Report, pk=pk)
    a, note = request.POST.get('action'), request.POST.get('resolution', '')
    if a == 'suspend_target' and r.target_type == 'user' and r.target_id:
        t = User.objects.filter(pk=r.target_id).first()
        if t and not t.is_admin:
            t.status = 'suspended'
            t.save(update_fields=['status'])
            ProviderProfile.objects.filter(user=t).update(status='suspended')
            audit.log(request.user, 'user.suspend', 'user', t.pk, {'report': r.pk})
        a = 'resolve'
    if a in ('resolve', 'dismiss'):
        r.status = 'resolved' if a == 'resolve' else 'dismissed'
        r.resolution, r.assigned_to = note, request.user
        r.save()
        audit.log(request.user, f'report.{a}', 'report', r.pk)
        messages.success(request, 'Denúncia fechada.')
    elif a == 'review':
        r.status, r.assigned_to = 'in_review', request.user
        r.save()
    return redirect('admin_reports')


# ---------- Avaliações ----------
@perm('reviews')
def reviews(request):
    qs = Review.objects.exclude(contest_reason='').filter(status='published') | Review.objects.filter(status='pending')
    return render(request, 'admin/reviews.html', {'items': qs.distinct().select_related('author', 'provider', 'venue').order_by('-created_at')[:50]})


@perm('reviews')
@require_POST
def reviews_act(request, pk):
    r = get_object_or_404(Review, pk=pk)
    a = request.POST.get('action')
    if a not in ('publish', 'remove', 'keep'):
        raise Http404()
    if a == 'publish':
        r.status = 'published'
    elif a == 'remove':
        r.status = 'removed'
    elif a == 'keep':
        r.contest_reason = ''
    r.save()
    ratings.recompute(r)
    audit.log(request.user, f'review.{a}', 'review', r.pk)
    return redirect('admin_reviews')


# ---------- Conteúdo ----------
@perm('content')
def content(request):
    return render(request, 'admin/content.html', {'faqs': Faq.objects.all(), 'contacts': SupportContact.objects.all(), 'legals': LegalText.objects.all()})


@perm('content')
@require_POST
def content_store(request, entity):
    p = request.POST
    if entity == 'faq':
        Faq.objects.create(question=p['question'][:200], answer=p['answer'], position=int(p.get('position') or 0))
    elif entity == 'contact':
        SupportContact.objects.create(label=p['label'][:100], phone=p['phone'][:30], note=p.get('note', '')[:200])
    elif entity == 'announce':
        seg = p.get('segment', 'all')
        users = User.objects.exclude(type='admin').filter(status='active')
        if seg in ('client', 'provider', 'venue'):
            users = users.filter(type=seg)
        Notice.objects.bulk_create([Notice(user=u, title=p['title'][:120], body=p['body']) for u in users])
    else:
        raise Http404()
    audit.log(request.user, f'content.{entity}', entity)
    messages.success(request, 'Guardado.')
    return redirect('admin_content')


@perm('content')
@require_POST
def content_delete(request, entity, pk):
    model = {'faq': Faq, 'contact': SupportContact}.get(entity)
    if not model:
        raise Http404()
    model.objects.filter(pk=pk).delete()
    audit.log(request.user, f'content.{entity}.delete', entity, pk)
    return redirect('admin_content')


@perm('content')
@require_POST
def content_legal(request, pk):
    t = get_object_or_404(LegalText, pk=pk)
    t.title, t.body = request.POST['title'][:120], request.POST['body']
    t.save()
    audit.log(request.user, 'content.legal', 'legal', t.pk)
    messages.success(request, 'Texto legal atualizado.')
    return redirect('admin_content')


# ---------- Configuração (cidades, zonas, serviços, comodidades, parâmetros) ----------
@perm('config')
def config(request):
    keys = [k for k in FLAG_DEFAULTS if k not in ('billing_enabled', 'billing_start_date', 'trial_days', 'trial_credits', 'trial_conversations', 'grace_days')]
    return render(request, 'admin/config.html', {'cities': City.objects.prefetch_related('zones'), 'services': Service.objects.all(), 'amenities': Amenity.objects.all(),
                                                 'params': [(k, flags.get(k)) for k in keys]})


@perm('config')
@require_POST
def config_store(request, entity):
    p = request.POST
    name = p.get('name', '').strip()[:80]
    if not name:
        return redirect('admin_config')
    if entity == 'city':
        from django.utils.text import slugify
        City.objects.get_or_create(slug=slugify(name), defaults={'name': name})
    elif entity == 'zone':
        Zone.objects.create(city_id=p['city'], name=name)
    elif entity == 'service':
        Service.objects.create(name=name)
    elif entity == 'amenity':
        Amenity.objects.create(name=name)
    else:
        raise Http404()
    audit.log(request.user, f'config.{entity}.add', entity, meta={'name': name})
    return redirect('admin_config')


@perm('config')
@require_POST
def config_delete(request, entity, pk):
    m = {'city': City, 'zone': Zone, 'service': Service, 'amenity': Amenity}.get(entity)
    if not m:
        raise Http404()
    m.objects.filter(pk=pk).update(active=False)
    audit.log(request.user, f'config.{entity}.disable', entity, pk)
    return redirect('admin_config')


@perm('config')
@require_POST
def config_params(request):
    for k in FLAG_DEFAULTS:
        if k in request.POST and k not in ('billing_enabled',):
            flags.set_flag(k, request.POST[k].strip()[:40])
    audit.log(request.user, 'config.params')
    messages.success(request, 'Parâmetros guardados.')
    return redirect('admin_config')


# ---------- Administradores (RBAC) ----------
@perm('config')
def admins(request):
    return render(request, 'admin/admins.html', {'admins': User.objects.filter(type='admin').order_by('id'), 'roles': ROLE_LABELS})


@perm('config')
@require_POST
def admins_store(request):
    p = request.POST
    email = p.get('email', '').strip().lower()
    if not email or not p.get('password') or p.get('role') not in ROLE_LABELS or User.objects.filter(email__iexact=email).exists():
        messages.error(request, 'Dados inválidos ou email já existente.')
        return redirect('admin_admins')
    u = User.objects.create_user(phone=p.get('phone') or None, email=email, password=p['password'], name=p.get('name', 'Admin')[:120], type='admin',
                                 admin_role=p['role'], phone_verified_at=timezone.now(), age_confirmed_at=timezone.now(), terms_accepted_at=timezone.now())
    audit.log(request.user, 'admin.create', 'user', u.pk, {'role': u.admin_role})
    messages.success(request, 'Administrador criado.')
    return redirect('admin_admins')


@perm('config')
@require_POST
def admins_update(request, pk):
    u = get_object_or_404(User, pk=pk, type='admin')
    if u.pk == request.user.pk:
        messages.error(request, 'Não pode alterar a sua própria conta aqui.')
        return redirect('admin_admins')
    role = request.POST.get('role')
    if role in ROLE_LABELS:
        u.admin_role = role
    u.status = 'active' if request.POST.get('active') else 'suspended'
    u.save()
    audit.log(request.user, 'admin.update', 'user', u.pk, {'role': u.admin_role, 'status': u.status})
    return redirect('admin_admins')


# ---------- Auditoria ----------
@perm('config')
def audit_view(request):
    bad = audit.verify_chain()
    return render(request, 'admin/audit.html', {'page': Paginator(AuditLog.objects.select_related('admin').order_by('-id'), 40).get_page(request.GET.get('page')), 'bad': bad})


# ---------- Financeiro ----------
BILLING_KEYS = ['billing_enabled', 'billing_start_date', 'trial_days', 'trial_credits', 'trial_conversations', 'grace_days']


@perm('finance')
def finance(request):
    scopes = [('global', '')] + [('city', str(c.pk)) for c in City.objects.all()] + [('segment', s) for s in ('client', 'provider', 'venue')]
    names = {str(c.pk): c.name for c in City.objects.all()}
    rows = [{'type': t, 'value': v, 'label': 'Global' if t == 'global' else (names.get(v, v) if t == 'city' else f'Segmento: {v}'),
             'on': flags.get('billing_enabled', city_id=int(v) if t == 'city' else None, segment=v if t == 'segment' else None) == '1'} for t, v in scopes]
    return render(request, 'admin/finance.html', {
        'scopes': rows, 'params': [(k, flags.get(k)) for k in BILLING_KEYS[1:]], 'plans': Plan.objects.prefetch_related('entitlements'), 'coupons': Coupon.objects.all(),
        'payments': Payment.objects.select_related('user', 'plan').order_by('-id')[:20], 'shadow': billing.shadow_revenue(), 'features': FEATURES,
        'shadow_prices': SHADOW_PRICES})


@perm('finance')
@require_POST
def finance_params(request):
    p = request.POST
    if p.get('toggle') == '1':
        st, sv = p.get('scope_type', 'global'), p.get('scope_value', '')
        flags.set_flag('billing_enabled', '1' if p.get('enabled') else '0', st, sv)
        audit.log(request.user, 'billing.toggle', 'flag', meta={'scope': st, 'value': sv, 'enabled': bool(p.get('enabled'))})
    else:
        for k in BILLING_KEYS[1:]:
            if k in p:
                flags.set_flag(k, p[k].strip()[:40])
        audit.log(request.user, 'billing.params')
    messages.success(request, 'Guardado.')
    return redirect('admin_finance')


@perm('finance')
@require_POST
def finance_plan(request):
    p = request.POST
    plan = Plan.objects.create(name=p['name'][:80], audience=p['audience'], price_mzn=int(p.get('price') or 0), period_days=int(p.get('period') or 30), credits=int(p.get('credits') or 0))
    for f in p.getlist('features'):
        if f in FEATURES:
            Entitlement.objects.create(plan=plan, feature=f, limit=int(p['limit']) if p.get('limit', '').isdigit() else None)
    audit.log(request.user, 'billing.plan', 'plan', plan.pk)
    return redirect('admin_finance')


@perm('finance')
@require_POST
def finance_coupon(request):
    p = request.POST
    Coupon.objects.create(code=p['code'].strip().upper()[:30], credits=int(p.get('credits') or 0), trial_extra_days=int(p.get('days') or 0),
                          max_uses=int(p['max_uses']) if p.get('max_uses', '').isdigit() else None)
    audit.log(request.user, 'billing.coupon', 'coupon', meta={'code': p['code']})
    return redirect('admin_finance')


@perm('finance')
@require_POST
def finance_credits(request):
    p = request.POST
    u = User.objects.filter(phone__endswith=p.get('phone', '').strip()[-9:]).first() if p.get('phone') else None
    try:
        amount = int(p.get('amount', 0))
    except ValueError:
        amount = 0
    if not u or not amount or not p.get('reason'):
        messages.error(request, 'Utilizador, valor e motivo são obrigatórios.')
        return redirect('admin_finance')
    try:
        (billing.credit if amount > 0 else billing.debit)(u, abs(amount), p['reason'], admin=request.user, type='adjustment')
    except billing.BillingError as e:
        messages.error(request, str(e))
        return redirect('admin_finance')
    audit.log(request.user, 'billing.adjust', 'user', u.pk, {'amount': amount, 'reason': p['reason']})
    messages.success(request, 'Créditos ajustados.')
    return redirect('admin_finance')


@perm('finance')
@require_POST
def finance_payment(request, pk):
    pay = get_object_or_404(Payment, pk=pk)
    res = billing.handle_payment_event('manual', f'manual-{pay.pk}-{request.user.pk}', pay.external_ref, 'paid')
    audit.log(request.user, 'billing.payment_manual', 'payment', pay.pk, {'result': res})
    messages.success(request, f'Pagamento: {res}')
    return redirect('admin_finance')


# ---------- SMS próprio (telemóveis) ----------
@perm('config')
def sms_admin(request):
    from accounts.models import SmsDevice, SmsOutbox
    from django.conf import settings
    since = timezone.now() - timedelta(hours=24)
    qs = SmsOutbox.objects.filter(created_at__gte=since)
    counts = {s: qs.filter(status=s).count() for s in ('pending', 'sending', 'sent', 'failed', 'expired')}
    return render(request, 'admin/sms.html', {
        'devices': SmsDevice.objects.order_by('-id'), 'queue': SmsOutbox.objects.order_by('-id')[:30], 'counts': counts,
        'driver': settings.AURORA['SMS_DRIVER'], 'new_token': request.session.pop('new_sms_token', None),
        'server': request.build_absolute_uri('/').rstrip('/')})


@perm('config')
@require_POST
def sms_device_new(request):
    import secrets
    from accounts.models import SmsDevice
    from accounts.sms_api import hash_token
    name = request.POST.get('name', '').strip()[:60] or 'Telemóvel'
    token = secrets.token_urlsafe(32)
    d = SmsDevice.objects.create(name=name, token_hash=hash_token(token))
    request.session['new_sms_token'] = token
    audit.log(request.user, 'sms.device_create', 'sms_device', d.pk, {'name': name})
    return redirect('admin_sms')


@perm('config')
@require_POST
def sms_device_act(request, pk):
    from accounts.models import SmsDevice
    d = get_object_or_404(SmsDevice, pk=pk)
    a = request.POST.get('action')
    if a == 'toggle':
        d.active = not d.active
        d.save(update_fields=['active'])
    elif a == 'delete':
        d.delete()
    else:
        raise Http404()
    audit.log(request.user, f'sms.device_{a}', 'sms_device', pk)
    return redirect('admin_sms')


@perm('config')
@require_POST
def sms_test(request):
    from accounts.models import SmsOutbox
    from accounts.utils import normalize_phone
    phone = normalize_phone(request.POST.get('phone', ''))
    if not phone:
        messages.error(request, 'Número inválido.')
    else:
        SmsOutbox.objects.create(phone=phone, body='Aurora: SMS de teste.')
        messages.success(request, 'SMS de teste colocado na fila. O telemóvel envia-o em poucos segundos.')
    return redirect('admin_sms')
