"""Parsowanie odpowiedzi portali (dane syntetyczne, bez sieci)."""
from __future__ import annotations

import json

from jobradar.models import Workplace
from jobradar.sources import bulldogjob, justjoin, nofluffjobs
from jobradar.sources.base import (
    embedded_arrays,
    flight_text,
    job_posting,
    json_ld_blocks,
    with_page,
)
from tests.fixtures import bulldogjob_card_html, justjoin_html, nofluffjobs_html

NOFLUFF_POSTING = {
    "id": "senior-net-developer-acme-gdansk-1",
    "title": "Senior .NET Developer",
    "name": "Acme",
    "url": "senior-net-developer-acme-gdansk-1",
    "location": {
        "places": [{"city": "Gdańsk"}, {"city": "Remote"}],
        "fullyRemote": False,
    },
    "salary": {"from": 18_000, "to": 24_000, "currency": "PLN", "period": "Month", "type": "b2b"},
    "posted": 1_700_000_000_000,
    "tiles": {
        "values": [
            {"value": "backend", "type": "category"},
            {"value": ".NET", "type": "requirement"},
            {"value": "C#", "type": "requirement"},
            {"value": "Senior", "type": "seniority"},
        ]
    },
}

JUSTJOIN_OFFER = {
    "slug": "acme-senior-net-developer-gdansk-net",
    "title": "Senior .NET Developer",
    "companyName": "Acme",
    "city": "Gdańsk",
    "workplaceType": "hybrid",
    "experienceLevel": "senior",
    "publishedAt": "2026-11-20T10:00:00Z",
    "requiredSkills": ["C#", ".NET", "Azure"],
    "niceToHaveSkills": ["Angular"],
    "applyUrl": None,
    "multilocation": [{"city": "Gdańsk"}, {"city": "Sopot"}],
    "employmentTypes": [
        {
            "from": 18_000,
            "to": 24_000,
            "currency": "PLN",
            "currencySource": "original",
            "type": "b2b",
            "unit": "month",
        },
        {
            "from": 4_000,
            "to": 5_000,
            "currency": "USD",
            "currencySource": "conversion",
            "type": "b2b",
            "unit": "month",
        },
    ],
}


def test_nofluffjobs_parses_ssr_state():
    html = nofluffjobs_html([NOFLUFF_POSTING])
    postings = nofluffjobs.postings_from_html(html)
    assert len(postings) == 1

    offer = nofluffjobs.offer_from_posting(postings[0])
    assert offer.title == "Senior .NET Developer"
    assert offer.company == "Acme"
    assert offer.url == "https://nofluffjobs.com/pl/job/senior-net-developer-acme-gdansk-1"
    assert offer.workplace is Workplace.HYBRID
    assert offer.city == "Gdańsk"
    assert offer.skills == [".NET", "C#"]
    assert offer.seniority == "senior"
    assert offer.salary is not None and offer.salary.max == 24_000
    assert offer.published_at is not None


def test_nofluffjobs_fully_remote():
    posting = {**NOFLUFF_POSTING, "location": {"places": [{"city": "Remote"}], "fullyRemote": True}}
    offer = nofluffjobs.offer_from_posting(posting)
    assert offer.workplace is Workplace.REMOTE


def test_nofluffjobs_external_portal_links():
    state = {
        "/posting/x": {
            "apply": {
                "option": "external",
                "externalPortalLinks": [{"url": "https://jobs.lever.co/acme/123"}],
            }
        }
    }
    html = f'<script id="serverApp-state" type="application/json">{json.dumps(state)}</script>'
    assert nofluffjobs._external_links(html) == ["https://jobs.lever.co/acme/123"]


def test_justjoin_parses_flight_payload():
    html = justjoin_html([JUSTJOIN_OFFER])
    raws = justjoin.offers_from_html(html)
    assert len(raws) == 1

    offer = justjoin.offer_from_raw(raws[0])
    assert offer.title == "Senior .NET Developer"
    assert offer.company == "Acme"
    assert offer.workplace is Workplace.HYBRID
    assert offer.cities == ["Gdańsk", "Sopot"]
    assert offer.skills == ["C#", ".NET", "Azure", "Angular"]
    assert offer.salary is not None
    assert offer.salary.currency == "PLN"
    assert offer.salary.monthly_range() == (18_000, 24_000)
    assert offer.apply_method == "portal"


def test_justjoin_external_apply_url():
    raw = {**JUSTJOIN_OFFER, "applyUrl": "https://ats.example.com/apply/1"}
    offer = justjoin.offer_from_raw(raw)
    assert offer.apply_method == "external"
    assert offer.apply_url == "https://ats.example.com/apply/1"


def test_justjoin_stable_id_strips_hash_suffix():
    raw = {**JUSTJOIN_OFFER, "slug": "acme-senior-net-developer-gdansk-net-22b066c8"}
    offer = justjoin.offer_from_raw(raw)
    assert offer.external_id == "acme-senior-net-developer-gdansk-net"
    assert offer.url.endswith("-22b066c8")


def test_bulldogjob_card_parsing():
    html = f"<html><body>{bulldogjob_card_html(location='Warsaw, Remote')}</body></html>"
    offers = bulldogjob.offers_from_html(html)
    assert len(offers) == 1
    offer = offers[0]
    assert offer.title == ".NET Developer"
    assert offer.company == "Acme"
    assert offer.workplace is Workplace.HYBRID
    assert offer.city == "Warsaw"
    assert offer.skills == ["C#", ".NET", "Azure"]
    assert offer.salary is not None and offer.salary.max == 24_000


def test_bulldogjob_remote_card():
    html = bulldogjob_card_html(location="Remote", slug="123-net-developer-remote-acme")
    offers = bulldogjob.offers_from_html(html)
    assert offers[0].workplace is Workplace.REMOTE


def test_bulldogjob_ignores_non_offer_links():
    html = '<a href="/companies/jobs">Wszystkie oferty</a><a href="/companies/profiles/1">Firma</a>'
    assert bulldogjob.offers_from_html(html) == []


def test_json_ld_job_posting_extraction():
    payload = json.dumps(
        {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "BreadcrumbList"},
                {
                    "@type": "JobPosting",
                    "title": ".NET Developer",
                    "description": "<p>Opis</p>",
                    "jobLocationType": "TELECOMMUTE",
                    "jobLocation": {"address": {"addressLocality": "Gdańsk"}},
                },
            ],
        }
    )
    html = f'<script type="application/ld+json">{payload}</script>'
    assert len(json_ld_blocks(html)) == 2
    posting = job_posting(html)
    assert posting is not None
    assert posting["title"] == ".NET Developer"


def test_flight_text_and_embedded_arrays():
    html = justjoin_html([JUSTJOIN_OFFER, {**JUSTJOIN_OFFER, "slug": "second"}])
    text = flight_text(html)
    assert '"offers"' in text
    arrays = embedded_arrays(text, '"offers":')
    assert len(arrays) == 1 and len(arrays[0]) == 2


def test_with_page_preserves_query():
    url = with_page("https://example.test/jobs?keyword=c%23", 2)
    assert "keyword=c%23" in url and "page=2" in url


def test_bulldogjob_salary_hourly():
    assert bulldogjob._parse_salary("120 – 150 PLN/h").period == "hour"
    assert bulldogjob._parse_salary("brak widełek") is None
