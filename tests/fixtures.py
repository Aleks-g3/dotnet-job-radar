"""Fabryki danych testowych — bez sieci i bez prawdziwych danych osobowych."""
from __future__ import annotations

import json
from datetime import UTC, datetime

from jobradar.models import Offer, Salary, Workplace


def offer(
    *,
    title: str = ".NET Developer",
    company: str = "Acme",
    city: str = "Gdańsk",
    cities: list[str] | None = None,
    workplace: Workplace = Workplace.OFFICE,
    skills: list[str] | None = None,
    description: str = "",
    salary: Salary | None = None,
    source: str = "test",
    external_id: str = "1",
    contact_email: str | None = None,
) -> Offer:
    return Offer(
        source=source,
        external_id=external_id,
        title=title,
        company=company,
        url=f"https://example.test/{external_id}",
        description=description,
        city=city,
        cities=cities if cities is not None else [city],
        workplace=workplace,
        skills=skills if skills is not None else ["C#", ".NET"],
        salary=salary,
        published_at=datetime.now(UTC),
        contact_email=contact_email,
    )


def nofluffjobs_html(postings: list[dict]) -> str:
    state = {"some-hash": {"postings": postings, "totalCount": len(postings)}}
    payload = json.dumps(state, ensure_ascii=False)
    return f'<html><head><script id="serverApp-state" type="application/json">{payload}</script></head><body></body></html>'


def justjoin_html(offers: list[dict]) -> str:
    flight = json.dumps({"offers": offers}, ensure_ascii=False)
    literal = json.dumps("1:" + flight)  # tak jak robi Next.js: string w argumencie push
    return f'<html><body><script>self.__next_f.push([1,{literal}])</script></body></html>'


def bulldogjob_card_html(
    *,
    external_id: str = "123",
    slug: str = "123-net-developer-gdansk-acme",
    title: str = ".NET Developer",
    company: str = "Acme",
    location: str = "Gdańsk",
    seniority: str = "Mid",
    tags: tuple[str, ...] = ("C#", ".NET", "Azure"),
) -> str:
    tag_html = "".join(f"<span>{tag}</span>" for tag in tags)
    return f"""
    <a class="JobListItem_item__fYh8y" href="https://bulldogjob.pl/companies/jobs/{external_id}-{slug}">
      <div class="JobListItem_item__logo__x"><img alt="{company}"></div>
      <div class="JobListItem_item__title__x">
        <h3 class="break-words">{title}</h3>
        <div class="mt-2 flex items-center"><div class="text-xxs uppercase">{company}</div></div>
      </div>
      <div class="JobListItem_item__details__x">
        <div><span>{location}</span></div>
        <div><span>Umowa o pracę</span></div>
        <div><span>{seniority}</span></div>
      </div>
      <div class="JobListItem_item__salary__x">18 000 – 24 000 PLN</div>
      <div class="JobListItem_item__tags__x">{tag_html}</div>
    </a>
    """
