/* "Show me the feel": draws the fix for a fault on your own swing, and the drill as an animated figure
   made from your own body positions. The green figure is a guide to the motion, not a measured ideal. */

// Joint order in pose.json
const J = { nose: 0, sh: [1, 2], el: [3, 4], wr: [5, 6], hip: [7, 8], kn: [9, 10], an: [11, 12], ft: [13, 14] };

/* guide: what is drawn. moves: [from position, to position, seconds, caption] */
const FEELS = {
  'Over the top': {
    guide: 'slot', drill: 'Pump drill', key: 'pump',
    feel: 'From the top, your hands fall toward your back pocket while your chest still faces away from the target.',
    now: 'Red is where your hands came down. The green lane is the slot: at or just behind the path they went up.',
    steps: ['Swing to the top and stop.', 'Drop your hands halfway down, trail elbow brushing your side. Go back up. Do that twice.',
      'On the third drop, keep going through the ball.', 'Put a headcover just outside the ball. If you come over the top, you hit it.'],
    moves: [['address', 'top', 1.8, 'Swing to the top'], ['top', 'mid_downswing', 1, 'Pump 1: elbow drops to your side'], ['mid_downswing', 'top', .9, 'Back up'],
      ['top', 'mid_downswing', 1, 'Pump 2: same drop'], ['mid_downswing', 'top', .9, 'Back up'], ['top', 'impact', 1.3, 'Now go through'], ['impact', 'finish', .9, 'Finish']],
    search: 'golf pump drill over the top',
  },
  'Early extension': {
    guide: 'wall', drill: 'Wall drill', key: 'wall',
    feel: 'Your backside stays on the wall. Going back the trail cheek presses it, coming down the lead cheek takes over.',
    now: 'The wall is where your backside was at setup. The red line is your spine standing up from the dashed green setup line. A red block is the gap when your hips leave the wall.',
    steps: ['Set up with your backside just touching a wall or chair. No club, arms crossed.', 'Turn back: feel your trail cheek on the wall.',
      'Turn through: your lead cheek replaces it without either losing contact.', 'Add your arms, then slow swings a few inches from the wall.'],
    moves: [['address', 'top', 2, 'Trail cheek presses the wall'], ['top', 'impact', 2, 'Lead cheek takes over, still touching'], ['impact', 'impact', 1, 'Hold: hips back, chest down'], ['impact', 'finish', 1.2, 'Now turn up to the finish']],
    search: 'golf early extension wall drill',
  },
  'Losing posture in the backswing': {
    guide: 'posture', drill: 'Chest-down turns', key: 'chest',
    feel: 'Your chest stays pointed down at the ball while your shoulders turn. Nothing lifts.',
    now: 'The green line is your spine at setup. Red is your spine now: the space between them is the posture you lost.',
    steps: ['Cross your arms over your chest and set your posture.', 'Turn back slowly, keeping your sternum pointed near the ball.', 'Stop and check in a mirror or on video: same bend as setup?', 'Return and repeat ten times, then add the club.'],
    moves: [['address', 'top', 2.2, 'Turn, chest stays down'], ['top', 'top', .9, 'Same bend as setup'], ['top', 'address', 0, ''], ['address', 'address', .8, 'Reset']],
    search: 'golf keep posture in backswing drill',
  },
  'Head rising': {
    guide: 'posture', drill: 'Head on the wall', key: 'head',
    feel: 'Your head stays where it started and your chest covers the ball through impact.',
    now: 'The circle is where your head started. Red shows how far it moved.',
    steps: ['Stand in posture with your forehead resting lightly on a wall or a pillow. No club.', 'Make slow turns back and through without the pressure changing.', 'Then swing slowly with a club, away from the wall, keeping the same feel.'],
    moves: [['address', 'top', 2, 'Head stays in the circle'], ['top', 'impact', 1.8, 'Chest covers the ball'], ['impact', 'impact', 1, 'Head still there'], ['impact', 'finish', 1.1, 'Now let it come up']],
    search: 'golf head against wall drill posture',
  },
};
FEELS['Head dipping'] = { ...FEELS['Head rising'], now: 'The circle is where your head started. Red shows how far it dropped.', search: 'golf stop head dipping drill' };
const hasFeel = fault => fault in FEELS;
const feelLink = (id, fault) => `#/feel/${id}?fault=${encodeURIComponent(fault)}`;

