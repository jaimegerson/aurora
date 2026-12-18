from datetime import datetime, timedelta

from django.contrib import messages
from django.db.models import Q
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from billing import services as billing

from . import flags, guard, ratings
from .constants import PROVIDER_CRITERIA, VENUE_CRITERIA
from .decorators import adult_required, throttle, type_required
from .models import Block, Booking, Conversation, Message, ProviderProfile, Report, Review, Venue


def _conv_for(request, pk) -> Conversation:
    c = get_object_or_404(Conversation.objects.select_related('client', 'provider__profile'), pk=pk)
    u = request.user
    if not c.involves(u):
        raise Http404()
    if c.other(u).pk in u.blocked_ids():
        raise PermissionError('Conversa indisponível (bloqueio).')
    return c


def _system(c, text):
    Message.objects.create(conversation=c, body=text, system=True)
    Conversation.objects.filter(pk=c.pk).update(last_message_at=timezone.now())


def _auto_report(msg, sender_id):
    Report.objects.create(author=None, target_type='message', target_id=msg.pk, reason='abuso', priority=2,
                          details=f'Deteção automática de linguagem abusiva do utilizador #{sender_id}.')


def _block_minor(request, body, conv):
    """Conteúdo de menores: a mensagem não é entregue; fica registada na denúncia de urgência máxima."""
    if guard.mentions_minor(body):
        Report.objects.create(author=None, target_type='user', target_id=request.user.pk, reason='menor', priority=1,
                              details=f'Deteção automática de possível conteúdo sobre menores (conversa #{conv.pk if conv else "nova"}). Texto: {body}')
        return True
    return False


@adult_required
def conv_list(request):
    u = request.user
    if u.is_venue_owner:
        return redirect('venue_requests')
    col, other = ('client', 'provider') if u.is_client else ('provider', 'client')
    blocked = u.blocked_ids()
    convs = (Conversation.objects.filter(**{col: u}).exclude(**{f'{other}_id__in': blocked})
             .select_related('client', 'provider__profile').order_by('-last_message_at'))
    rows = []
    for c in convs:
        o = c.other(u)
        label = o.profile.display_name if (u.is_client and hasattr(o, 'profile')) else o.name
        rows.append((c, label))
    return render(request, 'chat/list.html', {'rows': rows})


@adult_required
@type_required('client')
@require_POST
@throttle('chat', 20, by='user')
def conv_start(request):
    u = request.user
    pid, body = request.POST.get('profile_id', ''), request.POST.get('body', '').strip()
    p = get_object_or_404(ProviderProfile.objects.listed(), pk=pid) if pid.isdigit() else None
    if not p:
        raise Http404()
    back = redirect('provider_detail', p.pk)
    if not body or len(body) > 1000:
        messages.error(request, 'Escreva uma mensagem (máx. 1000 caracteres).')
        return back
    if p.user_id in u.blocked_ids():
        return HttpResponseForbidden()
    if p.who_can_contact == 'verified' and not u.verified_client:
        messages.error(request, 'Esta prestadora só aceita contacto de clientes verificados.')
        return back
    existing = Conversation.objects.filter(client=u, provider_id=p.user_id).first()
    if existing:
        if existing.status == 'declined':
            messages.error(request, 'A prestadora recusou o seu pedido de conversa.')
            return back
        return redirect('conv_detail', existing.pk)
    if _block_minor(request, body, None):
        messages.error(request, 'Esta mensagem não pode ser enviada. A plataforma tem tolerância zero para conteúdo envolvendo menores.')
        return back
    sent_today = Message.objects.filter(sender=u, created_at__date=timezone.localdate()).count()
    if sent_today >= flags.as_int('daily_chat_limit'):
        messages.error(request, 'Atingiu o limite diário de mensagens. Tente amanhã.')
        return back
    if not billing.consume(u, 'chat.start'):
        messages.error(request, 'Para iniciar novas conversas escolha um plano ou use créditos.')
        return redirect('plans')
    c = Conversation.objects.create(client=u, provider_id=p.user_id, status='requested', last_message_at=timezone.now())
    m = Message.objects.create(conversation=c, sender=u, body=body, flagged=guard.is_abusive(body))
    if m.flagged:
        _auto_report(m, u.pk)
    messages.success(request, 'Pedido de conversa enviado. A prestadora decide se aceita.')
    return redirect('conv_detail', c.pk)


