"""Gateways de SMS. Escolha com a variável AURORA_SMS_DRIVER: log | outbox | android | africastalking | twilio | http

Só usa a biblioteca standard (urllib), sem dependências novas.
Falhas de envio são registadas no log e nunca expõem o código ao utilizador.
"""
import base64
import json
import logging
import os
import sys
import threading
import urllib.parse
import urllib.request

from django.conf import settings

log = logging.getLogger('aurora.sms')
TIMEOUT = 10
ASYNC = os.environ.get('AURORA_SMS_ASYNC', '1') == '1' and 'test' not in sys.argv


def _env(name, default=''):
    return os.environ.get(name, default)


def _post(url, data=None, json_body=None, headers=None):
    headers = dict(headers or {})
    headers.setdefault('User-Agent', 'Aurora/1.0 (+https://aurora.local)')
    headers.setdefault('Accept', 'application/json')
    if json_body is not None:
        body = json.dumps(json_body).encode()
        headers['Content-Type'] = 'application/json'
    else:
        body = urllib.parse.urlencode(data or {}).encode()
        headers.setdefault('Content-Type', 'application/x-www-form-urlencoded')
    req = urllib.request.Request(url, data=body, headers=headers, method='POST')
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.status, r.read().decode('utf-8', 'replace')


class LogSmsGateway:
    """Desenvolvimento: escreve no log, não envia nada."""
    def send(self, phone, message):
        log.info('[SMS → %s] %s', phone, message)


class AfricasTalkingGateway:
    """Africa's Talking (cobre Moçambique). Variáveis: AT_USERNAME, AT_API_KEY, AT_SENDER_ID (opcional), AT_SANDBOX=1 para testes."""
    def send(self, phone, message):
        sandbox = _env('AT_SANDBOX') == '1'
        url = 'https://api.sandbox.africastalking.com/version1/messaging' if sandbox else 'https://api.africastalking.com/version1/messaging'
        data = {'username': _env('AT_USERNAME'), 'to': phone, 'message': message}
        if _env('AT_SENDER_ID'):
            data['from'] = _env('AT_SENDER_ID')
        _post(url, data=data, headers={'apiKey': _env('AT_API_KEY'), 'Accept': 'application/json'})


class TwilioGateway:
    """Twilio. Variáveis: TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM (número ou Sender ID alfanumérico)."""
    def send(self, phone, message):
        sid, token = _env('TWILIO_SID'), _env('TWILIO_TOKEN')
        auth = base64.b64encode(f'{sid}:{token}'.encode()).decode()
        _post(f'https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json',
              data={'To': phone, 'From': _env('TWILIO_FROM'), 'Body': message}, headers={'Authorization': f'Basic {auth}'})


class HttpGateway:
    """Gateway genérico (operadora local / agregador). Variáveis:
    SMS_HTTP_URL, SMS_HTTP_TOKEN (opcional, vai em 'Authorization: Bearer'), SMS_HTTP_SENDER (opcional).
    Envia JSON: {"to": "+258...", "message": "...", "from": "..."}"""
    def send(self, phone, message):
        headers = {}
        if _env('SMS_HTTP_TOKEN'):
            headers['Authorization'] = 'Bearer ' + _env('SMS_HTTP_TOKEN')
        body = {'to': phone, 'message': message}
        if _env('SMS_HTTP_SENDER'):
            body['from'] = _env('SMS_HTTP_SENDER')
        _post(_env('SMS_HTTP_URL'), json_body=body, headers=headers)


class AndroidGateway:
    """O seu telemóvel Android como gateway (app 'SMS Gateway for Android', modo Cloud Server).
    Variáveis: SMSGATE_USER, SMSGATE_PASS; opcionais: SMSGATE_URL (por defeito a cloud pública), SMSGATE_SIM (1-3)."""
    def send(self, phone, message):
        auth = base64.b64encode(f"{_env('SMSGATE_USER')}:{_env('SMSGATE_PASS')}".encode()).decode()
        # priority>=100: o telemóvel ignora os atrasos/limites entre mensagens; ttl: um código velho não vale a pena enviar
        body = {'textMessage': {'text': message}, 'phoneNumbers': [phone], 'priority': 100, 'ttl': 300, 'withDeliveryReport': False}
        if _env('SMSGATE_SIM'):
            body['simNumber'] = int(_env('SMSGATE_SIM'))
        _post(_env('SMSGATE_URL', 'https://api.sms-gate.app/3rdparty/v1/messages'), json_body=body, headers={'Authorization': f'Basic {auth}'})


class OutboxGateway:
    """Fila própria: grava o SMS na base de dados e o SEU telemóvel (script no Termux) vai buscá-lo e enviá-lo.
    Sem terceiros. Ver GUIA-TELEMOVEL-SMS.html."""
    def send(self, phone, message):
        from .models import SmsOutbox
        SmsOutbox.objects.create(phone=str(phone), body=message)


class SafeGateway:
    """Envolve o gateway real: erros são registados e não rebentam o pedido do utilizador."""
    def __init__(self, inner):
        self.inner = inner

    def _run(self, phone, message):
        try:
            self.inner.send(phone, message)
        except Exception:
            log.exception('Falha ao enviar SMS para %s***', str(phone)[:7])

    def send(self, phone, message):
        # Em segundo plano: a página do utilizador responde logo, sem esperar pelo gateway.
        if ASYNC:
            threading.Thread(target=self._run, args=(phone, message), daemon=True).start()
        else:
            self._run(phone, message)


DRIVERS = {'log': LogSmsGateway, 'africastalking': AfricasTalkingGateway, 'twilio': TwilioGateway, 'android': AndroidGateway, 'outbox': OutboxGateway, 'http': HttpGateway}


def get_gateway():
    name = settings.AURORA['SMS_DRIVER']
    cls = DRIVERS.get(name)
    if cls is None:
        raise RuntimeError(f'AURORA_SMS_DRIVER desconhecido: {name}')
    return cls() if name in ('log', 'outbox') else SafeGateway(cls())
