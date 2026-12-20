/* SwingTrainer desktop UI: plain JS, no build step. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const view = $('#view');
const tip = $('#tooltip');

const PHASES = ['address', 'mid_backswing', 'top', 'mid_downswing', 'impact', 'finish'];
const PHASE_LABEL = { address: 'Address', mid_backswing: 'Halfway back', top: 'Top',
  mid_downswing: 'Halfway down', impact: 'Impact', finish: 'Finish' };
let METRICS = [];
let current = { type: null, id: null };
let remote = !['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname);   // opened on a phone
document.body.classList.toggle('remote', remote);

// ------------------------------------------------------------ helpers
const esc = s => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const bold = s => esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');

async function api(path, opts = {}) {
  const headers = opts.body && !(opts.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {};
  const r = await fetch(path, { ...opts, headers });
  if (r.status === 403 && remote) location.href = '/phone';     // this phone isn't connected any more
  if (!r.ok) throw Object.assign(new Error((await r.json().catch(() => ({}))).detail || r.statusText), { status: r.status });
  return r.json();
}
const patch = (path, data) => api(path, { method: 'PATCH', body: JSON.stringify(data) });

const fmtDate = iso => new Date(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
const fmtShort = iso => new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
const fmtLong = iso => new Date(iso).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' });
const fmtTime = iso => new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
const fmtVal = (m, v) => v == null ? '–' : `${Number(v).toFixed(m.digits)}${m.unit}`;

function badness(m, v) {
  if (v == null) return null;
  const [lo, hi] = m.ideal;
  return Math.max(0, lo - v, v - hi) / m.scale;
}
function direction(m, before, after) {
  if (before == null || after == null) return null;
  const b0 = badness(m, before), b1 = badness(m, after);
  if (Math.abs(b0 - b1) < 0.15) return 'same';
  return b1 < b0 ? 'better' : 'worse';
}
const dirCell = d => d === 'better' ? '<span class="better">▲ better</span>'
  : d === 'worse' ? '<span class="worse">▼ worse</span>' : d === 'same' ? '<span class="muted">≈ same</span>' : '';

async function ensureMetrics() {
  if (!METRICS.length) METRICS = (await api('/api/progress')).metrics;
}

function showTip(html, x, y) {
  tip.innerHTML = html; tip.hidden = false;
  const r = tip.getBoundingClientRect();
  tip.style.left = Math.min(x + 14, innerWidth - r.width - 8) + 'px';
  tip.style.top = Math.max(8, y - r.height - 10) + 'px';
}
const hideTip = () => { tip.hidden = true; };

// ------------------------------------------------------------ line chart (single series + ideal band)
function lineChart(el, points, { ideal = null, digits = 2, unit = '', wide = false } = {}) {
  const W = el.clientWidth || (wide ? 760 : 360), H = wide ? 220 : 170, m = { l: 42, r: 14, t: 12, b: 26 };
  const vals = points.map(p => p.y).filter(v => v != null);
  if (!vals.length) { el.innerHTML = '<div class="muted">No data yet</div>'; return; }
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (ideal) { lo = Math.min(lo, ideal[0]); hi = Math.max(hi, ideal[1]); }
  const pad = (hi - lo) * 0.12 || Math.abs(hi) * 0.1 || 1;
  lo -= pad; hi += pad;
  if (!digits && hi - lo < 30) {   // scores: don't make a 1-point change look like a leap
    lo = Math.max(0, Math.round((lo + hi) / 2) - 15); hi = lo + 30;
  }
  const n = points.length, iw = W - m.l - m.r, ih = H - m.t - m.b;
  const X = i => m.l + (n === 1 ? iw / 2 : (i * iw) / (n - 1));
  const Y = v => m.t + ih - ((v - lo) / (hi - lo)) * ih;
  const ticks = [0, 1, 2, 3].map(k => lo + ((hi - lo) * k) / 3);

  let path = '', pen = false;
  points.forEach((p, i) => {
    if (p.y == null) { pen = false; return; }
    path += `${pen ? 'L' : 'M'}${X(i).toFixed(1)},${Y(p.y).toFixed(1)}`; pen = true;
  });
  const labelIdx = n <= 3 ? points.map((_, i) => i) : [0, Math.floor((n - 1) / 2), n - 1];
  el.innerHTML = `
  <svg viewBox="0 0 ${W} ${H}" role="img">
    <g class="grid">${ticks.map(t => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(t)}" y2="${Y(t)}"/>`).join('')}</g>
    ${ideal ? `<rect class="band" x="${m.l}" width="${iw}" y="${Y(ideal[1])}" height="${Math.max(0, Y(ideal[0]) - Y(ideal[1]))}"/>` : ''}
    <g class="axis">${ticks.map(t => `<text x="${m.l - 6}" y="${Y(t) + 4}" text-anchor="end">${t.toFixed(digits > 1 ? 2 : digits)}</text>`).join('')}
      ${labelIdx.map(i => `<text x="${X(i)}" y="${H - 6}" text-anchor="${n > 1 && i === 0 ? 'start' : n > 1 && i === n - 1 ? 'end' : 'middle'}">${esc(points[i].x.length > 16 ? points[i].x.slice(0, 15) + '…' : points[i].x)}</text>`).join('')}</g>
    <line class="cross" y1="${m.t}" y2="${m.t + ih}" x1="-10" x2="-10"/>
    <path class="line" d="${path}"/>
    ${points.map((p, i) => p.y == null ? '' : `<circle class="dot ${p.mark || ''}" data-i="${i}" cx="${X(i)}" cy="${Y(p.y)}" r="4"/>`).join('')}
  </svg>`;
  const svg = $('svg', el), cross = $('.cross', el);
  const nearest = ev => {
    const r = svg.getBoundingClientRect();
    const sx = ((ev.clientX - r.left) / r.width) * W;
    let best = null;
    points.forEach((p, i) => { if (p.y != null && (best == null || Math.abs(X(i) - sx) < Math.abs(X(best) - sx))) best = i; });
    return best;
  };
  svg.addEventListener('mousemove', ev => {
    const i = nearest(ev); if (i == null) return;
    const p = points[i];
    cross.setAttribute('x1', X(i)); cross.setAttribute('x2', X(i));
    $$('.dot', el).forEach(d => d.classList.toggle('hot', +d.dataset.i === i));
    showTip(`${esc(p.x)}<br><b>${Number(p.y).toFixed(digits)}${unit}</b>${p.sub ? `<br>${esc(p.sub)}` : ''}${p.mark ? `<br>${p.mark === 'clicked' ? 'It clicked' : 'Starred'}` : ''}`, ev.clientX, ev.clientY);
    svg.style.cursor = p.href ? 'pointer' : 'default';
  });
  svg.addEventListener('mouseleave', () => { hideTip(); cross.setAttribute('x1', -10); cross.setAttribute('x2', -10); });
  svg.addEventListener('click', ev => { const i = nearest(ev); if (i != null && points[i].href) location.hash = points[i].href; });
}

function chartCard(title, help, latest) {
  return `<div class="card"><div class="chart-head"><h3 title="${esc(help)}">${esc(title)} <span class="muted" style="cursor:help">ⓘ</span></h3>
    <span class="latest">${latest}</span></div><div class="chart"></div></div>`;
}

// ------------------------------------------------------------ shared pieces
const ICON = {
  star: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.2l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17.2l-5.4 2.9 1-6.1L3.200 9.700l6.100-.9z"/></svg>',
  bulb: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 17.500h6M10 20.500h4M12 3.500a6 6 0 0 0-3.700 10.700c.6.500.9 1.100.9 1.800v1.500h5.600V16c0-.7.3-1.300.9-1.800A6 6 0 0 0 12 3.500z"/></svg>',
  trash: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4.500 7h15M9.500 7V4.500h5V7M6.500 7l.8 12.500h9.400L17.500 7M10.200 10.500v5.500M13.800 10.500v5.500"/></svg>',
};
const FLAG = {
  favorite: { icon: ICON.star, on: 'Starred', off: 'Star' },
  clicked: { icon: ICON.bulb, on: 'It clicked', off: 'It clicked' },
};
/* kind is 'swings' or 'sessions', matching the API path. */
const flagBtn = (kind, item, flag, withText = false) =>
  `<button class="flag ${flag} ${withText ? '' : 'icon-only'}" data-flag="${flag}" data-kind="${kind}" data-id="${item.id}" aria-pressed="${!!item[flag]}"
    ${withText ? '' : `aria-label="${FLAG[flag].off}: ${esc(item.name)}"`} title="${flag === 'favorite' ? 'Star this one' : 'Mark it as one where it clicked'}">${FLAG[flag].icon}${withText ? `<span>${item[flag] ? FLAG[flag].on : FLAG[flag].off}</span>` : ''}</button>`;
