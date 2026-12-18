from core import files
from core.models import Media, ProviderPrivate, Venue


def erase_user(u):
    """Apaga a conta, perfil, fotos e documentos cifrados. Denúncias são preservadas; o registo de auditoria nunca é apagado."""
    for m in Media.objects.filter(user=u):
        files.delete(m.image)
    pp = ProviderPrivate.objects.filter(user=u).first()
    if pp:
        files.delete(pp.doc_path)
        files.delete(pp.selfie_path)
    for v in Venue.objects.filter(owner=u):
        files.delete(v.business_doc_path)
    u.delete()
