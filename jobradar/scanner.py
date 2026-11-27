"""Pipeline skanowania: pobranie źródeł, deduplikacja, filtry, zapis i raport."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .config import AppContext, user_agent
from .db import OfferRecord, RadarDB
from .filters import FilterRules, evaluate
from .http import HttpError, PoliteClient, RobotsDisallowed
from .models import FilterDecision, Offer
from .normalize import ascii_fold
from .report import render_report
from .sources import SOURCES


@dataclass(slots=True)
class ScanResult:
    found: int = 0
    accepted: int = 0
    rejected: int = 0
    new: int = 0
    expired: int = 0
    duplicates: int = 0
    errors: list[str] = field(default_factory=list)
    report_path: Path | None = None
    accepted_records: list[OfferRecord] = field(default_factory=list)
    new_accepted_keys: list[str] = field(default_factory=list)


def _company_key(value: str) -> str:
    text = ascii_fold(value)
    text = re.sub(r"\b(sp|spolka|spółka|z|o|o\.o|s\.a|sa|gmbh|ltd|inc|llc)\b", " ", text)
    return re.sub(r"[^a-z0-9]+", "", text)


def fingerprint(offer: Offer) -> str:
    title = re.sub(r"[^a-z0-9]+", "", ascii_fold(offer.title))
    return f"{_company_key(offer.company)}|{title}"


class Scanner:
    def __init__(self, ctx: AppContext, db: RadarDB, *, log=print) -> None:
        self.ctx = ctx
        self.db = db
        self.log = log
        self.config = ctx.config
        self.rules = FilterRules.from_config(self.config.get("filters"), ctx.profile)

    def _client(self) -> PoliteClient:
        return PoliteClient(
            user_agent(self.config, self.ctx.profile),
            delay_seconds=float(self.config.get("request_delay_seconds", 1.5)),
            timeout=int(self.config.get("request_timeout_seconds", 25)),
            retries=int(self.config.get("request_retries", 3)),
            respect_robots=bool(self.config.get("respect_robots", True)),
            cache_dir=self.ctx.paths.db.parent / "http-cache",
            cache_ttl_seconds=int(self.config.get("cache_ttl_seconds", 900)),
            log=self.log,
        )

    def scan(self) -> ScanResult:
        started_at = datetime.now(UTC).isoformat(timespec="seconds")
        result = ScanResult()
        client = self._client()
        collected: list[Offer] = []

        try:
            for name, source in SOURCES.items():
                cfg = self.ctx.source_cfg(name)
                if not cfg.get("enabled"):
                    self.log(f"--- pomijam źródło: {name} (wyłączone) ---")
                    continue
                self.log(f"--- sprawdzam źródło: {name} ---")
                try:
                    offers = source.collect(cfg, client)
                except RobotsDisallowed as exc:
                    message = f"{name}: {exc}"
                    result.errors.append(message)
                    self.log(f"  [robots] {message}")
                    continue
                except HttpError as exc:
                    message = f"{name}: {exc}"
                    result.errors.append(message)
                    self.log(f"  [http] {message}")
                    continue
                except Exception as exc:  # źródło nie może wywalić całego skanu
                    message = f"{name}: {type(exc).__name__}: {exc}"
                    result.errors.append(message)
                    self.log(f"  [błąd] {message}")
                    continue
                self.log(f"  [ {name} ] ofert na stronach: {len(offers)}")
                collected.extend(offers)
        finally:
            self.log(
                f"  [http] requestów: {client.request_count}, z cache: {client.cache_hits}"
            )
            client.close()

        result.found = len(collected)
        max_age = int(self.config.get("max_age_days", 0))
        now = datetime.now(UTC)

        evaluated: list[tuple[Offer, FilterDecision]] = []
        for offer in collected:
            if max_age and offer.published_at and (now - offer.published_at).days > max_age:
                continue
            evaluated.append((offer, evaluate(offer, self.rules)))

        # Ten sam wakat bywa na kilku portalach — wybieramy najlepszą wersję,
        # ale dopiero po filtrach, żeby odrzucona kopia nie przesłoniła trafionej.
        groups: dict[str, list[tuple[Offer, FilterDecision]]] = {}
        for pair in evaluated:
            groups.setdefault(fingerprint(pair[0]), []).append(pair)

        result.duplicates = len(evaluated) - len(groups)
        seen_ids: list[str] = []
        for group in groups.values():
            offer, decision = max(
                group,
                key=lambda pair: (pair[1].accepted, pair[1].score, len(pair[0].skills)),
            )
            seen_ids.append(offer.key)
            is_new = self.db.upsert_offer(
                offer,
                score=decision.score,
                accepted=decision.accepted,
                reasons=decision.reasons,
                matched_skills=decision.matched_skills,
            )
            result.new += int(is_new)
            if decision.accepted:
                result.accepted += 1
                if is_new:
                    result.new_accepted_keys.append(offer.key)
            else:
                result.rejected += 1

        result.expired = self.db.expire_missing(
            seen_ids,
            int(self.config.get("expire_after_days", 3)),
        )

        records = self.db.report_rows()
        result.accepted_records = [
            record for record in records if record.status not in {"rejected", "expired", "sent"}
        ]
        result.report_path = render_report(
            records,
            self.db.stats(),
            output=self.ctx.paths.reports / "latest.html",
            onsite_cities=self.rules.location.onsite_cities,
            new_keys=set(result.new_accepted_keys),
        )
        self.db.record_run(
            started_at=started_at,
            offers_found=result.found,
            offers_accepted=result.accepted,
            offers_new=result.new,
        )
        return result
