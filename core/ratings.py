"""Ranking: média bayesiana com decaimento por recência. Perfis novos partem da média global (não são penalizados em excesso)."""
from django.db.models import Avg
from django.utils import timezone

PRIOR_WEIGHT = 3
HALF_LIFE_DAYS = 180


def global_mean(target_type: str) -> float:
    from .models import Review
    m = Review.objects.filter(target_type=target_type, status='published').aggregate(a=Avg('stars'))['a']
    return float(m) if m else 4.0


def recompute(review_or_target) -> None:
    """Aceita uma Review ou um ProviderProfile/Venue."""
    from .models import ProviderProfile, Review
    if isinstance(review_or_target, Review):
        obj, ttype = (review_or_target.provider, 'provider') if review_or_target.target_type == 'provider' else (review_or_target.venue, 'venue')
    else:
        obj, ttype = review_or_target, ('provider' if isinstance(review_or_target, ProviderProfile) else 'venue')
    qs = Review.objects.filter(target_type=ttype, status='published', **({'provider': obj} if ttype == 'provider' else {'venue': obj}))
    reviews = list(qs)
    count = len(reviews)
    avg = round(sum(r.stars for r in reviews) / count, 2) if count else 0
    sw = swS = 0.0
    now = timezone.now()
    for r in reviews:
        w = 0.5 ** ((now - r.created_at).days / HALF_LIFE_DAYS)
        sw += w
        swS += w * r.stars
    score = (swS + PRIOR_WEIGHT * global_mean(ttype)) / (sw + PRIOR_WEIGHT)
    obj.rating_avg, obj.rating_count, obj.rank_score = avg, count, round(score, 4)
    obj.save(update_fields=['rating_avg', 'rating_count', 'rank_score'])
