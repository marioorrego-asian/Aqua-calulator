import sys
import time
import requests
import html
import json
import re
import threading
import unicodedata
from datetime import datetime
from urllib.parse import unquote
from concurrent.futures import ThreadPoolExecutor

from points import parse_time, points_from_time, lookup_base_time, table_year, normalize_gender

def get_current_year():
    return datetime.now().year

DEFAULT_YEAR = get_current_year()

CATEGORIES = {
    "Freestyle": "Freestyle",
    "Backstroke": "Backstroke",
    "Breaststroke": "Breaststroke",
    "Butterfly": "Butterfly",
    "Medley": "Individual Medley"
}

SHORT_NAMES = {
    "Freestyle": "Free",
    "Backstroke": "Back",
    "Breaststroke": "Breast",
    "Butterfly": "Fly",
    "Medley": "IM"
}

def format_event_name(distance, stroke):
    return f"{distance} {SHORT_NAMES[stroke]}"

BROWSER_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'sv-SE,sv;q=0.9,en-US;q=0.8,en;q=0.7',
}

def _extract_inertia_data(html_text):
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

def resolve_points(swim, distance, category, course, gender):
    """Points for a swim. Uses Tempus' value, but recomputes locally when Tempus
    gives 0 (e.g. relay lead-off legs) and we know gender + base time."""
    points = swim.get('aqua_points') or 0
    if points or not gender:
        return points, False
    seconds = parse_time(swim.get('swim_time'))
    result_date = swim.get('result_date', '')
    if not seconds or len(result_date) < 7:
        return points, False
    try:
        year, month = int(result_date[:4]), int(result_date[5:7])
    except ValueError:
        return points, False
    base, _ = lookup_base_time(table_year(course, year, month), course, gender, distance, category)
    if not base:
        return points, False
    return points_from_time(base, seconds), True

def fetch_swimmer_data(swimmer_id, year=None):
    target_year = int(year) if year else get_current_year()
    url = f"https://www.tempusopen.se/swimmers/{swimmer_id}/swimming?from_date={target_year}-01-01&to_date={target_year}-12-31"

    resp = None
    last_err = None
    for attempt in range(2):
        try:
            resp = requests.get(url, headers=BROWSER_HEADERS, timeout=12)
            if resp.status_code == 403 and attempt == 0:
                time.sleep(0.3)
                continue
            resp.raise_for_status()
            last_err = None
            break
        except Exception as e:
            last_err = e
            if attempt == 0:
                time.sleep(0.3)

    if last_err is not None or resp is None:
        return {"error": f"Error fetching data for swimmer {swimmer_id}: {last_err}"}

    try:
        data = _extract_inertia_data(resp.text)
    except json.JSONDecodeError:
        return {"error": "Failed to decode JSON data."}

    if data is None:
        return {"error": "Could not find the data container on the page."}

    props = data.get('props') or {}
    swimmer_info = props.get('swimmer') or {}
    swimmer_name = swimmer_info.get('name', 'Unknown')
    actual_id = swimmer_info.get('id', swimmer_id)
    club_name = swimmer_info.get('club_name', '')
    gender = normalize_gender(
        swimmer_info.get('class_name') or swimmer_info.get('gender') or swimmer_info.get('sex')
    )
    birth_year_str = swimmer_info.get('birth_year')
    try:
        birth_year = int(birth_year_str) if birth_year_str else None
        age = target_year - birth_year if birth_year else None
    except ValueError:
        age = None

    short_data = (props.get('results_short') or {}).get('data') or []
    long_data = (props.get('results_long') or {}).get('data') or []
    all_swims = short_data + long_data

    cat_events = {cat: {} for cat in CATEGORIES.values()}
    event_regex = re.compile(r'^(\d+)m\s+(Freestyle|Backstroke|Breaststroke|Butterfly|Medley)$')

    for swim in all_swims:
        result_date = swim.get('result_date', '')
        if not result_date.startswith(str(target_year)):
            continue
        
        event_name = swim.get('event_name', '')
        match = event_regex.match(event_name)
        if not match:
            continue
        
        distance = match.group(1)
        stroke = match.group(2)
        
        category = CATEGORIES[stroke]

        pool_type = swim.get('pool_type_name', '')
        if pool_type == '50 M':
            course = 'LCM'
        elif pool_type == '25 M':
            course = 'SCM'
        else:
            course = pool_type

        points, recomputed = resolve_points(swim, distance, category, course, gender)

        event_key = (distance, course)
        swim_data = {
            "points": points,
            "points_recomputed": recomputed,
            "formatted_name": format_event_name(distance, stroke),
            "course": course,
            "swim_time": swim.get('swim_time', ''),
            "result_date": result_date,
            "competition": swim.get('competition_name', '')
        }
        
        if event_key not in cat_events[category] or points > cat_events[category][event_key]["points"]:
            cat_events[category][event_key] = swim_data

    best_swims = {}
    for cat in CATEGORIES.values():
        events_for_cat = list(cat_events[cat].values())
        events_for_cat.sort(key=lambda x: x["points"], reverse=True)
        
        if events_for_cat:
            best_swims[cat] = {
                **events_for_cat[0],
                "all_runs": events_for_cat
            }
        else:
            best_swims[cat] = {
                "points": 0,
                "formatted_name": "None",
                "course": "",
                "swim_time": "",
                "result_date": "",
                "competition": "",
                "all_runs": []
            }

    display_order = ["Freestyle", "Backstroke", "Breaststroke", "Butterfly", "Individual Medley"]
    
    strokes_list = []
    total_score = 0
    
    for cat in display_order:
        data = best_swims[cat]
        strokes_list.append({
            "category": cat,
            "data": data
        })
        total_score += data["points"]
        
    return {
        "swimmer_name": swimmer_name,
        "club_name": club_name,
        "swimmer_id": actual_id,
        "target_year": target_year,
        "age": age,
        "gender": gender,
        "strokes": strokes_list,
        "total_score": total_score
    }

