#!/usr/bin/env python3
"""Import a historical base-time table written as an ini-style text file, e.g.

    [LC Men]
    100_FR= 48.30
    200_BU= 1:55.14
    4_100_FR= 3:15.04      <- relays (keys starting with "4_") are skipped

Sections: "LC"/"SC" + "Men"/"Women". Stroke codes: FR, BA, BR, BU, IM.

The table is stored under the given year and marked "historical" in data/base_times.json:
it is only used when that year is asked for explicitly and never as a fallback for
other years.

Usage:
    python3 tools/import_ini_base_times.py data/historical/2004_base_times.txt --year 2004 \
        --label "2004 (first table)"
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from points import DATA_PATH, parse_time  # noqa: E402

COURSE = {"LC": "LCM", "SC": "SCM"}
GENDER = {"MEN": "M", "WOMEN": "F"}
STROKE = {"FR": "Freestyle", "BA": "Backstroke", "BR": "Breaststroke", "BU": "Butterfly", "IM": "Individual Medley"}
SECTION_RE = re.compile(r"^\[(LC|SC)\s+(Men|Women)\]$", re.I)
ROW_RE = re.compile(r"^(\d{2,4})_(FR|BA|BR|BU|IM)\s*=\s*(\S+)$", re.I)


def parse(text):
    tables = {}
    current = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        sec = SECTION_RE.match(line)
        if sec:
            current = (COURSE[sec.group(1).upper()], GENDER[sec.group(2).upper()])
            tables.setdefault(current[0], {}).setdefault(current[1], {})
            continue
        if re.match(r"^\d_", line):          # relay, e.g. 4_100_FR
            continue
        row = ROW_RE.match(line)
        if not row or current is None:
            raise SystemExit(f"Line {n} not understood: {raw!r}")
        dist, stroke, value = row.groups()
        seconds = parse_time(value)
        if seconds is None:
            raise SystemExit(f"Line {n}: bad time {value!r}")
        tables[current[0]][current[1]][f"{int(dist)} {STROKE[stroke.upper()]}"] = seconds
    return tables


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--year", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", default=DATA_PATH)
    args = ap.parse_args()

    with open(args.source, encoding="utf-8") as f:
        tables = parse(f.read())
    for course, genders in tables.items():
        print(course, {g: len(v) for g, v in genders.items()})

    with open(args.out, encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("tables", {})[str(args.year)] = tables
    data["tables"] = dict(sorted(data["tables"].items()))
    data.setdefault("historical", {})[str(args.year)] = {"label": args.label}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
