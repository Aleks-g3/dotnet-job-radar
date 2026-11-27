"""Składanie i wysyłka aplikacji e-mail przez SMTP."""
from __future__ import annotations

import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr
from pathlib import Path

from .utils import is_board_email

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
_BLOCKED_SUFFIXES = {".exe", ".bat", ".cmd", ".ps1", ".js", ".vbs", ".scr", ".msi", ".jar"}


class EmailError(RuntimeError):
    pass


@dataclass(slots=True)
class EmailConfig:
    host: str
    port: int
    user: str
    password: str
    sender: str
    sender_name: str = ""
    security: str = "starttls"

    @classmethod
    def from_env(cls, env: dict[str, str], profile: dict) -> EmailConfig:
        return cls(
            host=env.get("SMTP_HOST", "").strip(),
            port=int(env.get("SMTP_PORT", "587") or 587),
            user=env.get("SMTP_USER", "").strip(),
            password=env.get("SMTP_PASSWORD", ""),
            sender=(env.get("SMTP_FROM") or profile.get("email") or "").strip(),
            sender_name=str(profile.get("name") or "").strip(),
            security=(env.get("SMTP_SECURITY") or "starttls").strip().lower(),
        )

    @property
    def enabled(self) -> bool:
        return bool(self.host and self.sender)


def _header(value: str) -> str:
    """Usuwa CR/LF — nagłówki nie mogą być wstrzykiwane z treści oferty."""
    return re.sub(r"[\r\n]+", " ", value or "").strip()


def validate_recipient(email: str) -> str:
    candidate = (email or "").strip()
    _, address = parseaddr(candidate)
    if not address or "@" not in address or " " in address:
        raise EmailError(f"Niepoprawny adres odbiorcy: {candidate!r}")
    if is_board_email(address):
        raise EmailError(f"Adres {address} należy do portalu — aplikację wyślij przez jego formularz.")
    return address


def build_message(
    cfg: EmailConfig,
    *,
    recipient: str,
    subject: str,
    body: str,
    attachments: list[Path] | None = None,
) -> EmailMessage:
    to = validate_recipient(recipient)
    message = EmailMessage()
    message["From"] = formataddr((_header(cfg.sender_name), _header(cfg.sender)))
    message["To"] = to
    message["Subject"] = _header(subject)
    message["Message-ID"] = make_msgid(domain=cfg.sender.partition("@")[2] or None)
    message["Content-Language"] = "pl"
    message.set_content(body)

    for path in attachments or []:
        path = Path(path)
        if not path.exists():
            raise EmailError(f"Brak załącznika: {path}")
        if path.suffix.lower() in _BLOCKED_SUFFIXES:
            raise EmailError(f"Nie załączam plików wykonywalnych: {path.name}")
        data = path.read_bytes()
        if len(data) > MAX_ATTACHMENT_BYTES:
            raise EmailError(f"Załącznik {path.name} jest za duży (>10 MB)")
        subtype = "pdf" if path.suffix.lower() == ".pdf" else "octet-stream"
        message.add_attachment(
            data,
            maintype="application",
            subtype=subtype,
            filename=path.name,
        )
    return message


def send_message(cfg: EmailConfig, message: EmailMessage) -> str:
    if not cfg.enabled:
        raise EmailError("Brak konfiguracji SMTP (SMTP_HOST / SMTP_FROM).")
    context = ssl.create_default_context()
    try:
        if cfg.security == "ssl" or cfg.port == 465:
            with smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=30, context=context) as smtp:
                if cfg.user:
                    smtp.login(cfg.user, cfg.password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(cfg.host, cfg.port, timeout=30) as smtp:
                smtp.ehlo()
                if cfg.security != "none":
                    smtp.starttls(context=context)
                    smtp.ehlo()
                if cfg.user:
                    smtp.login(cfg.user, cfg.password)
                smtp.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        raise EmailError(
            "Autoryzacja SMTP odrzucona. Dla Gmaila użyj 16-znakowego hasła aplikacji "
            "(bez spacji) i upewnij się, że konto ma włączone uwierzytelnianie dwuetapowe."
        ) from exc
    except smtplib.SMTPServerDisconnected as exc:
        raise EmailError(
            "Serwer SMTP przerwał połączenie podczas logowania. Sprawdź hasło aplikacji "
            "(Gmail: 16 znaków), 2FA oraz dostęp sieci/firewalla."
        ) from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailError(f"SMTP: {exc}") from exc
    return str(message["Message-ID"] or "")