const delBtn = (kind, item, withText = false) =>
  `<button class="del ${withText ? 'ghost' : 'icon-only'}" data-del="${kind}" data-id="${item.id}" data-name="${esc(item.name)}" ${withText ? '' : `aria-label="Delete ${esc(item.name)}"`} title="Delete (you can undo)">${ICON.trash}${withText ? '<span>Delete</span>' : ''}</button>`;
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const scoreBadge = v => v == null ? '' : `<span class="score" title="100 = every measurement in its target range">${v}</span>`;

let toastTimer = null;
function toast(text, undo) {
  const t = $('#toast');
  t.innerHTML = `<span>${esc(text)}</span>${undo ? '<button>Undo</button>' : ''}`;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, undo ? 9000 : 4000);
  if (undo) $('button', t).onclick = async () => { t.hidden = true; try { await undo(); } catch (e) { toast(e.message); } };
}

async function removeItems(kind, ids, name) {
  for (const id of ids) await api(`/api/${kind}/${id}`, { method: 'DELETE' });
  const here = location.hash;
  toast(`${name} deleted.`, async () => {
    for (const id of ids) await api(`/api/trash/${kind}/${id}/restore`, { method: 'POST' });
    if (location.hash === here) route(); else location.hash = here;
  });
}

document.addEventListener('click', async ev => {
  const b = ev.target.closest('[data-flag],[data-del]');
  if (!b) return;
  ev.preventDefault(); ev.stopPropagation();
  try {
    if (b.dataset.flag) {
      const on = b.getAttribute('aria-pressed') !== 'true', flag = b.dataset.flag;
      await patch(`/api/${b.dataset.kind}/${b.dataset.id}`, { [flag]: on ? 1 : 0 });
      $$(`[data-flag="${flag}"][data-kind="${b.dataset.kind}"][data-id="${b.dataset.id}"]`).forEach(x => {
        x.setAttribute('aria-pressed', on);
        const label = $('span', x); if (label) label.textContent = on ? FLAG[flag].on : FLAG[flag].off;
      });
    } else {
      const kind = b.dataset.del, id = +b.dataset.id;
      await removeItems(kind, [id], b.dataset.name);
      if (kind === 'sessions' && current.type === 'session') location.hash = '#/sessions';
      else if (kind === 'swings' && current.type === 'swing') location.hash = `#/session/${current.session}`;
      else route();
    }
  } catch (e) { toast(e.message); }
}, true);

/* A heading you can click and type in. Empty goes back to the automatic name. */
const nameInput = (item, auto) => `<input type="text" class="name-input" id="name" maxlength="80" value="${esc(item.name)}" data-auto="${esc(auto)}" aria-label="Name" title="Click to rename">`;
function wireName(path) {
  const el = $('#name');
  el.onkeydown = e => { if (e.key === 'Enter') el.blur(); };
  el.onchange = async () => {
    const v = el.value.trim();
    try { const r = await patch(path, { title: v === el.dataset.auto ? '' : v }); el.value = r.name; toast('Renamed.'); }
    catch (e) { toast(e.message); }
  };
}

function swingTile(w, { pick = false, where = false } = {}) {
  const ready = w.status === 'done';
  const img = w.thumb && ready ? `<img src="${w.thumb}" loading="lazy" alt="">`
    : `<div class="ph">${w.status === 'error' ? '⚠ ' + esc(w.error || 'Failed') : w.finding ? 'Looking for swings…' : w.status === 'processing' ? 'Analyzing…' : 'Waiting…'}</div>`;
  return `<div class="swing" data-id="${w.id}">
    <a href="#/swing/${w.id}" class="pic" aria-label="Open ${esc(w.name)}">${img}${scoreBadge(w.score)}${w.drill_result ? `<span class="score ${VERDICT_CLASS[w.drill_result.verdict]}">${{ good: 'Right', close: 'Nearly', off: 'Not yet' }[w.drill_result.verdict]}</span>` : ''}${w.auto_star && w.favorite ? '<span class="ribbon">Best of its video</span>' : ''}</a>
    ${pick && ready ? `<input type="checkbox" class="pick" aria-label="Select ${esc(w.name)}">` : ''}
    <div class="meta"><a class="title" href="#/swing/${w.id}">${esc(w.name)}</a>
      <div class="muted">${where ? esc(w.session_name) : fmtTime(w.recorded_at)}${w.club ? ' · ' + esc(w.club) : ''}${w.kind === 'drill' ? ' · ' + esc((w.drill_name || 'drill').toLowerCase()) : ''}</div>
      ${w.note ? `<div class="quote">${esc(w.note)}</div>` : ''}
      <div class="tile-actions">${flagBtn('swings', w, 'favorite')}${flagBtn('swings', w, 'clicked')}<span class="spacer"></span>${delBtn('swings', w)}</div></div></div>`;
}

function sessionCard(s) {
  const waiting = s.n_swings - (s.n_done || 0);
  return `<div class="card session-card">
    <a class="cover" href="#/session/${s.id}" aria-label="Open ${esc(s.name)}"><div class="thumbs">${s.thumbs.slice(0, 5).map(t => `<img src="${t}" loading="lazy" alt="">`).join('') || '<span class="muted">No swings yet</span>'}</div></a>
    <div class="row-between"><a class="title" href="#/session/${s.id}">${esc(s.name)}</a>${scoreBadge(s.score)}</div>
    <div class="muted">${fmtDate(s.started_at)}, ${fmtTime(s.started_at)} · ${plural(s.n_swings, 'swing')}${waiting ? ` (${waiting} not analyzed)` : ''}</div>
    ${s.notes ? `<div class="quote">${esc(s.notes)}</div>` : ''}
    <div class="chips">${s.top_fault ? `<span class="chip">${esc(s.top_fault)}</span>` : ''}${s.n_clicked ? `<span class="chip clicked">${s.n_clicked} clicked</span>` : ''}${s.n_starred ? `<span class="chip starred">${s.n_starred} starred</span>` : ''}</div>
    <div class="tile-actions">${flagBtn('sessions', s, 'favorite')}${flagBtn('sessions', s, 'clicked')}<span class="spacer"></span>${delBtn('sessions', s)}</div></div>`;
}

const emptyLibrary = () => `<div class="empty"><h2>Send your first swing</h2>
  <p>Film in slo-mo from behind, looking down the target line, with your whole body in frame.</p>
  <p>${remote ? 'Then add it here.' : 'Then click <b>Connect phone</b> to send it from your iPhone, or drag a video onto this window.'}</p>
  <a class="btn primary" href="#/send">Add videos</a></div>`;

