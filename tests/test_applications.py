"""Paczki aplikacyjne, zatwierdzanie i wysyłka (bez prawdziwego SMTP)."""
from __future__ import annotations

from pathlib import Path

import pytest

from jobradar.applications import ApplicationService
from jobradar.config import AppContext, Paths
from jobradar.db import RadarDB
from jobradar.emailer import EmailConfig, EmailError, build_message
from jobradar.models import Offer, Salary, Workplace


def make_context(tmp_path: Path) -> AppContext:
    cv_dir = tmp_path / "cv"
    cv_dir.mkdir()
    (cv_dir / "cv.pdf").write_bytes(b"%PDF-1.4 fake")
    paths = Paths(
        root=tmp_path,
        config=tmp_path / "config.yaml",
        profile=tmp_path / "profile.yaml",
        db=tmp_path / "data" / "radar.sqlite3",
        reports=tmp_path / "data" / "reports",
        outbox=tmp_path / "data" / "outbox",
        cv=cv_dir,
    )
    profile = {
        "name": "Jan Kowalski",
        "title": ".NET Developer",
        "email": "jan@example.com",
        "phone": "+48 600 000 000",
        "city": "Gdańsk",
        "experience_years": "5 lat",
        "cv_path": "cv.pdf",
        "skills": ["C#", ".NET", "Angular"],
        "experience": [{"company": "Acme", "role": "Developer", "stack": [".NET 8"]}],
        "consent_clause": "Wyrażam zgodę.",
    }
    config = {
        "application": {"allow_email": True, "require_approval": True, "daily_limit": 3},
        "letter": {"mode": "template"},
    }
    return AppContext(config=config, profile=profile, env={}, paths=paths)


def store_offer(db: RadarDB, offer: Offer) -> None:
    db.upsert_offer(offer, score=80, accepted=True, reasons=[], matched_skills=["C#"])


def make_offer(**overrides) -> Offer:
    data = dict(
        source="justjoin",
        external_id="offer-1",
        title=".NET Developer",
        company="Acme",
        url="https://example.test/1",
        description="Stack: .NET 8, C#, Angular. Aplikuj: hr@acme.pl",
        city="Gdańsk",
        cities=["Gdańsk"],
        workplace=Workplace.OFFICE,
        skills=["C#", ".NET", "Angular"],
        salary=Salary(min=15_000, max=20_000),
    )
    data.update(overrides)
    return Offer(**data)


def test_prepare_creates_package_and_manual_status(tmp_path):
    ctx = make_context(tmp_path)
    db = RadarDB(ctx.paths.db)
    offer = make_offer(description="Opis bez adresu e-mail.")
    store_offer(db, offer)

    service = ApplicationService(ctx, db, log=lambda *_: None)
    result = service.prepare(db.get_offer(offer.key))

    assert result.channel == "manual"
    assert (result.package_dir / "list-motywacyjny.txt").exists()
    assert (result.package_dir / "oferta.md").exists()
    assert (result.package_dir / "PRZECZYTAJ.txt").exists()
    assert list(result.package_dir.glob("cv-*.pdf"))
    application = db.application(offer.key)
    assert application["status"] == "manual"
    db.close()


def test_prepare_detects_email_and_requires_approval(tmp_path):
    ctx = make_context(tmp_path)
    db = RadarDB(ctx.paths.db)
    offer = make_offer()
    store_offer(db, offer)

    service = ApplicationService(ctx, db, log=lambda *_: None)
    result = service.prepare(db.get_offer(offer.key))
    assert result.channel == "email"

    application = db.application(offer.key)
    assert application["recipient"] == "hr@acme.pl"
    assert application["status"] == "prepared"
    assert (result.package_dir / "aplikacja.eml").exists()

    with pytest.raises(EmailError, match="zatwierdź"):
        service.send(offer.key)

    assert service.approve(offer.key) is True
    assert db.application(offer.key)["status"] == "approved"
    assert service.send(offer.key, dry_run=True) == "DRY-RUN"
    db.close()


