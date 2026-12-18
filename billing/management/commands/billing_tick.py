from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from billing import services
from billing.models import Subscription
from core import flags
from core.models import Notice


class Command(BaseCommand):
    help = 'Atualiza estados de subscrição/trial e envia avisos (7, 3 e 1 dia antes do fim). Agendar diariamente.'

    def handle(self, *args, **opts):
        grace = flags.as_int('grace_days')
        now = timezone.now()
        for s in Subscription.objects.select_related('user').filter(state__in=['trial', 'active', 'grace']):
            if not s.ends_at:
                continue
            if s.state == 'grace':
                if s.ends_at + timedelta(days=grace) < now:
                    s.state = 'expired'
                    s.save(update_fields=['state'])
                continue
            if s.ends_at < now:
                s.state = 'grace' if grace > 0 else 'expired'
                s.save(update_fields=['state'])
                continue
            if not services.enabled(s.user):
                continue  # sem cobrança ativa não há avisos
            days_left = max(0, -(-(s.ends_at - now).total_seconds() // 86400))
            for threshold in (1, 3, 7):
                if days_left <= threshold and (s.last_warning is None or s.last_warning > threshold):
                    Notice.objects.create(user=s.user, title='O seu período está a terminar',
                                          body=f"Faltam {threshold} dia(s) para o fim do seu {'trial' if s.state == 'trial' else 'plano'}. Escolha um plano para manter todas as funcionalidades.")
                    s.last_warning = threshold
                    s.save(update_fields=['last_warning'])
                    break
        self.stdout.write('Estados de subscrição atualizados.')
