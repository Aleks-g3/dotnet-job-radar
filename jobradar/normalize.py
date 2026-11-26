"""Normalizacja nazw miast, formy pracy i poziomu stanowiska."""
from __future__ import annotations

import re
import unicodedata

from .models import Workplace

_CITY_ALIASES: dict[str, str] = {
    "gdansk": "gdansk",
    "gdanskie": "gdansk",
    "sopot": "sopot",
    "gdynia": "gdynia",
    "trojmiasto": "tricity",
    "tricity": "tricity",
    "trojmiasto gdansk sopot gdynia": "tricity",
    "warszawa": "warszawa",
    "warsaw": "warszawa",
    "krakow": "krakow",
    "cracow": "krakow",
    "wroclaw": "wroclaw",
    "poznan": "poznan",
    "lodz": "lodz",
    "katowice": "katowice",
    "lublin": "lublin",
    "rzeszow": "rzeszow",
    "szczecin": "szczecin",
    "bydgoszcz": "bydgoszcz",
    "torun": "torun",
    "bialystok": "bialystok",
    "remote": "remote",
    "zdalnie": "remote",
    "zdalna": "remote",
    "fully remote": "remote",
    "poland": "poland",
    "polska": "poland",
}

_SENIORITY_MAP = {
    "intern": "intern",
    "internship": "intern",
    "praktykant": "intern",
    "praktykantka": "intern",
    "trainee": "intern",
    "junior": "junior",
    "młodszy": "junior",
    "mlodszy": "junior",
    "mid": "mid",
    "regular": "mid",
    "średni": "mid",
    "sredni": "mid",
    "senior": "senior",
    "starszy": "senior",
    "lead": "lead",
    "principal": "lead",
    "staff": "lead",
    "architect": "lead",
    "manager": "manager",
    "kierownik": "manager",
}


def ascii_fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def normalize_city(value: str) -> str:
    key = re.sub(r"[^a-z0-9 ]+", " ", ascii_fold(value)).strip()
    key = re.sub(r"\s+", " ", key)
    return _CITY_ALIASES.get(key, key)


def normalize_workplace(value: str | None) -> Workplace:
    text = ascii_fold(value or "").strip()
    if text in {"remote", "zdalna", "zdalnie", "fully remote", "full remote"}:
        return Workplace.REMOTE
    if text in {"hybrid", "hybrydowa", "hybrydowo", "hybrydowy"}:
        return Workplace.HYBRID
    if text in {"office", "stacjonarna", "stacjonarnie", "onsite", "on-site"}:
        return Workplace.OFFICE
    return Workplace.UNKNOWN


def detect_workplace_from_text(text: str) -> Workplace:
    """Awaryjne wykrywanie formy pracy z treści ogłoszenia."""
    low = (text or "").lower()
    if re.search(r"(fully remote|100% remote|praca w pełni zdalna|w pełni zdaln)", low):
        return Workplace.REMOTE
    if re.search(r"(praca zdalna|zdalnie|remote work|remote position|work from home)", low):
        return Workplace.REMOTE
    if re.search(r"(hybryd|hybrid|częściowo zdaln|czesciowo zdaln)", low):
        return Workplace.HYBRID
    if re.search(r"(praca stacjonarna|stacjonarnie|on-?site|in-?office|z pracy w biurze)", low):
        return Workplace.OFFICE
    return Workplace.UNKNOWN


def normalize_seniority(value: str) -> str:
    low = ascii_fold(value or "")
    for token, canonical in _SENIORITY_MAP.items():
        token_fold = ascii_fold(token)
        if re.search(rf"(?<![a-z]){re.escape(token_fold)}(?![a-z])", low):
            return canonical
    return ""


def city_in(value: str, allowed: list[str]) -> bool:
    return normalize_city(value) in {normalize_city(item) for item in allowed}


def any_city_in(cities: list[str], allowed: list[str]) -> bool:
    allowed_keys = {normalize_city(item) for item in allowed}
    return bool(allowed_keys & {normalize_city(city) for city in cities if city})


def is_tricity(cities: list[str]) -> bool:
    keys = {normalize_city(city) for city in cities if city}
    return "tricity" in keys or {"gdansk", "sopot", "gdynia"} <= keys
