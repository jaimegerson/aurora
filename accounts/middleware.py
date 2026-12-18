import hashlib
import secrets


class DeviceIdMiddleware:
    """Identificador de dispositivo (cookie persistente) — deteção de contas duplicadas e banimento por dispositivo."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        did = request.COOKIES.get('did')
        new = not did or len(did) != 40
        if new:
            did = secrets.token_urlsafe(30)[:40]
        request.device_hash = hashlib.sha256(did.encode()).hexdigest()
        response = self.get_response(request)
        if new:
            response.set_cookie('did', did, max_age=60 * 60 * 24 * 730, httponly=True, samesite='Lax')
        return response