// ------------------------------------------------------------ home
async function homeView() {
  await ensureMetrics();
  const [sessions, prog, swings] = await Promise.all([api('/api/sessions'), api('/api/progress'), api('/api/swings')]);
  if (!sessions.length) { view.innerHTML = emptyLibrary(); return; }
  const latest = sessions.find(s => s.n_done) || sessions[0];
  const d = await api(`/api/sessions/${latest.id}`);
  const best = d.swings.find(w => w.id === d.stats.best_swing_id) || d.swings.find(w => w.status === 'done');
  const still = best && (best.stills.top || best.thumb);
  const feelSwing = d.focus && hasFeel(d.focus.fault) && [best, ...d.swings].find(w => w?.pose && w.faults.includes(d.focus.fault));
  const before = !d.problem && d.prev_stats ? d.prev_stats.score : null;
  const change = before != null && d.stats.score != null ? d.stats.score - before : null;
  const found = uploadCards(d), drill = d.stats.n ? null : d.uploads.map(u => u.drill).filter(Boolean).at(-1);   // a session of drills only
  const keepers = swings.filter(w => w.clicked || w.favorite).sort((a, b) => b.clicked - a.clicked || b.id - a.id).slice(0, 6);

  view.innerHTML = `
    <div class="home-top">
      <div class="card hero">
        ${still ? `<a class="hero-pic" href="#/swing/${best.id}"><img src="${still}" alt="Best swing of ${esc(d.name)}, at the top"></a>` : ''}
        <div class="hero-body">
          <div class="muted">Latest session · ${fmtDate(d.started_at)}, ${fmtTime(d.started_at)}</div>
          <h1><a href="#/session/${d.id}">${esc(d.name)}</a></h1>
          ${d.stats.score != null ? `<div class="big-score">${d.stats.score}<small>score out of 100</small>${change ? `<span class="${change > 0 ? 'better' : 'worse'}">${change > 0 ? '▲' : '▼'} ${Math.abs(change)} since ${esc(d.prev_session.name)}</span>` : ''}</div>` : ''}
          <p>${[d.stats.n || !d.stats.n_drills ? plural(d.stats.n, 'swing') : '', d.stats.n_drills ? plural(d.stats.n_drills, 'drill rep') : ''].filter(Boolean).join(' and ')} analyzed.${d.problem ? ` <span class="muted">${esc(d.problem)}</span>` : ''}</p>
          ${d.notes ? `<div class="quote">${esc(d.notes)}</div>` : ''}
          <div class="controls"><a class="btn primary" href="#/session/${d.id}">Open session</a>
            ${best && !drill ? `<a class="btn" href="#/swing/${best.id}">Watch best swing</a>` : ''}
            ${d.prev_session && d.stats.n ? `<a class="btn" href="#/compare?sa=${d.prev_session.id}&sb=${d.id}">Compare with ${esc(d.prev_session.name)}</a>` : ''}</div>
        </div>
      </div>
      <div class="card focus"><h2>Work on this next</h2>
        ${d.focus ? `<h3>${esc(d.focus.fault)}</h3><p class="muted">Seen in ${d.focus.count} of ${plural(d.stats.n, 'swing')}.</p>
          <p>${esc(d.focus.what_it_means)}</p><p><b>Try:</b> ${esc(d.focus.common_fix)}</p>
          ${feelSwing ? `<div class="controls"><a class="btn primary" href="${feelLink(feelSwing.id, d.focus.fault)}">Show me the feel</a><a class="btn" href="#/send?drill=${FEELS[d.focus.fault].key}">Film the ${esc(FEELS[d.focus.fault].drill.toLowerCase())}</a></div>` : ''}`
          : d.stats.n ? '<p>Nothing crossed the fault thresholds last session. Keep doing that.</p>' : drill ? `<h3>${esc(drill.name)}</h3><p>${drill.fix ? esc(drill.fix.cue) : esc(drill.carry || drill.text)}</p>
            <div class="controls"><a class="btn primary" href="#/send?drill=${drill.key}">Film another set</a><a class="btn" href="#/send">Send full swings</a></div>`
          : '<p class="muted">Send a swing to get your first pointer.</p>'}</div>
    </div>
    ${found ? `<section>${found}</section>` : ''}
    <section><div class="section-head"><h2>Keepers</h2><a href="#/progress">See progress</a></div>
      ${keepers.length ? `<div class="swing-grid">${keepers.map(w => swingTile(w, { where: true })).join('')}</div>`
        : `<div class="hint">Star the swings you like and tap the bulb on ones where it clicked. They'll collect here so you can go back to that feel.</div>`}</section>
    ${prog.sessions.length > 1 ? `<section><div class="section-head"><h2>Score by session</h2><a href="#/progress">All measurements</a></div><div class="card"><div class="chart" id="home-chart"></div></div></section>` : ''}
    <section><div class="section-head"><h2>Recent sessions</h2><a href="#/sessions">All sessions</a></div>
      <div class="session-grid">${sessions.slice(0, 4).map(sessionCard).join('')}</div></section>`;
  if (prog.sessions.length > 1) lineChart($('#home-chart'), sessionPoints(prog.sessions, 'score'), { digits: 0, wide: true });
}

// ------------------------------------------------------------ sessions
let sessionFilter = 'all';
async function sessionsView() {
  const [all, trash] = await Promise.all([api('/api/sessions'), api('/api/trash')]);
  const binned = trash.sessions.length + trash.swings.length;
  const keep = { all: () => true, favorite: s => s.favorite || s.n_starred, clicked: s => s.clicked || s.n_clicked }[sessionFilter];
  const shown = all.filter(keep);
  const days = new Map();
  for (const s of shown) { const k = s.started_at.slice(0, 10); days.set(k, [...(days.get(k) || []), s]); }
  view.innerHTML = `
    <div class="page-head"><h1>Sessions</h1><div class="segmented" role="group" aria-label="Show">
        ${[['all', 'All'], ['favorite', 'Starred'], ['clicked', 'It clicked']].map(([k, l]) => `<button data-filter="${k}" aria-pressed="${k === sessionFilter}">${l}</button>`).join('')}</div>
      <span class="spacer"></span>${binned ? `<a class="btn ghost" href="#/trash">Recently deleted (${binned})</a>` : ''}</div>
    ${!all.length ? emptyLibrary() : !shown.length ? '<div class="hint">Nothing here yet. Use the star and bulb buttons on a session or swing.</div>' : ''}
    ${[...days.values()].map(list => `<section><h2>${fmtLong(list[0].started_at)}</h2><div class="session-grid">${list.map(sessionCard).join('')}</div></section>`).join('')}`;
  $$('[data-filter]').forEach(b => b.onclick = () => { sessionFilter = b.dataset.filter; route(); });
}

async function trashView() {
  const t = await api('/api/trash');
  const row = (kind, x, detail) => `<div class="trash-row"><div><b>${esc(x.name)}</b><div class="muted">${detail} · deleted ${fmtDate(x.deleted_at)}</div></div><span class="spacer"></span>
    <button data-restore="${kind}/${x.id}">Restore</button><button class="ghost danger" data-purge="${kind}/${x.id}" data-name="${esc(x.name)}">Delete forever</button></div>`;
  view.innerHTML = `<a href="#/sessions" class="muted">← Sessions</a><div class="page-head"><div><h1>Recently deleted</h1>
    <div class="muted">Kept for ${t.days} days, then removed for good.</div></div></div>
    ${t.sessions.length + t.swings.length ? `<div class="card">${t.sessions.map(s => row('sessions', s, `${fmtDate(s.started_at)} · ${plural(s.n_swings, 'swing')}`)).join('')}
      ${t.swings.map(w => row('swings', w, `Swing from ${fmtDate(w.recorded_at)}`)).join('')}</div>` : '<div class="hint">Nothing here.</div>'}`;
  $$('[data-restore]').forEach(b => b.onclick = async () => { await api(`/api/trash/${b.dataset.restore}/restore`, { method: 'POST' }); toast('Restored.'); route(); });
  $$('[data-purge]').forEach(b => b.onclick = async () => {
    if (!confirm(`Delete ${b.dataset.name} forever, including its videos? This can't be undone.`)) return;
    await api(`/api/trash/${b.dataset.purge}`, { method: 'DELETE' }); route();
  });
}

