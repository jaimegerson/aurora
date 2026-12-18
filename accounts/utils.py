import re


def normalize_phone(raw: str) -> str | None:
    """Aceita 84 123 4567 / +258841234567; devolve +2588XXXXXXXX ou None."""
    d = re.sub(r'\D+', '', raw or '')
    if len(d) == 9 and d[0] == '8':
        return '+258' + d
    if len(d) == 12 and d.startswith('2588'):
        return '+' + d
    return None
