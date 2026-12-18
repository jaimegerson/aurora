from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.simple_tag
def stars(value):
    v = float(value or 0)
    full = int(round(v))
    return mark_safe(f'<span class="stars" title="{v:.1f} / 5" aria-label="{v:.1f} de 5">{"★" * full}<i>{"★" * (5 - full)}</i></span>')


@register.filter
def mzn(value):
    try:
        return f'{int(value):,}'.replace(',', ' ')
    except (TypeError, ValueError):
        return value


@register.filter
def get_item(d, key):
    try:
        return d.get(key)
    except AttributeError:
        return None


@register.filter
def widthpct(v):
    try:
        return int(float(v) * 20)
    except (TypeError, ValueError):
        return 0


@register.filter
def first_letter(s):
    return (str(s)[:1] or '?').upper()


@register.filter
def pluck(items, attr):
    return [getattr(i, attr, '') for i in items]


@register.filter
def short_phone(s):
    return str(s or '')


@register.simple_tag
def fav_mark(favs, kind, pk):
    return '♥' if f'{kind}:{pk}' in favs else '♡'


@register.simple_tag(takes_context=True)
def qs_replace(context, **kw):
    q = context['request'].GET.copy()
    for k, v in kw.items():
        q[k] = v
    return q.urlencode()


@register.filter
def weekday_name(n):
    from core.constants import WEEKDAYS
    return dict(WEEKDAYS).get(n, '')


ADMIN_ITEMS = [
    ('admin_dashboard', 'Painel', None, 'Geral'), ('admin_verif_index', 'Verificação', 'verification', 'Operação'),
    ('admin_moderation', 'Moderação de fotos', 'moderation', 'Operação'), ('admin_reports', 'Denúncias', 'reports', 'Operação'),
    ('admin_reviews', 'Avaliações', 'reviews', 'Operação'), ('admin_profiles', 'Perfis', 'profiles', 'Gestão'),
    ('admin_clients', 'Clientes', 'clients', 'Gestão'), ('admin_finance', 'Financeiro', 'finance', 'Negócio'),
    ('admin_content', 'Conteúdo e avisos', 'content', 'Negócio'), ('admin_config', 'Configuração', 'config', 'Sistema'),
    ('admin_sms', 'SMS (telemóveis)', 'config', 'Sistema'), ('admin_admins', 'Administradores', 'config', 'Sistema'), ('admin_audit', 'Auditoria', 'config', 'Sistema'),
]


@register.simple_tag(takes_context=True)
def admin_menu(context):
    from django.urls import reverse
    from core.models import Report
    u = context['request'].user
    cur = context['request'].resolver_match.url_name
    urgent = Report.objects.filter(status__in=['open', 'in_review'], priority=1).count()
    out, group = [], None
    for name, label, perm, g in ADMIN_ITEMS:
        if perm and not u.can(perm):
            continue
        out.append({'url': reverse(name), 'label': label, 'group': g if g != group else None, 'on': cur == name or cur.startswith(name.rsplit('_', 1)[0] + '_') and name != 'admin_dashboard' and cur.split('_')[1] == name.split('_')[1],
                    'urgent': urgent if name == 'admin_reports' else 0})
        group = g
    return out
