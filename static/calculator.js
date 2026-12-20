/* Stand-alone points calculator: time <-> points, always visible under the search/results. */
document.addEventListener('DOMContentLoaded', () => {
    const AP = window.AquaPoints;
    const root = document.getElementById('points-calculator');
    if (!root || !AP) return;

    const genderEl = document.getElementById('pc-gender');
    const strokeEl = document.getElementById('pc-stroke');
    const distanceEl = document.getElementById('pc-distance');
    const courseEl = document.getElementById('pc-course');
    const yearEl = document.getElementById('pc-year');
    const timeEl = document.getElementById('pc-time');
    const pointsEl = document.getElementById('pc-points');
    const infoEl = document.getElementById('pc-info');

    let lastEdited = 'time'; // which field drives the other one

    AP.STROKES.forEach(s => {
        const o = document.createElement('option');
        o.value = s;
        o.textContent = s;
        strokeEl.appendChild(o);
    });

    function fillDistances() {
        const prev = distanceEl.value;
        const list = AP.DISTANCES[courseEl.value][strokeEl.value];
        distanceEl.innerHTML = '';
        list.forEach(d => {
            const o = document.createElement('option');
            o.value = String(d);
            o.textContent = `${d} m`;
            distanceEl.appendChild(o);
        });
        distanceEl.value = list.includes(Number(prev)) ? prev : (list.includes(100) ? '100' : String(list[0]));
    }

    function fillYears() {
        const now = new Date().getFullYear();
        const years = new Set(AP.availableYears());
        years.add(now);
        const prev = yearEl.value;
        yearEl.innerHTML = '';
        Array.from(years).sort((a, b) => b - a).forEach(y => {
            const o = document.createElement('option');
            o.value = String(y);
            o.textContent = AP.yearLabel(y);
            yearEl.appendChild(o);
        });
        yearEl.value = prev && years.has(Number(prev)) ? prev : String(now);
    }

    function setInfo(text, isError) {
        infoEl.textContent = text;
        infoEl.classList.toggle('error', !!isError);
    }

    function recalc() {
        const found = AP.lookupBase(
            Number(yearEl.value), courseEl.value, genderEl.value,
            Number(distanceEl.value), strokeEl.value
        );
        if (!found) {
            setInfo('No base time available for this event yet.', true);
            if (lastEdited === 'time') pointsEl.value = '';
            else timeEl.value = '';
            return;
        }
        const usedNote = found.year !== Number(yearEl.value) ? ` (closest available table: ${found.year})` : '';
        const retroNote = AP.isHistorical(found.year)
            ? ' \u00b7 historical table, calculated with today\'s formula' : '';
        setInfo(`Base time (1000 pts): ${AP.formatTime(found.base)} \u00b7 ${courseEl.value} ${found.year}${usedNote}${retroNote}`, false);

        if (lastEdited === 'time') {
            const secs = AP.parseTime(timeEl.value);
            pointsEl.value = secs ? String(AP.pointsFromTime(found.base, secs)) : '';
            if (timeEl.value.trim() && !secs) setInfo('Unrecognised time', true);
        } else {
            const pts = parseInt(pointsEl.value, 10);
            const t = pts > 0 ? AP.timeFromPoints(found.base, pts) : null;
            timeEl.value = t ? AP.formatTime(t) : '';
        }
    }

    timeEl.addEventListener('input', () => { lastEdited = 'time'; recalc(); });
    pointsEl.addEventListener('input', () => {
        pointsEl.value = pointsEl.value.replace(/[^\d]/g, '');
        lastEdited = 'points';
        recalc();
    });
    [genderEl, courseEl, yearEl, distanceEl].forEach(el => el.addEventListener('change', () => {
        if (el === courseEl) fillDistances();
        recalc();
    }));
    strokeEl.addEventListener('change', () => { fillDistances(); recalc(); });

    fillDistances();
    fillYears();
    AP.loadBaseTimes().then(() => { fillYears(); recalc(); });
});
