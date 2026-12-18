import math
import re

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Case, IntegerField, Prefetch, Q, When
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from billing import services as billing
from billing.models import UsageEvent

from . import ratings
from .constants import LANGS, PROVIDER_CRITERIA, VENUE_CRITERIA
from .decorators import adult_required, throttle
from .models import Amenity, City, Conversation, Favorite, Media, ProviderProfile, Review, Service, Venue, Zone


def _approved():
    return Prefetch('media', queryset=Media.objects.filter(moderation_state='approved'), to_attr='approved_photos')


def _provider_qs(user):
    blocked = user.blocked_ids()
    return ProviderProfile.objects.listed().exclude(user_id__in=blocked).select_related('zone', 'city').prefetch_related(_approved())


def _highlight_order():
    return Case(When(highlighted_until__gt=timezone.now(), then=0), default=1, output_field=IntegerField())


@adult_required
def feed(request):
    u = request.user
    if u.is_provider:
        return redirect('provider_edit')
    if u.is_venue_owner:
        return redirect('venue_edit')
    ctx = {
        'top': list(_provider_qs(u).filter(rating_count__gt=0).order_by('-rank_score')[:8]),
        'newest': list(_provider_qs(u).order_by('-activated_at', '-id')[:8]),
        'venues': list(Venue.objects.listed().select_related('zone', 'city').prefetch_related(_approved()).order_by('-rank_score')[:6]),
        'favs': u.favorite_keys(),
    }
    return render(request, 'pages/feed.html', ctx)


def distance_km(lat1, lng1, lat2, lng2):
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def weekday_now():
    """0 = domingo."""
    return (timezone.localtime().weekday() + 1) % 7


@adult_required
@throttle('browse', 90)
def explore(request):
    u, g = request.user, request.GET
    tab = 'venues' if g.get('tab') == 'venues' else 'providers'
    advanced_keys = ['min_rating', 'verified', 'language', 'price_min', 'price_max', 'amenities', 'near', 'service']
    uses_advanced = any(g.get(k) for k in advanced_keys)
    adv_blocked = False
    if uses_advanced:
        if not billing.can(u, 'filters.advanced'):
            adv_blocked = True
        elif not UsageEvent.objects.filter(user=u, feature='filters.advanced', created_at__date=timezone.localdate()).exists():
            billing.consume(u, 'filters.advanced')
    adv = not adv_blocked

    def num(key, cast=float):
        try:
            return cast(g.get(key))
        except (TypeError, ValueError):
            return None

    if tab == 'providers':
        qs = _provider_qs(u)
        if g.get('city', '').isdigit(): qs = qs.filter(city_id=g['city'])
        if g.get('zone', '').isdigit(): qs = qs.filter(zone_id=g['zone'])
        now = timezone.localtime()
        if g.get('availability') == 'now':
            qs = qs.filter(availability_status='available', availabilities__weekday=weekday_now(),
                           availabilities__start__lte=now.time(), availabilities__end__gte=now.time())
        elif g.get('availability') == 'today':
            qs = qs.filter(availabilities__weekday=weekday_now())
        if adv:
            if (r := num('min_rating')): qs = qs.filter(rating_count__gt=0, rating_avg__gte=r)
            if g.get('verified'): qs = qs.filter(verified=True)
            if g.get('language') in LANGS: qs = qs.filter(languages__contains=g['language'])
            if g.get('service', '').isdigit(): qs = qs.filter(services__id=g['service'])
        qs = qs.distinct().annotate(_hl=_highlight_order()).order_by('_hl', '-rank_score', '-id')
        page = Paginator(qs, 12).get_page(g.get('page'))
    else:
        qs = Venue.objects.listed().select_related('zone', 'city').prefetch_related(_approved())
        if g.get('city', '').isdigit(): qs = qs.filter(city_id=g['city'])
        if g.get('zone', '').isdigit(): qs = qs.filter(zone_id=g['zone'])
        if adv:
            if (v := num('price_min', int)) is not None: qs = qs.filter(price_mzn__gte=v)
            if (v := num('price_max', int)) is not None: qs = qs.filter(price_mzn__lte=v)
            if (r := num('min_rating')): qs = qs.filter(rating_count__gt=0, rating_avg__gte=r)
            if g.get('verified'): qs = qs.filter(verified=True)
            for a in g.getlist('amenities'):
                if a.isdigit(): qs = qs.filter(amenities__id=a)
        qs = qs.distinct().annotate(_hl=_highlight_order()).order_by('_hl', '-rank_score', '-id')
        m = re.fullmatch(r'(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)', g.get('near', '')) if adv else None
        if m:  # distância (haversine); com PostGIS isto passa a ser feito na base de dados
            lat, lng, km = float(m[1]), float(m[2]), max(1, num('km') or 10)
            items = []
            for v in qs:
                if v.lat is not None and v.lng is not None and (d := distance_km(lat, lng, v.lat, v.lng)) <= km:
                    v.distance = d
                    items.append(v)
            items.sort(key=lambda x: x.distance)
            page = Paginator(items, 12).get_page(g.get('page'))
        else:
            page = Paginator(qs, 12).get_page(g.get('page'))

    q = g.copy()
    q.pop('page', None)
    return render(request, 'pages/explore.html', {
        'tab': tab, 'page': page, 'favs': u.favorite_keys(), 'adv_blocked': adv_blocked, 'querystring': q.urlencode(),
        'cities': City.objects.filter(active=True), 'zones': Zone.objects.filter(active=True), 'services': Service.objects.filter(active=True),
        'amenities': Amenity.objects.filter(active=True), 'langs': LANGS, 'g': g, 'sel_amenities': g.getlist('amenities'),
        'adv_open': any(g.get(k) for k in advanced_keys),
    })


