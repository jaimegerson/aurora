import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .sms import get_gateway

TTL_MINUTES = 10
MAX_ATTEMPTS = 5


class OtpError(Exception):
    pass


def _hash(code: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), code.encode(), hashlib.sha256).hexdigest()


def issue(user) -> str | None:
    """Gera e envia um código. Devolve o código só em modo de desenvolvimento (driver 'log' + DEBUG)."""
    if user.otp_sent_at and (timezone.now() - user.otp_sent_at).total_seconds() < 45:
        raise OtpError('Aguarde alguns segundos antes de pedir novo código.')
    code = f'{secrets.randbelow(1_000_000):06d}'
    user.otp_hash = _hash(code)
    user.otp_expires_at = timezone.now() + timedelta(minutes=TTL_MINUTES)
    user.otp_attempts = 0
    user.otp_sent_at = timezone.now()
    user.save(update_fields=['otp_hash', 'otp_expires_at', 'otp_attempts', 'otp_sent_at'])
    get_gateway().send(user.phone or user.email, f"{settings.AURORA['NAME']} – o seu código: {code}. Válido por {TTL_MINUTES} min. Não o partilhe.")
    return code if (settings.AURORA['SMS_DRIVER'] == 'log' and settings.DEBUG) else None


def verify(user, code: str) -> bool:
    if not user.otp_hash or not user.otp_expires_at or user.otp_expires_at < timezone.now():
        return False
    if user.otp_attempts >= MAX_ATTEMPTS:
        return False
    user.otp_attempts += 1
    user.save(update_fields=['otp_attempts'])
    if not hmac.compare_digest(user.otp_hash, _hash(code.strip())):
        return False
    user.otp_hash = ''
    user.otp_expires_at = None
    user.otp_attempts = 0
    user.save(update_fields=['otp_hash', 'otp_expires_at', 'otp_attempts'])
    return True