from concurrent.futures import ThreadPoolExecutor

def fetch_swimmer_evolution(swimmer_id, start_year=None, end_year=None):
    curr = get_current_year()
    if end_year is None:
        end_year = curr
    if start_year is None:
        start_year = end_year - 6

    years_range = list(range(start_year, end_year + 1))

    def fetch_single_year(target_year):
        url = f"https://www.tempusopen.se/swimmers/{swimmer_id}/swimming?from_date={target_year}-01-01&to_date={target_year}-12-31"
        for attempt in range(2):
            try:
                resp = requests.get(url, headers=BROWSER_HEADERS, timeout=12)
                if not resp.ok:
                    time.sleep(0.2)
                    continue
                data = _extract_inertia_data(resp.text)
                if not data:
                    continue
                props = data.get('props') or {}
                swimmer_info = props.get('swimmer') or {}
                short_data = (props.get('results_short') or {}).get('data') or []
                long_data = (props.get('results_long') or {}).get('data') or []
                return target_year, swimmer_info, short_data + long_data
            except Exception:
                time.sleep(0.2)
        return target_year, None, []

    with ThreadPoolExecutor(max_workers=min(len(years_range), 4)) as executor:
        yearly_results = list(executor.map(fetch_single_year, years_range))

    event_regex = re.compile(r'^(\d+)m\s+(Freestyle|Backstroke|Breaststroke|Butterfly|Medley)$')
    display_order = ["Freestyle", "Backstroke", "Breaststroke", "Butterfly", "Individual Medley"]
    
    history = []
    swimmer_name = "Unknown"
    actual_id = swimmer_id
    club_name = ""
    evo_gender = None
    for _yr, _info, _swims in yearly_results:
        if _info:
            evo_gender = normalize_gender(_info.get('class_name') or _info.get('gender') or _info.get('sex'))
            if evo_gender:
                break

    for yr, swimmer_info, all_swims in sorted(yearly_results, key=lambda x: x[0]):
        if swimmer_info and swimmer_name == "Unknown":
            swimmer_name = swimmer_info.get('name', 'Unknown')
            actual_id = swimmer_info.get('id', swimmer_id)
            club_name = swimmer_info.get('club_name', '')

        cat_events = {cat: {} for cat in CATEGORIES.values()}
        for swim in all_swims:
            result_date = swim.get('result_date', '')
            if not result_date.startswith(str(yr)):
                continue

            event_name = swim.get('event_name', '')
            match = event_regex.match(event_name)
            if not match:
                continue

            distance = match.group(1)
            stroke = match.group(2)
            category = CATEGORIES[stroke]

            pool_type = swim.get('pool_type_name', '')
            if pool_type == '50 M':
                course = 'LCM'
            elif pool_type == '25 M':
                course = 'SCM'
            else:
                course = pool_type

            points, _ = resolve_points(swim, distance, category, course, evo_gender)

            event_key = (distance, course)
            swim_data = {
                "points": points,
                "formatted_name": format_event_name(distance, stroke),
                "course": course,
                "swim_time": swim.get('swim_time', ''),
                "result_date": result_date,
                "competition": swim.get('competition_name', '')
            }

            if event_key not in cat_events[category] or points > cat_events[category][event_key]["points"]:
                cat_events[category][event_key] = swim_data

        yr_strokes = {}
        yr_total = 0
        for cat in display_order:
            events_for_cat = list(cat_events[cat].values())
            events_for_cat.sort(key=lambda x: x["points"], reverse=True)
            if events_for_cat:
                best = events_for_cat[0]
                yr_strokes[cat] = {
                    "points": best["points"],
                    "event": f"{best['formatted_name']} {best['course']}",
                    "time": best["swim_time"],
                    "date": best["result_date"],
                    "competition": best["competition"]
                }
                yr_total += best["points"]
            else:
                yr_strokes[cat] = {
                    "points": 0,
                    "event": "None",
                    "time": "",
                    "date": "",
                    "competition": ""
                }

        # Fallback check: if yr_total is 0, invoke fetch_swimmer_data for this year as backup
        if yr_total == 0:
            try:
                single_data = fetch_swimmer_data(swimmer_id, year=yr)
                if single_data and not single_data.get("error") and single_data.get("total_score", 0) > 0:
                    yr_total = single_data["total_score"]
                    for stroke_item in single_data.get("strokes", []):
                        cat = stroke_item["category"]
                        sdata = stroke_item["data"]
                        yr_strokes[cat] = {
                            "points": sdata.get("points", 0),
                            "event": f"{sdata.get('formatted_name', '')} {sdata.get('course', '')}".strip() if sdata.get('points') else "None",
                            "time": sdata.get("swim_time", ""),
                            "date": sdata.get("result_date", ""),
                            "competition": sdata.get("competition", "")
                        }
                    if swimmer_name == "Unknown" and single_data.get("swimmer_name"):
                        swimmer_name = single_data.get("swimmer_name")
                        actual_id = single_data.get("swimmer_id", actual_id)
                        club_name = single_data.get("club_name", "")
            except Exception:
                pass

        history.append({
            "year": yr,
            "total_score": yr_total,
            "strokes": yr_strokes
        })

    return {
        "swimmer_name": swimmer_name,
        "swimmer_id": actual_id,
        "club_name": club_name,
        "years": years_range,
        "history": history
    }

