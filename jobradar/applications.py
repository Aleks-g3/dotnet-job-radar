"""Paczki aplikacyjne, zatwierdzanie i wysyłka zgłoszeń."""
from __future__ import annotations

import hashlib
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .config import AppContext, user_agent
from .db import OfferRecord, RadarDB
from .emailer import (
    EmailConfig,
    EmailError,
    build_message,
    send_message,
    validate_recipient,
)
from .http import PoliteClient
from .letters import LetterResult, build_letter, build_subject
from .models import Offer
from .sources import SOURCES
from .utils import choose_contact_email, find_apply_url, find_emails, safe_filename, truncate


@dataclass(slots=True)
class PrepareResult:
    offer_id: str
    package_dir: Path
    channel: str
    letter: LetterResult
    warnings: list[str] = field(default_factory=list)


class PackageBuilder:
    """Buduje katalog aplikacji: CV, list, opis oferty i instrukcję wysyłki."""

    def __init__(self, outbox: Path) -> None:
        self.outbox = outbox

    def build(
        self,
        record: OfferRecord,
        *,
        letter: str,
        subject: str,
        cv_path: Path,
        channel: str,
        recipient: str | None,
        eml: bytes | None = None,
    ) -> Path:
        offer = record.offer
        day = datetime.now().strftime("%Y-%m-%d")
        digest = hashlib.sha1(offer.key.encode("utf-8")).hexdigest()[:6]
        folder = self.outbox / day / f"{safe_filename(offer.company)[:24]}-{safe_filename(offer.title)[:36]}-{digest}"
        folder.mkdir(parents=True, exist_ok=True)

        (folder / "list-motywacyjny.txt").write_text(letter, encoding="utf-8")
        cv_target = folder / f"cv-{safe_filename(cv_path.stem)}{cv_path.suffix.lower() or '.pdf'}"
        shutil.copy2(cv_path, cv_target)
        if eml:
            (folder / "aplikacja.eml").write_bytes(eml)

        offer_md = "\n".join(
            [
                f"# {offer.title}",
                "",
                f"- **Firma:** {offer.company}",
                f"- **Źródło:** {offer.source}",
                f"- **Lokalizacja:** {offer.location_label}",
                f"- **Widełki:** {offer.salary.describe() if offer.salary else 'nie podano'}",
                f"- **Opublikowano:** {offer.published_at.date().isoformat() if offer.published_at else 'nie podano'}",
                f"- **Link:** {offer.url}",
                f"- **Aplikuj przez:** {offer.apply_url or offer.url}",
                "",
                "## Opis oferty",
                "",
                truncate(offer.description or "Brak opisu.", 8000),
            ]
        )
        (folder / "oferta.md").write_text(offer_md, encoding="utf-8")

        instructions = [
            f"Aplikacja: {offer.title} — {offer.company}",
            "",
            f"Kanał: {'e-mail' if channel == 'email' else 'ręcznie (portal/ATS)'}",
        ]
        if recipient:
            instructions.append(f"Odbiorca: {recipient}")
            instructions.append(f"Temat: {subject}")
        else:
            instructions.append(f"Link do formularza: {offer.apply_url or offer.url}")
        instructions += [
            "",
            "Pliki w katalogu:",
            "  list-motywacyjny.txt  — treść wiadomości (do wklejenia lub wysyłki)",
            f"  {cv_target.name} — załącznik",
            "  oferta.md — opis oferty na wypadek, gdyby ogłoszenie zniknęło",
            "",
        ]
        if channel == "email":
            instructions += [
                "Szybka wysyłka bez SMTP: otwórz aplikacja.eml (podwójne kliknięcie)",
                f"Albo zatwierdź i wyślij z radaru: python main.py approve {offer.key}",
                "Wyślij e-mailem:     python main.py send --limit 1",
            ]
        else:
            instructions += [
                "1. Otwórz link do formularza i wklej list motywacyjny.",
                f"2. Po wysłaniu oznacz ofertę: python main.py mark {offer.key}",
            ]
        instructions += ["", "Pełny raport: data/reports/latest.html"]
        (folder / "PRZECZYTAJ.txt").write_text("\n".join(instructions), encoding="utf-8")
        return folder


