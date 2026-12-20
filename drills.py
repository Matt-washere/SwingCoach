"""The drills the app hands out: finding each rep in a video and checking it against what the drill is for.

Reps are found from which way the chest faces, not from hand height: filmed from behind, the chest turns toward
the camera going back and away from it going through. That tells a pump from the real swing, and it also works
for drills done without a club. Only positions are used, never timing, so slowed-down clips and slow reps are fine.
The limits are the same ones that flag the fault on a full swing (see analyze.find_faults).
"""
from collections import Counter
from statistics import mean

import numpy as np

from analyze import (L_HIP, L_SH, L_WR, R_HIP, R_SH, R_WR, AnalysisError, angle_from_vertical, x_at_level)

TURNED = 0.30      # shoulder line across the image, in torso-lengths: clearly turned back (+) or through (-)


def _spine(r):
    return r["metrics"]["spine_tilt_deg"]


def _upper_gap(r):
    g = [r["metrics"]["hand_path_gap_down_vs_back"].get(k) for k in ("50%", "75%")]
    g = [v for v in g if v is not None]
    return max(g) if g else None


# number: the one measurement the drill is meant to move. limit: at or under it, the fault is gone.
DRILLS = {
    "pump": dict(name="Pump drill", faults=["Over the top"], through=True,
                 number="Hands outside the way up", unit="", digits=2, limit=0.06, step=0.04, get=_upper_gap),
    "wall": dict(name="Wall drill", faults=["Early extension"], through=True,
                 number="Posture lost by impact", unit="°", digits=1, limit=6, step=2,
                 get=lambda r: _spine(r)["address"] - _spine(r)["impact"]),
    "chest": dict(name="Chest-down turns", faults=["Losing posture in the backswing"], through=False,
                  number="Posture lost going back", unit="°", digits=1, limit=8, step=2,
                  get=lambda r: _spine(r)["address"] - _spine(r)["top"]),
    "head": dict(name="Head on the wall", faults=["Head rising", "Head dipping"], through=True,
                 number="Head up or down by impact", unit="", digits=2, limit=0.10, step=0.03,
                 get=lambda r: abs(r["metrics"]["head_move"]["impact_down"])),
}


def listing():
    return [{"key": k, "name": d["name"], "faults": d["faults"]} for k, d in DRILLS.items()]


# ---------------------------------------------------------------- finding reps
def signals(P):
    """(chest direction, hand height above the hips), both in torso-lengths, per frame."""
    sh, hip, hands = [(P[:, a] + P[:, b]) / 2 for a, b in ((L_SH, R_SH), (L_HIP, R_HIP), (L_WR, R_WR))]
    size = np.linalg.norm(sh - hip, axis=1)
    torso = np.median(size)
    chest = (P[:, L_SH, 0] - P[:, R_SH, 0]) / torso
    # Walking to and from the camera also turns the chest: ignore it while away from the usual spot.
    away = (np.abs(hip - np.median(hip, axis=0)).max(axis=1) > 0.7 * torso) | (np.abs(size / torso - 1) > 0.35)
    chest = np.where(away, 0.0, chest)
    if len(chest) > 4:
        pad = np.pad(chest, 1, mode="edge")
        chest = np.median(np.stack([pad[:-2], pad[1:-1], pad[2:]]), axis=0)     # one-frame left/right mix-ups
    return chest, (hip[:, 1] - hands[:, 1]) / torso


def _runs(mask):
    """[(first, last)] of each stretch of True."""
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(int), [0]])))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2])]


def find_reps(P, key):
    """[(turned back from, turned back to, turned through from, turned through to)] as frame numbers.

    For drills that only turn back, the last two are where the rep returns to setup.
    """
    C, H = signals(P)
    if not DRILLS[key]["through"]:
        low, high = np.percentile(C, 15), np.percentile(C, 97)
        if high - low < 0.15:
            return []
        hi, lo = low + 0.6 * (high - low), low + 0.35 * (high - low)
        out = []
        for a, b in _runs(C > lo):          # a rep stays above the lower line and gets over the higher one
            if C[a:b + 1].max() > hi and b - a >= 2:
                out.append((a, b, min(b + 1, len(C) - 1), min(b + 1, len(C) - 1)))
        return out
    marks = sorted([(a, b, 1) for a, b in _runs(C > TURNED) if b > a] + [(a, b, -1) for a, b in _runs(C < -TURNED) if b > a])
    out, first, last = [], None, None
    for a, b, side in marks:
        if side == 1:
            first = first if first is not None else a
            last = b
        elif first is not None:
            if key != "pump" or H[first:last + 1].max() > 0.7:     # pumps start from hands at shoulder height
                out.append((first, last, a, b))
            first = None
    return out