// ------------------------------------------------------------ one session
/* Best-swing and drill cards for the videos of a session. */
function uploadCards(s) {
  const cards = s.uploads.map(u => u.drill ? drillCard(u.drill) : u.best ? bestCard(u.best) : '').filter(Boolean);
  if (!s.uploads.some(u => u.best) && s.best) cards.unshift(bestCard(s.best));
  return cards.length ? `<div class="found">${cards.join('')}</div>` : '';
}
async function sessionView(sid) {
  await ensureMetrics();
  const s = await api(`/api/sessions/${sid}`);
  const st = s.stats, ps = s.prev_stats?.n ? s.prev_stats : null;
  const swings = s.swings, done = swings.filter(w => w.status === 'done' && w.kind === 'swing');
  const isToday = new Date(s.started_at).toDateString() === new Date().toDateString();

  view.innerHTML = `
    <nav class="tabs" aria-label="Sessions on ${esc(fmtDate(s.started_at))}"><span class="muted">${fmtDate(s.started_at)}</span>
      ${s.day_sessions.map(x => `<a href="#/session/${x.id}" ${x.id === sid ? 'aria-current="page"' : ''}>${esc(x.name)} <small>${x.n_swings}</small></a>`).join('')}
      ${isToday ? '<button class="ghost" data-new-session>+ New session</button>' : ''}</nav>
    <div class="page-head">
      <div class="grow">${nameInput(s, `Session ${s.number}`)}
        <div class="muted">${fmtTime(s.started_at)} · ${plural(swings.length, 'swing')}${st.score != null ? ` · average score <b>${st.score}</b>` : ''}</div></div>
      ${done.length ? `<a class="btn" href="#/compare?${s.prev_session ? `sa=${s.prev_session.id}&` : ''}sb=${sid}">Compare session</a>` : ''}
      <a class="btn" href="#/send?session=${sid}">Add videos</a>
      ${flagBtn('sessions', s, 'favorite', true)}${flagBtn('sessions', s, 'clicked', true)}${delBtn('sessions', s, true)}
    </div>
    ${!swings.length ? `<div class="empty"><h2>Ready for swings</h2><p>The next videos you send will land here.</p></div>` : `
    ${uploadCards(s)}
    <section><div class="section-head"><h2>Swings</h2><span class="muted">Tick swings to compare, move or delete several at once.</span></div>
      <div class="swing-grid" id="swings">${swings.map(w => swingTile(w, { pick: true })).join('')}</div></section>
    <div class="grid cols-2">
      <div class="card"><h2>Recap</h2><ul class="recap">${s.recap.map(l => `<li>${bold(l)}</li>`).join('')}</ul></div>
      <div class="card"><h2>${ps ? `Compared with ${esc(s.prev_session.name)}` : 'Averages'}</h2>
        <table><tr><th>Measurement</th>${ps ? `<th>${esc(s.prev_session.name)}</th>` : ''}<th>${ps ? 'This session' : 'Average'}</th>${ps && !s.problem ? '<th></th>' : ''}</tr>
        ${METRICS.map(m => `<tr><td title="${esc(m.help)}">${esc(m.label)}</td>${ps ? `<td class="num">${fmtVal(m, ps.means[m.key])}</td>` : ''}
          <td class="num">${fmtVal(m, st.means[m.key])}</td>${ps && !s.problem ? `<td>${dirCell(direction(m, ps.means[m.key], st.means[m.key]))}</td>` : ''}</tr>`).join('')}
        </table></div>
    </div>`}
    <section><h2>Notes</h2><textarea id="s-notes" aria-label="Session notes" placeholder="What you worked on, how it felt, what to try next time">${esc(s.notes || '')}</textarea></section>
    ${done.length >= 3 ? '<section><h2>Swing by swing</h2><div class="grid charts" id="s-charts"></div></section>' : ''}
    <div class="bulk" id="bulk" hidden><b id="bulk-n"></b><button id="b-compare">Compare</button><button id="b-star">Star</button><button id="b-click">It clicked</button>
      <select id="b-move" aria-label="Move to another session"></select><button id="b-del" class="danger">Delete</button><button id="b-clear" class="ghost">Clear</button></div>`;

  wireName(`/api/sessions/${sid}`);
  $('#s-notes').onchange = async e => { await patch(`/api/sessions/${sid}`, { notes: e.target.value }); toast('Notes saved.'); };
  if (done.length >= 3) {
    const box = $('#s-charts');
    for (const m of METRICS) {
      if (done.every(w => w.values[m.key] == null)) continue;
      box.insertAdjacentHTML('beforeend', chartCard(m.label, m.help, fmtVal(m, st.means[m.key]) + ' <small>avg</small>'));
      lineChart($('.chart', box.lastElementChild), done.map(w => swingPoint(w, m.key)), { ideal: m.ideal, digits: m.digits, unit: m.unit });
    }
  }

  const ids = () => $$('.pick:checked', view).map(x => +x.closest('.swing').dataset.id);
  const update = () => {
    const n = ids().length;
    $('#bulk').hidden = !n; $('#bulk-n').textContent = `${n} selected`; $('#b-compare').disabled = n !== 2;
    $('#b-compare').title = n === 2 ? '' : 'Select exactly two swings';
  };
  $$('.pick', view).forEach(box => box.onchange = () => { box.closest('.swing').classList.toggle('picked', box.checked); update(); });
  $('#b-clear').onclick = () => { $$('.pick:checked', view).forEach(b => { b.checked = false; b.onchange(); }); };
  $('#b-compare').onclick = () => { const [a, b] = ids(); location.hash = `#/compare?a=${a}&b=${b}`; };
  const flagAll = async flag => { for (const id of ids()) await patch(`/api/swings/${id}`, { [flag]: 1 }); route(); };
  $('#b-star').onclick = () => flagAll('favorite');
  $('#b-click').onclick = () => flagAll('clicked');
  $('#b-del').onclick = async () => { const x = ids(); await removeItems('swings', x, plural(x.length, 'swing')); route(); };
  if (swings.length) {
    const others = (await api('/api/sessions')).filter(x => x.id !== sid);
    const sel = $('#b-move');
    if (!sel) return;   // left the page meanwhile
    sel.innerHTML = `<option value="">Move to…</option><option value="new">A new session</option>${others.map(x => `<option value="${x.id}">${esc(x.name)} (${fmtShort(x.started_at)})</option>`).join('')}`;
    sel.onchange = async () => {
      const moving = ids(), asNew = sel.value === 'new';
      const to = await api('/api/swings/move', { method: 'POST', body: JSON.stringify({ ids: moving, session_id: asNew ? null : +sel.value }) });
      toast(`Moved ${plural(moving.length, 'swing')} to ${to.name}.`, async () => {
        await api('/api/swings/move', { method: 'POST', body: JSON.stringify({ ids: moving, session_id: sid }) });
        if (asNew) await api(`/api/sessions/${to.id}`, { method: 'DELETE' });
        location.hash === `#/session/${sid}` ? route() : location.hash = `#/session/${sid}`;
      });
      location.hash = `#/session/${to.id}`;
    };
  }
}

// ------------------------------------------------------------ progress
const sessionPoints = (list, key) => list.map(t => ({ x: t.name, y: key === 'score' ? t.score : t.means[key],
  href: `#/session/${t.session_id}`, sub: `${fmtShort(t.date)} · ${plural(t.n, 'swing')}`, mark: t.clicked ? 'clicked' : t.favorite ? 'favorite' : '' }));
const swingPoint = (w, key) => ({ x: w.name, y: key === 'score' ? w.score : w.values[key], href: `#/swing/${w.id}`,
  sub: w.session_name || fmtTime(w.recorded_at), mark: w.clicked ? 'clicked' : w.favorite ? 'favorite' : '' });