class ApplicationService:
    def __init__(self, ctx: AppContext, db: RadarDB, *, log=print) -> None:
        self.ctx = ctx
        self.db = db
        self.log = log
        self.settings = ctx.section("application")
        self.letter_cfg = ctx.section("letter")
        self.email_cfg = EmailConfig.from_env(ctx.env, ctx.profile)
        self.builder = PackageBuilder(ctx.paths.outbox)

    # --- przygotowanie --------------------------------------------------
    def cv_path(self) -> Path:
        configured = str(self.ctx.profile.get("cv_path") or "").strip()
        if configured:
            candidate = Path(configured)
            if not candidate.is_absolute():
                candidate = self.ctx.paths.cv / candidate
            if candidate.exists():
                return candidate
        fallback = sorted(self.ctx.paths.cv.glob("*.pdf"))
        if fallback:
            return fallback[0]
        raise EmailError(
            f"Nie znaleziono CV. Wgraj PDF do {self.ctx.paths.cv} i ustaw 'cv_path' w profile.yaml."
        )

    def _extract_links(self, offer) -> None:
        if not offer.description:
            return
        emails = find_emails(offer.description)
        chosen = choose_contact_email(emails, offer.description, allow_personal=True)
        if chosen and not offer.contact_email:
            offer.contact_email = chosen
            if offer.apply_method == "portal":
                offer.apply_method = "email"
        apply_url = find_apply_url(offer.description)
        if apply_url and not offer.apply_url:
            offer.apply_url = apply_url
            offer.apply_method = "external"

    def _enrich(self, record: OfferRecord, *, force: bool = False) -> None:
        offer = record.offer
        if offer.description and not force:
            self._extract_links(offer)
            return
        source = SOURCES.get(offer.source)
        if not source:
            return
        client = PoliteClient(
            user_agent(self.ctx.config, self.ctx.profile),
            delay_seconds=float(self.ctx.config.get("request_delay_seconds", 1.5)),
            cache_dir=self.ctx.paths.db.parent / "http-cache",
            log=self.log,
        )
        try:
            source.enrich(offer, client)
            record.offer = offer
            self._extract_links(offer)
        except Exception as exc:
            self.log(f"  [enrich] nie udało się pobrać opisu: {exc}")
        finally:
            client.close()

    def enrich_record(self, record: OfferRecord) -> Offer:
        """Dociąga opis, e-mail i link ATS; zapisuje bez zmiany decyzji o ofercie."""
        self._enrich(record, force=True)
        if record.status not in {"rejected", "expired"}:
            self.db.upsert_offer(
                record.offer,
                score=record.score,
                accepted=True,
                reasons=record.reasons,
                matched_skills=record.matched_skills,
            )
        return record.offer

    def prepare(self, record: OfferRecord) -> PrepareResult:
        if record.status == "rejected":
            raise ValueError(f"Oferta {record.offer.key} została odrzucona przez filtry")

        self._enrich(record)
        offer = record.offer
        letter = build_letter(self.ctx.profile, offer, self.letter_cfg, self.ctx.env)
        for warning in letter.warnings:
            self.log(f"  [list] {warning}")

        subject = build_subject(offer, self.ctx.profile)
        recipient = None
        channel = "manual"
        if self.settings.get("allow_email", True):
            candidates = find_emails(offer.description)
            if offer.contact_email and offer.contact_email not in candidates:
                candidates.append(offer.contact_email)
            chosen = choose_contact_email(
                candidates,
                offer.description,
                allow_personal=bool(self.settings.get("allow_personal_emails", False)),
            )
            if chosen:
                try:
                    recipient = validate_recipient(chosen)
                    channel = "email"
                except EmailError as exc:
                    self.log(f"  [e-mail] {exc}")

        cv_path = self.cv_path()
        eml: bytes | None = None
        if channel == "email" and recipient:
            try:
                eml = build_message(
                    self.email_cfg,
                    recipient=recipient,
                    subject=subject,
                    body=letter.text,
                    attachments=[cv_path],
                ).as_bytes()
            except EmailError as exc:
                self.log(f"  [eml] nie udało się przygotować szkicu: {exc}")

        package_dir = self.builder.build(
            record,
            letter=letter.text,
            subject=subject,
            cv_path=cv_path,
            channel=channel,
            recipient=recipient,
            eml=eml,
        )

        self.db.save_application(
            offer.key,
            status="prepared" if channel == "email" else "manual",
            channel=channel,
            package_dir=str(package_dir),
            subject=subject,
            body=letter.text,
            recipient=recipient,
        )
        self.db.set_status(offer.key, "prepared" if channel == "email" else "manual")
        return PrepareResult(
            offer_id=offer.key,
            package_dir=package_dir,
            channel=channel,
            letter=letter,
            warnings=letter.warnings,
        )

    # --- zatwierdzanie i wysyłka ---------------------------------------
    def approve(self, offer_id: str) -> bool:
        application = self.db.application(offer_id)
        if not application or application["status"] not in {"prepared", "failed"}:
            return False
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        self.db.update_application(offer_id, status="approved", approved_at=now)
        self.db.set_status(offer_id, "approved")
        return True

    def send(self, offer_id: str, *, dry_run: bool = False) -> str:
        application = self.db.application(offer_id)
        if not application:
            raise EmailError(f"Brak przygotowanej aplikacji dla {offer_id}")
        if application["status"] == "sent":
            raise EmailError("Ta aplikacja została już wysłana.")
        if application["status"] == "prepared" and self.settings.get("require_approval", True):
            raise EmailError("Najpierw zatwierdź aplikację: python main.py approve <id>")
        if application["status"] not in {"approved", "prepared"}:
            raise EmailError(f"Status aplikacji {application['status']} nie pozwala na wysyłkę.")
        if application["channel"] != "email":
            raise EmailError("Ta oferta wymaga aplikowania ręcznego (brak adresu e-mail w ogłoszeniu).")

        limit = int(self.settings.get("daily_limit", 5))
        if not dry_run and self.db.sent_today() >= limit:
            raise EmailError(f"Dzienny limit wysyłek ({limit}) osiągnięty. Spróbuj jutro.")

        record = self.db.get_offer(offer_id)
        if not record:
            raise EmailError(f"Nie znaleziono oferty {offer_id}")

        message = build_message(
            self.email_cfg,
            recipient=str(application["recipient"]),
            subject=str(application["subject"]),
            body=str(application["body"]),
            attachments=[self.cv_path()],
        )
        if dry_run:
            return "DRY-RUN"

        message_id = send_message(self.email_cfg, message)
        self.db.mark_sent(offer_id, message_id=message_id)
        return message_id

    def send_batch(self, limit: int, *, assume_yes: bool = False, dry_run: bool = False) -> list[tuple[str, str]]:
        pending = self.db.applications("approved")
        if not pending:
            self.log("Brak zatwierdzonych aplikacji do wysłania. Użyj: python main.py approve <id>")
            return []

        daily_limit = int(self.settings.get("daily_limit", 5))
        remaining = daily_limit - self.db.sent_today()
        if not dry_run and remaining <= 0:
            self.log(f"Dzienny limit wysyłek ({daily_limit}) został wykorzystany. Spróbuj jutro.")
            return []
        budget = limit if dry_run else min(limit, remaining)

        results: list[tuple[str, str]] = []
        for application in pending[:budget]:
            offer_id = application["offer_id"]
            if not dry_run and not assume_yes:
                answer = self._confirm(application)
                if answer != "y":
                    self.log(f"  pominięto {offer_id}")
                    continue
            try:
                message_id = self.send(offer_id, dry_run=dry_run)
            except EmailError as exc:
                self.log(f"  BŁĄD {offer_id}: {exc}")
                self.db.update_application(offer_id, status="failed", error=str(exc))
                self.db.set_status(offer_id, "failed")
                results.append((offer_id, f"błąd: {exc}"))
                continue
            results.append((offer_id, message_id))
            self.log(f"  wysłano: {offer_id} ({message_id or 'dry-run'})")
        return results

    def _confirm(self, application: dict) -> str:
        if not sys.stdin.isatty():
            raise EmailError("Brak interaktywnej konsoli — użyj --yes, aby potwierdzić wysyłkę.")
        print(
            f"\nWyślij aplikację do {application['recipient']}?\n"
            f"  Temat: {application['subject']}\n"
            f"  ID: {application['offer_id']}\n"
            "  [y] tak / [n] pomiń: ",
            end="",
        )
        return input().strip().lower()