// ------------------------------------------------------------ geometry
const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
const add = (a, b) => [a[0] + b[0], a[1] + b[1]];
const less = (a, b) => [a[0] - b[0], a[1] - b[1]];
const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/* Middle joint between a and c, keeping limb lengths and bending the same way as before.
   low (0-1) blends toward the solution where the joint hangs down, e.g. an elbow dropping to the side. */
function bend(a, c, oldA, oldB, oldC) {
  const l1 = dist(oldA, oldB), l2 = dist(oldB, oldC), d = Math.max(1e-6, dist(a, c));
  const side = Math.sign((oldC[0] - oldA[0]) * (oldB[1] - oldA[1]) - (oldC[1] - oldA[1]) * (oldB[0] - oldA[0])) || 1;
  if (d >= l1 + l2) return mix(a, c, l1 / (l1 + l2 || 1));
  const along = clamp((l1 * l1 - l2 * l2 + d * d) / (2 * d), -l1, l1), off = Math.sqrt(Math.max(0, l1 * l1 - along * along));
  const u = [(c[0] - a[0]) / d, (c[1] - a[1]) / d];
  const at = sd => [a[0] + u[0] * along - u[1] * off * sd, a[1] + u[1] * along + u[0] * off * sd];
  return at(side);
}

class SwingModel {
  constructor(pose) {
    this.w = pose.size[0]; this.h = pose.size[1];
    this.F = pose.frames.map(f => f.map(p => [p[0] * this.w, p[1] * this.h]));
    this.Z = pose.frames.map(f => f.map(p => p[2] || 0));   // depth: smaller is closer to the camera
    Object.assign(this, { ph: pose.phases, dir: pose.facing, fps: pose.out_fps, extra: pose.hold - 1 });
    this.keys = [...new Set(Object.values(this.ph))].sort((a, b) => a - b);
    const a = this.A = this.F[this.ph.address];
    this.hipA = mid(a[7], a[8]); this.shA = mid(a[1], a[2]);
    this.T = dist(this.hipA, this.shA);
    this.wallX = this.hipA[0] - this.dir * 0.24 * this.T;   // about where the backside is
    // the way the hands went up, as a path that only rises
    this.path = [];
    for (let k = this.ph.address; k <= this.ph.top; k++) {
      const p = this.hands(this.F[k]);
      if (!this.path.length || p[1] < this.path.at(-1)[1]) this.path.push(p);
    }
  }
  hands(p) { return mid(p[5], p[6]); }
  /* Frame shown at a time in the annotated video, where key positions are held. */
  frameAt(t) {
    const n = Math.floor(t * this.fps + 0.01);
    let passed = 0;
    for (const k of this.keys) {
      const start = k + passed * this.extra;
      if (n < start) break;
      if (n <= start + this.extra) return k;
      passed++;
    }
    return clamp(n - passed * this.extra, 0, this.F.length - 1);
  }
  pose(k) {   // fractional frames are blended
    const i = clamp(Math.floor(k), 0, this.F.length - 1), j = Math.min(i + 1, this.F.length - 1);
    return this.F[i].map((p, n) => mix(p, this.F[j][n], k - i));
  }
  /* Point on the slot at height y; offset in torso-lengths behind the way up. */
  slot(y, offset) {
    const p = this.path, lo = p[0][1], hi = p.at(-1)[1];
    const yy = clamp(y, hi, lo), i = clamp(p.findIndex(q => q[1] <= yy), 1, p.length - 1);
    const t = (p[i - 1][1] - yy) / Math.max(1e-6, p[i - 1][1] - p[i][1]);
    const up = (lo - yy) / Math.max(1e-6, lo - hi);
    return [mix(p[i - 1], p[i], clamp(t, 0, 1))[0] - this.dir * offset * this.T * Math.sin(Math.PI * up), y];
  }
  /* You, with the setup posture kept and the hands dropped into the slot. */
  fixed(k) {
    const p = this.pose(k), { address, top, impact, finish } = this.ph;
    const keep = k <= address ? 0 : k <= impact ? Math.min(1, (k - address) / 6) : clamp(1 - (k - impact) / Math.max(1, finish - impact), 0, 1);
    const hip = mid(p[7], p[8]), sh = mid(p[1], p[2]);
    const goodHip = [this.hipA[0] + this.dir * clamp((hip[0] - this.hipA[0]) * this.dir, -0.08 * this.T, 0), Math.max(hip[1], this.hipA[1] - 0.03 * this.T)];
    const h = mix(hip, goodHip, keep), s = mix(sh, add(goodHip, less(this.shA, this.hipA)), keep);
    const g = [];
    g[0] = mix(p[0], add(s, less(this.A[0], this.shA)), keep);
    for (const i of J.hip) g[i] = add(h, less(p[i], hip));
    for (const i of J.sh) g[i] = add(s, less(p[i], sh));
    for (const i of [...J.an, ...J.ft]) if (p[i]) g[i] = p[i];
    const was = this.hands(p);
    let hands = was;
    if (k > top) hands = mix(was, this.slot(was[1], 0.1), keep * Math.min(1, (k - top) / 4));
    for (const i of [0, 1]) {
      const off = less(p[J.wr[i]], was), far = Math.hypot(...off) || 1;
      g[J.wr[i]] = add(hands, off.map(v => v * Math.min(1, 0.08 * this.T / far)));   // both hands stay on the grip
      // the elbow moves along with its shoulder and hand, so it keeps the bend your own arm has
      g[J.el[i]] = add(p[J.el[i]], mix(less(g[J.sh[i]], p[J.sh[i]]), less(g[J.wr[i]], p[J.wr[i]]), .5));
      g[J.kn[i]] = bend(g[J.hip[i]], g[J.an[i]], p[J.hip[i]], p[J.kn[i]], p[J.an[i]]);
    }
    return g;
  }
}

