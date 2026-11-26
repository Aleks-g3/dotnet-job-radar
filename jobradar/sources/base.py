"""Wspólne helpery źródeł: JSON-LD, dane osadzone w HTML i paginacja."""
from __future__ import annotations

import json
import re
from typing import Any, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..http import PoliteClient
from ..models import Offer


class Source(Protocol):
    """Adapter pojedynczego portalu z ofertami pracy."""

    name: str

    def collect(self, cfg: dict, client: PoliteClient) -> list[Offer]: ...

    def enrich(self, offer: Offer, client: PoliteClient) -> Offer: ...


def with_page(url: str, page: int) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["page"] = str(page)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def json_ld_blocks(html: str) -> list[dict[str, Any]]:
    """Zwraca wszystkie obiekty JSON-LD (także spłaszczone z @graph i tablic)."""
    blocks: list[dict[str, Any]] = []
    for match in re.finditer(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.DOTALL | re.IGNORECASE
    ):
        payload = match.group(1).strip()
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            graph = item.get("@graph")
            if isinstance(graph, list):
                blocks.extend(node for node in graph if isinstance(node, dict))
            else:
                blocks.append(item)
    return blocks


def job_posting(html: str) -> dict[str, Any] | None:
    for block in json_ld_blocks(html):
        if str(block.get("@type", "")).lower() == "jobposting":
            return block
    return None


def flight_text(html: str) -> str:
    """Skleja payload React Server Components z atrybutów self.__next_f.push."""
    chunks: list[str] = []
    for match in re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html):
        try:
            chunks.append(json.loads(match.group(1)))
        except json.JSONDecodeError:
            continue
    return "".join(chunks)


def _decode_array_at(text: str, start: int) -> tuple[Any, int] | None:
    decoder = json.JSONDecoder()
    try:
        return decoder.raw_decode(text[start:])
    except json.JSONDecodeError:
        return None


def embedded_arrays(text: str, marker: str) -> list[list[Any]]:
    """Wyciąga kolejne tablice JSON występujące po `marker` (np. '"offers":')."""
    arrays: list[list[Any]] = []
    position = 0
    while True:
        found = text.find(marker, position)
        if found < 0:
            break
        bracket = text.find("[", found + len(marker))
        if bracket < 0:
            break
        decoded = _decode_array_at(text, bracket)
        if decoded and isinstance(decoded[0], list):
            arrays.append(decoded[0])
        position = bracket + 1
    return arrays


def location_name(value: Any) -> str:
    """Nazwa miasta z różnych wariantów jobLocation (dict lub lista)."""
    if isinstance(value, list):
        for item in value:
            name = location_name(item)
            if name:
                return name
        return ""
    if not isinstance(value, dict):
        return ""
    address = value.get("address")
    if isinstance(address, dict):
        for key in ("addressLocality", "name", "addressRegion"):
            if address.get(key):
                return str(address[key])
    return str(value.get("name") or "")


def is_remote_posting(posting: dict[str, Any]) -> bool:
    marker = str(posting.get("jobLocationType") or "").upper()
    if marker == "TELECOMMUTE":
        return True
    description = str(posting.get("description") or "").lower()
    return "fully remote" in description or "w pełni zdalna" in description
