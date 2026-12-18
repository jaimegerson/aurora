"""Ficheiros privados: fotos fora de qualquer pasta pública; documentos cifrados em repouso (Fernet/AES)."""
import base64
import hashlib
import io
import secrets
from pathlib import Path

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from PIL import Image, ImageOps


def get_private_storage():
    return FileSystemStorage(location=str(settings.PRIVATE_ROOT))


def _fernet() -> Fernet:
    key = settings.FILE_ENCRYPTION_KEY
    if key:
        return Fernet(key.encode())
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(('files:' + settings.SECRET_KEY).encode()).digest()))


def put_encrypted(uploaded, subdir: str) -> str:
    data = uploaded.read()
    mime = getattr(uploaded, 'content_type', None) or 'application/octet-stream'
    token = _fernet().encrypt(mime.encode() + b'\n' + data)
    rel = f'{subdir.strip("/")}/{secrets.token_hex(16)}.enc'
    get_private_storage().save(rel, ContentFile(token))
    return rel


def read_encrypted(rel: str) -> tuple[bytes, str]:
    raw = _fernet().decrypt(get_private_storage().open(rel).read())
    mime, _, data = raw.partition(b'\n')
    return data, mime.decode()


def delete(rel) -> None:
    name = getattr(rel, 'name', rel)
    if name:
        try:
            get_private_storage().delete(name)
        except OSError:
            pass


def clean_photo(uploaded, max_side: int = 1600) -> ContentFile:
    """Valida a imagem, corrige a rotação, remove metadados EXIF (incl. GPS) e reduz o tamanho (poupança de dados)."""
    img = Image.open(uploaded)
    img.load()
    img = ImageOps.exif_transpose(img).convert('RGB')
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=82, optimize=True)  # re-codificar descarta EXIF
    return ContentFile(buf.getvalue(), name=secrets.token_hex(12) + '.jpg')