// ------------------------------------------------------------ drawing
const GREEN = '#5fe0a6', RED = '#ff6b5e', BLUE = '#6cb8ff';

function stroke(c, pts, color, width, dash = []) {
  c.beginPath(); pts.forEach((p, i) => (i ? c.lineTo(...p) : c.moveTo(...p)));
  Object.assign(c, { strokeStyle: color, lineWidth: width, lineCap: 'round', lineJoin: 'round' });
  c.setLineDash(dash); c.stroke(); c.setLineDash([]);
}
function arrow(c, from, to, color, width) {
  if (dist(from, to) < width * 3) return;
  stroke(c, [from, to], color, width);
  const a = Math.atan2(to[1] - from[1], to[0] - from[0]), r = width * 3.5;
  stroke(c, [[to[0] - r * Math.cos(a - .5), to[1] - r * Math.sin(a - .5)], to, [to[0] - r * Math.cos(a + .5), to[1] - r * Math.sin(a + .5)]], color, width);
}
function bones(c, m, g, color, thick) {
  for (const [a, b] of [[1, 2], [7, 8], [1, 7], [2, 8], [1, 3], [3, 5], [2, 4], [4, 6], [7, 9], [9, 11], [8, 10], [10, 12]]) stroke(c, [g[a], g[b]], color, thick);
  c.beginPath(); c.arc(...headOf(m, g), 0.2 * m.T, 0, 7); c.lineWidth = thick; c.strokeStyle = color; c.stroke();
}
const headOf = (m, g) => add(g[0], [-m.dir * 0.14 * m.T, -0.07 * m.T]);