let progressBy = 'session';
async function progressView() {
  await ensureMetrics();
  const [prog, swings] = await Promise.all([api('/api/progress'), api('/api/swings')]);
  const trend = prog.sessions;
  if (!trend.length) { view.innerHTML = emptyLibrary(); return; }
  const full = swings.filter(w => w.kind === 'swing' && w.score != null);
  const first = trend[0], last = trend.at(-1), many = trend.length > 1;
  const points = key => progressBy === 'session' ? sessionPoints(trend, key) : full.map(w => swingPoint(w, key));
  const clicked = swings.filter(w => w.clicked).reverse();
  const starred = swings.filter(w => w.favorite && !w.clicked).reverse();
  const problems = [...new Set(trend.map(t => t.problem).filter(Boolean))];
  const recent = trend.slice(-6);
  const faults = [...new Set(recent.flatMap(t => Object.keys(t.fault_rate)))];

  view.innerHTML = `
    <div class="page-head"><h1>Progress</h1><div class="segmented" role="group" aria-label="Chart by">
      ${[['session', 'By session'], ['swing', 'Every swing']].map(([k, l]) => `<button data-by="${k}" aria-pressed="${k === progressBy}">${l}</button>`).join('')}</div></div>
    ${problems.map(p => `<div class="info-box">${esc(p.replace('This session', trend.find(t => t.problem === p).name))}</div>`).join('')}
    <div class="grid progress-top">
      <div class="card"><div class="chart-head"><h2>Score</h2><span class="latest">${last.score ?? '–'} <small>latest</small></span></div><div class="chart" id="score-chart"></div>
        <p class="muted legend"><span class="key clicked"></span>It clicked <span class="key favorite"></span>Starred</p></div>
      <div class="card"><h2>${many ? 'Then and now' : 'Where you started'}</h2>
        <table><tr><th>Measurement</th><th>${esc(first.name)}</th>${many ? `<th>${esc(last.name)}</th>${problems.length ? '' : '<th></th>'}` : '<th>Target</th>'}</tr>
        ${METRICS.map(m => `<tr><td title="${esc(m.help)}">${esc(m.label)}</td><td class="num">${fmtVal(m, first.means[m.key])}</td>
          ${many ? `<td class="num">${fmtVal(m, last.means[m.key])}</td>${problems.length ? '' : `<td>${dirCell(direction(m, first.means[m.key], last.means[m.key]))}</td>`}` : `<td class="num muted">${m.ideal.map(v => v.toFixed(m.digits)).join(' to ')}</td>`}</tr>`).join('')}</table>
        ${many && first.best_swing_id && last.best_swing_id ? `<div class="controls"><a class="btn" href="#/compare?a=${first.best_swing_id}&b=${last.best_swing_id}">Watch best swings side by side</a></div>` : ''}</div>
    </div>
    <section><h2>When it clicked</h2>${clicked.length ? `<div class="swing-grid">${clicked.map(w => swingTile(w, { where: true })).join('')}</div>`
      : '<div class="hint">Tap the bulb on a swing when something clicks, and write down the feel in its note. It shows up here and on the charts.</div>'}</section>
    ${starred.length ? `<section><h2>Starred</h2><div class="swing-grid">${starred.map(w => swingTile(w, { where: true })).join('')}</div></section>` : ''}
    <section><div class="section-head"><h2>Measurements</h2><span class="muted">The green band is the target.</span></div><div class="grid charts" id="charts"></div></section>
    ${faults.length ? `<section><h2>How often each fault shows up</h2><div class="card scroll"><table>
      <tr><th>Fault</th>${recent.map(t => `<th>${esc(t.name)}</th>`).join('')}</tr>
      ${faults.map(f => `<tr><td>${esc(f)}</td>${recent.map(t => `<td class="num">${Math.round((t.fault_rate[f] || 0) * 100)}%</td>`).join('')}</tr>`).join('')}</table></div></section>` : ''}
    <section><details><summary>Every session as a table</summary><div class="card scroll"><table>
      <tr><th>Session</th><th>Date</th><th>Swings</th><th>Score</th>${METRICS.map(m => `<th>${esc(m.label)}</th>`).join('')}</tr>
      ${trend.map(t => `<tr><td><a href="#/session/${t.session_id}">${esc(t.name)}</a></td><td>${fmtShort(t.date)}</td><td class="num">${t.n}</td><td class="num">${t.score ?? '–'}</td>
        ${METRICS.map(m => `<td class="num">${fmtVal(m, t.means[m.key])}</td>`).join('')}</tr>`).join('')}</table></div></details></section>`;

  $$('[data-by]').forEach(b => b.onclick = () => { progressBy = b.dataset.by; route(); });
  lineChart($('#score-chart'), points('score'), { digits: 0, wide: true });
  const charts = $('#charts');
  for (const m of METRICS) {
    const pts = points(m.key);
    const none = pts.every(p => p.y == null);
    charts.insertAdjacentHTML('beforeend', chartCard(m.label, m.help, fmtVal(m, last.means[m.key])));
    const box = $('.chart', charts.lastElementChild);
    if (none) box.innerHTML = `<div class="muted">${m.key === 'tempo' ? 'Not measurable from slowed-down iPhone copies. Send the original slo-mo to get tempo.' : 'No data yet.'}</div>`;
    else lineChart(box, pts, { ideal: m.ideal, digits: m.digits, unit: m.unit });
  }
}

