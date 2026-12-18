"""API usada pelo telemóvel (script no Termux) para ir buscar e confirmar SMS.

Autenticação: cabeçalho  Authorization: Bearer <token do dispositivo>  (só por HTTPS).
GET  /api/sms/proximo/      -> {"id":..,"to":"+258..","text":".."}  ou  {"id":null}
POST /api/sms/<id>/feito/   -> corpo JSON {"ok":true}  ou  {"ok":false,"error":".."}
"""
import hashlib
import json
from datetime import timedelta

from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import SmsDevice, SmsOutbox

CODE_TTL = timedelta(minutes=10)     # um código mais velho não vale a pena enviar
LOCK = timedelta(seconds=90)         # tempo que o telemóvel tem para confirmar
MAX_ATTEMPTS = 3
KEEP = timedelta(days=1)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _device(request):
    h = request.headers.get('Authorization', '')
    if not h.startswith('Bearer '):
        return None
    return SmsDevice.objects.filter(token_hash=hash_token(h[7:].strip()), active=True).first()


def _unauth():
    return JsonResponse({'error': 'unauthorized'}, status=401)


def housekeeping(now=None):
    now = now or timezone.now()
    SmsOutbox.objects.filter(status__in=['pending', 'sending'], created_at__lt=now - CODE_TTL).update(status='expired', body='')
    SmsOutbox.objects.filter(created_at__lt=now - KEEP).delete()


@csrf_exempt
@require_GET
def next_message(request):
    dev = _device(request)
    if not dev:
        return _unauth()
    now = timezone.now()
    dev.last_seen = now
    dev.save(update_fields=['last_seen'])
    housekeeping(now)
    from django.db.models import Q
    for _ in range(3):  # tenta de novo se outro telemóvel apanhar a mesma mensagem
        m = SmsOutbox.objects.filter(Q(status='pending') | Q(status='sending', locked_until__lt=now)).order_by('id').first()
        if not m:
            return JsonResponse({'id': None})
        if m.attempts >= MAX_ATTEMPTS:
            SmsOutbox.objects.filter(pk=m.pk).update(status='failed', body='', error=m.error or 'excedeu tentativas')
            continue
        with transaction.atomic():
            claimed = SmsOutbox.objects.filter(pk=m.pk, status=m.status, attempts=m.attempts).update(
                status='sending', attempts=m.attempts + 1, device=dev, locked_until=now + LOCK)
        if claimed:
            return JsonResponse({'id': m.pk, 'to': m.phone, 'text': m.body})
    return JsonResponse({'id': None})


@csrf_exempt
@require_POST
def done(request, pk):
    dev = _device(request)
    if not dev:
        return _unauth()
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        data = {}
    m = SmsOutbox.objects.filter(pk=pk, device=dev, status='sending').first()
    if not m:
        return JsonResponse({'ok': False, 'error': 'not_found'}, status=404)
    now = timezone.now()
    if data.get('ok'):
        SmsOutbox.objects.filter(pk=m.pk).update(status='sent', sent_at=now, body='', error='')
        SmsDevice.objects.filter(pk=dev.pk).update(sent_count=dev.sent_count + 1, last_seen=now)
    else:
        err = str(data.get('error', ''))[:200]
        final = m.attempts >= MAX_ATTEMPTS
        SmsOutbox.objects.filter(pk=m.pk).update(status='failed' if final else 'pending', body='' if final else m.body, error=err, locked_until=None)
    return JsonResponse({'ok': True})