def test_board_email_falls_back_to_manual(tmp_path):
    ctx = make_context(tmp_path)
    db = RadarDB(ctx.paths.db)
    offer = make_offer(description="Kontakt: rekrutacja@justjoin.it")
    store_offer(db, offer)

    service = ApplicationService(ctx, db, log=lambda *_: None)
    result = service.prepare(db.get_offer(offer.key))
    assert result.channel == "manual"
    db.close()


def test_personal_email_requires_opt_in(tmp_path):
    ctx = make_context(tmp_path)
    db = RadarDB(ctx.paths.db)
    offer = make_offer(description="Administrator danych: radek@acme.pl")
    store_offer(db, offer)

    service = ApplicationService(ctx, db, log=lambda *_: None)
    assert service.prepare(db.get_offer(offer.key)).channel == "manual"

    ctx.config["application"]["allow_personal_emails"] = True
    service = ApplicationService(ctx, db, log=lambda *_: None)
    assert service.prepare(db.get_offer(offer.key)).channel == "email"
    db.close()


def test_offer_rejected_by_filters_cannot_be_prepared(tmp_path):
    ctx = make_context(tmp_path)
    db = RadarDB(ctx.paths.db)
    offer = make_offer()
    db.upsert_offer(offer, score=0, accepted=False, reasons=["lokalizacja"], matched_skills=[])
    service = ApplicationService(ctx, db, log=lambda *_: None)
    with pytest.raises(ValueError):
        service.prepare(db.get_offer(offer.key))
    db.close()


def test_build_message_and_recipient_validation(tmp_path):
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF-1.4 fake")
    cfg = EmailConfig(host="smtp.example.com", port=587, user="u", password="p", sender="jan@example.com", sender_name="Jan")
    message = build_message(cfg, recipient="hr@acme.pl", subject="Aplikacja", body="Treść", attachments=[cv])
    assert message["To"] == "hr@acme.pl"
    assert message["Subject"] == "Aplikacja"
    attachments = [part for part in message.walk() if part.get_filename()]
    assert attachments and attachments[0].get_filename() == "cv.pdf"

    with pytest.raises(EmailError):
        build_message(cfg, recipient="niepoprawny", subject="x", body="y")
    with pytest.raises(EmailError):
        build_message(cfg, recipient="kontakt@justjoin.it", subject="x", body="y")


def test_build_message_sanitizes_header_injection(tmp_path):
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF-1.4 fake")
    cfg = EmailConfig(host="smtp.example.com", port=587, user="u", password="p", sender="jan@example.com", sender_name="Jan")
    message = build_message(
        cfg,
        recipient="hr@acme.pl",
        subject="Aplikacja\nBcc: attacker@example.com",
        body="Treść",
        attachments=[cv],
    )
    assert "\n" not in str(message["Subject"])
    assert str(message["Subject"]) == "Aplikacja Bcc: attacker@example.com"


def test_send_message_uses_starttls_and_login(tmp_path, monkeypatch):
    from unittest.mock import patch

    from jobradar.emailer import send_message

    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF-1.4 fake")
    cfg = EmailConfig(host="smtp.example.com", port=587, user="u", password="p", sender="jan@example.com")
    message = build_message(cfg, recipient="hr@acme.pl", subject="Aplikacja", body="Treść", attachments=[cv])

    with patch("smtplib.SMTP") as smtp_cls:
        smtp = smtp_cls.return_value.__enter__.return_value
        message_id = send_message(cfg, message)

    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("u", "p")
    smtp.send_message.assert_called_once()
    assert message_id == message["Message-ID"]


def test_missing_cv_raises(tmp_path):
    ctx = make_context(tmp_path)
    for pdf in ctx.paths.cv.glob("*.pdf"):
        pdf.unlink()
    db = RadarDB(ctx.paths.db)
    offer = make_offer()
    store_offer(db, offer)
    service = ApplicationService(ctx, db, log=lambda *_: None)
    with pytest.raises(EmailError, match="CV"):
        service.prepare(db.get_offer(offer.key))
    db.close()