def _criteria_avgs(reviews, labels):
    out = []
    for key, label in labels.items():
        vals = [r.criteria.get(key) for r in reviews if r.criteria.get(key)]
        if vals:
            out.append((label, round(sum(vals) / len(vals), 1)))
    return out


@adult_required
def provider_detail(request, pk):
    u = request.user
    p = get_object_or_404(ProviderProfile.objects.select_related('zone', 'city', 'user').prefetch_related('availabilities', 'services', _approved()), pk=pk)
    own = p.user_id == u.pk
    if not own and not ProviderProfile.objects.listed().filter(pk=pk).exists():
        raise Http404()
    if not own and p.user_id in u.blocked_ids():
        raise Http404()
    reviews = list(Review.objects.filter(provider=p, status='published').select_related('author')[:20])
    conv = Conversation.objects.filter(client=u, provider_id=p.user_id).first() if u.is_client else None
    return render(request, 'providers/detail.html', {
        'p': p, 'own': own, 'reviews': reviews, 'criteria': _criteria_avgs(reviews, PROVIDER_CRITERIA), 'conversation': conv,
        'is_fav': f'provider:{p.pk}' in u.favorite_keys(),
        'can_contact': u.is_client and (p.who_can_contact == 'all' or u.verified_client),
        'avail': sorted(p.availabilities.all(), key=lambda a: (a.weekday + 6) % 7),
    })


@adult_required
def venue_detail(request, pk):
    u = request.user
    v = get_object_or_404(Venue.objects.select_related('zone', 'city').prefetch_related('amenities', _approved()), pk=pk)
    if v.owner_id != u.pk and not Venue.objects.listed().filter(pk=pk).exists():
        raise Http404()
    reviews = list(Review.objects.filter(venue=v, status='published').select_related('author')[:20])
    return render(request, 'venues/detail.html', {'v': v, 'reviews': reviews, 'criteria': _criteria_avgs(reviews, VENUE_CRITERIA), 'is_fav': f'venue:{v.pk}' in u.favorite_keys()})


@adult_required
@require_POST
def favorite_toggle(request):
    t, i = request.POST.get('type'), request.POST.get('id', '')
    if t not in ('provider', 'venue') or not i.isdigit():
        raise Http404()
    ok = ProviderProfile.objects.listed().filter(pk=i).exists() if t == 'provider' else Venue.objects.listed().filter(pk=i).exists()
    if not ok:
        raise Http404()
    obj, created = Favorite.objects.get_or_create(user=request.user, target_type=t, target_id=int(i))
    if not created:
        obj.delete()
    return redirect(request.META.get('HTTP_REFERER') or 'feed')


@adult_required
def favorites(request):
    u = request.user
    favs = Favorite.objects.filter(user=u)
    pids = [f.target_id for f in favs if f.target_type == 'provider']
    vids = [f.target_id for f in favs if f.target_type == 'venue']
    return render(request, 'account/favorites.html', {
        'providers': ProviderProfile.objects.listed().filter(pk__in=pids).select_related('zone').prefetch_related(_approved()),
        'venues': Venue.objects.listed().filter(pk__in=vids).select_related('zone').prefetch_related(_approved()), 'favs': u.favorite_keys()})