// ------------------------------------------------------------ single swing
async function swingView(wid) {
  await ensureMetrics();
  const w = await api(`/api/swings/${wid}`);
  current.status = w.status; current.session = w.session_id;
  const sess = await api(`/api/sessions/${w.session_id}`);
  const back = `<a href="#/session/${w.session_id}" class="muted">← ${esc(sess.name)}</a>`;
  if (w.status !== 'done') {
    view.innerHTML = `${back}<div class="empty"><h2>${w.status === 'error' ? 'Analysis failed' : w.finding ? 'Looking for swings in the video…' : w.status === 'processing' ? 'Analyzing…' : 'Waiting in queue…'}</h2>
      <p>${esc(w.error || w.source_name || '')}</p>
      <div class="controls center">${w.status === 'error' ? '<button id="retry">Try again</button>' : ''}${delBtn('swings', w, true)}</div></div>`;
    $('#retry')?.addEventListener('click', async () => { try { await api(`/api/swings/${wid}/retry`, { method: 'POST' }); route(); } catch (e) { toast(e.message); } });
    return;
  }
  const list = sess.swings.filter(x => x.status === 'done'), at = list.findIndex(x => x.id === wid);
  const prevBest = sess.prev_stats?.best_swing_id, sessBest = sess.stats.best_swing_id;
  const lastClick = (await api('/api/swings')).filter(x => x.clicked && x.id !== wid).at(-1);
  const m = w.metrics, chest = w.drill === 'chest';
  const label = p => chest && p === 'impact' ? 'Back at setup' : chest && p === 'mid_downswing' ? 'Halfway returned' : w.drill && w.drill !== 'pump' && p === 'impact' ? 'Square again' : PHASE_LABEL[p];
  const bestHere = [...sess.uploads.map(u => u.best), sess.best].find(b => b?.id === wid);
  const r = w.drill_result;

  view.innerHTML = `
    <div class="swing-nav">${back}<span class="spacer"></span>
      ${list[at - 1] ? `<a class="btn ghost" href="#/swing/${list[at - 1].id}">← ${esc(list[at - 1].name)}</a>` : ''}
      ${list[at + 1] ? `<a class="btn ghost" href="#/swing/${list[at + 1].id}">${esc(list[at + 1].name)} →</a>` : ''}</div>
    <div class="page-head"><div class="grow">${nameInput(w, w.title ? `Swing ${sess.swings.findIndex(x => x.id === wid) + 1}` : w.name)}
      <div class="muted">${fmtDate(w.recorded_at)}, ${fmtTime(w.recorded_at)}${w.score != null ? ` · score <b>${w.score}</b>` : ''}${w.fps ? ` · ${Math.round(w.fps)} fps` : ''}</div></div>
      ${flagBtn('swings', w, 'favorite', true)}${flagBtn('swings', w, 'clicked', true)}${delBtn('swings', w, true)}</div>
    <div class="swing-layout">
      <div>
        <video id="vid" src="${w.video}" controls playsinline loop autoplay muted></video>
        <div class="controls"><span class="muted">Speed</span>
          ${[0.25, 0.5, 1].map(r => `<button data-rate="${r}" class="${r === 1 ? 'sel' : ''}">${r}x</button>`).join('')}
          <button id="step-back">Frame back</button><button id="step-fwd">Frame forward</button>
          ${w.clean ? '<label class="check"><input type="checkbox" id="skeleton" checked> Skeleton</label>' : ''}</div>
        <div class="strip">${PHASES.filter(p => w.stills[p] && !(chest && p === 'finish')).map(p => `<button data-phase="${p}" title="Jump to ${label(p).toLowerCase()}"><img src="${w.stills[p]}" alt=""><span>${label(p)}</span></button>`).join('')}</div>
      </div>
      <div class="grid">
        ${w.outdated ? `<div class="info-box">Measured by an older version of the analyzer, so these numbers may be off.${w.has_original ? ' <button id="again">Measure again</button>' : ''}</div>` : ''}
        ${w.warnings.map(x => `<div class="info-box">${esc(x)}</div>`).join('')}
        ${bestHere ? bestCard(bestHere, { link: false }) : ''}
        ${r ? `<div class="card"><div class="row-between"><h2>${esc(w.drill_name)}</h2><b class="${VERDICT_CLASS[r.verdict]}">${{ good: 'Done right', close: 'Nearly', off: 'Not yet' }[r.verdict]}</b></div>
          <ul class="checks">${r.checks.map(c => `<li class="${c.ok ? 'ok' : 'miss'}"><b>${esc(c.label)}</b><p>${esc(c.found)}</p>${c.ok ? '' : `<p><b>Try:</b> ${esc(c.cue)}</p>`}</li>`).join('')}</ul>
          <p class="muted">Judged from your body position only. The club and ball aren't tracked.</p>
          <div class="controls"><a class="btn" href="#/send?drill=${w.drill}&session=${w.session_id}">Send another set</a></div></div>` : `
        <div class="card"><h2>What I see</h2>
          ${w.faults_detail.length ? w.faults_detail.map(f => `<div class="fault sev-${f.severity}"><b>${esc(f.fault)}</b> <small>${f.severity}</small>
            <p>${esc(f.evidence)}</p><p class="muted">${esc(f.what_it_means)}</p><p><b>Try:</b> ${esc(f.common_fix)}</p>
            ${w.pose && hasFeel(f.fault) ? `<a class="btn" href="${feelLink(wid, f.fault)}">Show me the feel</a>` : ''}</div>`).join('')
            : '<p>No faults crossed the thresholds on this swing.</p>'}</div>`}
        <div class="card"><h2>How it felt</h2><textarea id="f-note" aria-label="Note" placeholder="The feel, the thought, where the ball went">${esc(w.note)}</textarea>
          <div class="two"><label>Club<input type="text" id="f-club" value="${esc(w.club)}" placeholder="e.g. 7 iron"></label>
          ${w.drill ? '' : '<label>Type<select id="f-kind"><option value="swing">Full swing</option><option value="drill">Drill rep</option></select></label>'}</div></div>
        <div class="card"><h2>Compare</h2><div class="controls">
          ${lastClick ? `<a class="btn" href="#/compare?a=${lastClick.id}&b=${wid}">With one that clicked</a>` : ''}
          ${sessBest && sessBest !== wid ? `<a class="btn" href="#/compare?a=${sessBest}&b=${wid}">With this session's best</a>` : ''}
          ${prevBest ? `<a class="btn" href="#/compare?a=${prevBest}&b=${wid}">With the best of ${esc(sess.prev_session.name)}</a>` : ''}
          <a class="btn" href="#/compare?b=${wid}">With any swing</a></div></div>
        <div class="card"><h2>Measurements</h2>
          ${w.drill ? '' : METRICS.map(mt => `<div class="metric-row"><span>${esc(mt.label)}<span class="help" title="${esc(mt.help)}">ⓘ</span></span>
            <span class="num ${badness(mt, w.values[mt.key]) === 0 ? 'better' : ''}">${mt.key === 'tempo' && !w.tempo_known ? '<span class="muted">not measurable</span>' : fmtVal(mt, w.values[mt.key])}</span></div>`).join('')}
          <details><summary>More detail</summary>
            ${w.tempo_known ? `<div class="metric-row"><span>Backswing / downswing time</span><span>${m.tempo.backswing_s}s / ${m.tempo.downswing_s}s</span></div>` : ''}
            <div class="metric-row"><span>Spine tilt (address → top → impact)</span><span>${m.spine_tilt_deg.address}° → ${m.spine_tilt_deg.top}° → ${m.spine_tilt_deg.impact}°</span></div>
            <div class="metric-row"><span>Lead / trail elbow at top</span><span>${m.joints_3d_deg.lead_elbow_top}° / ${m.joints_3d_deg.trail_elbow_top}°</span></div>
            <div class="metric-row"><span>Trail knee (address → top)</span><span>${m.joints_3d_deg.trail_knee_address}° → ${m.joints_3d_deg.trail_knee_top}°</span></div>
            <div class="metric-row"><span>Turn at top, rough (shoulders / hips)</span><span>${m.rough_turn_deg.shoulders_at_top}° / ${m.rough_turn_deg.hips_at_top}°</span></div>
            <div class="metric-row"><span>Camera view</span><span>${esc(m.view_check.looks_like)}</span></div>
            <div class="metric-row"><span>File</span><span>${esc(w.source_name || '')}</span></div>
            <div class="controls"><a class="btn" href="${w.video}" download>Save video</a></div>
          </details></div>
      </div>
    </div>`;

  wireName(`/api/swings/${wid}`);
  const vid = $('#vid');
  $$('[data-rate]').forEach(b => b.onclick = () => {
    vid.playbackRate = +b.dataset.rate; $$('[data-rate]').forEach(x => x.classList.toggle('sel', x === b));
  });
  const step = d => { vid.pause(); vid.currentTime = Math.max(0, vid.currentTime + d / 30); };
  $('#skeleton')?.addEventListener('change', e => {      // same video with or without the drawing, at the same moment
    const t = vid.currentTime, playing = !vid.paused, rate = vid.playbackRate;
    vid.src = e.target.checked ? w.video : w.clean;
    vid.onloadedmetadata = () => { vid.currentTime = t; vid.playbackRate = rate; if (playing) vid.play().catch(() => {}); };
  });
  $('#step-back').onclick = () => step(-1);
  $('#step-fwd').onclick = () => step(1);
  $$('.strip [data-phase]').forEach(b => b.onclick = () => {
    const p = w.sync?.positions[b.dataset.phase];
    if (p) { vid.pause(); vid.currentTime = p[0] + 0.1; vid.scrollIntoView({ block: 'nearest' }); }
  });
  const save = field => async e => { try { await patch(`/api/swings/${wid}`, { [field]: e.target.value }); toast('Saved.'); } catch (x) { toast(x.message); } };
  if (!w.drill) { $('#f-kind').value = w.kind; $('#f-kind').onchange = save('kind'); }
  $('#f-club').onchange = save('club'); $('#f-note').onchange = save('note');
  $('#again')?.addEventListener('click', async () => { try { await api(`/api/swings/${wid}/reanalyze`, { method: 'POST' }); pollNow(); route(); } catch (e) { toast(e.message); } });
}

// ------------------------------------------------------------ compare
/* Maps time in video A to the same moment of the swing in video B, stretching each section between
   swing positions. Before address and after the finish both run at the same speed. */
function swingMap(a, b) {
  const pts = [];
  for (const p of PHASES) {
    const pa = a.positions[p], pb = b.positions[p];
    if (!pa || !pb) continue;
    const last = pts.at(-1);
    if (last && (pa[0] <= last[0] || pb[0] <= last[1])) continue;   // two positions on one frame
    pts.push([pa[0], pb[0]], [pa[1], pb[1]]);
  }
  const first = pts[0], end = pts.at(-1);
  const at = t => {   // [time in B, B's speed relative to A]
    if (t <= first[0]) return [Math.max(0, first[1] + t - first[0]), 1];
    for (let i = 1; i < pts.length; i++) {
      const [a0, b0] = pts[i - 1], [a1, b1] = pts[i];
      if (t <= a1) { const k = (b1 - b0) / (a1 - a0); return [b0 + (t - a0) * k, k]; }
    }
    return [Math.min(b.duration, end[1] + t - end[0]), 1];
  };
  return { at, start: first[0] - Math.min(first[0], first[1], 1),
    end: end[0] + Math.min(a.duration - end[0], b.duration - end[1]) - 0.04 };
}

const compareHead = (mode, right = '') => `<div class="page-head"><h1>Compare</h1><div class="segmented">
  <a href="#/compare" ${mode === 'swings' ? 'aria-current="page"' : ''}>Two swings</a><a href="#/compare?sessions=1" ${mode === 'sessions' ? 'aria-current="page"' : ''}>Two sessions</a></div><span class="spacer"></span>${right}</div>`;

async function compareSessionsView(params) {
  const list = (await api('/api/sessions')).filter(s => s.n_done);   // newest first
  if (list.length < 2) {
    view.innerHTML = `${compareHead('sessions')}<div class="empty"><h2>You need two sessions with swings</h2><p>Come back after your next session.</p></div>`;
    return;
  }
  const b = +(params.get('sb') || list[0].id), a = +(params.get('sa') || list.find(s => s.id !== b && s.id === list.at(-1).id)?.id || list.find(s => s.id !== b).id);
  const { a: A, b: B, problem } = await api(`/api/compare-sessions?a=${a}&b=${b}`);
  const options = sel => list.map(s => `<option value="${s.id}" ${s.id === sel ? 'selected' : ''}>${esc(s.name)} · ${fmtShort(s.started_at)}${s.score != null ? ` · score ${s.score}` : ''}</option>`).join('');
  const faults = [...new Set([...Object.keys(A.stats.fault_rate), ...Object.keys(B.stats.fault_rate)])];
  const pct = (s, f) => Math.round((s.stats.fault_rate[f] || 0) * 100);
  const side = (s, cls, letter) => `<div class="card"><div class="row-between"><a class="title" href="#/session/${s.id}"><span class="${cls}">${letter}</span> ${esc(s.name)}</a>${scoreBadge(s.stats.score)}</div>
    <div class="muted">${fmtDate(s.started_at)} · ${plural(s.stats.n, 'swing')}</div>${s.notes ? `<div class="quote">${esc(s.notes)}</div>` : ''}
    ${s.best?.thumb ? `<a class="best" href="#/swing/${s.best.id}"><img src="${s.best.stills.top || s.best.thumb}" alt="Best swing of ${esc(s.name)}, at the top"><span class="muted">Best swing: ${esc(s.best.name)}</span></a>` : ''}</div>`;
  view.innerHTML = `${compareHead('sessions', '<button id="swap">Swap A and B</button>')}
    <div class="compare-pickers"><label><span class="label-a">A</span> <select id="pick-a">${options(a)}</select></label>
      <label><span class="label-b">B</span> <select id="pick-b">${options(b)}</select></label></div>
    ${a === b ? '<div class="info-box">Pick two different sessions.</div>' : problem ? `<div class="info-box">${esc(problem)}</div>` : ''}
    <div class="session-pair">${side(A, 'label-a', 'A')}${side(B, 'label-b', 'B')}
      <div class="card"><h2>Averages</h2><table><tr><th>Measurement</th><th class="label-a">A</th><th class="label-b">B</th>${problem ? '' : '<th>B vs A</th>'}</tr>
        <tr><td>Score</td><td class="num">${A.stats.score ?? '–'}</td><td class="num">${B.stats.score ?? '–'}</td>${problem ? '' : '<td></td>'}</tr>
        ${METRICS.map(m => `<tr><td title="${esc(m.help)}">${esc(m.label)}</td><td class="num">${fmtVal(m, A.stats.means[m.key])}</td><td class="num">${fmtVal(m, B.stats.means[m.key])}</td>
          ${problem ? '' : `<td>${dirCell(direction(m, A.stats.means[m.key], B.stats.means[m.key]))}</td>`}</tr>`).join('')}</table>
        ${A.best && B.best ? `<div class="controls"><a class="btn primary" href="#/compare?a=${A.best.id}&b=${B.best.id}">Play best swings side by side</a></div>` : ''}
        ${faults.length ? `<h2 style="margin-top:22px">How often each fault showed up</h2><table><tr><th>Fault</th><th class="label-a">A</th><th class="label-b">B</th></tr>
          ${faults.map(f => `<tr><td>${esc(f)}</td><td class="num">${pct(A, f)}%</td><td class="num">${pct(B, f)}%</td></tr>`).join('')}</table>` : ''}</div></div>`;
  const go = (x, y) => { location.hash = `#/compare?sa=${x}&sb=${y}`; };
  $('#pick-a').onchange = $('#pick-b').onchange = () => go($('#pick-a').value, $('#pick-b').value);
  $('#swap').onclick = () => go(b, a);
}

