# Tempus Open Stroke Profile Calculator

Ett verktyg för att räkna ut poäng för vandringspriset i Eskilstuna Simklubb. (A tool to calculate the points for the perpetual trophy in Eskilstuna Simklubb).

This Python application takes a Tempus Open swimmer ID and calculates a swimmer's stroke profile based on their best AQUA-point swim in each of the five stroke categories during the 2026 season.

## Features
- Scrapes the swimmer's public results from Tempus Open.
- Automatically selects the single highest-AQUA point swim from Freestyle, Backstroke, Breaststroke, Butterfly, and Individual Medley.
- Outputs a neatly formatted scorecard with pool type (LCM/SCM), swim time, date, and points.

## Prerequisites
- **Python 3.11** or higher.
- Mac or Linux terminal.

## Installation & Setup (Mac / Linux)

1. **Navigate** into the project folder:
   ```bash
   cd Aqua-calulator
   ```

2. **Create a virtual environment** to keep dependencies isolated:
   ```bash
   python3 -m venv venv
   ```

3. **Activate the virtual environment**:
   ```bash
   source venv/bin/activate
   ```

4. **Install the required libraries**:
   ```bash
   pip install -r requirements.txt
   ```

## Usage

Ensure your virtual environment is active (`source venv/bin/activate`), then run the script with a valid Tempus Open swimmer ID:

```bash
python3 main.py <swimmer_id>
```

**Example:**
```bash
python3 main.py 316250
```

The output lists the best swim per stroke category (event, time, date, competition, points) and the combined score.

## Creating a Terminal Shortcut (Optional)

If you want to be able to run this tool from anywhere on your computer without having to navigate to the folder and activate the virtual environment manually, you can add an alias to your shell profile.

1. Open your terminal configuration file (usually `.zshrc` on Mac, or `.bashrc` on Linux):
   ```bash
   nano ~/.zshrc
   # OR
   nano ~/.bashrc
   ```

2. Add the following line to the bottom of the file (make sure to replace `/path/to/` with the actual absolute path to where you saved the `Aqua-calulator` folder):
   ```bash
   alias aqua='/path/to/Aqua-calulator/venv/bin/python /path/to/Aqua-calulator/main.py'
   ```

3. Save the file and reload your terminal settings:
   ```bash
   source ~/.zshrc
   ```

4. Now you can calculate a score from any directory simply by typing:
   ```bash
   aqua 316250
   ```

## Points calculator & base times

The page has a World Aquatics points calculator (`P = floor(1000 * (B / T)^3)`):

- **Stand-alone calculator** under the search box: pick gender, stroke, distance, LCM/SCM and base year, then type a time (gives points) or points (gives time).
- **Hypothetical times** on a swimmer's stroke cards: `+` opens a time field (gender and stroke are locked to the swimmer), `−` removes it, **Clear all** resets everything. A hypothetical time replaces the actual best for that stroke when totals are calculated.
- Swims where Tempus reports 0 points (e.g. relay lead-off legs) are recalculated locally when the gender and base time are known.

The base-year list also has **2004 (first table)**, the earliest FINA points base times found, just for fun: it shows what a time (or a points value) would have been worth then. It is calculated with today's formula, is only used when you pick 2004 in the calculator, and is never used as a fallback for other years. It lives in `data/base_times.json` under `historical`; the source text is `data/historical/2004_base_times.txt` (relays are not imported) and `tools/import_ini_base_times.py` converts such a file.

Base times live in `data/base_times.json` (`tables → year → LCM/SCM → M/F → "100 Butterfly"`). SCM tables are named after their start year (valid 1 Sep – 31 Aug), LCM tables are calendar years. Once a year, import the new official PDF (from <https://www.worldaquatics.com/swimming/points>):

```bash
python3 tools/import_base_times.py "Points-Base-times-SCM-and-LCM-2027.pdf"   # needs pdftotext
python3 -m unittest test_points
```

## Talking to Tempus (403 / rate limiting)

All requests to tempusopen.se go through `tempus_client.py`:

- one shared session with cookies; after a 403 a fresh session is started
- back-off retries (about 1 s, then 3 s, plus jitter; honours `Retry-After`) on 403, 429, 5xx and network errors
- a small in-memory cache of swimmer pages (default 10 minutes, max 32 pages, nothing is written to disk). If Tempus fails, a saved copy (up to 24 h old) is shown with a notice. Set `TEMPUS_CACHE_TTL=0` to turn the cache off completely
- after a confirmed block the app stops sending requests for 30 s, so it does not hammer Tempus while blocked
- blocks are reported to the user ("Tempus blockerar eller svarar inte just nu") instead of "no swimmers found", and every 403/429 is logged with status, `Retry-After`, `Server` and the start of the response body, so the Render logs show whether it is rate limiting or a block

If the same code works from your own computer but not from Render, the cause is most likely Render's IP addresses; code changes cannot fix that. Ask Tempus about API access.

Tests: `python3 -m unittest test_tempus_client test_points`
