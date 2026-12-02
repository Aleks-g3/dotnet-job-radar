"""Digesty: Telegram i e-mail (opcjonalne powiadomienia o nowych ofertach)."""
from __future__ import annotations

import html

import requests

from .config import AppContext
from .db import OfferRecord
from .emailer import EmailConfig, EmailError, build_message, send_message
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


def build_email_digest(records: list[OfferRecord], *, limit: int = 10) -> tuple[str, str]:
    subject = f"Radar .NET: {len(records)} nowych ofert"
    lines = [f"Nowe trafione oferty: {len(records)}", ""]
    for index, record in enumerate(records[:limit], 1):
        offer = record.offer
        salary = offer.salary.describe() if offer.salary else "brak widełek"
        lines += [
            f"{index}. [{record.score}/100] {offer.title} @ {offer.company}",
            f"   {offer.location_label} | {salary} | {offer.source}",
            f"   {offer.url}",
            "",
        ]
    if len(records) > limit:
        lines.append(f"… i {len(records) - limit} więcej w raporcie HTML.")
    lines += ["", "Otwórz lokalnie: data/reports/latest.html"]
    return subject, "\n".join(lines)


def send_email_digest(ctx: AppContext, records: list[OfferRecord]) -> bool:
    """Wysyła podsumowanie nowych ofert na Twój adres (SMTP z .env)."""
    if not records:
        return False
    cfg = EmailConfig.from_env(ctx.env, ctx.profile)
    if not cfg.enabled or not ctx.profile.get("email"):
        return False
    subject, body = build_email_digest(records)
    try:
        message = build_message(cfg, recipient=str(ctx.profile["email"]), subject=subject, body=body)
        send_message(cfg, message)
    except EmailError as exc:
        print(f"[e-mail] nie udało się wysłać digestu: {exc}")
        return False
    return True
