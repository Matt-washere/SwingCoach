/* Adding videos (PC and phone), and the cards that say what was found in them. */

const VERDICT_CLASS = { good: 'better', close: 'nearly', off: 'worse' };
const STATE = { working: ['Works in the drill', 'better'], steady: ['Looking good', 'better'], closer: ['Getting closer', 'nearly'], not_yet: ['Not working yet', 'worse'], unknown: ["Can't tell", 'muted'] };

/* "This was your best swing": why it was, and what changed around it. */
function bestCard(b, { link = true } = {}) {
  const change = b.near.after ? `What slipped on the next swing, ${esc(b.near.name)}` : `What changed from the swing before, ${esc(b.near.name)}`;
  return `<div class="card best-card"><div class="row-between"><h2><span class="star">${ICON.star}</span> Best of ${b.n}: ${esc(b.name)}</h2>${scoreBadge(b.score)}</div>
    <p>${b.close ? `Nearly tied with <a href="#/swing/${b.close.id}">${esc(b.close.name)}</a> (${b.close.score}), so don't read too much into it. ` : ''}The others averaged ${b.others_score}.</p>
    ${b.why.length ? `<h3>Why it was the best</h3><ul>${b.why.map(x => `<li>${esc(x.text)} <span class="muted">(${esc(x.label.toLowerCase())} ${esc(x.best)}, others ${esc(x.others)})</span></li>`).join('')}</ul>`
      : '<p class="muted">No single measurement stands out. It was a little better in several.</p>'}
    ${b.fixed.length ? `<p>Faults the others had and this one didn't: <b>${esc(b.fixed.join(', '))}</b>.</p>` : ''}
    ${b.changed.length ? `<h3>${change}</h3><ul>${b.changed.map(x => `<li><span class="${x.direction}">${esc(x.text)}</span> <span class="muted">(${esc(x.label.toLowerCase())} ${esc(x.from)} → ${esc(x.to)})</span></li>`).join('')}</ul>` : `<p class="muted">Nothing measured changed clearly from ${esc(b.near.name)}.</p>`}
    ${b.still.length ? `<p>Still there: ${esc(b.still.join(', '))}.</p>` : ''}
    <div class="controls">${link ? `<a class="btn primary" href="#/swing/${b.id}">Watch it</a>` : ''}<a class="btn" href="#/compare?a=${b.near.id}&b=${b.id}">Side by side with ${esc(b.near.name)}</a></div></div>`;
}

/* Was the drill done right, and is it working? */
function drillCard(d) {
  const [title, cls] = STATE[d.state], a = d.averages;
  const row = (label, x) => `<tr><td>${label}</td><td class="num">${x ? esc(x.text) : '–'}</td><td class="muted">${x ? `${x.n} measured` : 'none yet'}</td></tr>`;
  return `<div class="card drill-card"><div class="row-between"><h2>${esc(d.name)}</h2><b class="${cls}">${title}</b></div>
    <p class="big-line">${d.good} of ${plural(d.n, 'rep')} done right</p>
    <p>${esc(d.text)} ${d.carry ? esc(d.carry) : ''}</p>
    ${d.fix ? `<div class="info-box"><b>Fix first: ${esc(d.fix.label.toLowerCase())}</b> (missed in ${d.fix.count} of ${d.n})<br>${esc(d.fix.cue)}</div>` : ''}
    <div class="reps">${d.reps.map(r => `<a href="#/swing/${r.id}"><b>${esc(r.name)}</b> <span class="${VERDICT_CLASS[r.verdict]}">${esc(r.label)}</span>${r.missed.length ? `<small>${esc(r.missed.join(', '))}</small>` : ''}</a>`).join('')}</div>
    <details><summary>${esc(d.number)}: target ${esc(d.target)}</summary><table>${row('Full swings before', a.before)}${row('In this drill', a.drill)}${row('Full swings since', a.since)}</table></details>
    <div class="controls"><a class="btn" href="#/swing/${d.best.id}">Watch the best rep</a></div></div>`;
}

// ------------------------------------------------------------ adding videos
const sentList = document.createElement('div');    // kept while you look at other tabs, so uploads carry on
let uploading = 0;

function watchUpload(id, card) {
  const line = $('.progress-text', card);
  const step = async () => {
    let u;
    try { u = await api(`/api/uploads/${id}`); }
    catch (e) {
      if (e.status === 404) { line.textContent = 'This video was deleted.'; return; }
      setTimeout(step, 3000); return;            // phone locked or connection blip: keep trying
    }
    const what = u.drill || u.swings[0]?.drill ? 'rep' : 'swing';
    if (!u.finished) {
      line.textContent = u.finding ? 'Looking for swings in the video…' : u.split ? `Found ${plural(u.n, what)}. ${u.n_done} of ${u.n} measured.` : 'Measuring on your PC…';
      setTimeout(step, 2000); return;
    }
    const one = u.swings.find(x => x.status === 'done'), session = `<a class="btn" href="#/session/${u.session_id}">Open the session</a>`;
    if (!one) { line.textContent = u.error || 'Analysis failed.'; line.className = 'worse'; return; }
    const failed = u.swings.filter(x => x.status === 'error').length;
    line.outerHTML = `<p><b>${u.split ? `Found ${plural(u.n, what)}.` : 'Measured.'}</b>${failed ? ` ${failed} could not be measured.` : ''}</p>`;
    let html = '';
    if (u.drill) html += drillCard(u.drill);
    else if (u.best) html += bestCard(u.best);
    else if (one.score != null) html += `<p class="big-line">Score ${one.score}</p><p>${one.faults.length ? esc(one.faults.join(', ')) : 'No faults flagged.'}</p>`;
    else html += '<p>Your body was not tracked well enough to score. Film from behind with your whole body in view.</p>';
    if (!u.drill && u.focus) {
      const ref = u.swings.find(x => x.pose && x.faults.includes(u.focus.fault));
      html += `<div class="card"><h2>Work on: ${esc(u.focus.fault.toLowerCase())}</h2><p>${esc(u.focus.what_it_means)}</p><p><b>Try:</b> ${esc(u.focus.common_fix)}</p>
        ${ref && hasFeel(u.focus.fault) ? `<a class="btn" href="${feelLink(ref.id, u.focus.fault)}">Show me the feel</a>` : ''}</div>`;
    }
    if (u.swings.length > 1 || !u.drill) html += `<div class="rep-strip">${u.swings.filter(x => x.thumb).map(x => `<a href="#/swing/${x.id}"><img src="${x.thumb}" alt=""><span>${esc(x.name)}${x.auto_star ? ' ★' : ''}</span></a>`).join('')}</div>`;
    html += u.warnings.map(x => `<p class="muted">${esc(x)}</p>`).join('');
    if (u.warnings.some(x => x.includes('only tempo is missing'))) html += `<details><summary>How to get tempo too</summary><p class="muted">In Photos, open the video, tap Share, then Options, and turn on All Photos Data. Save it to Files, then choose it here from Files instead of Photos.</p></details>`;
    card.insertAdjacentHTML('beforeend', `${html}<div class="controls">${session}</div>`);
  };
  step();
}

/* Sends files one after another. session: an id, 'new', or null for the one still going. */
async function sendFiles(files, { session = null, drill = '' } = {}) {
  files = [...files].filter(f => /\.(mov|mp4|m4v|avi|mkv)$/i.test(f.name) || f.type.startsWith('video/'));
  if (!files.length) return;
  if (current.type !== 'send') location.hash = '#/send';
  try { if (session === 'new') session = (await api('/api/sessions', { method: 'POST' })).id; }
  catch (e) { toast("Couldn't reach your PC, so nothing was sent."); return; }
  const cards = files.map(f => {
    const card = document.createElement('div');
    card.className = 'sent';
    card.innerHTML = `<div class="row-between"><b class="file">${esc(f.name)}</b><span class="muted">${(f.size / 1e6).toFixed(0)} MB</span></div><p class="progress-text">Waiting to send…</p><div class="bar"><div style="width:0"></div></div>`;
    return card;
  });
  sentList.prepend(...cards);
  setTimeout(() => cards[0].scrollIntoView({ behavior: 'smooth', block: 'start' }), 300);
  uploading++;
  for (const [i, f] of files.entries()) {
    const card = cards[i], line = $('.progress-text', card), bar = $('.bar', card);
    try {
      const d = await new Promise((resolve, reject) => {
        const fd = new FormData();
        fd.append('file', f); fd.append('last_modified', f.lastModified); fd.append('drill', drill);
        if (session) fd.append('session_id', session);
        const xhr = new XMLHttpRequest();
        xhr.open('POST', '/api/upload');
        xhr.upload.onprogress = e => {
          if (!e.lengthComputable) return;
          const pct = Math.round(100 * e.loaded / e.total);
          bar.firstChild.style.width = pct + '%'; line.textContent = `Sending… ${pct}%. Keep this page open.`;
        };
        xhr.onload = () => {
          let out = {}; try { out = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
          xhr.status < 300 ? resolve(out) : reject(new Error(out.detail || 'The PC rejected this video.'));
        };
        xhr.onerror = () => reject(new Error('Connection lost. Keep this page open while sending, then try again.'));
        xhr.send(fd);
      });
      session = d.session.id; bar.remove();
      line.textContent = 'Received. Waiting to be measured…';
      $('.file', card).insertAdjacentHTML('afterend', `<span class="muted grow-0">in ${esc(d.session.name)}${d.drill_name ? `, ${esc(d.drill_name.toLowerCase())}` : ''}</span>`);
      watchUpload(d.id, card); pollNow();
    } catch (e) { bar.remove(); line.textContent = e.message; line.className = 'progress-text worse'; }
  }
  uploading--;
  if (current.type === 'send' && !view.contains(document.activeElement)) route();
}
addEventListener('beforeunload', e => { if (uploading) e.preventDefault(); });

async function sendView(params) {
  const [st, drills, sessions] = await Promise.all([api('/api/status'), api('/api/drills'), api('/api/sessions')]);
  const wanted = sessions.find(s => s.id === +params.get('session')), here = wanted || st.active;
  const latest = sessions.find(s => s.top_fault), suggest = drills.find(d => d.faults.includes(latest?.top_fault));
  const chosen = drills.some(d => d.key === params.get('drill')) ? params.get('drill') : '';
  const option = (name, value, title, text, on) => `<label class="option"><input type="radio" name="${name}" value="${value}" ${on ? 'checked' : ''}><span><b>${esc(title)}</b>${text ? `<small>${esc(text)}</small>` : ''}</span></label>`;
  view.innerHTML = `<div class="send"><h1>Add videos</h1>
    <fieldset><legend>What are you doing in it?</legend>
      ${option('what', '', 'Full swings', 'One swing or a long clip. Every swing in it is cut out and measured, and the best one is starred.', !chosen)}
      ${drills.map(d => option('what', d.key, d.name, `For ${d.faults.join(' or ').toLowerCase()}. Each rep is cut out and checked.${d === suggest ? ' Suggested for you.' : ''}`, d.key === chosen)).join('')}</fieldset>
    <fieldset><legend>Put it in</legend>
      ${here ? option('dest', here.id, here.name, wanted ? `From ${fmtDate(here.started_at)}` : `${plural(here.n, 'swing')} so far`, true) : ''}
      ${option('dest', 'new', 'A new session', 'Keeps them separate, even on the same day', !here)}</fieldset>
    <label class="btn primary choose">Choose videos<input type="file" id="send-file" accept="video/*,.mov,.mp4,.m4v" multiple></label>
    <p class="muted">Film in slo-mo from behind, looking down the target line, with your whole body in the picture the whole time.</p>
    <div id="sent"></div></div>`;
  $('#sent').append(sentList);
  $('#send-file').onchange = e => { const f = [...e.target.files]; e.target.value = ''; sendFiles(f, sendChoice()); };
}
function sendChoice() {
  const dest = $('[name=dest]:checked')?.value;
  return { session: dest === 'new' ? 'new' : dest ? +dest : null, drill: $('[name=what]:checked')?.value || '' };
}