const MANNEQUIN = { shirt: ['#f4f7f5', '#9fb0a8'], legs: ['#7d98a8', '#3d505c'], skin: ['#dfe6e2', '#8d9c95'], shoe: ['#e9eeeb', '#8d9c95'], cap: ['#5fe0a6', '#2c8a62'], lead: ['#ffc46b', '#b8742a'], trail: ['#8ec5ff', '#3f6fa8'], line: '#10201a' };
const ONE_COLOR = (light, dark, line) => ({ shirt: [light, dark], legs: [light, dark], skin: [light, dark], shoe: [light, dark], cap: [light, dark], line });
const GREEN_BODY = { ...ONE_COLOR('#8ff5c8', '#1f9c67', '#c9ffe6'), lead: ['#e2fff0', '#62dca6'] }, RED_BODY = ONE_COLOR('#ff9a90', '#b53d33', '#ffd0cb');

/* A solid, shaded body: tapered limbs drawn from the farthest to the nearest, each with an edge so that an
   arm in front of the chest stays readable. g: joints, z: their depth. */
function solid(c, m, g, z, look) {
  const T = m.T, edge = T * 0.018, light = [-0.5, -0.7];
  const part = (tone, pieces) => {        // pieces: [[point, radius], [point, radius]] joined into one shape
    const pts = pieces.flat(), cx = pts.reduce((a, q) => a + q[0][0], 0) / pts.length, cy = pts.reduce((a, q) => a + q[0][1], 0) / pts.length;
    const R = Math.max(...pts.map(q => q[1])) * 1.1;
    const fill = c.createLinearGradient(cx + light[0] * R, cy + light[1] * R, cx - light[0] * R, cy - light[1] * R);
    fill.addColorStop(0, tone[0]); fill.addColorStop(1, tone[1]);
    for (const [color, grow] of [[look.line, edge], [fill, 0]]) {
      c.fillStyle = color;
      for (const [[a, ra], [b, rb]] of pieces) {
        const d = dist(a, b) || 1, n = [-(b[1] - a[1]) / d, (b[0] - a[0]) / d], r1 = ra + grow, r2 = rb + grow;
        c.beginPath(); c.arc(...a, r1, 0, 7); c.fill(); c.beginPath(); c.arc(...b, r2, 0, 7); c.fill();
        c.beginPath(); c.moveTo(a[0] + n[0] * r1, a[1] + n[1] * r1); c.lineTo(b[0] + n[0] * r2, b[1] + n[1] * r2);
        c.lineTo(b[0] - n[0] * r2, b[1] - n[1] * r2); c.lineTo(a[0] - n[0] * r1, a[1] - n[1] * r1); c.fill();
      }
    }
  };
  const sh = mid(g[1], g[2]), hip = mid(g[7], g[8]), head = headOf(m, g);
  const lead = m.dir > 0 ? 0 : 1;      // the arm on the target side: left when you face right
  const leg = i => () => {
    const foot = g[J.ft[i]] || add(g[J.an[i]], [m.dir * T * .2, T * .05]);
    const ankle = add(g[J.an[i]], [0, T * .05]), heel = mix(ankle, foot, -.3);
    part(look.shoe, [[[heel, T * .06], [ankle, T * .065]], [[ankle, T * .065], [foot, T * .05]]]);
    part(look.legs, [[[g[J.hip[i]], T * .16], [g[J.kn[i]], T * .105]], [[g[J.kn[i]], T * .105], [g[J.an[i]], T * .07]]]);
  };
  const arm = i => () => {
    const own = i === lead ? look.lead : look.trail;
    part(own || look.skin, [[[g[J.el[i]], T * .068], [g[J.wr[i]], T * .05]], [[g[J.wr[i]], T * .05], [mix(g[J.wr[i]], m.hands(g), .5), T * .06]]]);
    part(own || look.shirt, [[[g[J.sh[i]], T * .105], [g[J.el[i]], T * .078]]]);
  };
  const torso = () => part(look.shirt, [[[sh, T * .17], [hip, T * .165]], [[g[1], T * .125], [hip, T * .16]], [[g[2], T * .125], [hip, T * .16]], [[g[1], T * .125], [g[2], T * .125]], [[g[7], T * .15], [g[8], T * .15]]]);
  const top = () => {
    part(look.skin, [[[mix(sh, head, .35), T * .07], [mix(sh, head, .7), T * .07]]]);
    part(look.skin, [[[head, T * .165], [add(head, [0, T * .03]), T * .15]]]);
    const up = less(head, sh), a = Math.atan2(up[1], up[0]);     // cap sits on the side away from the shoulders
    c.beginPath(); c.arc(...head, T * .178, a - 1.45, a + 1.45); c.closePath(); c.fillStyle = look.cap[0]; c.fill(); c.strokeStyle = look.line; c.lineWidth = edge; c.stroke();
  };
  const far = list => list.sort((a, b) => b[0] - a[0]).forEach(x => x[1]());
  const depth = (...n) => n.reduce((a, k) => a + z[k], 0) / n.length, chest = depth(1, 2, 7, 8);
  far([0, 1].map(i => [depth(J.hip[i], J.kn[i]), leg(i)]));
  // Chest turned toward the camera (backswing to halfway down): both arms are in front of it, the lead arm nearest.
  if ((g[J.sh[lead]][0] - g[J.sh[1 - lead]][0]) * m.dir > 0.3 * T) { torso(); top(); arm(1 - lead)(); arm(lead)(); return; }
  const arms = [0, 1].map(i => [depth(J.el[i], J.wr[i]), arm(i)]);
  far(arms.filter(x => x[0] >= chest)); torso(); top(); far(arms.filter(x => x[0] < chest));
}
/* Draws a solid body see-through as one piece, so overlapping limbs don't show through each other. */
const layer = document.createElement('canvas');
function seeThrough(c, alpha, paint) {
  if (layer.width !== c.canvas.width || layer.height !== c.canvas.height) { layer.width = c.canvas.width; layer.height = c.canvas.height; }
  const l = layer.getContext('2d');
  l.setTransform(1, 0, 0, 1, 0, 0); l.clearRect(0, 0, layer.width, layer.height); l.setTransform(c.getTransform());
  paint(l);
  c.save(); c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = alpha; c.drawImage(layer, 0, 0); c.restore();
}