@adult_required
def conv_detail(request, pk):
    try:
        c = _conv_for(request, pk)
    except PermissionError as e:
        return HttpResponseForbidden(str(e))
    u = request.user
    other = c.other(u)
    label = other.profile.display_name if (u.is_client and hasattr(other, 'profile')) else other.name
    msgs = list(c.messages.order_by('-id')[:100])[::-1]
    return render(request, 'chat/detail.html', {
        'c': c, 'other': other, 'label': label, 'is_client': u.pk == c.client_id, 'messages_list': msgs,
        'last_id': msgs[-1].pk if msgs else 0, 'bookings': c.bookings.select_related('venue').order_by('-starts_at'),
        'venues': Venue.objects.listed().order_by('name'), 'min_dt': (timezone.localtime() + timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M'),
    })


@adult_required
def conv_poll(request, pk):
    try:
        c = _conv_for(request, pk)
    except PermissionError:
        return JsonResponse({}, status=403)
    after = int(request.GET.get('after', 0) or 0)
    rows = [{'id': m.pk, 'mine': m.sender_id == request.user.pk, 'system': m.system, 'body': m.body, 'time': timezone.localtime(m.created_at).strftime('%H:%M')}
            for m in c.messages.filter(pk__gt=after).order_by('id')]
    return JsonResponse({'messages': rows, 'status': c.status})


@adult_required
@require_POST
@throttle('chat', 20, by='user')
def conv_send(request, pk):
    try:
        c = _conv_for(request, pk)
    except PermissionError as e:
        return HttpResponseForbidden(str(e))
    if c.status != 'accepted':
        return HttpResponseForbidden('A conversa ainda não foi aceite pela prestadora.')
    body = (request.POST.get('body') or '').strip()
    if not body:
        import json
        try:
            body = (json.loads(request.body or '{}').get('body') or '').strip()
        except ValueError:
            body = ''
    wants_json = 'application/json' in request.headers.get('Accept', '')
    if not body or len(body) > 1000:
        return JsonResponse({'error': 'invalid'}, status=422) if wants_json else redirect('conv_detail', c.pk)
    if _block_minor(request, body, c):
        if wants_json:
            return JsonResponse({'error': 'blocked'}, status=422)
        messages.error(request, 'Esta mensagem não pode ser enviada. A plataforma tem tolerância zero para conteúdo envolvendo menores.')
        return redirect('conv_detail', c.pk)
    m = Message.objects.create(conversation=c, sender=request.user, body=body, flagged=guard.is_abusive(body))
    Conversation.objects.filter(pk=c.pk).update(last_message_at=timezone.now())
    if m.flagged:
        _auto_report(m, request.user.pk)
    return JsonResponse({'id': m.pk}) if wants_json else redirect('conv_detail', c.pk)


def _provider_conv(request, pk, status):
    c = _conv_for(request, pk)
    if c.provider_id != request.user.pk or c.status != status:
        raise PermissionError('Sem permissão.')
    return c


@adult_required
@require_POST
def conv_accept(request, pk):
    try:
        c = _provider_conv(request, pk, 'requested')
    except PermissionError as e:
        return HttpResponseForbidden(str(e))
    c.status = 'accepted'
    c.save(update_fields=['status'])
    _system(c, 'A prestadora aceitou a conversa.')
    return redirect('conv_detail', c.pk)


@adult_required
@require_POST
def conv_decline(request, pk):
    try:
        c = _provider_conv(request, pk, 'requested')
    except PermissionError as e:
        return HttpResponseForbidden(str(e))
    c.status = 'declined'
    c.save(update_fields=['status'])
    messages.success(request, 'Pedido recusado.')
    return redirect('conv_list')


@adult_required
@require_POST
def conv_share_contact(request, pk):
    """O contacto externo só é partilhado por ação da prestadora."""
    try:
        c = _provider_conv(request, pk, 'accepted')
    except PermissionError as e:
        return HttpResponseForbidden(str(e))
    prof = getattr(request.user, 'profile', None)
    phone = (prof.contact_phone if prof and prof.contact_phone else request.user.phone)
    c.contact_shared = True
    c.save(update_fields=['contact_shared'])
    _system(c, f'A prestadora partilhou o seu contacto: {phone}')
    return redirect('conv_detail', c.pk)


# ---------------- Reservas ----------------
def _settle(b: Booking):
    b.refresh_from_db()
    if b.status == 'proposed' and b.both_accepted:
        if b.venue_ok:
            b.status = 'confirmed'
            b.save(update_fields=['status'])
            _system(b.conversation, f'Reserva CONFIRMADA para {timezone.localtime(b.starts_at):%d/%m/%Y %H:%M}.')
        else:
            _system(b.conversation, 'Ambos aceitaram. A aguardar confirmação da guest house.')


def _mine(request, pk) -> Booking:
    b = get_object_or_404(Booking.objects.select_related('conversation', 'venue'), pk=pk)
    if not b.involves(request.user):
        raise Http404()
    return b


@adult_required
def booking_list(request):
    u = request.user
    if u.is_venue_owner:
        return redirect('venue_requests')
    col = 'client' if u.is_client else 'provider'
    bookings = Booking.objects.filter(**{col: u}).select_related('client', 'provider__profile', 'venue').prefetch_related('reviews').order_by('-starts_at')
    return render(request, 'chat/bookings.html', {'bookings': bookings, 'my_reviews_by': {b.pk: [r.target_type for r in b.reviews.all() if r.author_id == u.pk] for b in bookings}})


@adult_required
@type_required('venue')
def venue_requests(request):
    bookings = Booking.objects.filter(venue__owner=request.user).select_related('venue', 'client').order_by('-starts_at')
    return render(request, 'chat/venue_requests.html', {'bookings': bookings})


@adult_required
@require_POST
def booking_create(request, pk):
    u = request.user
    c = get_object_or_404(Conversation, pk=pk)
    if not c.involves(u) or c.status != 'accepted':
        return HttpResponseForbidden()
    if c.other(u).pk in u.blocked_ids():
        return HttpResponseForbidden()
    back = redirect('conv_detail', c.pk)
    try:
        starts = datetime.fromisoformat(request.POST.get('starts_at', '').replace(' ', 'T'))
        if timezone.is_naive(starts):
            starts = timezone.make_aware(starts)
    except ValueError:
        messages.error(request, 'Indique a data e hora.')
        return back
    if starts < timezone.now() + timedelta(hours=1):
        messages.error(request, 'Escolha uma data/hora futura.')
        return back
    venue = None
    if request.POST.get('venue_id', '').isdigit():
        venue = get_object_or_404(Venue.objects.listed(), pk=request.POST['venue_id'])
    replaces = request.POST.get('replaces', '')
    if replaces.isdigit():
        old = Booking.objects.filter(conversation=c, pk=replaces, status__in=['proposed', 'confirmed']).first()
        if old:
            if old.status == 'confirmed' and timezone.now() + timedelta(hours=flags.as_int('booking_cancel_hours')) > old.starts_at:
                messages.error(request, 'Já não é possível reagendar esta reserva (prazo ultrapassado).')
                return back
            old.status, old.cancelled_by = 'cancelled', u
            old.save(update_fields=['status', 'cancelled_by'])
    is_client = u.pk == c.client_id
    now = timezone.now()
    b = Booking.objects.create(conversation=c, client_id=c.client_id, provider_id=c.provider_id, venue=venue, starts_at=starts,
                               zone_note=request.POST.get('zone_note', '')[:160], proposed_by=u,
                               client_accepted_at=now if is_client else None, provider_accepted_at=None if is_client else now,
                               venue_state='pending' if venue else 'none')
    _system(c, f'Reserva proposta para {timezone.localtime(starts):%d/%m/%Y %H:%M}' + (f' em {venue.name}' if venue else '') + '. A outra parte tem de aceitar.')
    messages.success(request, 'Proposta de reserva enviada.')
    return back


@adult_required
@require_POST
def booking_accept(request, pk):
    b = _mine(request, pk)
    u = request.user
    if b.status != 'proposed' or b.proposed_by_id == u.pk:
        return HttpResponseForbidden()
    field = 'client_accepted_at' if u.pk == b.client_id else 'provider_accepted_at'
    setattr(b, field, timezone.now())
    b.save(update_fields=[field])
    _settle(b)
    return redirect(request.META.get('HTTP_REFERER') or 'booking_list')


@adult_required
@require_POST
def booking_decline(request, pk):
    b = _mine(request, pk)
    if b.status != 'proposed':
        return HttpResponseForbidden()
    b.status = 'declined'
    b.save(update_fields=['status'])
    _system(b.conversation, 'Proposta de reserva recusada.')
    return redirect(request.META.get('HTTP_REFERER') or 'booking_list')


@adult_required
@require_POST
def booking_cancel(request, pk):
    b = _mine(request, pk)
    if b.status not in ('proposed', 'confirmed'):
        return HttpResponseForbidden()
    hours = flags.as_int('booking_cancel_hours')
    if b.status == 'confirmed' and timezone.now() + timedelta(hours=hours) > b.starts_at:
        messages.error(request, f'Prazo de cancelamento ultrapassado ({hours} h antes).')
        return redirect(request.META.get('HTTP_REFERER') or 'booking_list')
    b.status, b.cancelled_by = 'cancelled', request.user
    b.save(update_fields=['status', 'cancelled_by'])
    _system(b.conversation, 'Reserva cancelada.')
    return redirect(request.META.get('HTTP_REFERER') or 'booking_list')


@adult_required
@require_POST
def booking_complete(request, pk):
    """Depois da data, cada parte confirma que o encontro aconteceu; com ambas, as avaliações são desbloqueadas."""
    b = _mine(request, pk)
    if b.status != 'confirmed' or b.starts_at > timezone.now():
        return HttpResponseForbidden()
    field = 'client_done_at' if request.user.pk == b.client_id else 'provider_done_at'
    setattr(b, field, timezone.now())
    b.save(update_fields=[field])
    if b.client_done_at and b.provider_done_at:
        b.status = 'completed'
        b.save(update_fields=['status'])
        _system(b.conversation, 'Encontro confirmado por ambos. Já pode deixar a sua avaliação.')
    return redirect(request.META.get('HTTP_REFERER') or 'booking_list')


@adult_required
@type_required('venue')
@require_POST
def booking_venue_decision(request, pk):
    b = get_object_or_404(Booking.objects.select_related('venue', 'conversation'), pk=pk)
    if not b.venue or b.venue.owner_id != request.user.pk or b.venue_state != 'pending':
        return HttpResponseForbidden()
    if request.POST.get('decision') == 'decline':
        b.venue_state, b.status = 'declined', 'declined'
        b.save(update_fields=['venue_state', 'status'])
        _system(b.conversation, 'A guest house não tem disponibilidade. Proponha outro local ou horário.')
    else:
        b.venue_state = 'confirmed'
        b.save(update_fields=['venue_state'])
        _system(b.conversation, 'A guest house confirmou disponibilidade.')
        _settle(b)
    return redirect('venue_requests')


# ---------------- Avaliações (da experiência, nunca do corpo) ----------------
def _eligible(request, b):
    return request.user.pk == b.client_id and b.status == 'completed'


@adult_required
def review_create(request, pk):
    b = get_object_or_404(Booking.objects.select_related('provider__profile', 'venue'), pk=pk)
    if not _eligible(request, b):
        return HttpResponseForbidden('Só pode avaliar depois de o encontro ser confirmado por ambos.')
    done = set(Review.objects.filter(booking=b, author=request.user).values_list('target_type', flat=True))
    errors = None
    targets = []
    if 'provider' not in done:
        targets.append(('provider', b.provider.profile.display_name, PROVIDER_CRITERIA))
    if b.venue_id and 'venue' not in done:
        targets.append(('venue', b.venue.name, VENUE_CRITERIA))
    if request.method == 'POST':
        created = False
        for ttype, _name, crit in targets:
            if f'{ttype}-go' not in request.POST:
                continue
            vals = {}
            for k in crit:
                v = request.POST.get(f'{ttype}-{k}', '')
                if not (v.isdigit() and 1 <= int(v) <= 5):
                    errors = 'Avalie todos os critérios (1 a 5).'
                vals[k] = int(v) if v.isdigit() else 0
            if errors:
                break
            comment = request.POST.get(f'{ttype}-comment', '').strip()[:500]
            stars = round(sum(vals.values()) / len(vals), 2)
            moderate = bool(comment) and (guard.has_personal_data(comment) or guard.is_abusive(comment))
            rv = Review.objects.create(booking=b, author=request.user, target_type=ttype, provider=b.provider.profile if ttype == 'provider' else None,
                                       venue=b.venue if ttype == 'venue' else None, criteria=vals, stars=stars, comment=comment,
                                       status='pending' if moderate else 'published')
            ratings.recompute(rv)
            created = True
        if created and not errors:
            messages.success(request, 'Obrigado pela sua avaliação.')
            return redirect('booking_list')
    return render(request, 'chat/review.html', {'b': b, 'targets': targets, 'errors': errors, 'done': done})


def _owns_target(request, rv: Review) -> bool:
    if rv.target_type == 'provider':
        return rv.provider.user_id == request.user.pk
    return rv.venue.owner_id == request.user.pk


@adult_required
@require_POST
def review_reply(request, pk):
    rv = get_object_or_404(Review.objects.select_related('provider', 'venue'), pk=pk)
    if not _owns_target(request, rv):
        return HttpResponseForbidden()
    rv.reply = request.POST.get('reply', '').strip()[:500]
    rv.save(update_fields=['reply'])
    messages.success(request, 'Resposta publicada.')
    return redirect(request.META.get('HTTP_REFERER') or 'account')


@adult_required
@require_POST
def review_contest(request, pk):
    rv = get_object_or_404(Review.objects.select_related('provider', 'venue'), pk=pk)
    if not _owns_target(request, rv):
        return HttpResponseForbidden()
    rv.contest_reason = request.POST.get('contest_reason', '').strip()[:500]
    rv.save(update_fields=['contest_reason'])
    messages.success(request, 'Contestação enviada à moderação.')
    return redirect(request.META.get('HTTP_REFERER') or 'account')
