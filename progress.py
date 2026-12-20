"""Progress math: key metrics per swing, session recaps, and trends across sessions."""
from collections import Counter
from datetime import datetime
from statistics import mean

import drills
import store


def _ott(r):
    g = r["metrics"]["hand_path_gap_down_vs_back"]
    vals = [g.get(k) for k in ("50%", "75%") if g.get(k) is not None]
    return max(vals) if vals else None


# Each metric: how to read it from a report, its ideal band, and a "badness" score (0 = ideal).
METRICS = [
    dict(key="tempo", label="Tempo", unit=":1", digits=2,
         help="Backswing time ÷ downswing time. Tour players average about 3:1.",
         get=lambda r: r["metrics"]["tempo"]["ratio"] if tempo_known(r) else None, ideal=(2.7, 3.3), scale=0.5),
    dict(key="ott", label="Over the top", unit="", digits=2,
         help="Hands coming down vs. going back, in torso-lengths. Positive = outside (over the top), negative = dropping inside.",
         get=_ott, ideal=(-0.25, 0.03), scale=0.08),
    dict(key="hip_fwd", label="Hips toward ball", unit="", digits=2,
         help="How far the hips move toward the ball by impact (early extension), in torso-lengths.",
         get=lambda r: r["metrics"]["hip_toward_ball_at_impact"], ideal=(-0.1, 0.05), scale=0.06),
    dict(key="spine_loss", label="Posture lost", unit="°", digits=1,
         help="Spine tilt at address minus spine tilt at impact. Near 0 means you kept your posture.",
         get=lambda r: r["metrics"]["spine_tilt_deg"]["address"] - r["metrics"]["spine_tilt_deg"]["impact"],
         ideal=(-3, 4), scale=4),
    dict(key="head", label="Head dip", unit="", digits=2,
         help="Head moving down (+) or up (−) by impact, in torso-lengths.",
         get=lambda r: r["metrics"]["head_move"]["impact_down"], ideal=(-0.05, 0.05), scale=0.05),
]
BY_KEY = {m["key"]: m for m in METRICS}


def badness(m, v):
    if v is None:
        return None
    lo, hi = m["ideal"]
    return max(0.0, lo - v, v - hi) / m["scale"]


def reliable(r):
    """Skip swings where the body was barely tracked: their numbers are noise."""
    return (r.get("pose_detected_pct") or 0) >= 50


ANALYZER = 2   # raise when a change to analyze.py makes old measurements not comparable


def outdated(r):
    """Measured by the first version, which misread slo-mo that the iPhone had slowed down."""
    return (r.get("analyzer") or (2 if (r.get("fps") or 0) >= 100 else 1)) < ANALYZER


def tempo_known(r):
    t = r["metrics"]["tempo"]
    return bool(t["ratio"]) and not (outdated(r) and t["downswing_s"] > 0.55)


def swing_values(w):
    r = w.get("report")
    if not r or w.get("status") != "done" or not reliable(r) or w.get("drill"):   # drill reps have their own checks
        return {}
    out = {}
    for m in METRICS:
        try:
            v = m["get"](r)
        except (KeyError, TypeError):
            v = None
        out[m["key"]] = None if v is None else round(float(v), 3)
    return out


def swing_score(vals):
    """Overall 0-100 score: 100 = every tracked metric inside its ideal band."""
    bads = [badness(BY_KEY[k], v) for k, v in vals.items() if v is not None]
    if not bads:
        return None
    return round(100 * mean(1 / (1 + b) for b in bads))


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(mean(xs), 3) if xs else None


def _faults(w):
    return [f["fault"] for f in fault_details(w)]


def fault_details(w):
    r = w.get("report") or {}
    return [f for f in r.get("faults", []) if "tempo" not in f["fault"].lower() or tempo_known(r)]


SEVERITY = {"high": 3, "medium": 2, "low": 1}


def focus(swings):
    """The one thing to work on: the fault that is most frequent and most severe."""
    weight, example, count = Counter(), {}, Counter()
    for w in swings:
        if w["status"] == "done" and w["kind"] == "swing" and reliable(w["report"] or {}):
            for f in fault_details(w):
                weight[f["fault"]] += SEVERITY.get(f["severity"], 1)
                count[f["fault"]] += 1
                example.setdefault(f["fault"], f)
    if not weight:
        return None
    name = weight.most_common(1)[0][0]
    return {**example[name], "count": count[name]}


def _video_keys(swings):
    return {(w["source_name"], w["recorded_at"], w["report"]["frames"]) for w in swings if w["report"]}


