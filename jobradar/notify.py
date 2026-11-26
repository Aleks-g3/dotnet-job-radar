"""Opcjonalny digest na Telegramie (włączany zmiennymi TELEGRAM_*)."""
from __future__ import annotations

import html

import requests

from .db import OfferRecord
from .utils import truncate

_API = "https://api.telegram.org/bot{token}/sendMessage"
_MAX_LEN = 4000


def enabled(env: dict[str, str]) -> bool:
    return bool(env.get("TELEGRAM_BOT_TOKEN") and env.get("TELEGRAM_CHAT_ID"))


def build_digest(records: list[OfferRecord], *, limit: int = 8) -> str:
    lines = [f"<b>Nowe oferty .NET ({len(records)})</b>"]
    for record in records[:limit]:
        offer = record.offer
        salary = f" — {html.escape(offer.salary.describe())}" if offer.salary else ""
        lines.append(
            f'\n• <a href="{html.escape(offer.url)}">{html.escape(offer.title)}</a>'
            f" — {html.escape(offer.company)}{salary}"
            f"\n  <i>{html.escape(offer.location_label)} · {record.score}/100 · {html.escape(offer.source)}</i>"
        )
    if len(records) > limit:
        lines.append(f"\n… i {len(records) - limit} więcej w raporcie HTML")
    return "\n".join(lines)


def send_digest(env: dict[str, str], records: list[OfferRecord]) -> bool:
    if not enabled(env) or not records:
        return False
    token = env["TELEGRAM_BOT_TOKEN"]
    chat_id = str(env["TELEGRAM_CHAT_ID"])
    text = build_digest(records)
    if len(text) > _MAX_LEN:
        text = truncate(text, _MAX_LEN)
    try:
        response = requests.post(
            _API.format(token=token),
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
            timeout=20,
        )
        response.raise_for_status()
    except requests.RequestException:
        # Nie logujemy wyjątku: URL zawiera token bota.
        print("[telegram] nie udało się wysłać wiadomości (błąd sieci lub HTTP).")
        return False
    return True
