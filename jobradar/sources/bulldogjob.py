"""Źródło: Bulldogjob — karty z listingu + JSON-LD JobPosting do opisu oferty."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..http import PoliteClient
from ..models import Offer, Salary, Workplace
from ..normalize import ascii_fold, normalize_seniority
from ..utils import choose_contact_email, find_apply_url, find_emails, html_links, parse_datetime, strip_html
from .base import is_remote_posting, job_posting, location_name, with_page

SOURCE = "bulldogjob"
BASE_URL = "https://bulldogjob.pl"
_OFFER_HREF_RE = re.compile(r"/companies/jobs/(\d+)-([a-z0-9\-]+)$", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\d[\d\s]*")


def _parse_salary(text: str) -> Salary | None:
    numbers = [int(value.replace(" ", "")) for value in _NUMBER_RE.findall(text or "") if value.strip()]
    if not numbers:
        return None
    low, high = min(numbers), max(numbers)
    if low == high:
        low = high = numbers[0]
    period = "hour" if re.search(r"(/h|godz|hour)", text, re.IGNORECASE) else "month"
    contract = ""
    if "b2b" in text.lower():
        contract = "b2b"
    elif re.search(r"(uop|umow[aę] o pracę)", text, re.IGNORECASE):
        contract = "uop"
    return Salary(min=low, max=high, currency="PLN", period=period, contract=contract)


def _workplace(cities: list[str]) -> Workplace:
    keys = {ascii_fold(city).strip() for city in cities}
    has_remote = any(key in {"remote", "zdalnie", "zdalna"} or key.startswith("remote ") for key in keys)
    has_office = any(key not in {"remote", "zdalnie", "zdalna"} for key in keys)
    if has_remote and has_office:
        return Workplace.HYBRID
    if has_remote:
        return Workplace.REMOTE
    if has_office:
        return Workplace.OFFICE
    return Workplace.UNKNOWN


def offers_from_html(html: str) -> list[Offer]:
    """Czyta karty ofert z listingu (tytuł, firma, miasto, widełki, technologie)."""
    soup = BeautifulSoup(html, "lxml")
    offers: dict[str, Offer] = {}
    for anchor in soup.select('a[href*="/companies/jobs/"]'):
        href = anchor.get("href") or ""
        match = _OFFER_HREF_RE.search(href)
        if not match:
            continue
        title_tag = anchor.find("h3")
        if not title_tag:
            continue
        external_id, slug = match.groups()
        title = title_tag.get_text(" ", strip=True)
        company_tag = anchor.select_one("div[class*='text-xxs']")
        company = company_tag.get_text(" ", strip=True) if company_tag else ""

        details = anchor.select_one("div[class*='details']")
        detail_texts = [item.get_text(" ", strip=True) for item in details.find_all("span")] if details else []
        location_tokens = [
            text
            for text in detail_texts
            if not re.search(r"(umow|b2b|uop|contract|junior|mid|senior|lead|regular|intern|praktyk)", text, re.I)
        ]
        location_text = location_tokens[0] if location_tokens else ""
        seniority = normalize_seniority(" ".join(detail_texts))

        salary_tag = anchor.select_one("div[class*='salary']")
        salary = _parse_salary(salary_tag.get_text(" ", strip=True) if salary_tag else "")

        skills_tag = anchor.select_one("div[class*='tags']")
        skills = [item.get_text(" ", strip=True) for item in skills_tag.find_all("span")] if skills_tag else []

        cities = [part.strip() for part in re.split(r"[,;/]", location_text) if part.strip()]
        offer = Offer(
            source=SOURCE,
            external_id=external_id,
            title=title,
            company=company,
            url=urljoin(BASE_URL, href),
            city=cities[0] if cities else "",
            cities=cities,
            workplace=_workplace(cities),
            seniority=seniority,
            skills=[skill for skill in skills if skill],
            salary=salary,
        )
        offers.setdefault(offer.key, offer)
    return list(offers.values())


def apply_posting(offer: Offer, posting: dict[str, Any]) -> Offer:
    """Uzupełnia ofertę opisem i szczegółami ze strony oferty (JSON-LD)."""
    raw_description = str(posting.get("description") or "")
    offer.description = strip_html(raw_description)
    organization = posting.get("hiringOrganization") or {}
    if isinstance(organization, dict) and organization.get("name") and not offer.company:
        offer.company = str(organization["name"]).strip()
    offer.published_at = parse_datetime(posting.get("datePosted")) or offer.published_at

    job_location = posting.get("jobLocation")
    locations = job_location if isinstance(job_location, list) else [job_location]
    cities = [location_name(item) for item in locations if location_name(item)]
    if cities:
        offer.cities = list(dict.fromkeys([*cities, *offer.cities]))
        if not offer.city:
            offer.city = cities[0]

    if is_remote_posting(posting):
        offer.workplace = Workplace.REMOTE

    skills = posting.get("skills")
    if isinstance(skills, str) and skills:
        offer.skills = [skill.strip() for skill in skills.split(",") if skill.strip()]

    emails = find_emails(offer.description)
    chosen = choose_contact_email(emails, offer.description, allow_personal=True)
    if chosen:
        offer.contact_email = chosen
        offer.apply_method = "email"
    apply_url = find_apply_url(raw_description, extra_urls=html_links(raw_description))
    if apply_url:
        offer.apply_url = apply_url
        offer.apply_method = "external"
    return offer


class BulldogJob:
    name = SOURCE

    def collect(self, cfg: dict, client: PoliteClient) -> list[Offer]:
        max_pages = max(1, int(cfg.get("max_pages", 1)))
        collected: dict[str, Offer] = {}
        for search in cfg.get("searches") or []:
            url = search.get("url")
            if not url:
                continue
            for page in range(1, max_pages + 1):
                page_url = url if page == 1 else with_page(url, page)
                response = client.get(page_url, use_cache=True)
                offers = offers_from_html(response.text)
                print(f"  [bulldogjob] {search.get('name', url)} — strona {page}: {len(offers)} ofert")
                if not offers:
                    break
                for offer in offers:
                    collected.setdefault(offer.key, offer)
        return list(collected.values())

    def enrich(self, offer: Offer, client: PoliteClient) -> Offer:
        posting = job_posting(client.get(offer.url, use_cache=True).text)
        return apply_posting(offer, posting) if posting else offer
