"""Raport HTML — escapowanie i podstawowa struktura."""
from __future__ import annotations

import re
from pathlib import Path

from jobradar.db import OfferRecord
from jobradar.models import Offer, Salary, Workplace
from jobradar.report import render_report


def make_record(title: str, status: str = "accepted", score: int = 75) -> OfferRecord:
    return OfferRecord(
        offer=Offer(
            source="justjoin",
            external_id="1",
            title=title,
            company="Acme",
            url="https://example.test/1?x=1&y=2",
            city="Gdańsk",
            cities=["Gdańsk"],
            workplace=Workplace.OFFICE,
            skills=["C#"],
            salary=Salary(min=15_000, max=20_000),
        ),
        score=score,
        status=status,
        reasons=["test"],
        matched_skills=["C#"],
    )


def test_report_is_self_contained_and_escaped(tmp_path: Path):
    rows = [make_record('<script>alert("xss")</script>'), make_record("Java Developer", status="rejected", score=0)]
    out = render_report(rows, {"accepted": 1, "rejected": 1}, output=tmp_path / "r.html")

    html = out.read_text(encoding="utf-8")
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
    assert "https://example.test/1?x=1&amp;y=2" in html
    assert 'lang="pl"' in html
    assert 'id="search"' in html
    assert "Zakres" in html
    assert "Trafione" in html and "Odrzucone" in html
    assert "Radar ofert .NET" in html


def test_report_location_verdict_and_score(tmp_path: Path):
    accepted = make_record("Senior .NET Developer", score=84)
    rejected = make_record("Java Developer", status="rejected", score=0)
    rejected.reasons = ["stacjonarna poza dozwoloną lokalizacją (Gdańsk, Sopot; jest: Warszawa)"]
    out = render_report([accepted, rejected], {"accepted": 1, "rejected": 1}, output=tmp_path / "v.html")
    html = out.read_text(encoding="utf-8")
    assert "loc-ok" in html and "loc-bad" in html
    assert "stacjonarna" in html
    assert "data-score=\"84\"" in html
    assert "data-score=\"-1\"" in html
    assert "data-decision=\"rejected\"" in html


def test_report_search_blob_is_folded(tmp_path: Path):
    record = make_record(".NET Developer")
    record.offer.city = "Gdańsk"
    record.offer.cities = ["Gdańsk"]
    out = render_report([record], {}, output=tmp_path / "s.html")
    html = out.read_text(encoding="utf-8")
    blob = html.split('data-search="', 1)[1].split('"', 1)[0]
    assert "gdansk" in blob
    assert "gdańsk" not in blob
    assert "stacjonarna" in blob


def test_report_handles_empty_list(tmp_path: Path):
    out = render_report([], {}, output=tmp_path / "empty.html")
    assert out.exists()
    assert "Brak ofert" in out.read_text(encoding="utf-8")


def test_rejected_rows_hidden_by_default(tmp_path: Path):
    rows = [make_record("Java Developer", status="rejected", score=0)]
    out = render_report(rows, {}, output=tmp_path / "hidden.html")
    html = out.read_text(encoding="utf-8")
    assert re.search(r'<tr[^>]*data-decision="rejected"[^>]*hidden', html)
    assert 'value="accepted" checked' in html


def test_new_offers_are_badged(tmp_path: Path):
    record = make_record(".NET Developer")
    out = render_report([record], {}, output=tmp_path / "new.html", new_keys={record.offer.key})
    html = out.read_text(encoding="utf-8")
    assert "Nowe trafione" in html
    assert "chip-new" in html


def test_expired_offers_have_scope_and_chip(tmp_path: Path):
    record = make_record(".NET Developer")
    record.status = "expired"
    out = render_report([record], {"expired": 1}, output=tmp_path / "expired.html")
    html = out.read_text(encoding="utf-8")
    assert 'value="expired"' in html
    assert "chip-expired" in html
    assert "Wygasłe <b>1</b>" in html
    assert re.search(r'<tr[^>]*data-decision="expired"[^>]*hidden', html)
