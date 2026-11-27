"""Etykiety statusów i form pracy — jedno źródło dla CLI i raportu."""
from __future__ import annotations

STATUS_LABELS = {
    "new": "nowa",
    "accepted": "trafiona",
    "rejected": "odrzucona",
    "prepared": "przygotowana",
    "approved": "zatwierdzona",
    "sent": "wysłana",
    "manual": "ręcznie",
    "failed": "błąd",
    "expired": "wygasła",
}

WORKPLACE_LABELS = {
    "remote": "zdalna",
    "hybrid": "hybrydowa",
    "office": "stacjonarna",
    "unknown": "nieoznaczona",
}

CHANNEL_LABELS = {
    "email": "e-mail",
    "manual": "ręcznie",
    "form": "formularz",
    "external": "zewnętrzny",
    "portal": "portal",
}


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def workplace_label(value: str) -> str:
    return WORKPLACE_LABELS.get(value, value)


def channel_label(value: str) -> str:
    return CHANNEL_LABELS.get(value, value)
