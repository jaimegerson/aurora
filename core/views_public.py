import mimetypes

from django.contrib import messages
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import files
from .constants import REPORT_REASONS, URGENT_REASONS
from .decorators import throttle
from .models import Faq, LegalText, Media, Report, SupportContact


def landing(request):
    u = request.user
    if u.is_authenticated:
        return redirect('admin_dashboard' if u.is_admin else 'feed')
    return render(request, 'pages/landing.html')


def legal(request, key):
    return render(request, 'pages/legal.html', {'text': get_object_or_404(LegalText, key=key)})


def faq(request):
    return render(request, 'pages/faq.html', {'faqs': Faq.objects.all()})


@throttle('report', 6)
def help_view(request):
    """Botão de ajuda/denúncia/pânico: acessível em todos os ecrãs, mesmo sem sessão."""
    if request.method == 'POST':
        reason = request.POST.get('reason', '')
        if reason not in REPORT_REASONS:
            messages.error(request, 'Escolha um motivo.')
            return redirect('help')
        ttype = request.POST.get('target_type', '')
        tid = request.POST.get('target_id', '')
        priority = 1 if reason in URGENT_REASONS else (2 if reason == 'abuso' else 3)
        Report.objects.create(
            author=request.user if request.user.is_authenticated else None, reason=reason, priority=priority,
            details=request.POST.get('details', '')[:2000], target_type=ttype if ttype in ('user', 'venue', 'message', 'review', 'media') else '',
            target_id=int(tid) if tid.isdigit() else None)
        messages.success(request, 'Recebemos o seu pedido e ele tem prioridade máxima. Se estiver em perigo imediato, contacte já uma das linhas abaixo.'
                         if priority == 1 else 'Denúncia recebida. Obrigado — a equipa de moderação vai analisá-la.')
        return redirect('help')
    return render(request, 'pages/help.html', {
        'contacts': SupportContact.objects.filter(active=True), 'reasons': REPORT_REASONS,
        'target_type': request.GET.get('target_type', ''), 'target_id': request.GET.get('target_id', ''),
    })


def media_file(request, pk):
    """Fotos ficam fora de /static: só são servidas se aprovadas (a utilizadores adultos) ou ao dono/moderadores."""
    u = request.user
    if not u.is_authenticated:
        return HttpResponseForbidden()
    m = get_object_or_404(Media, pk=pk)
    staff = u.is_admin and (u.can('moderation') or u.can('profiles') or u.can('verification'))
    ok = (m.moderation_state == 'approved' and (u.is_admin or u.age_confirmed_at)) or m.user_id == u.pk or staff
    if not ok:
        raise Http404()
    try:
        f = m.image.open('rb')
    except FileNotFoundError:
        raise Http404()
    resp = FileResponse(f, content_type=mimetypes.guess_type(m.image.name)[0] or 'image/jpeg')
    resp['Cache-Control'] = 'private, max-age=86400'
    return resp


def root_static(request, name):
    """PWA: sw.js, manifest.json e offline.html têm de ser servidos na raiz."""
    from django.conf import settings
    from django.http import FileResponse
    allowed = {'sw.js': 'application/javascript', 'manifest.json': 'application/manifest+json', 'offline.html': 'text/html'}
    if name not in allowed:
        raise Http404()
    r = FileResponse(open(settings.BASE_DIR / 'static' / name, 'rb'), content_type=allowed[name])
    r['Cache-Control'] = 'no-cache'
    return r
