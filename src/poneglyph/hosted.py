"""Hosted mode: what changes when Poneglyph runs as a public HTTP server.

Run locally, Poneglyph reads the user's own files and keeps its cache forever.
Run as a hosted server (``poneglyph serve``), it is shared by many people, so:

  * it only parses http(s) URLs, and refuses ones that point at private or
    internal addresses (so nobody can make the server fetch its own metadata
    service or anything else on its network);
  * downloads stop at the parsing service's size limit instead of 200 MB;
  * each client IP gets a limited number of uploads per hour, and uploads to
    SoMark's free API share a daily cap;
  * a user can send their own SoMark key in the X-SoMark-Key header, and their
    documents then go to SoMark's paid API under their own account;
  * list_documents shows only what the current session parsed;
  * cached results are deleted after PONEGLYPH_RETENTION_HOURS (default 24).
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
import time
from collections import OrderedDict, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx2 as httpx

MAX_REDIRECTS = 5
ALLOWED_PORTS = {None, 80, 443}


class HostedError(Exception):
    """A request the hosted server refuses, with a message for the user."""


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _int(name: str, default: int) -> int:
    raw = _env(name)
    return default if raw is None else int(raw)


def _flag(name: str, default: bool) -> bool:
    raw = _env(name)
    return default if raw is None else raw.lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class HostedConfig:
    enabled: bool
    uploads_per_hour: int  # per client IP, free API
    key_uploads_per_hour: int  # per client IP, own SoMark key
    free_uploads_per_day: int  # whole server, free API
    max_active_parses: int  # parse_document calls running at once
    retention_hours: float
    allow_free_api: bool  # False: every user must send a SoMark key
    allow_private_urls: bool  # tests only: lets the mock server on localhost through

    @classmethod
    def from_env(cls) -> "HostedConfig":
        return cls(
            enabled=_flag("PONEGLYPH_HOSTED", False),
            uploads_per_hour=_int("PONEGLYPH_UPLOADS_PER_HOUR", 10),
            key_uploads_per_hour=_int("PONEGLYPH_KEY_UPLOADS_PER_HOUR", 60),
            free_uploads_per_day=_int("PONEGLYPH_FREE_UPLOADS_PER_DAY", 200),
            max_active_parses=_int("PONEGLYPH_MAX_ACTIVE_PARSES", 4),
            retention_hours=float(_env("PONEGLYPH_RETENTION_HOURS") or 24),
            allow_free_api=_flag("PONEGLYPH_ALLOW_FREE_API", True),
            allow_private_urls=_flag("PONEGLYPH_ALLOW_PRIVATE_URLS", False),
        )


def header(headers, name: str) -> str | None:
    """A request header, ignoring blanks and unfilled plugin placeholders such as
    ${user_config.somark_api_key}, which Claude Code may send as-is when the
    user left the setting empty."""
    if not headers:
        return None
    value = (headers.get(name) or "").strip()
    if not value or value.startswith("${"):
        return None
    return value


def client_ip(headers) -> str:
    """The caller's IP. The server listens only on 127.0.0.1 behind Caddy, which
    replaces X-Forwarded-For with the real client address, so the last entry is
    the one Caddy wrote."""
    forwarded = header(headers, "x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return "unknown"


class RateLimiter:
    """Counts events per key in a sliding window. In memory: a restart resets it,
    which is fine for a single small server."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._windows: dict[str, float] = {}

    def check(self, key: str, limit: int, window: float, now: float | None = None) -> float | None:
        """Seconds until `key` may act again, or None if it may act now."""
        now = time.time() if now is None else now
        self._windows[key] = window
        events = self._events[key]
        while events and events[0] <= now - window:
            events.popleft()
        if len(events) < limit:
            return None
        return events[0] + window - now

    def add(self, key: str, now: float | None = None) -> None:
        self._events[key].append(time.time() if now is None else now)

    def sweep(self, now: float | None = None) -> None:
        """Forget keys with no events left in their window. Keys hold client IPs,
        so this keeps an address in memory no longer than its window."""
        now = time.time() if now is None else now
        for key in list(self._events):
            window = self._windows.get(key, 0)
            events = self._events[key]
            while events and events[0] <= now - window:
                events.popleft()
            if not events:
                del self._events[key]
                self._windows.pop(key, None)

    def __len__(self) -> int:
        return len(self._events)


class SessionDocs:
    """Which documents each MCP session parsed, so list_documents on a shared
    server never shows one person another person's documents."""

    def __init__(self, max_sessions: int = 2000) -> None:
        self._docs: OrderedDict[str, list[str]] = OrderedDict()
        self._max = max_sessions

    def add(self, session_id: str | None, doc_id: str) -> None:
        if not session_id:
            return
        docs = self._docs.pop(session_id, [])
        if doc_id not in docs:
            docs.append(doc_id)
        self._docs[session_id] = docs
        while len(self._docs) > self._max:
            self._docs.popitem(last=False)

    def get(self, session_id: str | None) -> list[str]:
        return list(self._docs.get(session_id or "", []))


async def _check_public_host(host: str, port: int | None, allow_private: bool) -> None:
    if allow_private:
        return  # tests only: the mock server runs on localhost on a random port
    if port not in ALLOWED_PORTS:
        raise HostedError("Only URLs on the standard web ports (80 and 443) can be parsed.")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise HostedError(f"Could not find the server {host!r}. Check the URL.") from None
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%")[0])
        if not address.is_global or address.is_multicast:
            raise HostedError(
                f"{host} points at a private or internal address, which the hosted server "
                "will not fetch. Use a public URL, or run Poneglyph locally for this file."
            )


async def safe_download(url: str, max_bytes: int, allow_private: bool = False) -> tuple[bytes, str, str]:
    """Download a public URL, checking every redirect hop, and stop as soon as the
    body passes max_bytes. Returns (data, final_url, content_type)."""
    async with httpx.AsyncClient(follow_redirects=False, timeout=httpx.Timeout(60, connect=15)) as client:
        for _ in range(MAX_REDIRECTS + 1):
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise HostedError("Only http(s) URLs can be parsed.")
            await _check_public_host(parsed.hostname, parsed.port, allow_private)
            async with client.stream("GET", url) as resp:
                if resp.is_redirect and resp.headers.get("location"):
                    url = urljoin(url, resp.headers["location"])
                    continue
                resp.raise_for_status()
                declared = resp.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise HostedError(_too_big(int(declared), max_bytes))
                chunks, size = [], 0
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise HostedError(_too_big(size, max_bytes, at_least=True))
                    chunks.append(chunk)
                return b"".join(chunks), url, resp.headers.get("content-type", "")
    raise HostedError(f"The URL redirected more than {MAX_REDIRECTS} times.")


def _too_big(size: int, limit: int, at_least: bool = False) -> str:
    return (
        f"The file is {'over ' if at_least else ''}{size / 2**20:.1f} MB, and this service accepts at "
        f"most {limit // 2**20} MB per document. Split it, send your own SoMark key "
        "(up to 200 MB), or run Poneglyph locally against your own OXR server."
    )


def prune(cache_dir: Path, max_age_hours: float, now: float | None = None) -> int:
    """Delete cached results, pending tasks and URL entries older than max_age_hours.
    Returns how many files were removed."""
    if not cache_dir.exists():
        return 0
    cutoff = (time.time() if now is None else now) - max_age_hours * 3600
    removed = 0
    for pattern in ("*.json", "pending/*.json", "urls/*.json", "*.tmp"):
        for path in cache_dir.glob(pattern):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
    return removed
