from django.conf import settings
from django.utils import timezone


def site(request):
    u = request.user
    unread = []
    if u.is_authenticated and not u.is_admin:
        unread = list(u.notices.filter(read_at__isnull=True)[:3])
    return {'SITE_NAME': settings.AURORA['NAME'], 'unread_notices': unread, 'DEBUG': settings.DEBUG, 'now': timezone.now()}
