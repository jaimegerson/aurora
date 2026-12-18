"""Deteção básica de linguagem abusiva e de conteúdo sobre menores. Complementa (não substitui) a moderação humana."""
import re

from .constants import ABUSIVE_TERMS, MINOR_AGE_REGEX, MINOR_TERMS


def mentions_minor(text: str) -> bool:
    t = text.lower()
    return any(term in t for term in MINOR_TERMS) or bool(re.search(MINOR_AGE_REGEX, t))


def is_abusive(text: str) -> bool:
    t = text.lower()
    return any(term in t for term in ABUSIVE_TERMS)


def has_personal_data(text: str) -> bool:
    return bool(re.search(r'(\+?\d[\d\s\-]{7,}\d)|([\w.\-]+@[\w\-]+\.\w+)', text))
