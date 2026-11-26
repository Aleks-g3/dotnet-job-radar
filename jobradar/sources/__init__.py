"""Rejestr źródeł — nowy portal wystarczy dodać tutaj."""
from __future__ import annotations

from .base import Source
from .bulldogjob import BulldogJob
from .justjoin import JustJoin
from .nofluffjobs import NoFluffJobs

SOURCES: dict[str, Source] = {
    "nofluffjobs": NoFluffJobs(),
    "justjoin": JustJoin(),
    "bulldogjob": BulldogJob(),
}

__all__ = ["SOURCES", "Source"]
