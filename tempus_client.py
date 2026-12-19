"""HTTP access to tempusopen.se: one shared session, back-off retries, a tiny
in-memory cache and a circuit breaker.

Goals: send fewer requests, look like one visitor instead of many anonymous ones,
never hammer Tempus while it is blocking us, and make failures visible.

Settings (environment variables):
    TEMPUS_CACHE_TTL   seconds a fetched swimmer page counts as fresh (default 600, 0 = no cache at all)
"""
import html
import json
import logging
import os
import random
import re
import threading
import time
from collections import OrderedDict

import requests

log = logging.getLogger("tempus")

BASE_URL = "https://www.tempusopen.se"

BROWSER_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'sv-SE,sv;q=0.9,en-US;q=0.8,en;q=0.7',
    'Upgrade-Insecure-Requests': '1',
}

BLOCKED_MESSAGE = "Tempus blockerar eller svarar inte just nu. Vänta en stund och försök igen."

RETRY_STATUSES = {403, 429, 500, 502, 503, 504}
RETRY_DELAYS = (1.0, 3.0)      # wait before the 2nd and 3rd attempt (plus a little jitter)
MAX_RETRY_AFTER = 5.0          # never wait longer than this because of a Retry-After header
MAX_TOTAL_SECONDS = 18.0       # keep well under a typical 30 s worker timeout
BLOCK_COOLDOWN = 30.0          # after a confirmed block, fail fast for this long

CACHE_TTL = float(os.environ.get("TEMPUS_CACHE_TTL", "600"))
STALE_MAX_AGE = 24 * 3600      # only used as a fallback when Tempus fails
CACHE_MAX_ENTRIES = 32


class TempusError(Exception):
    """Tempus could not be reached or returned something unusable."""


class TempusBlocked(TempusError):
    """Tempus keeps answering 403/429 (blocking or rate limiting us)."""

    def __init__(self, status=None):
        super().__init__(BLOCKED_MESSAGE)
        self.status = status


# ---------- shared session ----------

_session_lock = threading.Lock()
_session = None
_blocked_until = 0.0


def get_session(refresh=False):
    global _session
    with _session_lock:
        if _session is None or refresh:
            s = requests.Session()
            s.headers.update(BROWSER_HEADERS)
            _session = s
        return _session


def _log_bad_response(method, url, attempt, resp):
    log.warning(
        "Tempus %s %s -> %s (attempt %d) retry-after=%s server=%s cf-ray=%s body=%r",
        method, url, resp.status_code, attempt + 1,
        resp.headers.get("Retry-After"), resp.headers.get("Server"), resp.headers.get("CF-RAY"),
        (resp.text or "")[:200],
    )


def _delay_before_retry(attempt, resp=None):
    delay = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
    retry_after = resp.headers.get("Retry-After") if resp is not None else None
    if retry_after:
        try:
            delay = max(delay, min(float(retry_after), MAX_RETRY_AFTER))
        except ValueError:
            pass
    return delay + random.uniform(0, 0.5)


def request(method, url, *, timeout=8, retries=True, refresh=False, **kwargs):
    """Send a request through the shared session.

    With retries=True: back off and retry on 403/429/5xx and network errors, start a fresh
    session after a 403, and raise TempusBlocked / TempusError if it never works.
    With retries=False: a single attempt; the caller gets any HTTP response back and
    decides what to do with the status code (network errors still raise TempusError).
    """
    global _blocked_until
    if time.monotonic() < _blocked_until:
        raise TempusBlocked()

    started = time.monotonic()
    attempts = len(RETRY_DELAYS) + 1 if retries else 1
    last_status = None
    last_error = None

    for attempt in range(attempts):
        session = get_session(refresh=refresh or (attempt > 0 and last_status == 403))
        resp = None
        try:
            resp = session.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException as exc:
            last_error = exc
            last_status = None
            log.warning("Tempus %s %s failed (attempt %d): %s", method, url, attempt + 1, exc)
            if not retries:
                raise TempusError(f"Network error: {exc}") from exc
        else:
            if not retries or resp.status_code not in RETRY_STATUSES:
                if resp.status_code < 400:
                    _blocked_until = 0.0
                return resp
            last_status = resp.status_code
            _log_bad_response(method, url, attempt, resp)

        if attempt < attempts - 1:
            wait = _delay_before_retry(attempt, resp)
            if time.monotonic() - started + wait > MAX_TOTAL_SECONDS:
                break
            time.sleep(wait)

    if last_status in (403, 429):
        _blocked_until = time.monotonic() + BLOCK_COOLDOWN
        raise TempusBlocked(last_status)
    if last_status:
        raise TempusError(f"Tempus answered HTTP {last_status}")
    raise TempusError(f"Network error: {last_error}")


# ---------- parsing ----------

def extract_inertia_data(html_text):
    """Extract Inertia page JSON from either Inertia v2 (<script data-page>) or v1 (data-page attr)."""
    script_match = re.search(
        r'<script[^>]*\bdata-page=[\'"][^\'"]*[\'"][^>]*>(.*?)</script>',
        html_text,
        re.DOTALL,
    )
    if script_match:
        return json.loads(script_match.group(1))

    attr_match = re.search(r'\bdata-page=([\'"])(\{.*?\})\1', html_text, re.DOTALL)
    if attr_match:
        return json.loads(html.unescape(attr_match.group(2)))

    return None


# ---------- small in-memory cache for swimmer pages ----------

_cache = OrderedDict()   # (swimmer_id, year) -> (saved_at_epoch, monotonic_saved, data)
_cache_lock = threading.Lock()


def _cache_get(key, allow_stale=False):
    if CACHE_TTL <= 0:
        return None
    with _cache_lock:
        entry = _cache.get(key)
    if not entry:
        return None
    saved_at, saved_mono, data = entry
    age = time.monotonic() - saved_mono
    limit = STALE_MAX_AGE if allow_stale else CACHE_TTL
    return (data, saved_at) if age <= limit else None


def _cache_put(key, data):
    if CACHE_TTL <= 0:
        return
    with _cache_lock:
        _cache[key] = (time.time(), time.monotonic(), data)
        _cache.move_to_end(key)
        while len(_cache) > CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)


def clear_cache():
    with _cache_lock:
        _cache.clear()


def fetch_swimmer_page(swimmer_id, year):
    """Return (inertia_data, stale_since_epoch_or_None) for a swimmer's results page.

    Fresh cached data is returned without contacting Tempus. If Tempus fails but an older
    copy exists, that copy is returned together with the time it was saved.
    """
    key = (str(swimmer_id), int(year))
    fresh = _cache_get(key)
    if fresh:
        return fresh[0], None

    url = f"{BASE_URL}/swimmers/{swimmer_id}/swimming?from_date={year}-01-01&to_date={year}-12-31"
    try:
        resp = request("GET", url, timeout=8)
        try:
            resp.raise_for_status()
        except requests.HTTPError as exc:
            raise TempusError(f"HTTP {resp.status_code}") from exc
        try:
            data = extract_inertia_data(resp.text)
        except json.JSONDecodeError as exc:
            raise TempusError("Failed to decode JSON data.") from exc
        if data is None:
            raise TempusError("Could not find the data container on the page.")
    except TempusError:
        stale = _cache_get(key, allow_stale=True)
        if stale:
            log.warning("Serving stale Tempus data for %s (saved %s)", key, stale[1])
            return stale
        raise

    _cache_put(key, data)
    return data, None