def rep_spans(P, t, key):
    """[(start, end)] in file seconds, one per rep. P is sampled at times t."""
    reps, spans = find_reps(P, key), []
    for i, (a, _, c, d) in enumerate(reps):
        length = t[c] - t[a]
        end = min(t[d], t[c] + length) + 0.2 * length
        start = t[a] - 0.5 * length
        if i:
            start = max(start, (t[reps[i - 1][3]] + t[a]) / 2)
        if i + 1 < len(reps):
            end = min(end, (t[d] + t[reps[i + 1][0]]) / 2)
        spans.append((float(max(0, start)), float(min(end, t[-1] + 0.2))))
    return spans


# ---------------------------------------------------------------- one rep
def _turns(H, start, end, by=0.35):
    """Turning points of hand height between two frames, ignoring wobbles: [(frame, 'high' or 'low')]."""
    out, ext, rising = [], start, None
    for k in range(start, end + 1):
        if rising is None:
            if abs(H[k] - H[start]) > by:
                rising, ext = bool(H[k] > H[start]), k
        elif (H[k] > H[ext]) == rising:
            ext = k
        elif abs(H[k] - H[ext]) > by:
            out.append((ext, "high" if rising else "low"))
            rising, ext = not rising, k
    return out


def rep_phases(P, key):
    """(the usual six swing positions, the first top, the bottom of each pump)"""
    C, H = signals(P)
    reps = find_reps(P, key)
    if not reps:
        raise AnalysisError(f"No {DRILLS[key]['name'].lower()} rep could be followed in this clip. "
                            "Film from behind with your whole body in view, and check that you picked the right drill.")
    a, b, c, d = max(reps, key=lambda r: r[1] - r[0])
    through, pumps = DRILLS[key]["through"], []
    if key == "pump":
        S = H
        finish = c + int(np.argmax(H[c:d + 1]))
        impact = b + int(np.argmin(H[b:c + 1]))
        rest = int(np.argmin(H[:a + 1]))
        turns = _turns(H, rest, impact)
        highs = [k for k, kind in turns if kind == "high"] or [a + int(np.argmax(H[a:b + 1]))]
        first, top = highs[0], highs[-1]
        pumps = [k for k, kind in turns if kind == "low" and first < k < top]
        base = H[rest]
    else:
        S = C
        first = top = a + int(np.argmax(C[a:b + 1]))
        before = C[:a][np.abs(C[:a]) < TURNED] if through else C[:a]
        base = float(np.median(before)) if len(before) else float(C[0])
        square = np.flatnonzero(C[top:] <= base + 0.1 * (C[top] - base))
        impact = top + int(square[0]) if len(square) else len(C) - 1
        finish = c + int(np.argmin(C[c:d + 1])) if through else impact
    still = np.flatnonzero(S[:first + 1] <= base + 0.08 * (S[first] - base))
    address = int(still[-1]) if len(still) else 0
    up = np.flatnonzero(S[address:first + 1] >= (S[address] + S[first]) / 2)
    down = np.flatnonzero(S[top:impact + 1] <= (S[top] + S[impact]) / 2)
    ph = dict(address=address, mid_backswing=address + int(up[0]) if len(up) else first, top=top,
              mid_downswing=top + int(down[0]) if len(down) else impact, impact=impact, finish=max(finish, impact))
    return {k: int(v) for k, v in ph.items()}, int(first), [int(k) for k in pumps]