def compare_problem(swings, prev_swings, prev_name):
    """Why a change between two sessions would not be real progress, or None."""
    if _video_keys(swings) & _video_keys(prev_swings):
        return f"This session has the same videos as {prev_name}, so differences between them aren't progress."
    old = [any(outdated(w["report"]) for w in ws if w["report"]) for ws in (swings, prev_swings)]
    if old[0] != old[1]:
        return f"{prev_name if old[1] else 'This session'} was measured by an older version of the analyzer, so the numbers don't compare."
    return None


# How a difference reads in plain words: (better, worse), by which side of the ideal band the worse swing was on.
WORDS = {
    "tempo": {"low": ("Your tempo was closer to 3 to 1", "Your backswing got quicker compared with your downswing"),
              "high": ("Your tempo was closer to 3 to 1", "Your backswing got slower compared with your downswing")},
    "ott": {"low": ("Your hands didn't drop as far inside", "Your hands dropped too far inside"),
            "high": ("Your hands came down more from the inside", "Your hands came down further outside")},
    "hip_fwd": {"low": ("Your hips stayed closer to where they started", "Your hips moved back, away from the ball"),
                "high": ("Your hips stayed back from the ball more", "Your hips moved closer to the ball")},
    "spine_loss": {"low": ("You kept your setup posture better", "You bent over more by impact"),
                   "high": ("You held your posture better through impact", "You stood up more")},
    "head": {"low": ("Your head stayed steadier", "Your head came up more"),
             "high": ("Your head stayed steadier", "Your head dropped more")},
}


def _words(m, worse):
    """(what the better swing did well, what the worse one did wrong), given the worse value."""
    return WORDS[m["key"]]["low" if worse < m["ideal"][0] else "high"]


CLEAR = 0.3   # a difference smaller than this (in badness) is noise, so it is not called a reason or a change


def best_of(swings):
    """The best-scoring swing of a group (in order), why it won, and what changed around it. None if fewer than 2."""
    done = [w for w in swings if w["status"] == "done" and w["kind"] == "swing" and reliable(w["report"] or {})
            and not outdated(w["report"])]
    scored = [(w, swing_values(w)) for w in done]
    scored = [(w, v, swing_score(v)) for w, v in scored if swing_score(v) is not None]
    if len(scored) < 2:
        return None
    at = max(range(len(scored)), key=lambda i: (scored[i][2], -i))
    best, vals, score = scored[at]
    others = [x for i, x in enumerate(scored) if i != at]
    runner = max(others, key=lambda x: x[2])
    why = []
    for m in METRICS:
        avg = _avg(v.get(m["key"]) for _, v, _ in others)
        if vals.get(m["key"]) is not None and avg is not None and badness(m, avg) - badness(m, vals[m["key"]]) >= CLEAR:
            why.append((badness(m, avg) - badness(m, vals[m["key"]]),
                        {"text": _words(m, avg)[0], "label": m["label"], "best": _fmt(m, vals[m["key"]]), "others": _fmt(m, avg)}))
    mine = _faults(best)
    common = Counter(f for w, _, _ in others for f in _faults(w))
    # The change that made it work: from the swing before it, or if it came first, what slipped right after.
    first = at == 0
    near, near_vals, _ = scored[1] if first else scored[at - 1]
    changed = []
    for m in METRICS:
        a, b = near_vals.get(m["key"]), vals.get(m["key"])
        if first:
            a, b = b, a
        if a is not None and b is not None and abs(badness(m, a) - badness(m, b)) >= CLEAR:
            d = _direction(m, a, b)
            text = _words(m, a)[0] if d == "better" else _words(m, b)[1]
            changed.append({"text": text, "label": m["label"], "from": _fmt(m, a), "to": _fmt(m, b), "direction": d})
    return {"id": best["id"], "name": best["name"], "score": score, "n": len(scored),
            "others_score": round(mean(x[2] for x in others)),
            "close": {"id": runner[0]["id"], "name": runner[0]["name"], "score": runner[2]} if score - runner[2] < 6 else None,   # the same swing measured twice varies by about 5
            "why": [x for _, x in sorted(why, key=lambda x: -x[0])],
            "fixed": [f for f, c in common.items() if c * 2 >= len(others) and f not in mine],
            "still": mine, "near": {"id": near["id"], "name": near["name"], "after": first}, "changed": changed}


def uploads_of(swings):
    """Groups of swings cut from the same video, each with its best swing or how the drill went."""
    groups = {}
    for w in swings:
        if w["upload_id"] or w["drill"]:
            groups.setdefault(w["upload_id"] or w["id"], []).append(w)
    return [{"id": u, "swing_ids": [w["id"] for w in ws], "best": best_of(ws), "drill": drill_review(ws)} for u, ws in groups.items()]


def drill_review(reps):
    if not reps or not reps[0]["drill"]:
        return None
    full = [w for w in store.all_done_swings()
            if w["kind"] == "swing" and not w["drill"] and reliable(w["report"] or {}) and not outdated(w["report"])]
    return drills.review(reps, sorted(full, key=lambda w: (w["added_at"] or w["recorded_at"], w["id"])))


