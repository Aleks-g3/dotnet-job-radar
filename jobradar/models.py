"""Modele danych wspólne dla wszystkich źródeł i etapów przetwarzania."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class Workplace(StrEnum):
    """Forma pracy deklarowana przez ofertę."""

    REMOTE = "remote"
    HYBRID = "hybrid"
    OFFICE = "office"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class Salary:
    """Widełki wynagrodzenia w jednej walucie i jednostce czasu."""

    min: int | None = None
    max: int | None = None
    currency: str = "PLN"
    period: str = "month"  # month | hour | day | year
    contract: str = ""  # b2b | uop | zlecenie

    def monthly_range(self) -> tuple[int, int] | None:
        """Przelicza widełki na miesięczne, o ile jednostka jest znana."""
        if self.min is None and self.max is None:
            return None
        low = self.min or self.max or 0
        high = self.max or self.min or 0
        if self.period == "hour":
            low, high = low * 168, high * 168
        elif self.period == "day":
            low, high = low * 21, high * 21
        elif self.period == "year":
            low, high = low // 12, high // 12
        elif self.period != "month":
            return None
        return low, high

    def describe(self) -> str:
        if self.min is None and self.max is None:
            return ""
        currency = self.currency or "PLN"
        suffix = {"hour": "/h", "day": "/d", "year": "/rok", "month": "/mies."}.get(self.period, "")
        contract = f" {self.contract.upper()}" if self.contract else ""
        if self.min and self.max and self.min != self.max:
            value = f"{self.min:,}–{self.max:,}".replace(",", " ")
        else:
            value = f"{(self.min or self.max):,}".replace(",", " ")
        return f"{value} {currency}{suffix}{contract}"


@dataclass(slots=True)
class Offer:
    """Znormalizowana oferta pracy niezależna od portalu źródłowego."""

    source: str
    external_id: str
    title: str
    company: str
    url: str
    description: str = ""
    city: str = ""
    cities: list[str] = field(default_factory=list)
    workplace: Workplace = Workplace.UNKNOWN
    seniority: str = ""
    skills: list[str] = field(default_factory=list)
    salary: Salary | None = None
    published_at: datetime | None = None
    apply_url: str | None = None
    apply_method: str = "portal"
    contact_email: str | None = None

    @property
    def key(self) -> str:
        return f"{self.source}:{self.external_id}"

    @property
    def location_label(self) -> str:
        if self.workplace == Workplace.REMOTE:
            return "zdalnie"
        cities = ", ".join(dict.fromkeys(c for c in self.cities if c and c.lower() != "remote"))
        if cities:
            return f"{cities} ({self.workplace.value})"
        return self.city or self.workplace.value

    @property
    def search_text(self) -> str:
        """Tekst używany do dopasowania ról i technologii."""
        parts = [self.title, " ".join(self.skills), self.description[:4000]]
        return "\n".join(p for p in parts if p)

    def summary(self) -> str:
        salary = f" | {self.salary.describe()}" if self.salary else ""
        return f"[{self.source}] {self.title} @ {self.company} | {self.location_label}{salary}"


@dataclass(slots=True)
class FilterDecision:
    """Wynik oceny oferty przez reguły ról, lokalizacji i stażu."""

    accepted: bool
    reasons: list[str] = field(default_factory=list)
    score: int = 0
    matched_skills: list[str] = field(default_factory=list)
