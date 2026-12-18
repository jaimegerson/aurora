"""Parâmetros editáveis no painel (FeatureFlag), com âmbito global / cidade / segmento."""
from django.core.cache import cache

from .constants import FLAG_DEFAULTS


def _all():
    from .models import FeatureFlag
    data = cache.get('flags.all')
    if data is None:
        data = list(FeatureFlag.objects.values('key', 'value', 'scope_type', 'scope_value'))
        cache.set('flags.all', data, 60)
    return data


def get(key: str, city_id=None, segment=None):
    rows = _all()

    def match(stype, svalue):
        for f in rows:
            if f['key'] == key and f['scope_type'] == stype and (f['scope_value'] or '') == (svalue or ''):
                return f['value']
        return None

    if city_id is not None and (v := match('city', str(city_id))) is not None:
        return v
    if segment is not None and (v := match('segment', segment)) is not None:
        return v
    if (v := match('global', None)) is not None:
        return v
    return FLAG_DEFAULTS.get(key)


def as_int(key, city_id=None, segment=None) -> int:
    try:
        return int(get(key, city_id, segment) or 0)
    except ValueError:
        return 0


def on(key, city_id=None, segment=None) -> bool:
    return get(key, city_id, segment) == '1'


def set_flag(key, value, scope_type='global', scope_value=None):
    from .models import FeatureFlag
    FeatureFlag.objects.update_or_create(key=key, scope_type=scope_type, scope_value=scope_value or '', defaults={'value': value})
    cache.delete('flags.all')
