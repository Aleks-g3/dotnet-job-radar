"""Źródło: JustJoin.it — dane ofert osadzone w payloadzie React Server Components."""
from __future__ import annotations

import re
from typing import Any

from ..http import PoliteClient
from ..models import Offer, Salary, Workplace
from ..normalize import normalize_seniority
from ..utils import choose_contact_email, find_apply_url, find_emails, html_links, parse_datetime, strip_html
from .base import (
    embedded_arrays,
    flight_text,
    is_remote_posting,
    job_posting,
    location_name,
    with_page,
)

SOURCE = "justjoin"
BASE_URL = "https://justjoin.it"

_WORKPLACE = {
    "remote": Workplace.REMOTE,
    "hybrid": Workplace.HYBRID,
    "office": Workplace.OFFICE,
}

_CONTRACT = {
    "b2b": "b2b",
    "permanent": "uop",
    "mandate_contract": "zlecenie",
    "contract": "kontrakt",
    "internship": "staż",
}


def offers_from_html(html: str) -> list[dict[str, Any]]:
    """Zwraca obiekty ofert z listingu (jeden obiekt na unikalny slug)."""
    text = flight_text(html)
    offers: dict[str, dict[str, Any]] = {}
    for array in embedded_arrays(text, '"offers":'):
        for item in array:
            if isinstance(item, dict) and item.get("slug"):
                offers.setdefault(str(item["slug"]), item)
    return list(offers.values())


def _salary(raw_offer: dict[str, Any]) -> Salary | None:
    types = raw_offer.get("employmentTypes") or []
    if not isinstance(types, list):
        return None
    candidates = [
        item
        for item in types
        if isinstance(item, dict)
        and item.get("currency") == "PLN"
        and item.get("currencySource", "original") == "original"
    ] or [item for item in types if isinstance(item, dict)]
    if not candidates:
        return None
    chosen = candidates[0]
    if chosen.get("from") is None and chosen.get("to") is None:
        return None
    unit = str(chosen.get("unit") or "month").lower()
    return Salary(
        min=int(chosen["from"]) if chosen.get("from") is not None else None,
        max=int(chosen["to"]) if chosen.get("to") is not None else None,
        currency=str(chosen.get("currency") or "PLN"),
        period="hour" if unit == "hour" else "month",
        contract=_CONTRACT.get(str(chosen.get("type") or ""), str(chosen.get("type") or "")),
    )


def offer_from_raw(raw: dict[str, Any]) -> Offer:
    slug = str(raw.get("slug"))
    # JustJoin dokleja 8-znakowy hash do sluga przy odświeżeniu oferty;
    # stabilny klucz zapobiega duplikatom w bazie między skanami.
    external_id = re.sub(r"-[0-9a-f]{8}$", "", slug)
    cities = [str(raw.get("city") or "")]
    for place in raw.get("multilocation") or []:
        if isinstance(place, dict) and place.get("city"):
            cities.append(str(place["city"]))
    skills = [str(skill) for skill in (raw.get("requiredSkills") or []) + (raw.get("niceToHaveSkills") or [])]
    apply_url = raw.get("applyUrl") or None
    return Offer(
        source=SOURCE,
        external_id=external_id,
        title=str(raw.get("title") or "").strip(),
        company=str(raw.get("companyName") or "").strip(),
        url=f"{BASE_URL}/job-offer/{slug}",
        city=cities[0],
        cities=list(dict.fromkeys(city for city in cities if city)),
        workplace=_WORKPLACE.get(str(raw.get("workplaceType") or "").lower(), Workplace.UNKNOWN),
        seniority=normalize_seniority(str(raw.get("experienceLevel") or "")),
        skills=list(dict.fromkeys(skills)),
        salary=_salary(raw),
        published_at=parse_datetime(raw.get("publishedAt") or raw.get("lastPublishedAt")),
        apply_url=apply_url,
        apply_method="external" if apply_url else "portal",
    )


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
    if is_remote_posting(posting):
        offer.workplace = Workplace.REMOTE
    city = location_name(posting.get("jobLocation"))
    if city and city not in offer.cities:
        offer.cities.append(city)
    raw_skills = posting.get("skills")
    if isinstance(raw_skills, str) and raw_skills:
        known = {skill.lower() for skill in offer.skills}
        offer.skills.extend(
            skill.strip() for skill in raw_skills.split(",") if skill.strip() and skill.strip().lower() not in known
        )
    emails = find_emails(offer.description)
    chosen = choose_contact_email(emails, offer.description, allow_personal=True)
    if chosen:
        offer.contact_email = chosen
        if offer.apply_method == "portal":
            offer.apply_method = "email"
    apply_url = find_apply_url(raw_description, extra_urls=html_links(raw_description))
    if apply_url:
        offer.apply_url = apply_url
        offer.apply_method = "external"
    return offer


class JustJoin:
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
                raws = offers_from_html(response.text)
                if not raws:
                    break
                new_on_page = 0
                for raw in raws:
                    offer = offer_from_raw(raw)
                    if not offer.title or offer.key in seen:
                        continue
                    seen.add(offer.key)
                    offers.append(offer)
                    new_on_page += 1
                print(f"  [justjoin] {search.get('name', url)} — strona {page}: {new_on_page} ofert")
                if new_on_page == 0:
                    break
        return offers

    def enrich(self, offer: Offer, client: PoliteClient) -> Offer:
        return _enrich(offer, client)
