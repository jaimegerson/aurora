import secrets
from datetime import date, timedelta

from django.contrib.auth import login, logout
from django.db import transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from billing import services as billing
from core.decorators import throttle
from core.models import ProviderPrivate, ProviderProfile, Venue

from . import otp
from .models import User
from .utils import normalize_phone

TYPES = ('client', 'provider', 'venue')
BACKEND = 'django.contrib.auth.backends.ModelBackend'


def choose(request):
    return render(request, 'auth/choose.html')


@throttle('register', 10)
def register(request, type):
    if type not in TYPES:
        return redirect('register')
    errors, data = {}, {}
    if request.method == 'POST':
        p = request.POST
        data = p.dict()
        phone = normalize_phone(p.get('phone', ''))
        name = p.get('name', '').strip()
        email = p.get('email', '').strip().lower() or None
        if not name:
            errors['name'] = 'Indique o nome.'
        if not phone:
            errors['phone'] = 'Indique um número moçambicano válido (ex.: 84 123 4567).'
        elif User.objects.filter(phone=phone).exists():
            errors['phone'] = 'Este número já está registado. Use "Entrar".'
        if type == 'client' and not email:
            errors['email'] = 'Indique o email.'
        if email and User.objects.filter(email=email).exists():
            errors['email'] = 'Este email já está em uso.'
        if not p.get('age_confirm'):
            errors['age_confirm'] = 'Tem de confirmar que tem 18 anos ou mais.'
        if not p.get('terms'):
            errors['terms'] = 'Tem de aceitar os termos e o código de conduta.'
        birth = None
        if type == 'provider':
            try:
                birth = date.fromisoformat(p.get('birth_date', ''))
                t = date.today()
                age = t.year - birth.year - ((t.month, t.day) < (birth.month, birth.day))
                if age < 18:
                    errors['birth_date'] = 'É necessário ter 18 anos ou mais.'
            except ValueError:
                errors['birth_date'] = 'Indique a data de nascimento.'
            if not p.get('self_registration'):
                errors['self_registration'] = 'O registo tem de ser feito por si, de livre vontade. Registos feitos por terceiros são proibidos.'
        if type == 'venue' and not p.get('responsible_name', '').strip():
            errors['responsible_name'] = 'Indique o nome do responsável.'

        device = request.device_hash
        if not errors and User.objects.filter(status='banned').filter(Q(phone=phone) | Q(device_hash=device)).exists():
            errors['phone'] = 'Não é possível criar conta neste dispositivo ou número.'

        if not errors:
            duplicate_device = User.objects.filter(device_hash=device, subscriptions__isnull=False).exists()
            with transaction.atomic():
                user = User(name=name, phone=phone, email=email, type=type, device_hash=device,
                            age_confirmed_at=timezone.now(), terms_accepted_at=timezone.now())
                user.set_unusable_password()
                user.save()
                if type == 'provider':
                    ProviderProfile.objects.create(user=user, display_name=name, birth_date=birth)
                    ProviderPrivate.objects.create(user=user)
                if type == 'venue':
                    Venue.objects.create(owner=user, name=name, responsible_name=p['responsible_name'].strip())
                billing.start_trial(user, grant_credits=not duplicate_device)  # um trial por telemóvel e por dispositivo
            return _send_code(request, user)
    return render(request, 'auth/register.html', {'type': type, 'errors': errors, 'data': data})


def _send_code(request, user):
    request.session['otp_phone'] = user.phone
    try:
        dev = otp.issue(user)
    except otp.OtpError as e:
        request.session['otp_error'] = str(e)
        return redirect('otp')
    request.session['dev_code'] = dev
    return redirect('otp')


@throttle('login', 8)
def login_view(request):
    if request.user.is_authenticated:
        return redirect('home')
    error = None
    if request.GET.get('suspended'):
        error = 'Conta suspensa. Contacte o apoio.'
    if request.method == 'POST':
        phone = normalize_phone(request.POST.get('phone', ''))
        if not phone:
            error = 'Indique um número moçambicano válido (ex.: 84 123 4567).'
        else:
            user = User.objects.filter(phone=phone).exclude(type='admin').first()
            if user and user.status != 'active':
                error = 'Conta suspensa. Contacte o apoio.'
            elif not user:  # resposta genérica: não revela se o número existe
                request.session['otp_phone'] = phone
                return redirect('otp')
            else:
                request.session['next'] = request.GET.get('next', '')
                return _send_code(request, user)
    return render(request, 'auth/login.html', {'error': error})


def otp_view(request):
    phone = request.session.get('otp_phone')
    if not phone:
        return redirect('login')
    error = request.session.pop('otp_error', None)
    if request.method == 'POST':
        code = request.POST.get('code', '')
        user = User.objects.filter(phone=phone).exclude(type='admin').first()
        if not (code.isdigit() and len(code) == 6 and user and otp.verify(user, code)):
            error = 'Código inválido ou expirado.'
        elif user.status != 'active':
            error = 'Conta suspensa. Contacte o apoio.'
        else:
            if not user.phone_verified_at:
                user.phone_verified_at = timezone.now()
            user.last_seen_at = timezone.now()
            user.device_hash = request.device_hash
            user.save(update_fields=['phone_verified_at', 'last_seen_at', 'device_hash'])
            login(request, user, backend=BACKEND)
            request.session.pop('otp_phone', None)
            request.session.pop('dev_code', None)
            nxt = request.session.pop('next', '')
            if nxt.startswith('/') and not nxt.startswith('//'):
                return redirect(nxt)
            return redirect({'provider': 'provider_edit', 'venue': 'venue_edit'}.get(user.type, 'feed'))
    return render(request, 'auth/otp.html', {'phone': phone, 'error': error, 'dev_code': request.session.get('dev_code')})


@require_POST
@throttle('otp_resend', 5)
def otp_resend(request):
    phone = request.session.get('otp_phone')
    user = User.objects.filter(phone=phone).exclude(type='admin').first() if phone else None
    if user:
        return _send_code(request, user)
    return redirect('otp')


@require_POST
def logout_view(request):
    logout(request)
    return redirect('home')
