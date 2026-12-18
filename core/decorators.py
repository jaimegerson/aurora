import functools

from django.contrib.auth import logout
from django.core.cache import cache
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect


def adult_required(view):
    """Acesso à plataforma: sessão iniciada, conta ativa, telemóvel verificado e 18+ confirmado."""
    @functools.wraps(view)
    def wrapper(request, *a, **k):
        u = request.user
        if not u.is_authenticated:
            return redirect(f'/entrar/?next={request.path}')
        if u.is_admin:
            return HttpResponseForbidden('Utilize o painel de administração.')
        if not u.is_active_status:
            logout(request)
            return redirect('/entrar/?suspended=1')
        if not (u.phone_verified_at and u.age_confirmed_at and u.terms_accepted_at):
            return redirect('login')
        return view(request, *a, **k)
    return wrapper


def type_required(*types):
    def deco(view):
        @functools.wraps(view)
        def wrapper(request, *a, **k):
            if request.user.type not in types:
                return HttpResponseForbidden('Sem permissão.')
            return view(request, *a, **k)
        return wrapper
    return deco


def throttle(name, limit, seconds=60, by='ip'):
    """Limite simples por IP (ou utilizador) — proteção contra scraping/spam/força bruta."""
    def deco(view):
        @functools.wraps(view)
        def wrapper(request, *a, **k):
            if request.method == 'POST' or name == 'browse':
                ident = (request.user.pk if (by == 'user' and request.user.is_authenticated) else request.META.get('REMOTE_ADDR', '?'))
                key = f'thr:{name}:{ident}'
                n = cache.get(key, 0)
                if n >= limit:
                    return HttpResponse('Demasiados pedidos. Tente daqui a pouco.', status=429)
                cache.set(key, n + 1, seconds) if n == 0 else cache.incr(key)
            return view(request, *a, **k)
        return wrapper
    return deco
