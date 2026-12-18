import hashlib
import json

from django.db import transaction
from django.utils import timezone


def _payload(admin_id, action, subject_type, subject_id, meta, ts, prev):
    return json.dumps([admin_id, action, subject_type, subject_id, meta, ts, prev], sort_keys=True, ensure_ascii=False, default=str)


def log(admin, action, subject_type=None, subject_id=None, meta=None):
    """Regista uma ação encadeando o hash ao registo anterior (deteção de adulteração)."""
    from .models import AuditLog
    meta = meta or {}
    admin_id = getattr(admin, 'pk', admin)
    with transaction.atomic():
        prev = AuditLog.objects.order_by('-id').values_list('hash', flat=True).first()
        ts = timezone.now().replace(microsecond=0)
        h = hashlib.sha256(_payload(admin_id, action, subject_type, subject_id, meta, ts.isoformat(), prev).encode()).hexdigest()
        return AuditLog.objects.create(admin_id=admin_id, action=action, subject_type=subject_type or '', subject_id=subject_id,
                                       meta=meta, prev_hash=prev or '', hash=h, created_at=ts)


def verify_chain():
    """Devolve o id do primeiro registo inconsistente ou None."""
    from .models import AuditLog
    prev = None
    for r in AuditLog.objects.order_by('id').iterator():
        if (r.prev_hash or None) != prev:
            return r.id
        expect = hashlib.sha256(_payload(r.admin_id, r.action, r.subject_type or None, r.subject_id, r.meta, r.created_at.isoformat(), prev).encode()).hexdigest()
        if expect != r.hash:
            return r.id
        prev = r.hash
    return None
