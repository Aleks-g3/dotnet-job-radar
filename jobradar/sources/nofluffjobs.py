"""Źródło: NoFluffJobs — publiczne strony wyników z osadzonym stanem aplikacji."""
from __future__ import annotations

import json
import re
from typing import Any

from ..http import PoliteClient
from ..models import Offer, Salary, Workplace
from ..normalize import normalize_seniority
from ..utils import choose_contact_email, find_apply_url, find_emails, html_links, parse_datetime, strip_html
from .base import is_remote_posting, job_posting, location_name, with_page

SOURCE = "nofluffjobs"
BASE_URL = "https://nofluffjobs.com"
_STATE_RE = re.compile(
    r'<script[^>]*id="serverApp-state"[^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE
)


def postings_from_html(html: str) -> list[dict[str, Any]]:
    """Wyciąga listę ogłoszeń osadzoną w SSR-owym stanie Angulara."""
    match = _STATE_RE.search(html)
    if not match:
        return []
    try:
        state = json.loads(match.group(1))
    except json.JSONDecodeError:
        return []

    postings: list[dict[str, Any]] = []
    for value in state.values():
        if isinstance(value, dict) and isinstance(value.get("postings"), list):
            postings.extend(p for p in value["postings"] if isinstance(p, dict))
    return postings


def _tiles(posting: dict[str, Any], tile_type: str) -> list[str]:
    values = ((posting.get("tiles") or {}).get("values")) or []
    return [
        str(tile.get("value"))
        for tile in values
        if isinstance(tile, dict) and tile.get("type") == tile_type and tile.get("value")
    ]


def _salary(posting: dict[str, Any]) -> Salary | None:
    raw = posting.get("salary") or {}
    if not isinstance(raw, dict) or not (raw.get("from") or raw.get("to")):
        return None
    period = str(raw.get("period") or "Month").lower()
    unit = {"month": "month", "hour": "hour", "day": "day", "year": "year"}.get(period, "month")
    return Salary(
        min=int(raw["from"]) if raw.get("from") else None,
        max=int(raw["to"]) if raw.get("to") else None,
        currency=str(raw.get("currency") or "PLN"),
        period=unit,
        contract=str(raw.get("type") or ""),
    )


def _workplace(posting: dict[str, Any], cities: list[str]) -> Workplace:
    location = posting.get("location") or {}
    if location.get("fullyRemote"):
        return Workplace.REMOTE
    if any(city.lower() == "remote" for city in cities):
        return Workplace.HYBRID
    return Workplace.OFFICE


def offer_from_posting(posting: dict[str, Any]) -> Offer:
    location = posting.get("location") or {}
    places = [place for place in (location.get("places") or []) if isinstance(place, dict)]
    cities = [str(place.get("city")) for place in places if place.get("city")]
    slug = str(posting.get("url") or posting.get("id"))
    seniority = " ".join(_tiles(posting, "seniority")) or normalize_seniority(str(posting.get("title") or ""))
    return Offer(
        source=SOURCE,
        external_id=slug,
        title=str(posting.get("title") or "").strip(),
        company=str(posting.get("name") or "").strip(),
        url=f"{BASE_URL}/pl/job/{slug}",
        description="",
        city=cities[0] if cities else ("Zdalnie" if location.get("fullyRemote") else ""),
        cities=list(dict.fromkeys(cities)),
        workplace=_workplace(posting, cities),
        seniority=normalize_seniority(seniority),
        skills=_tiles(posting, "requirement"),
        salary=_salary(posting),
        published_at=parse_datetime(posting.get("posted") or posting.get("renewed")),
    )


def _external_links(html: str) -> list[str]:
    match = _STATE_RE.search(html)
    if not match:
        return []
    try:
        state = json.loads(match.group(1))
    except json.JSONDecodeError:
        return []
    posting = next((value for key, value in state.items() if key.startswith("/posting/")), None)
    if not isinstance(posting, dict):
        return []
    apply_data = posting.get("apply") or {}
    links: list[str] = []
    for item in apply_data.get("externalPortalLinks") or []:
        if isinstance(item, str):
            links.append(item)
        elif isinstance(item, dict):
            for key in ("url", "link", "href"):
                if item.get(key):
                    links.append(str(item[key]))
                    break
    return links


def _enrich(offer: Offer, client: PoliteClient) -> Offer:
    response = client.get(offer.url, use_cache=True)
    posting = job_posting(response.text)
    if not posting:
        return offer

    raw_description = str(posting.get("description") or "")
    description = strip_html(raw_description)
    if description:
        offer.description = description
    if not offer.company:
        organization = posting.get("hiringOrganization") or {}
        offer.company = str(organization.get("name") or "").strip()
    if not offer.published_at:
        offer.published_at = parse_datetime(posting.get("datePosted"))
    if not offer.seniority:
        offer.seniority = normalize_seniority(str(posting.get("title") or ""))
    if is_remote_posting(posting):
        offer.workplace = Workplace.REMOTE
    city = location_name(posting.get("jobLocation"))
    if city and city not in offer.cities:
        offer.cities.append(city)
    emails = find_emails(offer.description)
    chosen = choose_contact_email(emails, offer.description, allow_personal=True)
    if chosen:
        offer.contact_email = chosen
        offer.apply_method = "email"
    apply_url = find_apply_url(
        raw_description,
        extra_urls=html_links(raw_description),
        explicit_urls=_external_links(response.text),
    )
    if apply_url:
        offer.apply_url = apply_url
        offer.apply_method = "external"
    return offer


class NoFluffJobs:
    name = SOURCE

    def collect(self, cfg: dict, client: PoliteClient) -> list[Offer]:
        offers: list[Offer] = []
        seen: set[str] = set()
        max_pages = max(1, int(cfg.get("max_pages", 1)))
        for search in cfg.get("searches") or []:
            url = search.get("url")
            if not url:
                continue
            for page in range(1, max_pages + 1):
                page_url = url if page == 1 else with_page(url, page)
                response = client.get(page_url, use_cache=True)
                postings = postings_from_html(response.text)
                if not postings:
                    break
                new_on_page = 0
                for posting in postings:
                    offer = offer_from_posting(posting)
                    if not offer.title or offer.key in seen:
                        continue
                    seen.add(offer.key)
                    offers.append(offer)
                    new_on_page += 1
                print(f"  [nofluffjobs] {search.get('name', url)} — strona {page}: {new_on_page} ofert")
                if new_on_page == 0:
                    break
        return offers

    def enrich(self, offer: Offer, client: PoliteClient) -> Offer:
        return _enrich(offer, client)
