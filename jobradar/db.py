"""Repozytorium stanu w SQLite: oferty, decyzje i wysłane aplikacje."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .models import Offer, Salary, Workplace

_SCHEMA = """
CREATE TABLE IF NOT EXISTS offers (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    url TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    cities TEXT NOT NULL DEFAULT '[]',
    workplace TEXT NOT NULL DEFAULT 'unknown',
    seniority TEXT NOT NULL DEFAULT '',
    skills TEXT NOT NULL DEFAULT '[]',
    salary TEXT,
    published_at TEXT,
    apply_url TEXT,
    apply_method TEXT NOT NULL DEFAULT 'portal',
    contact_email TEXT,
    score INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'new',
    reasons TEXT NOT NULL DEFAULT '[]',
    matched_skills TEXT NOT NULL DEFAULT '[]',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
    offer_id TEXT PRIMARY KEY REFERENCES offers(id),
    status TEXT NOT NULL,
    channel TEXT NOT NULL,
    package_dir TEXT,
    subject TEXT,
    body TEXT,
    recipient TEXT,
    created_at TEXT NOT NULL,
    approved_at TEXT,
    sent_at TEXT,
    message_id TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    offers_found INTEGER NOT NULL,
    offers_accepted INTEGER NOT NULL,
    offers_new INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_offers_status ON offers(status);
CREATE INDEX IF NOT EXISTS idx_offers_score ON offers(score DESC);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(slots=True)
class OfferRecord:
    offer: Offer
    score: int = 0
    status: str = "new"
    reasons: list[str] = field(default_factory=list)
    matched_skills: list[str] = field(default_factory=list)
    first_seen: str = ""
    application: dict[str, Any] | None = None


class RadarDB:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA secure_delete=ON")
        self.connection.executescript(_SCHEMA)
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    # --- oferty ---------------------------------------------------------
    def upsert_offer(
        self,
        offer: Offer,
        *,
        score: int,
        accepted: bool,
        reasons: list[str],
        matched_skills: list[str],
    ) -> bool:
        """Zapisuje ofertę. Zwraca True, gdy oferta jest nowa w bazie."""
        existing = self.connection.execute("SELECT status FROM offers WHERE id = ?", (offer.key,)).fetchone()
        status = "accepted" if accepted else "rejected"
        if existing and existing["status"] not in {"new", "accepted", "rejected", "expired"}:
            status = existing["status"]
        now = _now()
        payload = {
            "id": offer.key,
            "source": offer.source,
            "external_id": offer.external_id,
            "title": offer.title,
            "company": offer.company,
            "url": offer.url,
            "description": offer.description,
            "city": offer.city,
            "cities": json.dumps(offer.cities, ensure_ascii=False),
            "workplace": offer.workplace.value,
            "seniority": offer.seniority,
            "skills": json.dumps(offer.skills, ensure_ascii=False),
            "salary": json.dumps(asdict(offer.salary) if offer.salary else None, ensure_ascii=False),
            "published_at": offer.published_at.isoformat() if offer.published_at else None,
            "apply_url": offer.apply_url,
            "apply_method": offer.apply_method,
            "contact_email": offer.contact_email,
            "score": score,
            "status": status,
            "reasons": json.dumps(reasons, ensure_ascii=False),
            "matched_skills": json.dumps(matched_skills, ensure_ascii=False),
            "first_seen": now,
            "last_seen": now,
        }
        columns = ", ".join(payload)
        placeholders = ", ".join(f":{key}" for key in payload)
        updates = ", ".join(
            f"{key} = excluded.{key}"
            for key in payload
            if key not in {"id", "first_seen"}
        )
        self.connection.execute(
            f"INSERT INTO offers ({columns}) VALUES ({placeholders}) "
            f"ON CONFLICT(id) DO UPDATE SET {updates}",
            payload,
        )
        self.connection.commit()
        return existing is None

    def set_status(self, offer_id: str, status: str) -> None:
        self.connection.execute("UPDATE offers SET status = ? WHERE id = ?", (status, offer_id))
        self.connection.commit()

    def expire_missing(self, seen_ids: list[str], after_days: int) -> int:
        """Oznacza jako wygasłe oferty, których nie było na portalach od N dni."""
        if not seen_ids or after_days <= 0:
            return 0
        cutoff = (datetime.now(UTC) - timedelta(days=after_days)).isoformat(timespec="seconds")
        placeholders = ", ".join("?" for _ in seen_ids)
        cursor = self.connection.execute(
            f"UPDATE offers SET status = 'expired' "
            f"WHERE status IN ('accepted', 'new') AND last_seen < ? AND id NOT IN ({placeholders})",
            [cutoff, *seen_ids],
        )
        self.connection.commit()
        return cursor.rowcount

    def get_offer(self, offer_id: str) -> OfferRecord | None:
        row = self.connection.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchone()
        return self._to_record(row) if row else None

    def find_offer_id(self, query: str) -> str | None:
        """Pozwala podać w CLI skrócony fragment ID zamiast pełnego klucza."""
        exact = self.connection.execute("SELECT id FROM offers WHERE id = ?", (query,)).fetchone()
        if exact:
            return exact["id"]
        rows = self.connection.execute(
            "SELECT id FROM offers WHERE id LIKE ? ORDER BY id", (f"%{query}%",)
        ).fetchall()
        if len(rows) == 1:
            return rows[0]["id"]
        return None

    def offers(
        self,
        *,
        statuses: Iterable[str] | None = None,
        limit: int | None = None,
        accepted_only: bool = False,
    ) -> list[OfferRecord]:
        query = "SELECT * FROM offers"
        params: list[Any] = []
        clauses: list[str] = []
        if statuses:
            values = list(statuses)
            clauses.append(f"status IN ({', '.join('?' for _ in values)})")
            params.extend(values)
        if accepted_only:
            clauses.append("status NOT IN ('rejected', 'expired')")
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY score DESC, COALESCE(published_at, last_seen) DESC"
        if limit:
            query += " LIMIT ?"
            params.append(limit)
        rows = self.connection.execute(query, params).fetchall()
        return [self._to_record(row) for row in rows]

    def offers_for_application(self, limit: int = 5) -> list[OfferRecord]:
        rows = self.connection.execute(
            """
            SELECT o.* FROM offers o
            LEFT JOIN applications a ON a.offer_id = o.id
            WHERE o.status = 'accepted' AND a.offer_id IS NULL
            ORDER BY o.score DESC, o.last_seen DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [self._to_record(row) for row in rows]

    # --- aplikacje ------------------------------------------------------
    def save_application(
        self,
        offer_id: str,
        *,
        status: str,
        channel: str,
        package_dir: str | None = None,
        subject: str | None = None,
        body: str | None = None,
        recipient: str | None = None,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO applications (offer_id, status, channel, package_dir, subject, body, recipient, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(offer_id) DO UPDATE SET
                status = excluded.status,
                channel = excluded.channel,
                package_dir = excluded.package_dir,
                subject = excluded.subject,
                body = excluded.body,
                recipient = excluded.recipient
            """,
            (offer_id, status, channel, package_dir, subject, body, recipient, _now()),
        )
        self.connection.commit()

    def update_application(self, offer_id: str, **fields: Any) -> None:
        allowed = {"status", "channel", "package_dir", "subject", "body", "recipient", "approved_at", "sent_at", "message_id", "error"}
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key in updates)
        self.connection.execute(
            f"UPDATE applications SET {assignments} WHERE offer_id = ?",
            [*updates.values(), offer_id],
        )
        self.connection.commit()

    def application(self, offer_id: str) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM applications WHERE offer_id = ?", (offer_id,)).fetchone()
        return dict(row) if row else None

    def applications(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self.connection.execute(
                "SELECT * FROM applications WHERE status = ? ORDER BY created_at DESC", (status,)
            ).fetchall()
        else:
            rows = self.connection.execute("SELECT * FROM applications ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]

    def sent_today(self, channel: str = "email") -> int:
        today = datetime.now(UTC).date().isoformat()
        row = self.connection.execute(
            "SELECT COUNT(*) AS n FROM applications WHERE status = 'sent' AND channel = ? AND sent_at LIKE ?",
            (channel, f"{today}%"),
        ).fetchone()
        return int(row["n"])

    def mark_sent(self, offer_id: str, *, message_id: str) -> None:
        now = _now()
        self.update_application(offer_id, status="sent", sent_at=now, message_id=message_id)
        self.set_status(offer_id, "sent")

    def mark_applied_manually(self, offer_id: str, *, channel: str = "manual") -> None:
        now = _now()
        self.update_application(offer_id, status="sent", channel=channel, sent_at=now)
        self.set_status(offer_id, "sent")

    def mark_manual(self, offer_id: str, *, package_dir: str) -> None:
        self.save_application(offer_id, status="manual", channel="manual", package_dir=package_dir)
        self.set_status(offer_id, "manual")

    # --- raport i statystyki -------------------------------------------
    def report_rows(self) -> list[OfferRecord]:
        rows = self.connection.execute(
            """
            SELECT o.*, a.status AS app_status, a.channel AS app_channel, a.package_dir AS app_package,
                   a.recipient AS app_recipient, a.sent_at AS app_sent_at, a.error AS app_error
            FROM offers o
            LEFT JOIN applications a ON a.offer_id = o.id
            ORDER BY CASE o.status WHEN 'rejected' THEN 2 WHEN 'expired' THEN 1 ELSE 0 END,
                     o.score DESC, o.last_seen DESC
            """
        ).fetchall()
        records = []
        for row in rows:
            record = self._to_record(row)
            if row["app_status"]:
                record.application = {
                    "status": row["app_status"],
                    "channel": row["app_channel"],
                    "package_dir": row["app_package"],
                    "recipient": row["app_recipient"],
                    "sent_at": row["app_sent_at"],
                    "error": row["app_error"],
                }
            records.append(record)
        return records

    def stats(self) -> dict[str, int]:
        rows = self.connection.execute("SELECT status, COUNT(*) AS n FROM offers GROUP BY status").fetchall()
        stats = {row["status"]: int(row["n"]) for row in rows}
        stats["matched"] = int(
            self.connection.execute(
                "SELECT COUNT(*) AS n FROM offers WHERE status NOT IN ('rejected', 'expired')"
            ).fetchone()["n"]
        )
        stats["applications_sent"] = int(
            self.connection.execute("SELECT COUNT(*) AS n FROM applications WHERE status = 'sent'").fetchone()["n"]
        )
        stats["applications_pending"] = int(
            self.connection.execute(
                "SELECT COUNT(*) AS n FROM applications WHERE status IN ('prepared', 'approved')"
            ).fetchone()["n"]
        )
        return stats

    def record_run(self, *, started_at: str, offers_found: int, offers_accepted: int, offers_new: int) -> None:
        self.connection.execute(
            "INSERT INTO runs (started_at, finished_at, offers_found, offers_accepted, offers_new) "
            "VALUES (?, ?, ?, ?, ?)",
            (started_at, _now(), offers_found, offers_accepted, offers_new),
        )
        self.connection.commit()

    def last_run(self) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    # --- mapowanie ------------------------------------------------------
    def _to_record(self, row: sqlite3.Row) -> OfferRecord:
        salary_data = json.loads(row["salary"]) if row["salary"] else None
        offer = Offer(
            source=row["source"],
            external_id=row["external_id"],
            title=row["title"],
            company=row["company"],
            url=row["url"],
            description=row["description"],
            city=row["city"],
            cities=json.loads(row["cities"] or "[]"),
            workplace=Workplace(row["workplace"]),
            seniority=row["seniority"],
            skills=json.loads(row["skills"] or "[]"),
            salary=Salary(**salary_data) if salary_data else None,
            published_at=datetime.fromisoformat(row["published_at"]) if row["published_at"] else None,
            apply_url=row["apply_url"],
            apply_method=row["apply_method"],
            contact_email=row["contact_email"],
        )
        return OfferRecord(
            offer=offer,
            score=int(row["score"]),
            status=row["status"],
            reasons=json.loads(row["reasons"] or "[]"),
            matched_skills=json.loads(row["matched_skills"] or "[]"),
            first_seen=row["first_seen"],
        )