def check_rep(P, ph, first, pumps, torso, facing, metrics, key):
    """Is this rep doing what the drill is for? Missing a main check means the fault is still there."""
    d, C = DRILLS[key], signals(P)[0]
    a, t, i = ph["address"], ph["top"], ph["impact"]
    hip, sh, hands = [(P[:, x] + P[:, y]) / 2 for x, y in ((L_HIP, R_HIP), (L_SH, R_SH), (L_WR, R_WR))]
    value = d["get"]({"metrics": metrics})
    checks = []

    def add(label, ok, found, cue, main=False):
        checks.append(dict(label=label, ok=bool(ok), found=found, cue=cue, main=main))

    def bend_check(cue, main=False):
        lost = angle_from_vertical(sh[a] - hip[a]) - angle_from_vertical(sh[i] - hip[i])
        add("Kept your bend coming through", lost <= 6, f"Your spine came up {lost:.0f}°." if lost >= 0.5 else "You kept all of it.", cue, main)

    side = lambda v, plus, minus: f"{abs(v):.2f} torso-lengths {plus if v > 0 else minus}"
    if key == "pump":
        add("Swing came down in the slot", value is not None and value <= d["limit"],
            "Your hands could not be measured coming down." if value is None else
            f"On the real swing your hands were {side(value, 'outside', 'inside')} the way they went up.",
            "Make the real swing feel exactly like the last pump. Don't hurry it.", main=True)
        gaps = []
        for n, low in enumerate(pumps):
            high = min(range(pumps[n - 1] if n else first, low), key=lambda k: hands[k, 1])
            for frac in (0.5, 0.75):
                level = hands[a, 1] + frac * (hands[first, 1] - hands[a, 1])
                up, down = x_at_level(hands[a:first + 1], level), x_at_level(hands[high:low + 1], level)
                if up is not None and down is not None:
                    gaps.append((down - up) * facing / torso)
        if gaps:
            add("Pumps dropped into the slot", max(gaps) <= d["limit"],
                f"At worst, your hands were {side(max(gaps), 'outside', 'inside')} the way up.",
                "Pump slower and let your trail elbow brush your side on the way down.")
            turned = min(C[k] for k in pumps) >= 0.2
            add("Chest stayed turned away", turned,
                "Your chest still faced away at the bottom of each pump." if turned else "Your chest opened up during a pump.",
                "Drop only your arms. Keep your chest facing away from the target.")
        add("Two pumps before the swing", len(pumps) >= 2, f"{len(pumps)} pump{'' if len(pumps) == 1 else 's'} found.",
            "Pump halfway down and back up twice, then swing on the third.")
    elif key == "wall":
        worst = max((hip[k, 0] - hip[a, 0]) * facing / torso for k in (t, ph["mid_downswing"], i))
        add("Backside stayed on the wall", worst <= 0.08,
            f"Your hips moved {side(worst, 'toward', 'away from')} the ball at the worst moment.",
            "Feel your lead cheek take over on the wall before your trail cheek leaves it.", main=True)
        bend_check("Keep your chest down over the ball until you are past it.", main=True)
    elif key == "chest":
        add("Chest stayed down", value <= d["limit"],
            f"Your spine came up {value:.0f}° going back." if value >= 0.5 else "You kept all of your bend.",
            "Keep your breastbone pointing near the ball as you turn.", main=True)
        rise = -metrics["head_move"]["top_down"]
        add("Head stayed level", rise <= 0.10, f"Your head {'rose' if rise > 0 else 'dropped'} {abs(rise):.2f} torso-lengths.",
            "Turn around your spine instead of lifting.")
    else:
        worst = max((metrics["head_move"][k] for k in ("top_down", "impact_down")), key=abs)
        add("Head stayed put", abs(worst) <= d["limit"],
            f"Your head {'dropped' if worst > 0 else 'rose'} {abs(worst):.2f} torso-lengths at most.",
            "Keep the same light pressure on your forehead all the way through.", main=True)
        bend_check("Let your chest cover the ball through the hit.")
    if key != "pump":
        turned = C[t] - C[a] >= 0.2
        add("Made a real turn", turned, "Your shoulders turned well back." if turned else "Your shoulders barely turned.",
            "Turn your shoulders as far as you would in a full swing.")

    missed = [x for x in checks if not x["ok"]]
    verdict = "good" if not missed else "close" if len(missed) == 1 and not missed[0]["main"] else "off"
    return dict(key=key, verdict=verdict, checks=checks, pumps=len(pumps), value=None if value is None else round(float(value), 3))