async function compareView(params) {
  await ensureMetrics();
  if (params.get('sessions') || params.get('sa') || params.get('sb')) return compareSessionsView(params);
  const list = await api('/api/swings');
  if (list.length < 2) {
    view.innerHTML = `${compareHead('swings')}<div class="empty"><h2>Not enough swings to compare</h2><p>Import at least two swings.</p></div>`;
    return;
  }
  const a = +(params.get('a') || list[0].id);
  const b = +(params.get('b') || list.at(-1).id);
  const label = s => `${s.clicked ? '💡 ' : ''}${s.favorite ? '★ ' : ''}${s.name}${s.kind === 'drill' ? ' · drill' : ''}${s.club ? ' · ' + s.club : ''}${s.score != null ? ' · score ' + s.score : ''}`;
  const groups = new Map();
  for (const s of list) groups.set(s.session_id, [s, ...(groups.get(s.session_id) || [])]);
  const options = sel => [...groups.values()].reverse().map(g => `<optgroup label="${esc(g[0].session_name)}">${[...g].reverse().map(s =>
    `<option value="${s.id}" ${s.id === sel ? 'selected' : ''}>${esc(label(s))}</option>`).join('')}</optgroup>`).join('');
  const [A, B] = await Promise.all([api(`/api/swings/${a}`), api(`/api/swings/${b}`)]);

  view.innerHTML = `
    ${compareHead('swings', '<button id="swap">Swap A and B</button>')}
    <div class="compare-pickers">
      <label><span class="label-a">A</span> <select id="pick-a">${options(a)}</select></label>
      <label><span class="label-b">B</span> <select id="pick-b">${options(b)}</select></label>
    </div>
    <div class="compare-videos">
      <video id="va" src="${A.video}" preload="auto" playsinline muted></video>
      <video id="vb" src="${B.video}" preload="auto" playsinline muted></video>
    </div>
    <input type="range" id="sync-bar" min="0" max="1000" value="0" aria-label="Position in both swings" style="width:100%;margin-top:10px">
    <div class="controls"><button id="play-both" class="primary">▶ Play both</button><button id="pause-both">Pause</button>
      <button id="restart-both">Restart</button><span class="muted" style="margin-left:10px">Speed</span>
      ${[0.25, 0.5, 1].map(r => `<button data-rate="${r}" class="${r === 1 ? 'sel' : ''}">${r}x</button>`).join('')}
      <label style="margin-left:10px" title="Adjusts B's speed so both swings reach each position together"><input type="checkbox" id="sync-on" checked> Match swing positions</label></div>

    <div class="phase-tabs" id="phase-tabs">${PHASES.map((p, i) => `<button data-phase="${p}" class="${i === 2 ? 'sel' : ''}">${PHASE_LABEL[p]}</button>`).join('')}
      <span class="spacer" style="flex:1"></span>
      <button id="mode-side" class="sel">Side by side</button><button id="mode-overlay">Overlay</button></div>
    <div id="phase-view"></div>

    <section style="margin-top:20px"><div class="card"><h2>Measurements</h2><table>
      <tr><th>Measurement</th><th class="label-a">A</th><th class="label-b">B</th><th>B vs A</th></tr>
      <tr><td>Score</td><td class="num">${A.score ?? '–'}</td><td class="num">${B.score ?? '–'}</td><td></td></tr>
      ${METRICS.map(m => `<tr><td title="${esc(m.help)}">${esc(m.label)}</td><td class="num">${fmtVal(m, A.values[m.key])}</td>
        <td class="num">${fmtVal(m, B.values[m.key])}</td><td>${dirCell(direction(m, A.values[m.key], B.values[m.key]))}</td></tr>`).join('')}
      <tr><td>Faults</td><td>${esc(A.faults.join(', ') || 'none')}</td><td>${esc(B.faults.join(', ') || 'none')}</td><td></td></tr>
    </table></div></section>`;

  const go = () => { location.hash = `#/compare?a=${$('#pick-a').value}&b=${$('#pick-b').value}`; };
  $('#pick-a').onchange = go; $('#pick-b').onchange = go;
  $('#swap').onclick = () => { location.hash = `#/compare?a=${b}&b=${a}`; };
  const va = $('#va'), vb = $('#vb');
  const map = A.sync && B.sync ? swingMap(A.sync, B.sync) : null;
  const bar = $('#sync-bar'), syncOn = $('#sync-on');
  let rate = 1, lastSpeed = null, lastFix = 0;
  const synced = () => map && syncOn.checked;
  const seek = t => {   // move both videos to the same moment of the swing
    va.currentTime = t; vb.currentTime = map.at(t)[0];
    bar.value = 1000 * (t - map.start) / (map.end - map.start);
  };
  const pause = () => { va.pause(); vb.pause(); if (synced()) seek(va.currentTime); };
  const play = restart => {
    if (synced()) { if (restart || va.currentTime < map.start || va.currentTime >= map.end - 0.05) seek(map.start); }
    else if (restart) { va.currentTime = 0; vb.currentTime = 0; }
    va.play().catch(() => {}); vb.play().catch(() => {});
  };
  const setMode = () => {
    va.controls = vb.controls = !synced();
    bar.hidden = !synced();
    va.playbackRate = vb.playbackRate = rate;
    if (synced()) { va.pause(); vb.pause(); seek(Math.min(map.end, Math.max(map.start, va.currentTime))); }
  };
  const tick = () => {
    if (!va.isConnected) { clearInterval(timer); return; }   // left the page
    if (synced() && !va.paused) {
      const t = va.currentTime;
      if (t >= map.end || va.ended) { va.pause(); vb.pause(); seek(map.end); }
      else {
        const [want, speed] = map.at(t), off = want - vb.currentTime;
        if (Math.abs(off) > 0.25) { if (!vb.seeking) vb.currentTime = want; }
        else if (speed !== lastSpeed || performance.now() - lastFix > 200) {
          // Changing the rate every frame makes the player stutter, so only correct real drift.
          const r = rate * speed * (Math.abs(off) > 0.03 ? Math.min(1.4, Math.max(0.6, 1 + off * 2)) : 1);
          if (Math.abs(r - vb.playbackRate) > 0.01) vb.playbackRate = Math.min(8, Math.max(0.07, r));
          lastSpeed = speed; lastFix = performance.now();
        }
        if (vb.paused) vb.play().catch(() => {});
        bar.value = 1000 * (t - map.start) / (map.end - map.start);
      }
    }
  };
  if (!map) { syncOn.checked = false; syncOn.disabled = true; }
  syncOn.onchange = setMode;
  bar.oninput = () => { va.pause(); vb.pause(); seek(map.start + (map.end - map.start) * bar.value / 1000); };
  $('#play-both').onclick = () => play(false);
  $('#pause-both').onclick = pause;
  $('#restart-both').onclick = () => play(true);
  setMode();
  const timer = setInterval(tick, 30);   // not requestAnimationFrame: it can stall while videos play
  $$('[data-rate]').forEach(btn => btn.onclick = () => {
    rate = +btn.dataset.rate; va.playbackRate = vb.playbackRate = rate;
    $$('[data-rate]').forEach(x => x.classList.toggle('sel', x === btn));
  });

  let phase = 'top', mode = 'side';
  const draw = () => {
    const sa = A.stills[phase], sb = B.stills[phase];
    const pv = $('#phase-view');
    if (!sa || !sb) { pv.innerHTML = '<div class="muted">This position is missing for one of the swings.</div>'; return; }
    if (mode === 'side') {
      pv.innerHTML = `<div class="phase-pair"><div><div class="label-a">A · ${PHASE_LABEL[phase]}</div><img src="${sa}" alt=""></div>
        <div><div class="label-b">B · ${PHASE_LABEL[phase]}</div><img src="${sb}" alt=""></div></div>`;
    } else {
      pv.innerHTML = `<div class="overlay-box"><img src="${sa}" alt=""><img class="top" id="ov-b" src="${sb}" alt="" style="opacity:.5"></div>
        <div class="controls" style="justify-content:center"><span class="label-a">A</span>
        <input type="range" id="ov-slider" min="0" max="100" value="50" style="width:260px"><span class="label-b">B</span></div>
        <p class="muted" style="text-align:center">Works best when the camera was in the same spot both days.</p>`;
      $('#ov-slider').oninput = e => { $('#ov-b').style.opacity = e.target.value / 100; };
    }
  };
  $$('#phase-tabs [data-phase]').forEach(btn => btn.onclick = () => {
    phase = btn.dataset.phase; $$('#phase-tabs [data-phase]').forEach(x => x.classList.toggle('sel', x === btn)); draw();
    if (synced() && A.sync.positions[phase]) { va.pause(); vb.pause(); seek(A.sync.positions[phase][0] + 0.1); }
  });
  $('#mode-side').onclick = () => { mode = 'side'; $('#mode-side').classList.add('sel'); $('#mode-overlay').classList.remove('sel'); draw(); };
  $('#mode-overlay').onclick = () => { mode = 'overlay'; $('#mode-overlay').classList.add('sel'); $('#mode-side').classList.remove('sel'); draw(); };
  draw();
}

