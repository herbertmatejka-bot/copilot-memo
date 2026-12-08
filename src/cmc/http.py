"""Shared HTTP helper: timeout, retry (max 3), per-host rate limit, optional disk cache."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

from cmc import config

log = logging.getLogger(__name__)

_RETRY_STATUS = {408, 429, 500, 502, 503, 504}
_last_request: dict[str, float] = {}
_lock = threading.Lock()
_client: httpx.Client | None = None


class FetchError(RuntimeError):
    pass


def client() -> httpx.Client:
    global _client
    if _client is None:
        cfg = config.rules()["http"]
        _client = httpx.Client(
            timeout=cfg["timeout_s"],
            follow_redirects=True,
            headers={"User-Agent": config.user_agent(), "Accept-Language": "cs,en;q=0.5"},
        )
    return _client


def _throttle(host: str) -> None:
    interval = config.rules()["http"]["min_interval_s"].get(host, 0.0)
    if not interval:
        return
    with _lock:
        wait = _last_request.get(host, 0.0) + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request[host] = time.monotonic()


def request(method: str, url: str, **kwargs) -> httpx.Response:
    """Send a request with throttling and up to `max_retries` attempts.

    4xx responses (other than 408/429) are returned to the caller, not retried.
    """
    if config.demo_mode():
        raise FetchError("Demo režim (CMC_DEMO): síťové požadavky jsou vypnuté")
    host = urlparse(url).hostname or ""
    attempts = config.rules()["http"]["max_retries"]
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        _throttle(host)
        try:
            resp = client().request(method, url, **kwargs)
            if resp.status_code not in _RETRY_STATUS:
                return resp
            last_exc = FetchError(f"HTTP {resp.status_code} for {url}")
        except httpx.TransportError as exc:
            last_exc = exc
        log.warning("Attempt %d/%d failed for %s: %s", attempt, attempts, url, last_exc)
        if attempt < attempts:
            time.sleep(2 ** (attempt - 1))
    raise FetchError(f"Giving up on {url}: {last_exc}") from last_exc


def get_cached(url: str, cache_path: Path, *, refresh: bool = False, **kwargs) -> bytes:
    """GET `url`, store the body in `cache_path` and reuse it on later calls."""
    if cache_path.exists() and not refresh:
        return cache_path.read_bytes()
    resp = request("GET", url, **kwargs)
    resp.raise_for_status()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_bytes(resp.content)
    return resp.content