# ---------------------------------------------------------------- a whole set
VERDICT = {"good": "Right", "close": "Nearly", "off": "Not yet"}


def review(reps, full):
    """Was the drill done right, and is it working? reps: swings from one drill video. full: every full swing, oldest first."""
    key = reps[0]["drill"]
    d = DRILLS[key]
    done = [w for w in reps if w["status"] == "done" and (w["report"] or {}).get("drill")]
    if not done:
        return None
    res = [w["report"]["drill"] for w in done]
    missed = Counter(c["label"] for r in res for c in r["checks"] if not c["ok"])
    fix = None
    if missed:
        order = [c["label"] for c in max(res, key=lambda r: len(r["checks"]))["checks"]]
        label = min(missed, key=lambda x: (-missed[x], order.index(x) if x in order else 9))
        fix = dict(label=label, count=missed[label],
                   cue=next(c["cue"] for r in res for c in r["checks"] if c["label"] == label and not c["ok"]))

    def value(w):
        try:
            v = d["get"](w["report"])
        except (KeyError, TypeError):
            return None
        return None if v is None else float(v)

    fmt = lambda v: f"{v:.{d['digits']}f}{d['unit']}"
    sent = lambda w: w["added_at"] or w["recorded_at"]
    when = min(map(sent, reps))
    avg = {}
    for name, ws in (("before", [w for w in full if sent(w) < when][-10:]), ("drill", done),
                     ("since", [w for w in full if sent(w) > when][:10])):
        vals = [v for v in map(value, ws) if v is not None]
        avg[name] = dict(n=len(vals), value=round(mean(vals), 3), text=fmt(mean(vals))) if vals else None
    b, v, s = (avg[k] and avg[k]["value"] for k in ("before", "drill", "since"))
    # Gone means the average is inside the limit and most reps pass the checks that matter.
    ok = v is not None and v <= d["limit"] and 2 * sum(any(c["main"] and not c["ok"] for c in r["checks"]) for r in res) < len(res)
    before = [w for w in full if sent(w) < when][-10:]
    had = b is not None and (b > d["limit"] or 2 * sum(any(f["fault"] in d["faults"] for f in w["report"]["faults"]) for w in before) >= len(before))
    if v is None:
        state, text = "unknown", "The movement this drill fixes could not be measured in these reps."
    elif b is None:
        state = "working" if ok else "not_yet"
        text = ("The fault is gone in the drill. " if ok else "The fault still shows up in the drill. ") \
            + "There are no full swings from before it to compare with."
    elif not had:
        state = "steady" if ok else "not_yet"
        text = ("Your recent full swings mostly didn't show this fault, and these reps don't either." if ok
                else "Your recent full swings mostly didn't show this fault, but these reps do. Slow them down.")
    elif ok:
        state, text = "working", "The fault in your full swings goes away when you do the drill."
    elif b - v >= d["step"]:
        state, text = "closer", "These reps are better than your full swings, but the fault is still there."
    else:
        state, text = "not_yet", "The fault shows up in the drill about as much as in your full swings."
    if state == "unknown":
        carry = None
    elif s is None:
        carry = "To see if it sticks, send a few full swings after the drill."
    elif s <= d["limit"]:
        carry = "The full swings you sent after the drill are inside the target."
    elif b is not None and b - s >= d["step"]:
        carry = "It is starting to carry over: your full swings after the drill are better than before it."
    else:
        carry = "It hasn't carried over to your full swings yet."
    rank = {"good": 0, "close": 1, "off": 2}
    best = min(done, key=lambda w: (rank[w["report"]["drill"]["verdict"]], value(w) if value(w) is not None else 99))
    return dict(key=key, name=d["name"], fault=d["faults"][0], n=len(res), good=sum(r["verdict"] == "good" for r in res),
                fix=fix, state=state, text=text, carry=carry, number=d["number"], target=f"{fmt(d['limit'])} or less",
                averages=avg, best=dict(id=best["id"], name=best["name"]),
                reps=[dict(id=w["id"], name=w["name"], verdict=r["verdict"], label=VERDICT[r["verdict"]],
                           missed=[c["label"] for c in r["checks"] if not c["ok"]]) for w, r in zip(done, res)])
