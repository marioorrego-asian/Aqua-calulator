#!/usr/bin/env python3
"""Import World Aquatics base times from the official PDF into data/base_times.json.

Usage:
    python3 tools/import_base_times.py "Points-Base-times-SCM-and-LCM-2026.pdf"
    python3 tools/import_base_times.py base_times.txt          # already-extracted text

The PDF contains one table per course (e.g. "SCM (25m) 2025" and
"LCM (50m) 2026"). Every table found is merged into the JSON file; existing
years/courses that are not in the PDF are left untouched.

Each row is validated: the printed time (3:39.96) must equal the printed
seconds column (219.96), otherwise the import stops. Relays are skipped.
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from points import DATA_PATH, parse_time  # noqa: E402

CATEGORY = {
    "freestyle": "Freestyle",
    "backstroke": "Backstroke",
    "breaststroke": "Breaststroke",
    "butterfly": "Butterfly",
    "medley": "Individual Medley",
    "individual medley": "Individual Medley",
}

HEADER_RE = re.compile(r"\b(SCM|LCM)\s*\(\s*(?:25|50)\s*m\s*\)\s*(\d{4})", re.I)
ROW_RE = re.compile(
    r"^\s*(\d{2,4})\s*m\s+(Freestyle|Backstroke|Breaststroke|Butterfly|(?:Individual\s+)?Medley)\s+"
    r"(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$",
    re.I,
)


EVENT_START_RE = re.compile(r"^\s*\d{2,4}\s*m\s+(Freestyle|Backstroke|Breaststroke|Butterfly|(Individual\s+)?Medley)\b", re.I)


def read_text(path):
    if path.lower().endswith(".pdf"):
        out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, check=True)
        return out.stdout
    with open(path, encoding="utf-8") as f:
        return f.read()


def parse_tables(text):
    """Return {(year, course): {"M": {...}, "F": {...}}} found in the text."""
    tables = {}
    current = None
    for line in text.splitlines():
        # The PDF sometimes prints "1 :54.00" with a stray space before the colon.
        line = re.sub(r"(\d)\s+:\s*(\d)", r"\1:\2", line)
        h = HEADER_RE.search(line)
        if h:
            current = (h.group(2), h.group(1).upper())
            tables.setdefault(current, {"M": {}, "F": {}})
            continue
        if current is None or "relay" in line.lower() or re.search(r"\dx\d", line, re.I):
            continue
        m = ROW_RE.match(line)
        if not m:
            if EVENT_START_RE.match(line):
                raise SystemExit(f"Could not parse event row ({current}): {line.strip()!r}")
            continue
        dist, stroke, m_time, m_secs, f_time, f_secs = m.groups()
        cat = CATEGORY[re.sub(r"\s+", " ", stroke.lower())]
        key = f"{int(dist)} {cat}"
        for gender, printed, secs in (("M", m_time, m_secs), ("F", f_time, f_secs)):
            parsed = parse_time(printed)
            try:
                secs_f = float(secs.replace(",", "."))
            except ValueError:
                secs_f = None
            if parsed is None or secs_f is None or abs(parsed - secs_f) > 0.005:
                raise SystemExit(f"Row does not validate ({current}, {key}, {gender}): {printed!r} vs {secs!r}")
            tables[current][gender][key] = secs_f
    return tables


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="+", help="PDF (needs pdftotext) or extracted .txt file(s)")
    ap.add_argument("--out", default=DATA_PATH)
    args = ap.parse_args()

    try:
        with open(args.out, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {"meta": {}, "tables": {}}
    data.setdefault("tables", {})

    for src in args.source:
        found = parse_tables(read_text(src))
        if not found:
            raise SystemExit(f"No base-time tables recognised in {src}")
        for (year, course), genders in found.items():
            data["tables"].setdefault(year, {})[course] = genders
            print(f"{src}: {course} {year}: M={len(genders['M'])} events, F={len(genders['F'])} events")

    data["tables"] = dict(sorted(data["tables"].items()))
    data["meta"] = {
        "source": "World Aquatics Points - Base Times (https://www.worldaquatics.com/swimming/points)",
        "note": "SCM tables are named after the start year (valid 1 Sep - 31 Aug). LCM = calendar year. "
                "Update once a year with tools/import_base_times.py.",
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
