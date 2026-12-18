import os

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.text import slugify

from accounts.models import User
from billing.models import Entitlement, Plan
from core import flags
from core.constants import FLAG_DEFAULTS
from core.models import Amenity, City, Faq, FeatureFlag, LegalText, Service, SupportContact, Zone

DRAFT = 'RASCUNHO — este texto é um modelo e tem de ser revisto por um advogado antes do lançamento.\n\n'


class Command(BaseCommand):
    help = 'Dados de referência: cidades, zonas, serviços, parâmetros, textos legais, FAQ, planos de exemplo e super-admin inicial.'

    def handle(self, *a, **k):
        maputo, _ = City.objects.get_or_create(slug='maputo', defaults={'name': 'Maputo'})
        City.objects.get_or_create(slug='matola', defaults={'name': 'Matola', 'active': False})
        for z in ['Polana Cimento', 'Sommerschield', 'Malhangalene', 'Alto-Maé', 'Baixa', 'Costa do Sol', 'Museu', 'Maxaquene', 'Julius Nyerere', 'Triunfo']:
            Zone.objects.get_or_create(city=maputo, name=z)
        for s in ['Companhia', 'Massagem', 'Jantares e eventos', 'Viagens', 'Conversa e convívio']:
            Service.objects.get_or_create(name=s)
        for s in ['Ar condicionado', 'Estacionamento', 'Wi-Fi', 'Privacidade na entrada', 'Casa de banho privativa', 'Água quente', 'Gerador']:
            Amenity.objects.get_or_create(name=s)
        for key, v in FLAG_DEFAULTS.items():  # Fase A: cobrança DESLIGADA, consumo em sombra
            if not FeatureFlag.objects.filter(key=key, scope_type='global').exists():
                flags.set_flag(key, v)
        SupportContact.objects.get_or_create(label='Linha Fala Criança', defaults={
            'phone': '116', 'note': 'Confirmar antes do lançamento. Adicione aqui a polícia, a linha de apoio à mulher e as linhas contra o tráfico.'})
        LegalText.objects.get_or_create(key='termos', defaults={'title': 'Termos de uso', 'body': DRAFT + 'A plataforma destina-se exclusivamente a maiores de 18 anos. Cada pessoa cria e controla o seu próprio perfil; é proibido o registo feito por terceiros. A plataforma não recebe nem retém pagamentos de serviços entre utilizadores e não cobra comissões sobre esses pagamentos. Contas podem ser suspensas ou banidas por violação do código de conduta.'})
        LegalText.objects.get_or_create(key='privacidade', defaults={'title': 'Política de privacidade', 'body': DRAFT + 'Recolhemos o mínimo de dados necessário. Documentos de identificação e selfies são guardados cifrados, usados só para verificação, e acedidos apenas por verificadores autorizados (cada acesso fica registado). Pode pausar o perfil ou apagar a conta e os seus dados a qualquer momento em "Conta".'})
        LegalText.objects.get_or_create(key='conduta', defaults={'title': 'Código de conduta', 'body': DRAFT + 'Tolerância zero para menores, coação, tráfico ou exploração. Respeite o consentimento e os limites definidos por cada pessoa. Avalie a experiência (respeito, pontualidade, segurança, higiene), nunca o corpo. Denuncie qualquer situação suspeita com o botão "Ajuda" visível em todos os ecrãs.'})
        for i, (q, ans) in enumerate([
            ('A plataforma cobra comissão sobre os serviços?', 'Não. O pagamento do serviço é combinado entre as partes e não passa pela plataforma.'),
            ('A minha morada fica pública?', 'Não. Prestadoras mostram apenas a cidade e a zona/bairro. Só as guest houses mostram a morada exata.'),
            ('Como denuncio um problema?', 'Use o botão "Ajuda" visível em todos os ecrãs. Denúncias envolvendo menores, coação ou tráfico têm prioridade máxima.')], 1):
            Faq.objects.get_or_create(question=q, defaults={'answer': ans, 'position': i})
        if not Plan.objects.exists():
            for name, aud, price, days, credits, feats in [
                ('Cliente — Mensal (exemplo)', 'client', 300, 30, 0, ['chat.start', 'filters.advanced']),
                ('Cliente — Pacote 20 créditos (exemplo)', 'client', 200, 365, 20, []),
                ('Guest house — Listagem (exemplo)', 'venue', 1500, 30, 0, ['venue.listing']),
                ('Guest house — Destaque (exemplo)', 'venue', 800, 30, 0, ['venue.highlight']),
                ('Prestadora — Destaque opcional (exemplo)', 'provider', 500, 30, 0, ['provider.highlight'])]:
                p = Plan.objects.create(name=name, audience=aud, price_mzn=price, period_days=days, credits=credits)
                for f in feats:
                    Entitlement.objects.create(plan=p, feature=f)
        email = os.environ.get('ADMIN_EMAIL', 'admin@example.com')
        if not User.objects.filter(email=email).exists():
            now = timezone.now()
            User.objects.create_user(phone=os.environ.get('ADMIN_PHONE', '+258840000000'), email=email, password=os.environ.get('ADMIN_PASSWORD', 'ChangeMe-Now-123'),
                                     name='Administrador', type='admin', admin_role='super_admin', phone_verified_at=now, age_confirmed_at=now, terms_accepted_at=now)
        self.stdout.write(self.style.SUCCESS('Dados de referência prontos.'))