class SwimmerSearchEngine:
    def __init__(self):
        self.lock = threading.Lock()
        self.headers = {
            'User-Agent': BROWSER_HEADERS['User-Agent'],
            'Accept-Language': BROWSER_HEADERS['Accept-Language'],
            'X-Inertia': 'true',
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'Origin': 'https://www.tempusopen.se',
            'Referer': 'https://www.tempusopen.se/swimmers',
        }
        self.cache = {}
        self.session = None
        self._init_session()

    def _init_session(self):
        with self.lock:
            try:
                s = requests.Session()
                r0 = s.get('https://www.tempusopen.se/swimmers', headers=BROWSER_HEADERS, timeout=8)
                data = _extract_inertia_data(r0.text)
                if data:
                    self.headers['X-Inertia-Version'] = data.get('version', '')
                csrf = s.cookies.get('XSRF-TOKEN')
                if csrf:
                    self.headers['X-XSRF-TOKEN'] = unquote(csrf)
                self.session = s
            except Exception:
                pass

    def _query_tempus(self, first_name='', last_name=''):
        payload = {
            'first_name': first_name.strip(),
            'last_name': last_name.strip(),
            'club': '',
            'category': '',
            'class': '',
            'status': ''
        }
        for attempt in range(2):
            try:
                if not self.session:
                    self._init_session()
                r = self.session.post('https://www.tempusopen.se/swimmers', headers=self.headers, json=payload, timeout=8)
                if r.status_code in (403, 409, 419):
                    self._init_session()
                    continue
                if r.status_code == 200:
                    data = r.json()
                    swimmers = data.get('props', {}).get('swimmers', {}).get('data', [])
                    return [{
                        'id': str(s.get('id')),
                        'name': f"{s.get('first_name', '')} {s.get('last_name', '')}".strip(),
                        'birth_year': s.get('birth_year') or '',
                        'club': s.get('swim_clubs_label') or '',
                        'gender': s.get('class_name') or ''
                    } for s in swimmers]
            except Exception:
                pass
        return []

    def normalize_query(self, q):
        if not q:
            return ""
        # 1. Unicode NFC normalization (resolves macOS / iOS decomposed NFD accents)
        norm = unicodedata.normalize('NFC', q.strip())
        # 2. Fix cases where user typed separate acute/apostrophe after letter (e.g. Rose'n or Rose´n)
        norm = re.sub(r'e[\'´\`\^]', 'é', norm)
        norm = re.sub(r'E[\'´\`\^]', 'É', norm)
        norm = re.sub(r'a[\'´\`\^]', 'á', norm)
        # 3. Standardize curly/smart apostrophes and backticks to standard single quote
        norm = re.sub(r'[’‘`´]', "'", norm)
        # 4. Standardize dashes
        norm = re.sub(r'[–—]', '-', norm)
        return norm

    def _get_diacritic_variants(self, word):
        variants = []
        w = word.strip()
        # é <-> e
        if re.search(r'[eE]', w):
            variants.append(re.sub(r'[eE]', 'é', w))
        if 'é' in w or 'É' in w:
            variants.append(re.sub(r'[éÉ]', 'e', w))
        # o <-> ö
        if re.search(r'[oO]', w):
            variants.append(re.sub(r'[oO]', 'ö', w))
        if 'ö' in w or 'Ö' in w:
            variants.append(re.sub(r'[öÖ]', 'o', w))
        # a <-> å, ä
        if re.search(r'[aA]', w):
            variants.append(re.sub(r'[aA]', 'å', w))
            variants.append(re.sub(r'[aA]', 'ä', w))
        if 'å' in w or 'Å' in w or 'ä' in w or 'Ä' in w:
            variants.append(re.sub(r'[åÅäÄ]', 'a', w))
        if re.search(r'[oO]', w) and re.search(r'[aA]', w):
            v = re.sub(r'[oO]', 'ö', w)
            variants.append(re.sub(r'[aA]', 'å', v))
            variants.append(re.sub(r'[aA]', 'ä', v))
        return variants

    def search(self, query):
        q = self.normalize_query(query)
        if not q or len(q) < 2:
            return []

        q_lower = q.lower()
        if q_lower in self.cache:
            return self.cache[q_lower]

        parts = q.split()
        results = []
        seen = set()

        def add_results(raw_list):
            for s in raw_list:
                if s['id'] not in seen:
                    seen.add(s['id'])
                    results.append(s)

        if len(parts) == 1:
            with ThreadPoolExecutor(max_workers=2) as ex:
                f1 = ex.submit(self._query_tempus, first_name=parts[0], last_name='')
                f2 = ex.submit(self._query_tempus, first_name='', last_name=parts[0])
                add_results(f1.result())
                add_results(f2.result())

            # If no results found, try common Swedish vowel variations (e.g. Sjostrom -> Sjöström)
            if not results:
                for cand in self._get_diacritic_variants(parts[0]):
                    add_results(self._query_tempus(first_name='', last_name=cand))
                    if not results:
                        add_results(self._query_tempus(first_name=cand, last_name=''))
                    if results:
                        break
        else:
            # 1. Standard: first word as first name, remaining as last name
            add_results(self._query_tempus(first_name=parts[0], last_name=' '.join(parts[1:])))

            # 2. Multi-word first name or middle name handling
            if len(results) < 3 and len(parts) > 2:
                add_results(self._query_tempus(first_name=' '.join(parts[:-1]), last_name=parts[-1]))
                if not results:
                    add_results(self._query_tempus(first_name=parts[0], last_name=parts[-1]))

            # 3. Inverted order (Lastname Firstname)
            if not results:
                add_results(self._query_tempus(first_name=parts[-1], last_name=' '.join(parts[:-1])))
            if not results:
                add_results(self._query_tempus(first_name=' '.join(parts[1:]), last_name=parts[0]))
            if not results and len(parts) > 2:
                add_results(self._query_tempus(first_name=parts[-1], last_name=parts[0]))

            # 4. Fallback with Swedish diacritics on last name
            if not results:
                for v in self._get_diacritic_variants(parts[-1]):
                    add_results(self._query_tempus(first_name=parts[0], last_name=v))
                    if results:
                        break

        res = results[:8]
        # Only cache positive results so temporary network errors are never permanently cached
        if res:
            if len(self.cache) > 300:
                self.cache.clear()
            self.cache[q_lower] = res
        return res

