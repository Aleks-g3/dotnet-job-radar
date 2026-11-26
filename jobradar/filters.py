"""Reguły dopasowania ofert: rola, technologia, lokalizacja i staż."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .labels import workplace_label
from .models import FilterDecision, Offer, Workplace
from .normalize import (
    any_city_in,
    detect_workplace_from_text,
    is_tricity,
    normalize_city,
    normalize_seniority,
)
from .utils import relative_days

DEFAULT_TITLE_TERMS = [
    "developer",
    "programista",
    "programistka",
    "software engineer",
    "engineer",
    "inżynier",
    "inzynier",
    "fullstack",
    "full-stack",
    "full stack",
    "backend",
    "back-end",
    "frontend",
    "front-end",
    "architekt",
    "architect",
    "tech lead",
    "lead",
]

DEFAULT_BLOCKED_TITLE_TERMS = [
    "tester",
    "test engineer",
    "qa",
    "sdet",
    "devops",
    "sre",
    "administrator",
    "admin",
    "support",
    "helpdesk",
    "analityk",
    "analyst",
    "scrum master",
    "project manager",
    "product manager",
    "kierownik projektu",
    "specjalista ds",
    "sprzedawca",
    "sprzedaż",
]

DEFAULT_DOTNET_SIGNALS = [
    ".net",
    "dotnet",
    "asp.net",
    "c#",
    "csharp",
    "blazor",
    "entity framework",
    "ef core",
    "wpf",
    "winforms",
    "maui",
    "xamarin",
    "razor",
    "microsoft dynamics",
]

DEFAULT_BLOCKED_STACKS = [
    "java",
    "python",
    "php",
    "node.js",
    "nodejs",
    "ruby",
    "golang",
    "go developer",
    "scala",
    "kotlin",
    "salesforce",
    "sharepoint",
    "sap ",
    "rust",
]

# .NET musi być osobnym tokenem — inaczej "internet" albo "netcompany" dałyby fałszywy traf.
_DOTNET_TITLE_RE = re.compile(
    r"(?<![a-z0-9])(?:\.net|dotnet|asp\.net|c#|csharp|blazor|wpf|winforms|maui|xamarin|razor)"
    r"(?![a-z0-9])",
    re.IGNORECASE,
)


@dataclass(slots=True)
class RoleRules:
    title_terms: list[str] = field(default_factory=lambda: list(DEFAULT_TITLE_TERMS))
    blocked_title_terms: list[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED_TITLE_TERMS))
    dotnet_signals: list[str] = field(default_factory=lambda: list(DEFAULT_DOTNET_SIGNALS))
    blocked_stacks: list[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED_STACKS))

    @classmethod
    def from_config(cls, cfg: dict | None) -> RoleRules:
        cfg = cfg or {}
        defaults = cls()
        return cls(
            title_terms=[t.lower() for t in cfg.get("title_terms", defaults.title_terms)],
            blocked_title_terms=[t.lower() for t in cfg.get("blocked_title_terms", defaults.blocked_title_terms)],
            dotnet_signals=[t.lower() for t in cfg.get("dotnet_signals", defaults.dotnet_signals)],
            blocked_stacks=[t.lower() for t in cfg.get("blocked_stacks", defaults.blocked_stacks)],
        )


@dataclass(slots=True)
class LocationRules:
    onsite_cities: list[str] = field(default_factory=lambda: ["Gdańsk", "Sopot"])
    allow_tricity: bool = False
    accept_remote: bool = True
    accept_hybrid: bool = True
    rejected_cities: list[str] = field(default_factory=list)

    @classmethod
    def from_config(cls, cfg: dict | None) -> LocationRules:
        cfg = cfg or {}
        defaults = cls()
        return cls(
            onsite_cities=cfg.get("onsite_cities", defaults.onsite_cities),
            allow_tricity=bool(cfg.get("allow_tricity", defaults.allow_tricity)),
            accept_remote=bool(cfg.get("accept_remote", defaults.accept_remote)),
            accept_hybrid=bool(cfg.get("accept_hybrid", defaults.accept_hybrid)),
            rejected_cities=cfg.get("rejected_cities", defaults.rejected_cities),
        )


@dataclass(slots=True)
class SeniorityRules:
    blocked: list[str] = field(default_factory=lambda: ["intern"])

    @classmethod
    def from_config(cls, cfg: dict | None) -> SeniorityRules:
        cfg = cfg or {}
        return cls(blocked=[normalize_seniority(s) or s.lower() for s in cfg.get("blocked", ["intern"])])


@dataclass(slots=True)
class FilterRules:
    role: RoleRules
    location: LocationRules
    seniority: SeniorityRules
    min_monthly_salary: int = 0
    profile_skills: list[str] = field(default_factory=list)

    @classmethod
    def from_config(cls, cfg: dict | None, profile: dict | None = None) -> FilterRules:
        cfg = cfg or {}
        profile = profile or {}
        return cls(
            role=RoleRules.from_config(cfg.get("role")),
            location=LocationRules.from_config(cfg.get("location")),
            seniority=SeniorityRules.from_config(cfg.get("seniority")),
            min_monthly_salary=int(cfg.get("min_monthly_salary") or 0),
            profile_skills=list(profile.get("skills") or []),
        )


def _contains_any(text: str, terms: list[str]) -> bool:
    return any(term in text for term in terms if term)


def _contains_blocked_term(text: str, terms: list[str]) -> bool:
    """Dopasowanie całych słów — 'qa' nie może łapać 'Qatar', 'test' nie 'contest'."""
    for term in terms:
        cleaned = term.strip()
        if cleaned and re.search(rf"(?<![a-z0-9]){re.escape(cleaned)}(?![a-z0-9])", text):
            return True
    return False


def has_dotnet_signal(text: str) -> bool:
    return bool(_DOTNET_TITLE_RE.search(text or ""))


def resolve_workplace(offer: Offer) -> Workplace:
    if offer.workplace != Workplace.UNKNOWN:
        return offer.workplace
    return detect_workplace_from_text(offer.description) or Workplace.UNKNOWN


def _cities_label(cities: list[str]) -> str:
    unique = [city for city in dict.fromkeys(cities) if city and normalize_city(city) != "remote"]
    return ", ".join(unique) or "brak miasta"


def evaluate_location(offer: Offer, rules: LocationRules) -> tuple[bool, str]:
    workplace = resolve_workplace(offer)
    cities = [c for c in [*offer.cities, offer.city] if c]
    onsite_ok = any_city_in(cities, rules.onsite_cities)
    matched_city = next((city for city in cities if any_city_in([city], rules.onsite_cities)), "")
    if rules.allow_tricity and (is_tricity(cities) or any_city_in(cities, ["Gdynia"])):
        onsite_ok = True
        matched_city = matched_city or next((city for city in cities if any_city_in([city], ["Gdynia"])), "")
    if rules.rejected_cities and any_city_in(cities, rules.rejected_cities) and not onsite_ok:
        return False, f"lokalizacja wykluczona ({_cities_label(cities)})"

    if workplace == Workplace.REMOTE:
        if not rules.accept_remote:
            return False, "oferta zdalna, a zdalna jest wyłączona w konfiguracji"
        return True, "praca zdalna"

    if workplace in (Workplace.OFFICE, Workplace.HYBRID):
        allowed = ", ".join(rules.onsite_cities)
        if onsite_ok and (workplace == Workplace.OFFICE or rules.accept_hybrid):
            return True, f"{workplace_label(workplace.value)} w dozwolonej lokalizacji ({matched_city})"
        return False, f"{workplace_label(workplace.value)} poza dozwoloną lokalizacją ({allowed}; jest: {_cities_label(cities)})"

    if onsite_ok:
        return True, f"lokalizacja biurowa bez oznaczenia formy ({matched_city})"
    return False, f"nieznana forma pracy i lokalizacja poza Gdańskiem/Sopotem ({_cities_label(cities)})"


def evaluate_role(offer: Offer, rules: RoleRules) -> tuple[bool, str]:
    title = (offer.title or "").lower()
    # "Azure DevOps" to technologia, nie rola — nie może blokować tytułu.
    blocklist_title = re.sub(r"azure\s+devops", " ", title)
    skills = " ".join(offer.skills).lower()
    description = (offer.description or "")[:5000].lower()

    if not _contains_any(title, rules.title_terms):
        return False, f"tytuł nie wskazuje roli deweloperskiej: {offer.title!r}"
    if _contains_blocked_term(blocklist_title, rules.blocked_title_terms):
        return False, f"rola wykluczona: {offer.title!r}"

    title_signal = has_dotnet_signal(title)
    skills_signal = has_dotnet_signal(skills)
    description_signal = description.count(".net") + description.count("c#") >= 2 and has_dotnet_signal(description)

    if not (title_signal or skills_signal or description_signal):
        return False, "brak .NET/C# w tytule, umiejętnościach ani opisie"

    if not (title_signal or skills_signal) and _contains_any(title, rules.blocked_stacks):
        return False, f"inny wiodący stack w tytule: {offer.title!r}"

    if title_signal:
        return True, "tytuł zawiera .NET/C#"
    if skills_signal:
        return True, "umiejętności zawierają .NET/C#"
    return True, "tylko opis zawiera .NET/C# (słaby sygnał)"


def evaluate_seniority(offer: Offer, rules: SeniorityRules) -> tuple[bool, str]:
    if not rules.blocked:
        return True, ""
    seniority = normalize_seniority(offer.seniority) or normalize_seniority(offer.title)
    if seniority and seniority in rules.blocked:
        return False, f"poziom stanowiska wykluczony: {seniority}"
    return True, ""


def _matched_skills(offer: Offer, profile_skills: list[str]) -> list[str]:
    wanted = [s.strip().lower() for s in profile_skills if s]
    if not wanted:
        return []
    matched = []
    for skill in offer.skills:
        low = skill.lower()
        if any(w in low or low in w for w in wanted):
            matched.append(skill)
    return list(dict.fromkeys(matched))


def _score(offer: Offer, workplace: Workplace, matched: list[str], rules: FilterRules) -> int:
    title = (offer.title or "").lower()
    skills = " ".join(offer.skills).lower()
    score = 25
    if has_dotnet_signal(title):
        score += 28
    elif has_dotnet_signal(skills):
        score += 18
    else:
        score += 6

    score += min(len(matched) * 4, 12)

    if workplace == Workplace.REMOTE:
        score += 7
    elif workplace == Workplace.HYBRID:
        score += 5

    if offer.salary:
        score += 4
        monthly = offer.salary.monthly_range()
        if monthly and rules.min_monthly_salary and monthly[1] >= rules.min_monthly_salary:
            score += 3

    days = relative_days(offer.published_at)
    if days is not None:
        if days <= 2:
            score += 5
        elif days <= 7:
            score += 3

    if normalize_seniority(offer.seniority) in {"mid", "senior"}:
        score += 3

    return max(0, min(score, 100))


def evaluate(offer: Offer, rules: FilterRules) -> FilterDecision:
    role_ok, role_reason = evaluate_role(offer, rules.role)
    if not role_ok:
        return FilterDecision(accepted=False, reasons=[role_reason])

    location_ok, location_reason = evaluate_location(offer, rules.location)
    if not location_ok:
        return FilterDecision(accepted=False, reasons=[location_reason])

    seniority_ok, seniority_reason = evaluate_seniority(offer, rules.seniority)
    if not seniority_ok:
        return FilterDecision(accepted=False, reasons=[seniority_reason])

    monthly = offer.salary.monthly_range() if offer.salary else None
    if rules.min_monthly_salary and monthly and monthly[1] < rules.min_monthly_salary:
        return FilterDecision(
            accepted=False,
            reasons=[f"widełki poniżej minimum ({monthly[1]} PLN < {rules.min_monthly_salary} PLN)"],
        )

    workplace = resolve_workplace(offer)
    matched = _matched_skills(offer, rules.profile_skills)
    reasons = [reason for reason in (role_reason, location_reason, seniority_reason) if reason]
    return FilterDecision(
        accepted=True,
        reasons=reasons,
        score=_score(offer, workplace, matched, rules),
        matched_skills=matched,
    )
