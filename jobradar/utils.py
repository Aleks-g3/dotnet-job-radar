"""Pomocnicze funkcje tekstowe, daty i adresy e-mail."""
from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from html import unescape
from urllib.parse import urlparse

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_BOARD_DOMAINS = {
    "justjoin.it",
    "nofluffjobs.com",
    "bulldogjob.pl",
    "bulldogjob.com",
    "pracuj.pl",
    "linkedin.com",
    "example.com",
    "sentry.io",
    "schema.org",
}
_EMAIL_BLOCKLIST_LOCALPART = {"noreply", "no-reply", "donotreply", "do-not-reply", "privacy"}
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_PL_TRANSLATION = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")

_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_HREF_RE = re.compile(r"""href=["']([^"']+)["']""", re.IGNORECASE)
_ATS_HOSTS = (
    "jobs.lever.co",
    "lever.co",
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "greenhouse.io",
    "jobs.smartrecruiters.com",
    "smartrecruiters.com",
    "apply.workable.com",
    "workable.com",
    "teamtailor.com",
    "recruitee.com",
    "recruitify.ai",
    "myworkdayjobs.com",
    "workday.com",
    "breezy.hr",
    "personio.com",
    "personio.de",
    "join.com",
    "traffit.com",
    "erecruiter.pl",
    "hrmaster.pl",
    "applytojob.com",
)


def is_board_email(email: str) -> bool:
    """True dla adresów portali/agregatorów — nie wysyłamy tam aplikacji."""
    _, _, domain = (email or "").lower().partition("@")
    return domain in _BOARD_DOMAINS


def _host_matches(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == domain or host.endswith(f".{domain}") for domain in domains)


def html_links(html: str) -> list[str]:
    """Linki z surowego HTML (href + gołe URL-e) — zanim usuniemy tagi."""
    links: list[str] = []
    for match in _HREF_RE.finditer(html or ""):
        value = unescape(match.group(1).strip())
        if value.startswith(("http://", "https://")):
            links.append(value)
    links.extend(_URL_RE.findall(html or ""))
    return list(dict.fromkeys(link.rstrip(".,;:)]}") for link in links))


def find_apply_url(
    text: str,
    extra_urls: list[str] | None = None,
    explicit_urls: list[str] | None = None,
) -> str | None:
    """Szuka bezpośredniego linku ATS w opisie oferty (Lever, Greenhouse, Teamtailor…)."""
    candidates: list[tuple[int, str]] = []
    extras = {url.rstrip(".,;:)]}") for url in (extra_urls or [])}
    explicit = {url.rstrip(".,;:)]}") for url in (explicit_urls or [])}
    for url in list(extras | explicit) + _URL_RE.findall(text or ""):
        cleaned = url.rstrip(".,;:)]}")
        try:
            parsed = urlparse(cleaned)
        except ValueError:
            continue
        host = (parsed.hostname or "").lower()
        if not host or parsed.scheme not in {"http", "https"}:
            continue
        if _host_matches(host, tuple(_BOARD_DOMAINS)):
            continue
        path = (parsed.path or "").lower()
        if cleaned in explicit:
            score = 3
        elif _host_matches(host, _ATS_HOSTS):
            score = 2
        elif cleaned in extras and any(word in path for word in ("career", "job", "apply", "rekrut", "praca")):
            score = 1
        else:
            score = 0
        if score:
            candidates.append((score, cleaned))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def strip_html(value: str) -> str:
    """Zamienia fragment HTML na czysty tekst (bez zewnętrznych zależności)."""
    if not value:
        return ""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", value)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|li|div|h[1-6])>", "\n", text)
    text = _TAG_RE.sub(" ", text)
    text = unescape(text).replace("\u00a0", " ")
    lines = [collapse_ws(line) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def collapse_ws(value: str) -> str:
    return _WS_RE.sub(" ", value or "").strip()


def find_emails(text: str) -> list[str]:
    """Zwraca unikalne, sensowne adresy e-mail znalezione w treści oferty."""
    if not text:
        return []
    found: list[str] = []
    for raw in _EMAIL_RE.findall(text):
        email = raw.strip(".,;:()<>[]").lower()
        local, _, domain = email.partition("@")
        if not domain or domain in _BOARD_DOMAINS:
            continue
        if local in _EMAIL_BLOCKLIST_LOCALPART or local.startswith("noreply"):
            continue
        if email not in found:
            found.append(email)
    return found


_ROLE_MAILBOX_TOKENS = (
    "hr",
    "job",
    "career",
    "kariera",
    "rekrutac",
    "recruit",
    "praca",
    "apply",
    "cv",
    "hello",
    "kontakt",
    "contact",
    "it.",
)
_APPLY_CONTEXT = ("aplik", "cv", "rekrutac", "apply", "send", "kandyd", "zgłos", "zglos")


def choose_contact_email(emails: list[str], text: str = "", *, allow_personal: bool = False) -> str | None:
    """Wybiera adres do aplikacji; adresy osobiste/RODO tylko po świadomej zgodzie."""
    if not emails:
        return None
    low = (text or "").lower()

    def score(email: str) -> int:
        local = email.partition("@")[0]
        value = 2 if any(token in local for token in _ROLE_MAILBOX_TOKENS) else 0
        position = low.find(email)
        if position >= 0:
            window = low[max(0, position - 180) : position + 180]
            if any(token in window for token in _APPLY_CONTEXT):
                value += 3
        return value

    best = max(emails, key=score)
    if score(best) >= 2 or allow_personal:
        return best
    return None


def slugify(value: str, max_length: int = 60) -> str:
    value = (value or "").translate(_PL_TRANSLATION)
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return value[:max_length].rstrip("-") or "oferta"


def fold_pl(value: str) -> str:
    """Składa polskie znaki do ASCII — do wyszukiwania bez diakrytyków."""
    text = (value or "").translate(_PL_TRANSLATION)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text.lower()).strip()


def parse_datetime(value: object) -> datetime | None:
    """Parsuje ISO-8601, znacznik ms (NFJ) lub datę YYYY-MM-DD."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=UTC)
    text = str(value).strip()
    if text.isdigit():
        return parse_datetime(int(text))
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.strptime(text[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def format_date(value: datetime | None) -> str:
    if not value:
        return "—"
    return value.astimezone(UTC).strftime("%Y-%m-%d")


def relative_days(value: datetime | None, now: datetime | None = None) -> int | None:
    if not value:
        return None
    now = now or datetime.now(UTC)
    published = value if value.tzinfo else value.replace(tzinfo=UTC)
    return max(0, (now - published).days)


def truncate(value: str, limit: int, suffix: str = "…") -> str:
    value = value or ""
    if len(value) <= limit:
        return value
    return value[: max(0, limit - len(suffix))].rstrip() + suffix


def safe_filename(value: str, max_length: int = 80) -> str:
    name = slugify(value, max_length)
    return name or "plik"