_search_engine = SwimmerSearchEngine()

def search_swimmers(query):
    return _search_engine.search(query)

def print_stroke_profile(swimmer_id, year=None):
    data = fetch_swimmer_data(swimmer_id, year=year)
    if "error" in data:
        print(data["error"])
        return
        
    print(f"Swimmer: {data['swimmer_name']} ({data['swimmer_id']})\n")
    print(f"{data['target_year']} Stroke Profile\n")
    
    for stroke in data["strokes"]:
        cat = stroke["category"]
        s_data = stroke["data"]
        points = s_data["points"]
        
        if points == 0:
            print(f"{cat + ':':<20} {'None':<15} {points}")
            continue

        name_with_course = f"{s_data['formatted_name']} {s_data['course']}"
        date_and_comp = f"({s_data['result_date']} | {s_data['competition']})"
        
        print(f"{cat + ':':<20} {name_with_course:<15} {s_data['swim_time']:<12} {date_and_comp:<55} {points}")
        
    print(f"\nCombined Score: {data['total_score']}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python main.py <swimmer_id> [year]")
        sys.exit(1)
    
    swimmer_id = sys.argv[1]
    year = int(sys.argv[2]) if len(sys.argv) > 2 else None
    print_stroke_profile(swimmer_id, year=year)