// ------------------------------------------------------------ router
async function route() {
  const [path, q] = location.hash.slice(1).split('?');
  const parts = (path || '/').split('/').filter(Boolean);
  const params = new URLSearchParams(q || '');
  current = { type: parts[0] || 'home', id: parts[1] ? +parts[1] : null };
  $$('[data-nav]').forEach(a => a.classList.toggle('active', a.dataset.nav === ({ session: 'sessions', swing: 'sessions', trash: 'sessions', feel: 'sessions' }[current.type] || current.type)));
  hideTip();
  try {
    if (current.type === 'home') await homeView();
    else if (current.type === 'sessions') await sessionsView();
    else if (current.type === 'progress') await progressView();
    else if (current.type === 'trash') await trashView();
    else if (current.type === 'feel') await feelView(current.id, params);
    else if (current.type === 'session') await sessionView(current.id);
    else if (current.type === 'swing') await swingView(current.id);
    else if (current.type === 'compare') await compareView(params);
    else if (current.type === 'send') await sendView(params);
    else location.hash = '#/';
  } catch (e) {
    view.innerHTML = `<div class="empty"><h2>Something went wrong</h2><p>${esc(e.message)}</p><a href="#/">Back to home</a></div>`;
  }
}
window.addEventListener('hashchange', () => { route(); scrollTo(0, 0); });

// ------------------------------------------------------------ dropping files
let dragDepth = 0;
addEventListener('dragenter', e => { if (e.dataTransfer?.types.includes('Files')) { dragDepth++; $('#drop-overlay').hidden = false; } });
addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; $('#drop-overlay').hidden = true; } });
addEventListener('dragover', e => e.preventDefault());
addEventListener('drop', e => { e.preventDefault(); dragDepth = 0; $('#drop-overlay').hidden = true; sendFiles(e.dataTransfer.files, current.type === 'send' ? sendChoice() : { session: current.type === 'session' ? current.id : null }); });

// ------------------------------------------------------------ queue status polling
let lastPending = null, pollTimer = null;
async function poll() {
  let n = 0;
  try {
    const st = await api('/api/status');
    n = st.pending.length;
    const q = $('#queue');
    q.hidden = n === 0;
    q.className = 'pill busy';
    q.textContent = st.finding ? 'Looking for swings…' : `Analyzing ${n} swing${n > 1 ? 's' : ''}…`;
    const key = st.pending.join(',');
    if (lastPending !== null && key !== lastPending) {
      const refresh = ['home', 'sessions', 'session', 'progress'].includes(current.type)
        || (current.type === 'swing' && current.status !== 'done');
      const busy = view.contains(document.activeElement) && document.activeElement.matches('input, textarea, select') || $('.pick:checked', view);
      if (refresh && !busy) route();
      if (!refresh || !busy) lastPending = key;   // busy: try again on the next poll
    } else lastPending = key;
  } catch { /* server restarting */ }
  pollTimer = setTimeout(poll, n ? 1500 : 4000);
}
function pollNow() { clearTimeout(pollTimer); poll(); }

// ------------------------------------------------------------ top bar actions
document.addEventListener('click', async e => {
  if (!e.target.closest('[data-new-session]')) return;
  try {
    const s = await api('/api/sessions', { method: 'POST' });
    toast(`${s.name} started. New videos go here.`);
    location.hash === `#/session/${s.id}` ? route() : location.hash = `#/session/${s.id}`;
  } catch (err) { toast(err.message); }
});
$('#btn-phone').onclick = async () => {
  try {
    const p = await api('/api/phone-link');
    $('#phone-qr').innerHTML = p.qr;
    $('#phone-address').textContent = p.address;
    $('#phone-where').textContent = p.away ? 'This address works anywhere, as long as Tailscale is on on your phone.'
      : 'This works on your home Wi-Fi. To use it at the range, install Tailscale (free) on this PC and your phone, sign in to both with the same account, then scan a new code here.';
  } catch (e) {
    $('#phone-qr').textContent = '';
    $('#phone-address').textContent = e.message;
  }
  $('#phone').showModal();
};
$('#btn-settings').onclick = async () => {
  const st = await api('/api/status');
  $('#cfg-lefty').checked = st.config.lefty;
  $('#cfg-keep').checked = st.config.keep_originals;
  $('#cfg-storage').textContent = `Library size on disk: ${st.storage_mb} MB`;
  $('#settings').showModal();
};
$('#cfg-lefty').onchange = e => patch('/api/config', { lefty: e.target.checked });
$('#cfg-keep').onchange = e => patch('/api/config', { keep_originals: e.target.checked });

route();
poll();
