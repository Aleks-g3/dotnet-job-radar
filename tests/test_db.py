"""Repozytorium SQLite."""
from __future__ import annotations

from pathlib import Path

from jobradar.db import RadarDB
from jobradar.models import Offer, Salary, Workplace


def make_offer(**overrides) -> Offer:
    data = dict(
        source="justjoin",
        external_id="offer-1",
        title=".NET Developer",
        company="Acme",
        url="https://example.test/1",
        city="Gdańsk",
        cities=["Gdańsk"],
        workplace=Workplace.OFFICE,
        skills=["C#", ".NET"],
        salary=Salary(min=15_000, max=20_000, currency="PLN", period="month", contract="b2b"),
    )
    data.update(overrides)
    return Offer(**data)


def test_upsert_is_idempotent(tmp_path: Path):
    db = RadarDB(tmp_path / "radar.sqlite3")
    offer = make_offer()
    assert db.upsert_offer(offer, score=70, accepted=True, reasons=["ok"], matched_skills=["C#"]) is True
    assert db.upsert_offer(offer, score=72, accepted=True, reasons=["ok"], matched_skills=["C#"]) is False

    record = db.get_offer(offer.key)
    assert record is not None
    assert record.score == 72
    assert record.offer.salary.max == 20_000
    db.close()


def test_expire_missing_and_renew(tmp_path: Path):
    db = RadarDB(tmp_path / "radar.sqlite3")
    offer = make_offer()
    db.upsert_offer(offer, score=70, accepted=True, reasons=[], matched_skills=[])
    db.connection.execute(
        "UPDATE offers SET last_seen = '2020-01-01T00:00:00+00:00' WHERE id = ?", (offer.key,)
    )
    db.connection.commit()

    assert db.expire_missing([], 3) == 0
    assert db.expire_missing(["inna-oferta"], 3) == 1
    assert db.get_offer(offer.key).status == "expired"

    db.upsert_offer(offer, score=70, accepted=True, reasons=[], matched_skills=[])
    assert db.get_offer(offer.key).status == "accepted"
    db.close()


def test_status_and_application_flow(tmp_path: Path):
    db = RadarDB(tmp_path / "radar.sqlite3")
    offer = make_offer()
    db.upsert_offer(offer, score=70, accepted=True, reasons=[], matched_skills=[])

    db.save_application(offer.key, status="prepared", channel="email", subject="Aplikacja", body="Treść", recipient="hr@firma.pl")
    db.set_status(offer.key, "prepared")
    assert db.application(offer.key)["status"] == "prepared"
    assert db.sent_today() == 0

    db.mark_sent(offer.key, message_id="<id@example.com>")
    assert db.application(offer.key)["status"] == "sent"
    assert db.sent_today() == 1

    # Ponowny skan nie może nadpisać statusu "sent".
    db.upsert_offer(offer, score=90, accepted=True, reasons=[], matched_skills=[])
    assert db.get_offer(offer.key).status == "sent"
    db.close()


def test_find_offer_id_by_prefix(tmp_path: Path):
    db = RadarDB(tmp_path / "radar.sqlite3")
    db.upsert_offer(make_offer(), score=70, accepted=True, reasons=[], matched_skills=[])
    db.upsert_offer(
        make_offer(external_id="offer-2", title="Fullstack .NET"),
        score=70,
        accepted=True,
        reasons=[],
        matched_skills=[],
    )
    assert db.find_offer_id("offer-2") == "justjoin:offer-2"
    assert db.find_offer_id("nic") is None
    db.close()


def test_find_offer_id_prefers_exact_match(tmp_path: Path):
    db = RadarDB(tmp_path / "radar.sqlite3")
    for external_id in ("demo-net", "demo-net-22b066c8"):
        db.upsert_offer(
            make_offer(external_id=external_id),
            score=70,
            accepted=True,
            reasons=[],
            matched_skills=[],
        )
    assert db.find_offer_id("justjoin:demo-net") == "justjoin:demo-net"
    assert db.find_offer_id("demo-net") is None
    db.close()


def test_offers_for_application_excludes_prepared(tmp_path: Path):
    db = RadarDB(tmp_path / "radar.sqlite3")
    offer = make_offer()
    db.upsert_offer(offer, score=70, accepted=True, reasons=[], matched_skills=[])
    assert len(db.offers_for_application(limit=5)) == 1

    db.save_application(offer.key, status="prepared", channel="email")
    assert db.offers_for_application(limit=5) == []
    db.close()


def test_stats_and_last_run(tmp_path: Path):
    db = RadarDB(tmp_path / "radar.sqlite3")
    db.upsert_offer(make_offer(), score=70, accepted=True, reasons=[], matched_skills=[])
    db.upsert_offer(
        make_offer(external_id="offer-2", title="Java Developer"),
        score=0,
        accepted=False,
        reasons=["brak .NET"],
        matched_skills=[],
    )
    stats = db.stats()
    assert stats["accepted"] == 1
    assert stats["rejected"] == 1

    db.record_run(started_at="2026-11-26T10:00:00+00:00", offers_found=2, offers_accepted=1, offers_new=2)
    assert db.last_run()["offers_found"] == 2
    db.close()