/* Reference marks: wall, slot or setup posture. p = the pose being judged, or null in the drill figure. */
function guides(c, m, kind, k, p, u) {
  const { address, top, impact } = m.ph;
  if (kind === 'wall') {
    const t = m.hipA[1] - m.T * 1.1, b = Math.max(m.A[11][1], m.A[12][1]) + m.T * .1;
    stroke(c, [[m.wallX, t], [m.wallX, b]], GREEN, u * 2);
    for (let y = t; y < b; y += m.T * .16) stroke(c, [[m.wallX, y], [m.wallX - m.dir * m.T * .1, y + m.T * .1]], GREEN, u * .8);
    if (p && k > address && k <= impact + 3) {
      const back = mid(p[7], p[8])[0] - m.dir * 0.24 * m.T, y = mid(p[7], p[8])[1];
      const gap = (back - m.wallX) * m.dir;
      stroke(c, [m.hipA, m.shA], GREEN, u * 2.4, [u * 5, u * 5]);
      stroke(c, [mid(p[7], p[8]), mid(p[1], p[2])], RED, u * 3.4);
      if (gap > 0.02 * m.T) {
        c.fillStyle = 'rgba(255,107,94,.45)'; c.fillRect(Math.min(m.wallX, back), y - m.T * .28, Math.abs(back - m.wallX), m.T * .56);
        arrow(c, [back, y], [m.wallX, y], RED, u * 1.6);
      }
    }
  } else if (kind === 'slot') {
    const ys = Array.from({ length: 24 }, (_, i) => m.path[0][1] + (m.path.at(-1)[1] - m.path[0][1]) * i / 23);
    const near = ys.map(y => m.slot(y, 0)), far = ys.map(y => m.slot(y, 0.2)).reverse();
    c.beginPath(); [...near, ...far].forEach((q, i) => (i ? c.lineTo(...q) : c.moveTo(...q)));
    c.closePath(); c.fillStyle = 'rgba(95,224,166,.35)'; c.fill();
    stroke(c, m.path, BLUE, u * 1.3);
    if (p && k > top) {
      stroke(c, m.F.slice(top, Math.min(Math.floor(k), impact) + 1).map(f => m.hands(f)), RED, u * 1.8);
      const h = m.hands(p);
      if (k <= impact) { const target = m.slot(h[1], 0.1); arrow(c, h, target, RED, u * 1.6); c.beginPath(); c.arc(...target, u * 4, 0, 7); c.fillStyle = GREEN; c.fill(); }
    }
  } else {
    stroke(c, [m.hipA, m.shA], GREEN, u * 2.4, [u * 5, u * 5]);
    c.beginPath(); c.arc(...m.A[0], 0.26 * m.T, 0, 7); c.strokeStyle = GREEN; c.lineWidth = u * 1.6; c.stroke();
    if (p && k > address && k <= impact + 3) {
      stroke(c, [mid(p[7], p[8]), mid(p[1], p[2])], RED, u * 3.4);
      arrow(c, p[0], m.A[0], RED, u * 1.6);
    }
  }
}

