"""SwingTrainer prototype: analyze a down-the-line (from behind) golf swing video.

Usage:
    .venv\\Scripts\\python.exe analyze.py path\\to\\swing.mov [--lefty]

Outputs go to output/<video name>/:
    annotated.mp4   slow-motion video with skeleton, hand path and coach lines
    clean.mp4       the same video, frame for frame, with nothing drawn on it
    pose.json       body positions, so the app can draw on the clean video
    keyframes.jpg   address / mid-back / top / mid-down / impact / finish
    report.md       measurements and detected faults in plain English
    report.json     the same data for the coach / app later
"""
import argparse
import json
import math
import os
import sys

os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "models" / "pose_landmarker_heavy.task"

# MediaPipe landmark indices (person's own left/right)
NOSE = 0
L_SH, R_SH, L_EL, R_EL, L_WR, R_WR = 11, 12, 13, 14, 15, 16
L_HIP, R_HIP, L_KN, R_KN, L_AN, R_AN, L_FT, R_FT = 23, 24, 25, 26, 27, 28, 31, 32

SKELETON = [(11, 12), (11, 13), (13, 15), (12, 14), (14, 16), (11, 23), (12, 24), (23, 24),
            (23, 25), (25, 27), (24, 26), (26, 28), (27, 31), (28, 32)]

PHASES = ["address", "mid_backswing", "top", "mid_downswing", "impact", "finish"]
PHASE_LABEL = {"address": "ADDRESS", "mid_backswing": "HALFWAY BACK", "top": "TOP",
               "mid_downswing": "HALFWAY DOWN", "impact": "IMPACT", "finish": "FINISH"}

# BGR colors
C_BODY, C_JOINT = (255, 255, 255), (0, 200, 255)
C_BACK, C_DOWN, C_THRU = (255, 200, 0), (60, 60, 255), (180, 180, 180)
C_REF, C_TEXT = (0, 255, 120), (255, 255, 255)


# ---------------------------------------------------------------- pose extraction
def extract_pose(video_path):
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise AnalysisError(f"Could not open video: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    img, world, vis = [], [], []
    size = None
    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        i = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            h, w = frame.shape[:2]
            size = (w, h)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb),
                                              int(round(i * 1000 / fps)))
            if res.pose_landmarks:
                p, pw = res.pose_landmarks[0], res.pose_world_landmarks[0]
                img.append([[l.x * w, l.y * h] for l in p])
                world.append([[l.x, l.y, l.z] for l in pw])
                vis.append([l.visibility if l.visibility is not None else 1.0 for l in p])
            else:
                img.append(np.full((33, 2), np.nan))
                world.append(np.full((33, 3), np.nan))
                vis.append(np.zeros(33))
            i += 1
            if i % 60 == 0:
                print(f"  pose: frame {i}/{total}", end="\r")
    cap.release()
    print(f"  pose: {i} frames done          ")
    return fps, size, np.array(img, float), np.array(world, float), np.array(vis, float)


def fill_nans(a):
    flat = a.reshape(len(a), -1).copy()
    idx = np.arange(len(a))
    for c in range(flat.shape[1]):
        col = flat[:, c]
        m = np.isnan(col)
        if m.all():
            continue
        if m.any():
            col[m] = np.interp(idx[m], idx[~m], col[~m])
    return flat.reshape(a.shape)


def smooth(a, win):
    if win < 3:
        return a
    flat = a.reshape(len(a), -1)
    pad = win // 2
    padded = np.pad(flat, ((pad, pad), (0, 0)), mode="edge")
    k = np.ones(win) / win
    out = np.stack([np.convolve(padded[:, c], k, mode="valid") for c in range(flat.shape[1])], axis=1)
    return out.reshape(a.shape)


# ---------------------------------------------------------------- swing phases
def first_crossing(y, level, start, end, rising):
    """First index in [start, end] where y reaches level (rising = y decreasing, i.e. hands going up)."""
    for k in range(start, end + 1):
        if (rising and y[k] <= level) or (not rising and y[k] >= level):
            return k
    return end


