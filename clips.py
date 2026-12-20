"""Find every swing in a long video and cut each one into its own clip.

A quick pass follows the hands at about 15 pictures a second. A swing is a short dip: the hands drop from
shoulder height to the ball and come straight back up. Standing over the ball also has the hands low, but for
much longer, and lowering the club after the finish isn't followed by a quick rise.
"""
import os
import subprocess
from pathlib import Path

import cv2
import imageio_ffmpeg
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

import drills
from analyze import L_HIP, L_SH, L_WR, MODEL, R_HIP, R_SH, R_WR, fill_nans, standing

SCAN_FPS = 15
MID, DEEP, HIGH = 0.45, 0.30, 0.70     # hand height above the hips, in torso-lengths
BEFORE, AFTER = 2.6, 1.6               # real seconds kept around impact


def scan(video):
    """(times of the sampled frames, body points at each or None, fps, number of frames)"""
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    long_slow = fps < 50 and cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps > 100   # slowed down, so half as often is plenty
    step = max(1, round(fps / (SCAN_FPS / 2 if long_slow else SCAN_FPS)))
    options = vision.PoseLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(MODEL)),
                                           running_mode=vision.RunningMode.VIDEO, num_poses=1)
    idx, pts, i = [], [], 0
    with vision.PoseLandmarker.create_from_options(options) as lm:
        while cap.grab():
            if i % step == 0:
                ok, frame = cap.retrieve()
                if not ok:
                    break
                s = 640 / max(frame.shape[:2])
                frame = cv2.cvtColor(cv2.resize(frame, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
                res = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(frame)),
                                          int(i * 1000 / fps))
                h, w = frame.shape[:2]
                pts.append([[p.x * w, p.y * h] for p in res.pose_landmarks[0]] if res.pose_landmarks
                           else np.full((33, 2), np.nan))
                idx.append(i)
            i += 1
    cap.release()
    P = np.array(pts, float)
    if len(P) < 5 or np.isnan(P[:, 0, 0]).mean() > 0.7:
        return np.array(idx) / fps, None, fps, i
    return np.array(idx) / fps, fill_nans(P), fps, i


def hand_height(P):
    """(height of the hands above the hips in torso-lengths, whether the whole body is seen standing) per frame"""
    hip, sh, hands = [(P[:, a] + P[:, b]) / 2 for a, b in ((L_HIP, R_HIP), (L_SH, R_SH), (L_WR, R_WR))]
    torso = np.median(np.linalg.norm(sh - hip, axis=1))
    return (hip[:, 1] - hands[:, 1]) / torso, standing(P, torso)


def find_swings(t, H, ok, fps):
    """[(start, end)] in file seconds for each swing. H, ok: see hand_height."""
    longest = 0.8 if fps >= 50 else 2.6    # a 30 fps file may be slo-mo that the iPhone slowed 4x or 8x
    found, k, n, high_at = [], 1, len(H), None

    def crossing(a):
        return t[a] + (t[a + 1] - t[a]) * (MID - H[a]) / (H[a + 1] - H[a])

    while k < n:
        if H[k] > HIGH and ok[k]:
            high_at = t[k]
        if high_at is None or not H[k] < MID <= H[k - 1]:
            k += 1
            continue
        e = k                       # the dip lasts until the hands are really back up, so jitter can't split it
        while e < n and H[e] <= HIGH:
            e += 1
        if e == n:
            break
        last_low = k + int(np.flatnonzero(H[k:e] < MID)[-1])
        down, up = crossing(k - 1), crossing(last_low)
        width, centre = up - down, (down + up) / 2
        if width <= longest and ok[k:e].mean() > 0.7 and H[k:e].min() < DEEP and down - high_at <= max(0.8, 3 * width):
            slow = 1 if fps >= 50 or width < 0.45 else 4 if width < 1.5 else 8
            if not found or centre - found[-1][0] > 2 * slow:    # nobody swings twice within two seconds
                found.append((centre, slow))
        high_at, k = None, e
    spans = [(c - BEFORE * s, c + AFTER * s) for c, s in found]
    for a in range(len(spans) - 1):          # never reach into a neighbouring swing
        (c0, _), (c1, _) = found[a], found[a + 1]
        if spans[a][1] > spans[a + 1][0]:
            edge = c0 + 0.4 * (c1 - c0)
            spans[a], spans[a + 1] = (spans[a][0], min(spans[a][1], edge)), (max(spans[a + 1][0], edge), spans[a + 1][1])
    return [(float(max(0, a)), float(min(b, t[-1] + 0.2))) for a, b in spans]


def cut(video, start, end, dest):
    """Re-encode one swing at full size and speed, so the cut lands exactly where asked."""
    flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", str(video),
                        "-t", f"{end - start:.3f}", "-map", "0:v:0", "-an", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "17", "-pix_fmt", "yuv420p", str(dest)], capture_output=True, text=True, creationflags=flags)
    if r.returncode or not Path(dest).exists():
        raise RuntimeError("Could not cut a swing out of the video: " + r.stderr.strip()[-200:])


def split(video, out_dir, stem, drill=None):
    """Cut a video into one clip per swing. Returns [(clip, seconds into the video)].

    An empty list means: analyze the video as it is (one swing that is already trimmed, or no clear swing).
    With a drill, reps of that drill are found instead.
    """
    t, P, fps, n = scan(video)
    if P is None:
        return []
    spans = drills.rep_spans(P, t, drill) if drill else find_swings(t, *hand_height(P), fps)
    print(f"  found {len(spans)} {'rep' if drill else 'swing'}(s) in {n / fps:.0f} s of video")
    if not spans or (len(spans) == 1 and n / fps < 1.6 * (spans[0][1] - spans[0][0])):
        return []
    out = []
    for k, (a, b) in enumerate(spans, 1):
        dest = Path(out_dir) / f"{stem}_{k}.mp4"
        cut(video, a, b, dest)
        out.append((dest, a))
    return out
