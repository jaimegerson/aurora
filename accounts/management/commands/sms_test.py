import urllib.error

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.sms import get_gateway


class Command(BaseCommand):
    help = 'Envia um SMS de teste: python manage.py sms_test +258841234567'

    def add_arguments(self, p):
        p.add_argument('phone')

    def handle(self, *a, phone, **k):
        name = settings.AURORA['SMS_DRIVER']
        self.stdout.write(f'Driver: {name}')
        gw = get_gateway()
        inner = getattr(gw, 'inner', gw)
        try:
            inner.send(phone, f"{settings.AURORA['NAME']}: SMS de teste.")
        except urllib.error.HTTPError as e:
            hint = {401: 'Utilizador/palavra-passe errados (SMSGATE_USER / SMSGATE_PASS).', 400: 'Pedido recusado: verifique o número (+258...).',
                    403: 'Acesso recusado pelo fornecedor.', 429: 'Demasiados pedidos, tente mais tarde.'}.get(e.code, '')
            raise CommandError(f'O fornecedor respondeu HTTP {e.code}. {hint}\n{e.read().decode("utf-8", "replace")[:300]}')
        except urllib.error.URLError as e:
            raise CommandError(f'Sem ligação ao fornecedor: {e.reason}. Se for timeout/refused, o alojamento pode estar a bloquear ligações de saída: peça ao suporte para permitir HTTPS para api.sms-gate.app.')
        except Exception as e:
            raise CommandError(f'{type(e).__name__}: {e}')
        self.stdout.write(self.style.SUCCESS('Pedido aceite pelo fornecedor. Verifique o telemóvel (e a app, que tem de estar ligada).' if name != 'log' else 'Driver "log": nada enviado.'))
