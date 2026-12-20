/* World Aquatics points helpers: P = floor(1000 * (B / T)^3).
 * Mirrors points.py. Base times come from /api/base-times (data/base_times.json). */
(function () {
    const EPS = 1e-9;

    const STROKES = ['Freestyle', 'Backstroke', 'Breaststroke', 'Butterfly', 'Individual Medley'];
    const SHORT_NAMES = {
        'Freestyle': 'Free', 'Backstroke': 'Back', 'Breaststroke': 'Breast',
        'Butterfly': 'Fly', 'Individual Medley': 'IM'
    };

    // Standard individual events per course (distances in metres).
    const DISTANCES = {
        LCM: {
            'Freestyle': [50, 100, 200, 400, 800, 1500],
            'Backstroke': [50, 100, 200],
            'Breaststroke': [50, 100, 200],
            'Butterfly': [50, 100, 200],
            'Individual Medley': [200, 400]
        },
        SCM: {
            'Freestyle': [50, 100, 200, 400, 800, 1500],
            'Backstroke': [50, 100, 200],
            'Breaststroke': [50, 100, 200],
            'Butterfly': [50, 100, 200],
            'Individual Medley': [100, 200, 400]
        }
    };

    let baseTimes = { tables: {}, historical: {} };
    let loadPromise = null;

    function loadBaseTimes() {
        if (!loadPromise) {
            loadPromise = fetch('/api/base-times')
                .then(r => (r.ok ? r.json() : { tables: {} }))
                .catch(() => ({ tables: {} }))
                .then(data => {
                    baseTimes = data && data.tables ? data : { tables: {} };
                    return baseTimes;
                });
        }
        return loadPromise;
    }

    /** '54.80', '54,80', '1:05.50', '00:54.80' -> seconds, or null. */
    function parseTime(value) {
        if (value === null || value === undefined) return null;
        const s = String(value).trim().replace(',', '.');
        if (!s) return null;
        const parts = s.split(':');
        if (parts.length > 3 || !parts.every(p => /^\d+(\.\d+)?$/.test(p))) return null;
        const total = parts.reduce((acc, p) => acc * 60 + parseFloat(p), 0);
        return total > 0 ? total : null;
    }

    /** seconds -> 'ss.hh' or 'm:ss.hh' */
    function formatTime(seconds) {
        const hundredths = Math.round(seconds * 100);
        const minutes = Math.floor(hundredths / 6000);
        const rest = hundredths % 6000;
        const secs = Math.floor(rest / 100);
        const hund = rest % 100;
        const pad = n => String(n).padStart(2, '0');
        return minutes ? `${minutes}:${pad(secs)}.${pad(hund)}` : `${secs}.${pad(hund)}`;
    }

    function pointsFromTime(base, seconds) {
        if (!(base > 0) || !(seconds > 0)) return 0;
        return Math.floor(1000 * Math.pow(base / seconds, 3) + EPS);
    }

    /** Slowest time (whole hundredths) that still gives at least `points`. */
    function timeFromPoints(base, points) {
        if (!(base > 0) || !(points > 0)) return null;
        let h = Math.floor(base * Math.cbrt(1000 / points) * 100 + EPS);
        while (pointsFromTime(base, (h + 1) / 100) >= points) h++;
        while (h > 1 && pointsFromTime(base, h / 100) < points) h--;
        return h / 100;
    }

    function isHistorical(year) {
        return !!(baseTimes.historical && baseTimes.historical[String(year)]);
    }

    /** Label for a base year in dropdowns, e.g. "2004 (first table)" or just "2026". */
    function yearLabel(year) {
        const h = baseTimes.historical && baseTimes.historical[String(year)];
        return (h && h.label) || String(year);
    }

    /** Returns { base, year } or null. Nearest earlier table first, then later.
     *  Historical tables (e.g. 2004) are only used when that exact year is asked for. */
    function lookupBase(year, course, gender, distance, category) {
        const tables = baseTimes.tables || {};
        const key = `${distance} ${category}`;
        const years = Object.keys(tables).filter(y => !isHistorical(y)).map(Number).sort((a, b) => a - b);
        const exact = tables[String(year)] ? [year] : [];
        const order = exact.concat(years.filter(y => y <= year).reverse(), years.filter(y => y > year));
        for (const y of order) {
            const t = tables[String(y)];
            const base = t && t[course] && t[course][gender] && t[course][gender][key];
            if (base) return { base: Number(base), year: y };
        }
        return null;
    }

    function availableYears() {
        return Object.keys(baseTimes.tables || {}).map(Number).sort((a, b) => b - a);
    }

    window.AquaPoints = {
        STROKES, SHORT_NAMES, DISTANCES,
        loadBaseTimes, parseTime, formatTime, pointsFromTime, timeFromPoints,
        lookupBase, availableYears, isHistorical, yearLabel
    };
})();
