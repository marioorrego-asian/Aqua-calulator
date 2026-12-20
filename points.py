"""World Aquatics points: P = 1000 * (B / T)^3.

B is the base time (seconds) for the event/course/gender/year, T is the swim time.
Base times live in data/base_times.json (see tools/import_base_times.py).

JSON layout:
{
  "tables": {
    "<year>": {"LCM": {"M": {"100 Freestyle": 46.40, ...}, "F": {...}}, "SCM": {...}}
  }
}
For SCM the year is the *start* year of the validity period (Sep 1 - Aug 31),
for LCM it is the calendar year.
"""
import json
import math
import os
import re
from functools import lru_cache

DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "base_times.json")

# Added to values before floor() so that e.g. 649.9999999 does not lose a point.
_EPS = 1e-9


@lru_cache(maxsize=1)
def load_base_times():
    try:
        with open(DATA_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"tables": {}}


def reload_base_times():
    load_base_times.cache_clear()
    return load_base_times()


def parse_time(value):
    """'54.80', '54,80', '1:05.50', '00:54.80' or '1:02:03.45' -> seconds (float) or None."""
    if value is None:
        return None
    s = str(value).strip().replace(",", ".")
    if not s:
        return None
    parts = s.split(":")
    if len(parts) > 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
        return None
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total if total > 0 else None


def format_time(seconds):
    """seconds -> 'ss.hh' or 'm:ss.hh' (hundredths)."""
    hundredths = int(round(seconds * 100))
    minutes, rest = divmod(hundredths, 6000)
    secs, hund = divmod(rest, 100)
    if minutes:
        return f"{minutes}:{secs:02d}.{hund:02d}"
    return f"{secs}.{hund:02d}"


def points_from_time(base, seconds):
    """Integer points (floored) for a swim of `seconds` against base time `base`."""
    if not base or not seconds or base <= 0 or seconds <= 0:
        return 0
    return int(math.floor(1000 * (base / seconds) ** 3 + _EPS))


def time_from_points(base, points):
    """Slowest time (whole hundredths) that still gives at least `points` points."""
    if not base or not points or base <= 0 or points <= 0:
        return None
    t = math.floor(base * (1000 / points) ** (1 / 3) * 100) / 100
    # Estimate is rounded down, so it can only be too fast: walk slower while still enough.
    while points_from_time(base, round(t + 0.01, 2)) >= points:
        t = round(t + 0.01, 2)
    while t > 0.01 and points_from_time(base, t) < points:
        t = round(t - 0.01, 2)
    return t


def table_year(course, year, month=None):
    """Which base-time table applies to a swim.

    LCM tables are calendar years. SCM tables run 1 Sep - 31 Aug and are named
    after the start year, so a January swim belongs to the previous year's table.
    """
    if course == "SCM" and month is not None and month < 9:
        return year - 1
    return year


def event_key(distance, category):
    return f"{int(distance)} {category}"


def normalize_gender(value):
    """Map Tempus/free-text gender labels to 'M', 'F' or None."""
    if not value:
        return None
    s = str(value).strip().lower()
    if s in ("m", "f"):
        return s.upper()
    if re.match(r"^(herr|män|man\b|men\b|male|pojk|killar|boy)", s):
        return "M"
    if re.match(r"^(dam|kvinn|women|woman|female|flick|tjej|girl)", s):
        return "F"
    return None


def lookup_base_time(year, course, gender, distance, category):
    """Return (base_seconds, table_year_used) or (None, None).

    Uses the requested year if present, otherwise the nearest earlier table,
    otherwise the nearest later one that has the event. Tables listed under
    "historical" (e.g. the first table from 2004) are only used when that exact
    year is requested, never as a fallback for other years.
    """
    data = load_base_times()
    tables = data.get("tables", {})
    historical = set(data.get("historical", {}))
    key = event_key(distance, category)
    years = sorted(int(y) for y in tables if y not in historical)
    earlier = [y for y in years if y <= year][::-1]
    later = [y for y in years if y > year]
    exact = [year] if str(year) in tables else []
    for y in exact + earlier + later:
        base = ((tables.get(str(y), {}).get(course, {}) or {}).get(gender, {}) or {}).get(key)
        if base:
            return float(base), y
    return None, None