// ------------------------------------------------------------ page
let feelShow = 'fix';    // what is drawn on the video; kept while moving between faults
async function feelView(wid, params) {
  const w = await api(`/api/swings/${wid}`);
  const faults = w.faults_detail.map(f => f.fault).filter(hasFeel);
  const name = faults.includes(params.get('fault')) ? params.get('fault') : faults[0];
  const back = `<div class="swing-nav"><a href="#/swing/${wid}" class="muted">← ${esc(w.name)}</a></div>`;
  if (!name || !w.pose) {
    view.innerHTML = `${back}<div class="empty"><h2>${name ? "Can't draw this one" : 'Nothing to show'}</h2><p>${name ? 'This swing was analyzed before body positions were saved, and its original video was not kept. Send the video again to see it.' : 'No faults with a drill were found on this swing.'}</p></div>`;
    return;
  }
  const m = new SwingModel(await api(w.pose)), f = FEELS[name], detail = w.faults_detail.find(x => x.fault === name);
  view.innerHTML = `${back}
    <div class="page-head"><div class="grow"><h1>${esc(name)}</h1><p class="lead">${esc(f.feel)}</p></div></div>
    ${faults.length > 1 ? `<nav class="tabs" aria-label="Faults on this swing">${faults.map(x => `<a href="${feelLink(wid, x)}" ${x === name ? 'aria-current="page"' : ''}>${esc(x)}</a>`).join('')}</nav>` : ''}
    <div class="feel-stages">
      <div><h2>Your swing</h2>
        <div class="stage" style="aspect-ratio:${m.w}/${m.h}"><video id="fv" src="${w.clean || w.video}" muted playsinline loop autoplay></video><canvas id="fc" role="img" aria-label="Your swing with the fix drawn over it"></canvas></div>
        <div class="controls"><button id="f-play">Pause</button>${[0.25, 0.5, 1].map(r => `<button data-rate="${r}" class="${r === .5 ? 'sel' : ''}">${r}x</button>`).join('')}</div>
        <div class="segmented wide" role="radiogroup" aria-label="Show on the video">${[['fix', 'Only the fix'], ['both', 'Both'], ['me', 'Only me'], ['none', 'Nothing']].map(([v, l]) =>
          `<label><input type="radio" name="f-show" value="${v}" ${v === feelShow ? 'checked' : ''}>${l}</label>`).join('')}</div>
        ${w.clean ? '' : '<p class="muted">The original of this swing was not kept, so your skeleton is part of the video and always shows.</p>'}
        <input type="range" id="f-bar" min="0" max="1000" value="0" aria-label="Position in swing">
        <p class="muted" id="f-now"></p></div>
      <div><h2>${esc(f.drill)}</h2>
        <div class="stage" style="aspect-ratio:${m.w}/${m.h}"><canvas id="dc" role="img" aria-label="Animation of the ${esc(f.drill.toLowerCase())}"></canvas></div><div class="caption" id="d-cap"></div>
        <div class="controls"><button id="d-play">Pause</button>${[['0.5', 'Slow'], ['1', 'Normal']].map(([v, l]) => `<button data-drill="${v}" class="${v === '1' ? 'sel' : ''}">${l}</button>`).join('')}
          <label class="check"><input type="checkbox" id="d-me"> Show what I do now, in red</label></div>
        <p class="arm-key"><span class="lead-arm"></span>Lead arm <span class="trail-arm"></span>Trail arm</p>
        <p class="muted">Built from your own body positions. It shows the motion to feel, not a measured perfect swing.</p></div>
      <div class="feel-notes"><h2>How to do it</h2><ol>${f.steps.map(s => `<li>${esc(s)}</li>`).join('')}</ol>
        <h3>What was measured</h3><p>${esc(detail.evidence)}</p><p class="muted">${esc(detail.what_it_means)}</p>
        <div class="controls"><a class="btn primary" href="#/send?drill=${f.key}">Film this drill and check it</a><a class="btn" target="_blank" rel="noopener noreferrer" href="https://www.youtube.com/results?search_query=${encodeURIComponent(f.search)}">Find videos of this drill</a></div></div>
    </div>`;

  const size = cv => {   // match the canvas to its size on screen
    const r = cv.getBoundingClientRect(), d = Math.min(2, devicePixelRatio || 1);
    const W = Math.round(r.width * d), H = Math.round(r.height * d);
    if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
    const c = cv.getContext('2d'); c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, W, H);
    return [c, W / m.w];
  };
  const vid = $('#fv'), bar = $('#f-bar'), unit = m.h / 480;
  vid.playbackRate = .5;
  const explain = () => { $('#f-now').textContent = { fix: 'The green body is you with this fault taken out. Where it leaves your real body is what to change. Pick Both to add red marks that show how far off you are.',
    both: `Green is the fix, white is you. ${f.now}`, me: f.now, none: 'Just the video.' }[feelShow]; };
  explain();
  const drawSwing = () => {
    const [c, s] = size($('#fc')), k = m.frameAt(vid.currentTime), p = m.F[k];
    c.setTransform(s, 0, 0, s, 0, 0);
    const fix = feelShow === 'fix' || feelShow === 'both', me = feelShow === 'me' || feelShow === 'both';
    if (fix) seeThrough(c, feelShow === 'both' ? .5 : .62, l => solid(l, m, m.fixed(k), m.Z[k], GREEN_BODY));
    if (me && w.clean) bones(c, m, p, '#fff', unit * 1.6);
    if (feelShow !== 'none') guides(c, m, f.guide, k, me ? p : null, unit);   // the red marks are about you, so they hide with you
  };

  // the drill figure, framed around the body
  const all = m.F.slice(m.ph.address, m.ph.finish + 1).flat(), xs = all.map(p => p[0]), ys = all.map(p => p[1]);
  const pad = m.T * .4, x0 = Math.min(...xs, m.wallX, f.guide === 'slot' ? m.hands(m.A)[0] + m.dir * m.T * 1.5 : Infinity) - pad, x1 = Math.max(...xs, f.guide === 'slot' ? m.hands(m.A)[0] + m.dir * m.T * 1.5 : -Infinity) + pad;
  const y0 = Math.min(...ys) - pad * 1.3, y1 = Math.max(...ys) + pad;
  $('#dc').parentElement.style.aspectRatio = `${x1 - x0}/${y1 - y0}`;
  const total = f.moves.reduce((a, x) => a + x[2], 0);
  let clock = 0, last = performance.now(), drillRate = 1, drillOn = true;
  const drawDrill = () => {
    let t = clock % total, mv = f.moves[0];
    for (mv of f.moves) { if (t < mv[2]) break; t -= mv[2]; }
    const q = mv[2] ? clamp(t / mv[2], 0, 1) : 1, e = q * q * (3 - 2 * q);
    const k = m.ph[mv[0]] + (m.ph[mv[1]] - m.ph[mv[0]]) * e, cv = $('#dc'), [c] = size(cv);
    const s = Math.min(cv.width / (x1 - x0), cv.height / (y1 - y0));
    c.setTransform(s, 0, 0, s, (cv.width - (x1 - x0) * s) / 2 - x0 * s, (cv.height - (y1 - y0) * s) / 2 - y0 * s);
    const ground = Math.max(...m.A.slice(11).map(q => q[1])) + m.T * .07, hx = m.hands(m.A)[0];
    stroke(c, [[x0, ground], [x1, ground]], '#3a4a43', unit * 1.5);
    c.globalAlpha = .75; guides(c, m, f.guide, k, null, unit); c.globalAlpha = 1;
    if (f.guide === 'slot') {   // ball, and a headcover just outside it (schematic)
      c.beginPath(); c.arc(hx + m.dir * m.T * 1.05, ground - m.T * .05, m.T * .05, 0, 7); c.fillStyle = '#fff'; c.fill();
      c.fillStyle = '#f0a868'; c.fillRect(hx + m.dir * m.T * 1.35 - m.T * .13, ground - m.T * .16, m.T * .26, m.T * .16);
    }
    const z = m.Z[Math.round(k)];
    if ($('#d-me').checked) seeThrough(c, .55, l => solid(l, m, m.pose(k), z, RED_BODY));
    solid(c, m, m.fixed(k), z, MANNEQUIN);
    const cap = $('#d-cap'); if (cap.textContent !== mv[3]) cap.textContent = mv[3];
  };
  const timer = setInterval(() => {
    if (!vid.isConnected) { clearInterval(timer); return; }
    const now = performance.now();
    if (drillOn) clock += (now - last) / 1000 * drillRate;
    last = now;
    if (document.activeElement !== bar || !vid.paused) bar.value = vid.duration ? 1000 * vid.currentTime / vid.duration : 0;
    drawSwing(); drawDrill();
  }, 33);
  $('#f-play').onclick = e => { vid.paused ? vid.play() : vid.pause(); e.target.textContent = vid.paused ? 'Play' : 'Pause'; };
  $('#d-play').onclick = e => { drillOn = !drillOn; e.target.textContent = drillOn ? 'Pause' : 'Play'; };
  bar.oninput = () => { vid.pause(); $('#f-play').textContent = 'Play'; vid.currentTime = vid.duration * bar.value / 1000; };
  $$('[name=f-show]').forEach(b => b.onchange = () => { feelShow = b.value; explain(); drawSwing(); });
  $$('[data-rate]').forEach(b => b.onclick = () => { vid.playbackRate = +b.dataset.rate; $$('[data-rate]').forEach(x => x.classList.toggle('sel', x === b)); });
  $$('[data-drill]').forEach(b => b.onclick = () => { drillRate = +b.dataset.drill; $$('[data-drill]').forEach(x => x.classList.toggle('sel', x === b)); });
}