def standing(P, torso):
    """Frames that show a whole standing body. An arm in front of the lens while setting up the phone doesn't count."""
    sh, hip, ank = [(P[:, a, 1] + P[:, b, 1]) / 2 / torso for a, b in ((L_SH, R_SH), (L_HIP, R_HIP), (L_AN, R_AN))]
    back, legs = hip - sh, ank - hip
    return (back > 0.5) & (back < 1.6) & (legs > 0.8) & (legs < 2.3)


def detect_phases(P, fps, slowed=False):
    hands = (P[:, L_WR] + P[:, R_WR]) / 2
    torso = float(np.median(np.linalg.norm((P[:, L_SH] + P[:, R_SH]) / 2 - (P[:, L_HIP] + P[:, R_HIP]) / 2, axis=1)))
    hy = hands[:, 1] / torso                      # image y grows downward
    vel = np.gradient(hands, axis=0) * fps / torso
    speed = np.linalg.norm(vel, axis=1)
    n = len(P)
    edge = max(1, int(0.05 * fps))

    # The downswing is the fastest downward hand movement, leaving out lowering the club after the finish:
    # seen from behind, the chest last turned away from the camera then, and toward it before a downswing.
    chest = (P[:, L_SH, 0] - P[:, R_SH, 0]) / torso
    side = np.where(chest > 0.3, 1, np.where(chest < -0.3, -1, 0))
    last = np.maximum.accumulate(np.where(side != 0, np.arange(n), 0))
    down = np.where(side[last] < 0, -np.inf, vel[:, 1])
    down = np.where(standing(P, torso), down, -np.inf)
    if not (down[edge:n - edge] > 0).any():
        down = vel[:, 1]
    peak_down = edge + int(np.argmax(down[edge:n - edge]))
    s0 = max(0, peak_down - int(3 * fps))
    top = s0 + int(np.argmin(hy[s0:peak_down + 1]))
    e1 = min(n, peak_down + int(0.3 * fps) + 1)
    impact = peak_down + int(np.argmax(hy[peak_down:e1]))

    # Takeaway: from the fastest point of the backswing, walk back until the hands are still.
    sb = max(0, top - int(2 * fps))
    if top - sb < 2:
        address = sb
    else:
        # If the hands were up before they were down at the ball, that was the previous finish: start after it.
        low = sb + int(np.argmax(hy[sb:top]))
        high = np.flatnonzero(hy[sb:low] < (hy[low] + hy[top]) / 2)
        if len(high):
            sb = low
        mb = sb + int(np.argmax(speed[sb:top]))
        still = max(0.15, 0.08 * speed[mb])
        address = mb
        while address > (sb if len(high) else 0) and speed[address] > still:
            address -= 1
        if slowed:   # the lead-in may play at normal speed, which hides a slow takeaway: use the stillest moment just before
            start = max(sb if len(high) else 0, address - int(0.2 * fps))
            address = start + int(np.argmin(speed[start:address + 1]))

    f_end = min(n, impact + int(1.5 * fps) + 1)
    finish = impact + int(np.argmin(hy[impact:f_end]))

    mid_level = (hy[address] + hy[top]) / 2
    mid_back = first_crossing(hy, mid_level, address, top, rising=True)
    mid_down = first_crossing(hy, mid_level, top, impact, rising=False)

    phases = dict(address=address, mid_backswing=mid_back, top=top,
                  mid_downswing=mid_down, impact=impact, finish=finish)
    warnings = []
    order = [phases[p] for p in PHASES]
    if order != sorted(order) or top - address < 0.25 * fps or impact - top < 0.08 * fps:
        warnings.append("Swing phases look unusual: the detection may be off for this clip.")
    return phases, torso, warnings


# ---------------------------------------------------------------- measurements
def angle_from_vertical(v):
    return math.degrees(math.atan2(abs(v[0]), -v[1]))


def joint_angle(a, b, c):
    ba, bc = a - b, c - b
    cos = np.dot(ba, bc) / (np.linalg.norm(ba) * np.linalg.norm(bc) + 1e-9)
    return math.degrees(math.acos(float(np.clip(cos, -1, 1))))


def turn_angle(W, k0, k1, a, b):
    """Rough rotation in the horizontal plane between frames k0 and k1 (3D guess from one camera)."""
    def ang(k):
        v = W[k, a] - W[k, b]
        return math.degrees(math.atan2(v[2], v[0]))
    d = ang(k1) - ang(k0)
    return abs((d + 180) % 360 - 180)


