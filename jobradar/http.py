"""Klient HTTP z throttlingiem, retry, cache i poszanowaniem robots.txt."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import time
import urllib.robotparser
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

MAX_RESPONSE_BYTES = 30 * 1024 * 1024


class HttpError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, url: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.url = url


class RobotsDisallowed(HttpError):
    pass


def ensure_public_url(url: str) -> None:
    """Dopuszcza tylko publiczne http(s) — zabezpieczenie przed SSRF z danych portali."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise HttpError(f"Nieobsługiwany schemat URL: {url}", url=url)
    host = (parsed.hostname or "").lower()
    if not host:
        raise HttpError(f"Brak hosta w URL: {url}", url=url)
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal")):
        raise HttpError(f"Zablokowany adres lokalny: {url}", url=url)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
        raise HttpError(f"Zablokowany adres prywatny: {url}", url=url)


@dataclass(slots=True)
class Response:
    url: str
    status: int
    text: str

    def json(self) -> object:
        return json.loads(self.text)


class FileCache:
    """Prosty cache odpowiedzi na dysku — mniej requestów przy powtórnych skanach."""

    def __init__(self, directory: Path, ttl_seconds: int = 900) -> None:
        self.directory = directory
        self.ttl_seconds = ttl_seconds
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        return self.directory / f"{digest}.json"

    def get(self, url: str) -> str | None:
        path = self._path(url)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if payload.get("url") != url:
            return None
        if time.time() - float(payload.get("fetched_at", 0)) > self.ttl_seconds:
            return None
        return payload.get("text")

    def put(self, url: str, text: str) -> None:
        payload = {"url": url, "fetched_at": time.time(), "text": text}
        self._path(url).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class PoliteClient:
    """Sekwencyjny klient: jeden request na host w zadanym odstępie czasu."""

    def __init__(
        self,
        user_agent: str,
        *,
        delay_seconds: float = 1.5,
        timeout: int = 25,
        retries: int = 3,
        respect_robots: bool = True,
        cache_dir: Path | None = None,
        cache_ttl_seconds: int = 900,
        log=print,
    ) -> None:
        self.user_agent = user_agent
        self.delay_seconds = max(0.0, delay_seconds)
        self.timeout = timeout
        self.retries = max(0, retries)
        self.respect_robots = respect_robots
        self.log = log
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.6",
            }
        )
        self.cache = FileCache(cache_dir, cache_ttl_seconds) if cache_dir else None
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self.request_count = 0
        self.cache_hits = 0

    def get(self, url: str, *, headers: dict[str, str] | None = None, use_cache: bool = False) -> Response:
        ensure_public_url(url)
        if self.respect_robots and not self._robots_allowed(url):
            raise RobotsDisallowed(f"robots.txt nie zezwala na {url}", url=url)

        if use_cache and self.cache:
            cached = self.cache.get(url)
            if cached is not None:
                self.cache_hits += 1
                return Response(url=url, status=200, text=cached)

        response = self._request(url, headers=headers)
        if use_cache and self.cache and response.status == 200:
            self.cache.put(url, response.text)
        return response

    def close(self) -> None:
        self.session.close()

    def _request(self, url: str, *, headers: dict[str, str] | None) -> Response:
        attempt = 0
        while True:
            try:
                raw = self._fetch(url, headers=headers)
            except requests.RequestException as exc:
                if attempt >= self.retries:
                    raise HttpError(f"błąd sieci dla {url}: {type(exc).__name__}", url=url) from exc
                self._backoff(attempt, reason=type(exc).__name__)
                attempt += 1
                continue

            self.request_count += 1
            if raw.status_code == 200:
                if len(raw.content) > MAX_RESPONSE_BYTES:
                    raise HttpError(f"odpowiedź większa niż 30 MB: {url}", url=url)
                return Response(url=raw.url, status=200, text=raw.text)

            if raw.status_code in (429, 500, 502, 503, 504) and attempt < self.retries:
                retry_after = raw.headers.get("Retry-After")
                self._backoff(attempt, reason=f"HTTP {raw.status_code}", retry_after=retry_after)
                attempt += 1
                continue

            if raw.status_code in (401, 403):
                raise HttpError(
                    f"portal odrzucił request (HTTP {raw.status_code}). "
                    f"Odczekaj, zmniejsz częstotliwość lub sprawdź nagłówek user_agent w config.yaml.",
                    status=raw.status_code,
                    url=url,
                )
            raise HttpError(f"HTTP {raw.status_code} dla {url}", status=raw.status_code, url=url)

    def _fetch(self, url: str, *, headers: dict[str, str] | None):
        """Wykonuje request, walidując każdy krok przekierowania (ochrona przed SSRF)."""
        current = url
        for _ in range(4):
            ensure_public_url(current)
            host = urlparse(current).netloc
            self._throttle(host)
            raw = self.session.get(
                current,
                headers=headers,
                timeout=self.timeout,
                allow_redirects=False,
            )
            if raw.status_code in (301, 302, 303, 307, 308):
                location = raw.headers.get("Location")
                if not location:
                    raise HttpError(f"przekierowanie bez adresu: {current}", url=current)
                current = urljoin(current, location)
                continue
            return raw
        raise HttpError(f"zbyt wiele przekierowań: {url}", url=url)

    def _throttle(self, host: str) -> None:
        now = time.monotonic()
        last = self._last_request.get(host, 0.0)
        wait = self.delay_seconds - (now - last)
        if wait > 0:
            time.sleep(wait)
        self._last_request[host] = time.monotonic()

    def _backoff(self, attempt: int, *, reason: str, retry_after: str | None = None) -> None:
        delay = min(2 ** attempt * self.delay_seconds, 30)
        if retry_after and retry_after.isdigit():
            delay = min(float(retry_after), 60)
        self.log(f"  [http] {reason} — ponawiam za {delay:.0f}s")
        time.sleep(delay)

    def _robots_allowed(self, url: str) -> bool:
        parsed = urlparse(url)
        host_key = f"{parsed.scheme}://{parsed.netloc}"
        parser = self._robots.get(host_key)
        if parser is None:
            parser = urllib.robotparser.RobotFileParser()
            robots_url = f"{host_key}/robots.txt"
            try:
                response = self._fetch(robots_url, headers=None)
                if response.status_code == 200:
                    parser.parse(response.text.splitlines())
                else:
                    parser.parse([])
            except (requests.RequestException, HttpError):
                parser.parse([])
            self._robots[host_key] = parser
        return parser.can_fetch("*", url)