def session_stats(swings):
    done = [w for w in swings if w["status"] == "done" and w["kind"] == "swing" and reliable(w["report"] or {})]
    vals = [swing_values(w) for w in done]
    fault_counts = Counter(f for w in done for f in _faults(w))
    stats = {
        "n": len(done),
        "n_drills": sum(1 for w in swings if w["status"] == "done" and w["kind"] == "drill"),
        "means": {m["key"]: _avg(v.get(m["key"]) for v in vals) for m in METRICS},
        "fault_rate": {f: round(c / len(done), 2) for f, c in fault_counts.most_common()} if done else {},
        "score": None,
    }
    sc = _avg(swing_score(v) for v in vals)
    stats["score"] = round(sc) if sc is not None else None
    if len(done) >= 4:   # first half vs second half of the session
        h = len(vals) // 2
        stats["first_half"] = {m["key"]: _avg(v.get(m["key"]) for v in vals[:h]) for m in METRICS}
        stats["second_half"] = {m["key"]: _avg(v.get(m["key"]) for v in vals[h:]) for m in METRICS}
    scored = [(swing_score(v), w["id"]) for v, w in zip(vals, done) if swing_score(v) is not None]
    stats["best_swing_id"] = max(scored)[1] if scored else None
    return stats


def _fmt(m, v):
    return "–" if v is None else f"{v:.{m['digits']}f}{m['unit']}"


def _direction(m, before, after):
    """'better', 'worse' or 'same' when moving from before to after."""
    if before is None or after is None:
        return None
    b0, b1 = badness(m, before), badness(m, after)
    if abs(b0 - b1) < 0.15:
        return "same"
    return "better" if b1 < b0 else "worse"


def recap(sid):
    swings = store.session_swings(sid)
    stats = session_stats(swings)
    prev = store.previous_session(sid)
    prev_swings = store.session_swings(prev["id"]) if prev else []
    prev_stats = session_stats(prev_swings) if prev else None
    problem = compare_problem(swings, prev_swings, prev["name"]) if prev else None
    lines = []

    if stats["n"] == 0:
        return dict(stats=stats, prev_stats=prev_stats, prev_session=prev, problem=None, lines=["No analyzed swings yet."])

    lines.append(f"{stats['n']} swing{'' if stats['n'] == 1 else 's'} analyzed" + (f", {stats['n_drills']} drill reps" if stats["n_drills"] else "") + ".")
    if stats["fault_rate"]:
        top = focus(swings)["fault"]
        rate = stats["fault_rate"][top]
        prev_rate = (prev_stats or {}).get("fault_rate", {}).get(top) if prev_stats and prev_stats["n"] and not problem else None
        s = f"Main issue: **{top}** in {round(rate * 100)}% of swings"
        if prev_rate is not None:
            s += f" (last session {round(prev_rate * 100)}%)"
        lines.append(s + ".")
    else:
        lines.append("No faults crossed the thresholds this session.")

    if "first_half" in stats:
        for m in METRICS:
            a, b = stats["first_half"][m["key"]], stats["second_half"][m["key"]]
            d = _direction(m, a, b)
            if d in ("better", "worse"):
                lines.append(f"{m['label']} got **{d}** during the session: {_fmt(m, a)} → {_fmt(m, b)}.")

    if problem:
        lines.append(problem)
    elif prev_stats and prev_stats["n"]:
        for m in METRICS:
            a, b = prev_stats["means"][m["key"]], stats["means"][m["key"]]
            d = _direction(m, a, b)
            if d in ("better", "worse"):
                lines.append(f"{m['label']} vs last session: {_fmt(m, a)} → {_fmt(m, b)} ({d}).")
    return dict(stats=stats, prev_stats=prev_stats, prev_session=prev, problem=problem, lines=lines)


def trends():
    """Per-session averages for every metric plus fault rates, oldest first."""
    out, before, before_name = [], [], ""
    for s in reversed(store.list_sessions()):
        swings = store.session_swings(s["id"])
        st = session_stats(swings)
        if st["n"] == 0:
            continue
        out.append(dict(session_id=s["id"], date=s["started_at"], name=s["name"], n=st["n"], favorite=s["favorite"],
                        clicked=s["clicked"], best_swing_id=st["best_swing_id"],
                        problem=compare_problem(swings, before, before_name) if before else None,
                        means=st["means"], fault_rate=st["fault_rate"], score=st["score"]))
        before, before_name = swings, s["name"]
    return out


def metric_defs():
    return [{k: v for k, v in m.items() if k != "get"} for m in METRICS]


def swing_summary(w):
    vals = swing_values(w)
    return dict(values=vals, score=swing_score(vals), faults=_faults(w))