def x_at_level(path, level):
    """x position where a hand path first crosses a given image height."""
    for i in range(len(path) - 1):
        y0, y1 = path[i, 1], path[i + 1, 1]
        if (y0 - level) * (y1 - level) <= 0 and y0 != y1:
            t = (level - y0) / (y1 - y0)
            return path[i, 0] + t * (path[i + 1, 0] - path[i, 0])
    return None


def measure(P, W, ph, torso, fps, lefty):
    a, t, i, f = ph["address"], ph["top"], ph["impact"], ph["finish"]
    sh = (P[:, L_SH] + P[:, R_SH]) / 2
    hip = (P[:, L_HIP] + P[:, R_HIP]) / 2
    hands = (P[:, L_WR] + P[:, R_WR]) / 2
    nose = P[:, NOSE]

    lead = dict(sh=R_SH, el=R_EL, wr=R_WR, hip=R_HIP, kn=R_KN, an=R_AN) if lefty else \
        dict(sh=L_SH, el=L_EL, wr=L_WR, hip=L_HIP, kn=L_KN, an=L_AN)
    trail = dict(sh=L_SH, el=L_EL, wr=L_WR, hip=L_HIP, kn=L_KN, an=L_AN) if lefty else \
        dict(sh=R_SH, el=R_EL, wr=R_WR, hip=R_HIP, kn=R_KN, an=R_AN)

    # Which way is the golfer facing in the image? (+1 = ball is to the right)
    facing = 1.0 if nose[a, 0] >= hip[a, 0] else -1.0
    view_ratio = abs(P[a, L_SH, 0] - P[a, R_SH, 0]) / torso

    spine = {k: angle_from_vertical(sh[ph[k]] - hip[ph[k]]) for k in ("address", "top", "impact")}

    gaps = {}
    for frac in (0.25, 0.5, 0.75):
        level = hands[a, 1] + frac * (hands[t, 1] - hands[a, 1])
        xb = x_at_level(hands[a:t + 1], level)
        xd = x_at_level(hands[t:i + 1], level)
        gaps[f"{int(frac * 100)}%"] = None if xb is None or xd is None else round(float((xd - xb) * facing / torso), 3)

    back_s, down_s = (t - a) / fps, (i - t) / fps
    m = {
        "view_check": {
            "shoulder_width_ratio": round(float(view_ratio), 2),
            "looks_like": "down-the-line" if view_ratio < 0.45 else "face-on (metrics assume down-the-line!)",
            "facing": "right" if facing > 0 else "left",
        },
        "tempo": {
            "backswing_s": round(back_s, 3),
            "downswing_s": round(down_s, 3),
            "ratio": round(back_s / down_s, 2) if down_s > 0 else None,
        },
        "spine_tilt_deg": {k: round(v, 1) for k, v in spine.items()},
        "hip_toward_ball_at_impact": round(float((hip[i, 0] - hip[a, 0]) * facing / torso), 3),
        "head_move": {
            "top_down": round(float((nose[t, 1] - nose[a, 1]) / torso), 3),
            "impact_down": round(float((nose[i, 1] - nose[a, 1]) / torso), 3),
            "impact_toward_ball": round(float((nose[i, 0] - nose[a, 0]) * facing / torso), 3),
        },
        "hand_path_gap_down_vs_back": gaps,
        "hands_height_at_top": round(float((sh[t, 1] - hands[t, 1]) / torso), 3),
        "joints_3d_deg": {
            "lead_elbow_top": round(joint_angle(W[t, lead["sh"]], W[t, lead["el"]], W[t, lead["wr"]]), 1),
            "trail_elbow_top": round(joint_angle(W[t, trail["sh"]], W[t, trail["el"]], W[t, trail["wr"]]), 1),
            "trail_knee_address": round(joint_angle(W[a, trail["hip"]], W[a, trail["kn"]], W[a, trail["an"]]), 1),
            "trail_knee_top": round(joint_angle(W[t, trail["hip"]], W[t, trail["kn"]], W[t, trail["an"]]), 1),
            "lead_knee_impact": round(joint_angle(W[i, lead["hip"]], W[i, lead["kn"]], W[i, lead["an"]]), 1),
        },
        "rough_turn_deg": {
            "shoulders_at_top": round(turn_angle(W, a, t, L_SH, R_SH), 1),
            "hips_at_top": round(turn_angle(W, a, t, L_HIP, R_HIP), 1),
        },
    }
    return m, facing


