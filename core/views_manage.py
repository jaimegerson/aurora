import random

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import files
from .constants import WEEKDAYS
from .decorators import adult_required, type_required
from .forms import ProviderProfileForm, VenueForm
from .models import Availability, City, Media, Review


def _save_photo(request, **owner):
    f = request.FILES.get('photo')
    if not f:
        messages.error(request, 'Escolha uma foto.')
        return False
    if f.size > 5 * 1024 * 1024:
        messages.error(request, 'A foto não pode ultrapassar 5 MB.')
        return False
    try:
        clean = files.clean_photo(f)
    except Exception:
        messages.error(request, 'Ficheiro de imagem inválido.')
        return False
    m = Media(user=request.user, caption=request.POST.get('caption', '')[:80], **owner)
    m.image.save(clean.name, clean, save=True)
    messages.success(request, 'Foto enviada. Fica visível depois de aprovada pela moderação.')
    return True


# ---------------- Prestadora ----------------
@adult_required
@type_required('provider')
def provider_edit(request):
    p = request.user.profile
    form = ProviderProfileForm(request.POST or None, instance=p)
    if request.method == 'POST' and form.is_valid():
        form.save()
        request.user.name = p.display_name
        request.user.save(update_fields=['name'])
        messages.success(request, 'Perfil guardado.')
        return redirect('provider_edit')
    media = list(p.media.all())
    avail = {a.weekday: a for a in p.availabilities.all()}
    return render(request, 'providers/edit.html', {
        'p': p, 'form': form, 'media': media, 'approved': sum(1 for m in media if m.moderation_state == 'approved'),
        'private': request.user.private, 'cities': City.objects.filter(active=True),
        'days': [(wd, label, avail.get(wd)) for wd, label in WEEKDAYS],
        'reviews': Review.objects.filter(provider=p).select_related('author')[:30]})


@adult_required
@type_required('provider')
@require_POST
def provider_status(request):
    v = request.POST.get('availability_status')
    if v in ('available', 'busy', 'paused'):
        p = request.user.profile
        p.availability_status = v
        p.save(update_fields=['availability_status'])
        messages.success(request, {'paused': 'Perfil pausado: já não aparece nas pesquisas. Pode reativar quando quiser.',
                                   'busy': 'Estado alterado para ocupada.', 'available': 'Estado alterado para disponível.'}[v])
    return redirect('provider_edit')


@adult_required
@type_required('provider')
@require_POST
def provider_availability(request):
    p = request.user.profile
    p.availabilities.all().delete()
    for wd, _ in WEEKDAYS:
        if not request.POST.get(f'day{wd}_on'):
            continue
        s, e = request.POST.get(f'day{wd}_start', '09:00'), request.POST.get(f'day{wd}_end', '18:00')
        if s and e and s < e:
            Availability.objects.create(profile=p, weekday=wd, start=s, end=e)
    messages.success(request, 'Disponibilidade guardada.')
    return redirect('provider_edit')


@adult_required
@type_required('provider')
@require_POST
def provider_photo_add(request):
    p = request.user.profile
    if p.media.count() >= 10:
        messages.error(request, 'Máximo de 10 fotos.')
    else:
        _save_photo(request, profile=p)
    return redirect('provider_edit')


@adult_required
@require_POST
def photo_delete(request, pk):
    m = get_object_or_404(Media, pk=pk, user=request.user)
    files.delete(m.image)
    m.delete()
    return redirect(request.META.get('HTTP_REFERER') or 'account')


@adult_required
@type_required('provider')
def provider_verification(request):
    """Documento + selfie com código (prova de vida). Ficheiros cifrados; só verificadores têm acesso."""
    p, pp = request.user.profile, request.user.private
    if not pp.liveness_code:
        pp.liveness_code = str(random.randint(1000, 9999))
        pp.save(update_fields=['liveness_code'])
    error = None
    if request.method == 'POST':
        legal = request.POST.get('legal_name', '').strip()
        doc, selfie = request.FILES.get('document'), request.FILES.get('selfie')
        if not legal or not doc or not selfie:
            error = 'Preencha o nome e envie o documento e a selfie.'
        elif not request.POST.get('consent'):
            error = 'É necessário consentir o tratamento dos documentos para verificação.'
        elif doc.size > 8 * 1024 * 1024 or selfie.size > 8 * 1024 * 1024:
            error = 'Ficheiros até 8 MB.'
        elif not p.city_id or not p.zone_id:
            error = 'Complete primeiro o seu perfil (cidade e zona).'
        elif p.media.count() < 2:
            error = 'Envie pelo menos 2 fotos do perfil antes de pedir verificação.'
        elif (selfie.content_type or '') not in ('image/jpeg', 'image/png') or (doc.content_type or '') not in ('image/jpeg', 'image/png', 'application/pdf'):
            error = 'Formatos aceites: JPG/PNG (selfie) e JPG/PNG/PDF (documento).'
        else:
            files.delete(pp.doc_path)
            files.delete(pp.selfie_path)
            pp.legal_name, pp.doc_path, pp.selfie_path = legal, files.put_encrypted(doc, 'docs'), files.put_encrypted(selfie, 'selfies')
            pp.submitted_at, pp.decision, pp.decision_note, pp.reviewed_by, pp.reviewed_at = timezone.now(), 'pending', '', None, None
            pp.save()
            if p.status != 'active':
                p.status = 'in_verification'
                p.save(update_fields=['status'])
            messages.success(request, 'Documentos enviados para verificação.')
            return redirect('provider_edit')
    return render(request, 'providers/verification.html', {'pp': pp, 'error': error})


# ---------------- Guest house ----------------
def _venue(request):
    v = request.user.venues.first()
    if not v:
        raise Http404()
    return v


@adult_required
@type_required('venue')
def venue_edit(request):
    v = _venue(request)
    form = VenueForm(request.POST or None, instance=v)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Dados guardados.')
        return redirect('venue_edit')
    return render(request, 'venues/edit.html', {'v': v, 'form': form, 'media': v.media.all(), 'reviews': Review.objects.filter(venue=v).select_related('author')[:30]})


@adult_required
@type_required('venue')
@require_POST
def venue_photo_add(request):
    v = _venue(request)
    if v.media.count() >= 20:
        messages.error(request, 'Máximo de 20 fotos.')
    else:
        _save_photo(request, venue=v)
    return redirect('venue_edit')


@adult_required
@type_required('venue')
@require_POST
def venue_verification(request):
    v = _venue(request)
    doc = request.FILES.get('business_doc')
    if not doc or doc.size > 8 * 1024 * 1024 or (doc.content_type or '') not in ('image/jpeg', 'image/png', 'application/pdf'):
        messages.error(request, 'Envie o alvará/NUIT (JPG, PNG ou PDF, até 8 MB).')
    elif not (v.address and v.city_id and v.nuit):
        messages.error(request, 'Preencha morada, cidade e NUIT antes de pedir verificação.')
    elif not v.media.exists():
        messages.error(request, 'Envie pelo menos uma foto do espaço.')
    else:
        files.delete(v.business_doc_path)
        v.business_doc_path = files.put_encrypted(doc, 'business')
        v.status, v.submitted_at, v.decision_note = 'in_verification', timezone.now(), ''
        v.save()
        messages.success(request, 'Documentos enviados para verificação.')
    return redirect('venue_edit')
