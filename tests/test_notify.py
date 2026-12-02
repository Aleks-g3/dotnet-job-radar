"""Digest e-mail o nowych ofertach."""
from __future__ import annotations

from types import SimpleNamespace

from jobradar.db import OfferRecord
from jobradar.models import Offer, Salary, Workplace
from jobradar.notify import build_email_digest, send_email_digest


def make_record(title: str = "Senior .NET Developer") -> OfferRecord:
    return OfferRecord(
        offer=Offer(
            source="justjoin",
            external_id="1",
            title=title,
            company="Acme",
            url="https://example.test/1",
            city="Gdańsk",
            cities=["Gdańsk"],
            workplace=Workplace.REMOTE,
            salary=Salary(min=18_000, max=24_000),
        ),
        score=84,
    )


def test_build_email_digest():
    subject, body = build_email_digest([make_record()])
    assert subject == "Radar .NET: 1 nowych ofert"
    assert "Senior .NET Developer @ Acme" in body
    assert "https://example.test/1" in body
    assert "84/100" in body
    assert "data/reports/latest.html" in body


def test_email_digest_disabled_without_smtp():
    ctx = SimpleNamespace(env={}, profile={"email": "jan@firma.pl"})
    assert send_email_digest(ctx, [make_record()]) is False


def test_email_digest_can_be_mocked(monkeypatch):
    sent = {}

    def fake_send(cfg, message):
        sent["to"] = message["To"]
        sent["subject"] = message["Subject"]
        return "id"

    monkeypatch.setattr("jobradar.notify.send_message", fake_send)
    ctx = SimpleNamespace(
        env={"SMTP_HOST": "smtp.firma.pl", "SMTP_FROM": "jan@firma.pl", "SMTP_USER": "u"},
        profile={"email": "jan@firma.pl"},
    )
    assert send_email_digest(ctx, [make_record()]) is True
    assert sent["to"] == "jan@firma.pl"
    assert sent["subject"].startswith("Radar .NET")