def find_faults(m):
    """First-pass rules. Thresholds are starting guesses to tune on real swings."""
    faults = []

    def add(name, severity, evidence, why, fix):
        faults.append(dict(fault=name, severity=severity, evidence=evidence, what_it_means=why, common_fix=fix))

    gaps = m["hand_path_gap_down_vs_back"]
    upper = [g for k, g in gaps.items() if k in ("50%", "75%") and g is not None]
    if upper and max(upper) > 0.06:
        g = max(upper)
        add("Over the top", "high" if g > 0.15 else "medium",
            f"Coming down, your hands are {g:.2f} torso-lengths farther toward the ball than on the way back.",
            "The club starts down outside the backswing path, giving an out-to-in path (pulls and slices).",
            "Feel the trail elbow drop into your side first; pump drill; headcover just outside the ball.")
    if upper and min(upper) < -0.30:
        add("Possibly stuck / too far inside", "medium",
            f"Coming down, your hands are {abs(min(upper)):.2f} torso-lengths inside the backswing path.",
            "Some drop is good, but a lot can leave the club stuck behind you (blocks and hooks).",
            "Keep turning the chest through impact; check the clubface at the top.")

    spine_loss = m["spine_tilt_deg"]["address"] - m["spine_tilt_deg"]["impact"]
    hip_fwd = m["hip_toward_ball_at_impact"]
    if hip_fwd > 0.08 or spine_loss > 6:
        add("Early extension", "high" if hip_fwd > 0.15 or spine_loss > 10 else "medium",
            f"Hips moved {hip_fwd:.2f} torso-lengths toward the ball; spine tilt went from "
            f"{m['spine_tilt_deg']['address']}° to {m['spine_tilt_deg']['impact']}° at impact.",
            "You stand up and your hips move toward the ball, so the arms get jammed (blocks, flips, thin and fat shots).",
            "Chair/wall drill: keep your backside touching the wall through impact.")

    if m["spine_tilt_deg"]["address"] - m["spine_tilt_deg"]["top"] > 8:
        add("Losing posture in the backswing", "medium",
            f"Spine tilt went from {m['spine_tilt_deg']['address']}° to {m['spine_tilt_deg']['top']}° at the top.",
            "Standing up going back changes the swing plane and your low point.",
            "Feel your chest stay over the ball; turn around your spine instead of lifting.")

    hd = m["head_move"]
    if hd["impact_down"] > 0.10:
        add("Head dipping", "medium", f"Head dropped {hd['impact_down']:.2f} torso-lengths by impact.",
            "Dipping lowers the low point (fat shots) and often comes with a reaction to save it.",
            "Hit balls with your head staying level against a reference line in the video.")
    elif hd["impact_down"] < -0.10:
        add("Head rising", "medium", f"Head rose {abs(hd['impact_down']):.2f} torso-lengths by impact.",
            "Usually goes with early extension; leads to thin shots.",
            "Same as early extension; keep the chest down through the ball.")

    ratio = m["tempo"]["ratio"]
    if ratio is not None and ratio < 2.3:
        add("Quick backswing tempo", "low", f"Backswing:downswing ratio is {ratio}:1 (tour players are ~3:1).",
            "A rushed backswing often throws off transition and sequencing.",
            "Count '1-2-3' going back and '4' coming down.")
    elif ratio is not None and ratio > 4.0:
        add("Very slow backswing / slow transition", "low", f"Ratio is {ratio}:1 (tour ~3:1).",
            "Fine for some players, but it can kill rhythm and speed.", "Try a slightly quicker, continuous backswing.")

    j = m["joints_3d_deg"]
    if j["trail_knee_top"] - j["trail_knee_address"] > 15:
        add("Trail leg straightening", "low",
            f"Trail knee went from {j['trail_knee_address']}° to {j['trail_knee_top']}° at the top.",
            "Losing trail knee flex lets the hips over-rotate and can push you out of posture.",
            "Keep some flex in the trail knee to the top; feel pressure on the inside of the trail foot.")
    if j["lead_elbow_top"] < 145:
        add("Bent lead arm at the top", "low", f"Lead elbow is about {j['lead_elbow_top']}° at the top (3D estimate).",
            "A collapsing lead arm shortens the arc and makes the swing less consistent.",
            "Make a slightly shorter backswing with a straighter lead arm.")
    return faults


# ---------------------------------------------------------------- rendering
def draw_frame(frame, k, P, ph, facing, torso, lw):
    a, t, i, f = ph["address"], ph["top"], ph["impact"], ph["finish"]
    pts = P[k].astype(int)
    hands = ((P[:, L_WR] + P[:, R_WR]) / 2).astype(int)

    if k >= a:  # coach reference lines from address
        hip_a = ((P[a, L_HIP] + P[a, R_HIP]) / 2).astype(int)
        sh_a = ((P[a, L_SH] + P[a, R_SH]) / 2).astype(int)
        h = frame.shape[0]
        cv2.line(frame, (hip_a[0], 0), (hip_a[0], h), C_REF, max(1, lw // 2), cv2.LINE_AA)   # hip line
        cv2.line(frame, tuple(hip_a), tuple(sh_a), C_REF, max(1, lw // 2), cv2.LINE_AA)      # spine at address
        cv2.circle(frame, tuple(P[a, NOSE].astype(int)), int(0.28 * torso), C_REF, max(1, lw // 2), cv2.LINE_AA)

    for s, e, color in ((a, min(k, t), C_BACK), (t, min(k, i), C_DOWN), (i, min(k, f), C_THRU)):
        if k > s and e > s:
            cv2.polylines(frame, [hands[s:e + 1].reshape(-1, 1, 2)], False, color, lw, cv2.LINE_AA)

    for p, q in SKELETON:
        cv2.line(frame, tuple(pts[p]), tuple(pts[q]), C_BODY, lw, cv2.LINE_AA)
    for j in (0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28):
        cv2.circle(frame, tuple(pts[j]), lw + 2, C_JOINT, -1, cv2.LINE_AA)
    return frame


def put_banner(frame, text, sub=None):
    h, w = frame.shape[:2]
    scale = max(0.6, w / 900)
    th = max(1, int(scale * 2))
    cv2.rectangle(frame, (0, 0), (w, int(55 * scale) + (int(35 * scale) if sub else 0)), (0, 0, 0), -1)
    cv2.putText(frame, text, (int(12 * scale), int(40 * scale)), cv2.FONT_HERSHEY_SIMPLEX, scale * 1.2, C_TEXT, th, cv2.LINE_AA)
    if sub:
        cv2.putText(frame, sub, (int(12 * scale), int(80 * scale)), cv2.FONT_HERSHEY_SIMPLEX, scale * 0.7, C_TEXT, max(1, th // 2), cv2.LINE_AA)


def phase_name(k, ph):
    if k < ph["address"]:
        return "SETUP"
    if k < ph["top"]:
        return "BACKSWING"
    if k < ph["impact"]:
        return "DOWNSWING"
    if k < ph["finish"]:
        return "FOLLOW-THROUGH"
    return "FINISH"


class H264Writer:
    """Pipes frames into ffmpeg to get a small H.264 MP4 that browsers can play."""

    def __init__(self, path, fps, size):
        import subprocess
        import imageio_ffmpeg
        self.size = size
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}", "-r", f"{fps:.3f}", "-i", "-",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(path)]
        flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=flags)

    def write(self, frame):
        if (frame.shape[1], frame.shape[0]) != self.size:
            frame = cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA)
        self.proc.stdin.write(frame.tobytes())

    def release(self):
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            raise RuntimeError("ffmpeg failed to encode the annotated video")


def scaled_size(size, max_side):
    s = min(1.0, max_side / max(size))
    return (int(size[0] * s) // 2 * 2, int(size[1] * s) // 2 * 2)


def render(video_path, out_dir, P, ph, facing, torso, fps, size, m, max_side=960, labels=PHASE_LABEL):
    out_fps = min(30.0, fps)
    slow = fps / out_fps
    small = scaled_size(size, max_side)
    s = small[0] / size[0]
    P, torso, lw = P * s, torso * s, max(2, int(min(small) / 300))
    writer = H264Writer(out_dir / "annotated.mp4", out_fps, small)
    clean = H264Writer(out_dir / "clean.mp4", out_fps, small)
    key_at = {}
    for name in PHASES:
        key_at.setdefault(ph[name], []).append(name)
    stills = {}
    tempo = m["tempo"]
    sub_after = (f"Tempo {tempo['ratio']}:1  (back {tempo['backswing_s']}s / down {tempo['downswing_s']}s)"
                 if tempo["ratio"] else None)

    cap = cv2.VideoCapture(str(video_path))
    k = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok or k >= len(P):
                break
            frame = cv2.resize(frame, small, interpolation=cv2.INTER_AREA)
            hold = int(out_fps * 0.7) if k in key_at else 1      # hold key positions
            for _ in range(hold):
                clean.write(frame)
            draw_frame(frame, k, P, ph, facing, torso, lw)
            if k in key_at:
                for name in key_at[k]:
                    stills[name] = frame.copy()      # clean still (no banner) for comparisons
                put_banner(frame, " / ".join(dict.fromkeys(labels[n] for n in key_at[k])),
                           f"{slow:.0f}x slow-mo" if slow > 1.5 else None)
            elif labels is PHASE_LABEL:      # drills don't follow the usual backswing-downswing order
                put_banner(frame, phase_name(k, ph), sub_after if k >= ph["impact"] else None)
            for _ in range(hold):
                writer.write(frame)
            k += 1
    finally:
        cap.release()
        writer.release()
        clean.release()

    still_dir = out_dir / "stills"
    still_dir.mkdir(exist_ok=True)
    for name, im in stills.items():
        cv2.imwrite(str(still_dir / f"{name}.jpg"), cv2.resize(im, scaled_size(im.shape[1::-1], 720)),
                    [cv2.IMWRITE_JPEG_QUALITY, 85])
    thumb = stills.get("top") if stills.get("top") is not None else next(iter(stills.values()), None)
    if thumb is not None:
        cv2.imwrite(str(out_dir / "thumb.jpg"), cv2.resize(thumb, scaled_size(thumb.shape[1::-1], 320)),
                    [cv2.IMWRITE_JPEG_QUALITY, 80])

    # keyframe grid
    tiles = []
    for name in PHASES:
        im = stills.get(name)
        if im is None:
            continue
        th = 480
        tiles.append(cv2.resize(im, (int(im.shape[1] * th / im.shape[0]), th)))
    if tiles:
        while len(tiles) % 3:
            tiles.append(np.zeros_like(tiles[0]))
        rows = [np.hstack(tiles[r:r + 3]) for r in range(0, len(tiles), 3)]
        cv2.imwrite(str(out_dir / "keyframes.jpg"), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])


POSE_JOINTS = [0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 31, 32]   # order used by static/feel.js


def write_pose(out_dir, P, W, ph, facing, fps, size):
    """Body positions per frame (x and y are 0-1 across the image, z is depth in meters), for drawing in the app."""
    out_fps = min(30.0, fps)
    pts = np.nan_to_num(np.concatenate([P[:, POSE_JOINTS, :2] / np.array(size, dtype=float), W[:, POSE_JOINTS, 2:]], axis=2))
    (out_dir / "pose.json").write_text(json.dumps({
        "size": [int(size[0]), int(size[1])], "facing": int(facing), "phases": {k: int(v) for k, v in ph.items()},
        "out_fps": out_fps, "hold": int(out_fps * 0.7), "frames": pts.round(4).tolist()}, separators=(",", ":")))


# ---------------------------------------------------------------- report
def write_report(out_dir, video_path, fps, n, ph, m, faults, warnings, detected_pct):
    data = dict(video=str(video_path), fps=round(fps, 2), frames=n, pose_detected_pct=detected_pct,
                phases_frame={k: int(v) for k, v in ph.items()},
                phases_time_s={k: round(v / fps, 3) for k, v in ph.items()},
                metrics=m, faults=faults, warnings=warnings)
    (out_dir / "report.json").write_text(json.dumps(data, indent=2))

    L = [f"# Swing report: {Path(video_path).name}", ""]
    L += [f"- Video: {fps:.0f} fps, {n} frames, body found in {detected_pct}% of frames",
          f"- View: looks **{m['view_check']['looks_like']}**, golfer facing {m['view_check']['facing']}"]
    L += [f"- ⚠️ {w}" for w in warnings]
    L += ["", "## Swing positions", "", "| Position | Time (s) | Frame |", "|---|---|---|"]
    L += [f"| {PHASE_LABEL[p].title()} | {ph[p] / fps:.3f} | {ph[p]} |" for p in PHASES]
    t = m["tempo"]
    L += ["", "## Measurements", "",
          f"- **Tempo:** {t['ratio']}:1 (backswing {t['backswing_s']}s, downswing {t['downswing_s']}s). Tour average is about 3:1."
          if t["ratio"] else "- **Tempo:** not measurable from this video",
          f"- **Spine tilt** (from vertical): address {m['spine_tilt_deg']['address']}°, top {m['spine_tilt_deg']['top']}°, impact {m['spine_tilt_deg']['impact']}°",
          f"- **Hips toward ball at impact:** {m['hip_toward_ball_at_impact']} torso-lengths (positive = toward ball = early extension)",
          f"- **Head movement:** down {m['head_move']['impact_down']} / toward ball {m['head_move']['impact_toward_ball']} torso-lengths by impact",
          f"- **Hand path, down vs back** (positive = outside/over the top, negative = inside/dropping in): {m['hand_path_gap_down_vs_back']}",
          f"- **Joints at the top (3D estimate):** lead elbow {m['joints_3d_deg']['lead_elbow_top']}°, trail elbow {m['joints_3d_deg']['trail_elbow_top']}°, "
          f"trail knee {m['joints_3d_deg']['trail_knee_address']}° → {m['joints_3d_deg']['trail_knee_top']}°",
          f"- **Turn at the top (rough 3D guess):** shoulders {m['rough_turn_deg']['shoulders_at_top']}°, hips {m['rough_turn_deg']['hips_at_top']}°",
          "", "## What I see", ""]
    if not faults:
        L.append("No faults crossed the current thresholds.")
    for flt in faults:
        L += [f"### {flt['fault']} ({flt['severity']})", f"- **Evidence:** {flt['evidence']}",
              f"- **What it means:** {flt['what_it_means']}", f"- **Common fix:** {flt['common_fix']}", ""]
    L += ["", "---", "_Prototype: body tracking only (no club or ball yet). Thresholds are first guesses to be tuned on your swings._"]
    (out_dir / "report.md").write_text("\n".join(L), encoding="utf-8")
    return data


# ---------------------------------------------------------------- main
class AnalysisError(Exception):
    pass


def analyze_drill(video, out_dir, key, lefty=False, max_side=960):
    """Analyze one rep of a drill (see drills.py). Same outputs as a swing, plus the drill's checks in the report."""
    import drills
    video, out_dir = Path(video), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Analyzing {video.name} as {key}")
    fps, size, img, world, vis = extract_pose(video)
    detected = ~np.isnan(img[:, 0, 0]) if len(img) else np.array([])
    if detected.sum() < 10:
        raise AnalysisError("Could not find a person in the video.")
    detected_pct = round(100 * detected.mean(), 1)
    win = max(3, int(fps * 0.04) | 1)
    P, W = smooth(fill_nans(img), win), smooth(fill_nans(world), win)
    ph, first, pumps = drills.rep_phases(P, key)
    torso = float(np.median(np.linalg.norm((P[:, L_SH] + P[:, R_SH]) / 2 - (P[:, L_HIP] + P[:, R_HIP]) / 2, axis=1)))
    m, facing = measure(P, W, ph, torso, fps, lefty)
    m["tempo"] = dict(backswing_s=None, downswing_s=None, ratio=None)
    warnings = [] if detected_pct >= 80 else [f"Body only found in {detected_pct}% of frames: results may be unreliable."]
    if key == "chest":
        labels = {**PHASE_LABEL, "mid_downswing": "HALFWAY RETURNED", "impact": "BACK AT SETUP", "finish": "BACK AT SETUP"}
    else:
        labels = {**PHASE_LABEL, "impact": "IMPACT" if key == "pump" else "SQUARE AGAIN"}
    render(video, out_dir, P, ph, facing, torso, fps, size, m, max_side=max_side, labels=labels)
    write_pose(out_dir, P, W, ph, facing, fps, size)
    data = write_report(out_dir, video, fps, len(img), ph, m, [], warnings, detected_pct)
    data["drill"] = drills.check_rep(P, ph, first, pumps, torso, facing, m, key)
    (out_dir / "report.json").write_text(json.dumps(data, indent=2))
    return data


def analyze_video(video, out_dir, lefty=False, max_side=960):
    """Analyze one swing video. Writes outputs into out_dir and returns the report dict."""
    video, out_dir = Path(video), Path(out_dir)
    if not MODEL.exists():
        raise AnalysisError("The body-tracking model is missing. Run get_model.py once, then try again.")
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Analyzing {video.name}")
    fps, size, img, world, vis = extract_pose(video)
    n = len(img)
    detected = ~np.isnan(img[:, 0, 0]) if n else np.array([])
    detected_pct = round(100 * detected.mean(), 1) if n else 0
    if n == 0 or detected.sum() < 10:
        raise AnalysisError("Could not find a person in the video.")
    print(f"  {fps:.1f} fps, {n} frames, body found in {detected_pct}% of frames")

    win = max(3, int(fps * 0.04) | 1)
    P = smooth(fill_nans(img), win)
    W = smooth(fill_nans(world), win)

    ph, torso, warnings = detect_phases(P, fps)
    # iOS can export slo-mo as a 30 fps file with the slow motion baked in. A real downswing takes about
    # 0.25-0.35 s, so a much longer one means the frames are really 4x (120 fps) or 8x (240 fps) faster.
    down_s = (ph["impact"] - ph["top"]) / fps
    slowed = 1
    if fps < 100 and down_s > 0.55:
        slowed = 4 if down_s < 1.6 else 8
        fps *= slowed
        win = max(3, int(fps * 0.04) | 1)
        P, W = smooth(fill_nans(img), win), smooth(fill_nans(world), win)
        ph, torso, warnings = detect_phases(P, fps, slowed=True)
    if detected_pct < 80:
        warnings.append(f"Body only found in {detected_pct}% of frames: results may be unreliable.")
    m, facing = measure(P, W, ph, torso, fps, lefty)
    if slowed > 1:   # iOS slows only part of the clip, so backswing and downswing times can't be compared
        m["tempo"] = dict(backswing_s=None, downswing_s=None, ratio=None)
    if "face-on" in m["view_check"]["looks_like"]:
        warnings.append("This looks like a face-on video; most measurements assume a down-the-line view.")
    faults = find_faults(m) if detected_pct >= 50 else []
    if detected_pct < 50:
        warnings.append("Skipped fault detection: not enough of the swing was tracked.")

    if slowed > 1:
        warnings.append("The iPhone sent this slo-mo as a slowed-down copy. Every position is measured as normal; only tempo is missing.")
    elif fps < 100:
        warnings.append(f"Video is {fps:.0f} fps. 120 or 240 fps slo-mo gives much better detail near impact.")

    render(video, out_dir, P, ph, facing, torso, fps, size, m, max_side=max_side)
    write_pose(out_dir, P, W, ph, facing, fps, size)
    return write_report(out_dir, video, fps, n, ph, m, faults, warnings, detected_pct)


def main():
    ap = argparse.ArgumentParser(description="Analyze a down-the-line golf swing video.")
    ap.add_argument("video")
    ap.add_argument("--lefty", action="store_true", help="left-handed golfer")
    ap.add_argument("--out", default=None, help="output folder (default output/<video name>)")
    args = ap.parse_args()

    video = Path(args.video)
    out_dir = Path(args.out) if args.out else ROOT / "output" / video.stem
    try:
        data = analyze_video(video, out_dir, args.lefty)
    except AnalysisError as e:
        sys.exit(str(e))
    ph = data["phases_time_s"]
    print("\nPositions (s): " + ", ".join(f"{p} {ph[p]:.2f}" for p in PHASES))
    print(f"Tempo ratio: {data['metrics']['tempo']['ratio'] or 'not measurable'}")
    for flt in data["faults"]:
        print(f"  - {flt['fault']} ({flt['severity']}): {flt['evidence']}")
    for w in data["warnings"]:
        print(f"  ! {w}")
    print(f"\nDone. Results in {out_dir}")


if __name__ == "__main__":
    main()
