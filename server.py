"""Local SwingTrainer server: receives swing videos, analyzes them in the background, serves the library."""
import hashlib
import hmac
import os
import queue
import re
import secrets
import shutil
import socket
import subprocess
import threading
import traceback
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import imageio_ffmpeg
import segno
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import drills
import progress
import store

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".avi", ".mkv"}

# ---------------------------------------------------------------- background worker
_jobs: "queue.Queue[int]" = queue.Queue()
_finding = set()            # uploads being searched for swings right now
_star_lock = threading.Lock()
WORKERS = max(1, min(3, (os.cpu_count() or 2) // 4))   # swings analyzed at the same time


def _find_swings(w, src):
    """Cut a long video into one clip per swing and queue them. False = analyze the video as it is."""
    import clips
    wid = w["id"]
    _finding.add(wid)
    try:
        found = clips.split(src, store.INBOX, uuid.uuid4().hex, w["drill"])
        if not found:
            return False
        ids = store.split_upload(wid, found)
    finally:
        _finding.discard(wid)
    if store.config()["keep_originals"]:
        originals = store.DATA / "originals"
        originals.mkdir(exist_ok=True)
        shutil.move(str(src), originals / f"upload-{wid}{src.suffix.lower()}")
    else:
        src.unlink(missing_ok=True)
    for i in ids:
        _jobs.put(i)
    return True


def _star_best(upload_id):
    """Once every swing from a video is measured, star the best one."""
    with _star_lock:
        ws = store.upload_swings(upload_id)
        if any(w["status"] in ("queued", "processing") or w["auto_star"] for w in ws):
            return
        best = progress.best_of(ws)
        if best:
            store.auto_star(best["id"])


def _worker():
    from analyze import analyze_drill, analyze_video   # heavy import, load once in the worker thread
    while True:
        wid = _jobs.get()
        w = store.get_swing(wid, include_deleted=True)
        if not w or w["status"] not in ("queued", "processing"):
            continue
        store.set_status(wid, "processing")
        src = Path(w["inbox_file"] or "")
        try:
            if not src.exists():
                raise FileNotFoundError("The uploaded video file is missing.")
            if not w["upload_id"] and not w["report"] and _find_swings(w, src):
                continue
            lefty = store.config()["lefty"]
            report = (analyze_drill(src, Path(w["dir"]), w["drill"], lefty=lefty) if w["drill"]
                      else analyze_video(src, Path(w["dir"]), lefty=lefty))
            report["analyzer"] = progress.ANALYZER
            originals = store.DATA / "originals"
            if src.parent == originals:   # measured again from the kept original
                pass
            elif store.config()["keep_originals"]:
                originals.mkdir(exist_ok=True)
                shutil.move(str(src), originals / f"{wid}{src.suffix.lower()}")
            else:
                src.unlink(missing_ok=True)
            store.set_status(wid, "done", report=report, clear_inbox=True)
        except Exception as e:   # keep the worker alive whatever happens
            traceback.print_exc()
            store.set_status(wid, "error", error=str(e) or e.__class__.__name__)
        if w["upload_id"]:
            _star_best(w["upload_id"])


def _queue_again(wid, src):
    store.set_inbox_file(wid, src)
    store.set_status(wid, "queued")
    _jobs.put(wid)


def start_worker():
    store.init()
    store.purge_old()
    for w in store.pending_swings():   # resume anything interrupted by a restart
        store.set_status(w["id"], "queued")
        _jobs.put(w["id"])
    for w in store.all_done_swings():   # made by a version without the skeleton-free video: measure again if we can
        src = store.original_file(w["id"])
        if src and not (Path(w["dir"]) / "clean.mp4").exists():
            _queue_again(w["id"], src)
    for _ in range(WORKERS):
        threading.Thread(target=_worker, daemon=True, name="analysis-worker").start()


@asynccontextmanager
async def lifespan(app):
    start_worker()
    yield


app = FastAPI(title="SwingTrainer", lifespan=lifespan)


PHONE_COOKIE = "swingtrainer_phone"


def is_this_pc(request):
    return bool(request.client) and request.client.host in ("127.0.0.1", "::1")


def phone_token():
    """What a connected phone's cookie holds. Pictures and videos can't send the key as a header."""
    return hmac.new(store.phone_key().encode(), b"phone", hashlib.sha256).hexdigest()


def pc_only(request):
    """Things a connected phone can't do: see the key, change settings, or delete for good."""
    path, method = request.url.path, request.method
    return (path in ("/api/phone-link", "/docs", "/redoc", "/openapi.json") or (path == "/api/config" and method != "GET")
            or (path.startswith("/api/trash/") and method == "DELETE"))


def from_another_site(request):
    """A web page open in this PC's browser must not be able to use the app: refuse requests that another site sent,
    and names other than localhost that point at this PC."""
    if is_this_pc(request) and request.url.hostname not in ("127.0.0.1", "localhost", "::1"):
        return True
    origin = request.headers.get("origin")
    return request.method not in ("GET", "HEAD") and origin is not None and urlsplit(origin).netloc != request.headers.get("host")


@app.middleware("http")
async def limit_other_devices(request: Request, call_next):
    """This PC gets the whole app. Other devices get only the phone page until they connect with the key.

    Note: a proxy on this PC (e.g. Tailscale Serve) would look like this PC; revisit before adding one.
    """
    path = request.url.path
    if from_another_site(request):
        return JSONResponse({"detail": "Not allowed from another website."}, status_code=403)
    if is_this_pc(request) or path == "/phone":
        return await call_next(request)
    key, cookie = request.headers.get("x-phone-key", ""), request.cookies.get(PHONE_COOKIE, "")
    if (secrets.compare_digest(key.encode(), store.phone_key().encode())
            or secrets.compare_digest(cookie.encode(), phone_token().encode())) and not pc_only(request):
        return await call_next(request)
    if path == "/":
        return RedirectResponse("/phone")
    return JSONResponse({"detail": "Not allowed. Scan the QR code in SwingTrainer again."}, status_code=403)


# ---------------------------------------------------------------- helpers
def probe_video(path: Path, fallback_ms: int | None):
    """(recording time, fps). Time comes from the video's metadata, else the file time from the client."""
    fps = None
    try:
        flags = 0x08000000 if hasattr(subprocess, "STARTUPINFO") else 0
        out = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                             capture_output=True, text=True, timeout=20, creationflags=flags,
                             encoding="utf-8", errors="replace").stderr
        rate = re.search(r"Video:.*?([\d.]+) fps", out)
        fps = float(rate.group(1)) if rate else None
        for pat in (r"com\.apple\.quicktime\.creationdate\s*:\s*(\S+)", r"creation_time\s*:\s*(\S+)"):
            mm = re.search(pat, out)
            if mm:
                s = mm.group(1)
                s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)     # -0500 -> -05:00
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                if dt.year > 2000:
                    return dt.astimezone().replace(tzinfo=None, microsecond=0), fps
    except Exception:
        pass
    if fallback_ms:
        return datetime.fromtimestamp(fallback_ms / 1000).replace(microsecond=0), fps
    return store.now(), fps


def video_sync(rep):
    """When each swing position appears in annotated.mp4, whose key frames are held (see analyze.render)."""
    frames = rep.get("phases_frame")
    if not frames:
        return None
    out_fps = min(30.0, rep["fps"])
    extra = int(out_fps * 0.7) - 1      # repeated frames added at each key position
    keys = sorted(set(frames.values()))
    start = {k: k + i * extra for i, k in enumerate(keys)}
    return {"duration": (rep["frames"] + len(keys) * extra) / out_fps,
            "positions": {p: [start[k] / out_fps, (start[k] + extra) / out_fps] for p, k in frames.items()}}


OLD_SLOWMO_TEXT = "converted to a slowed-down"
SLOWMO_TEXT = ("The iPhone sent this slo-mo as a slowed-down copy. Every position is measured as normal; "
               "only tempo is missing.")


def warnings_of(rep):
    return [SLOWMO_TEXT if OLD_SLOWMO_TEXT in x else x for x in rep.get("warnings", [])]


def media_url(w, name):
    """Link to a swing's file. The version changes when it is measured again, so old copies are never shown."""
    f = Path(w["dir"]) / name
    return f"/media/{w['id']}/{name}?v={f.stat().st_mtime_ns // 10**6}" if f.exists() else None


def swing_out(w):
    if w is None:
        return None
    rep = w.get("report") or {}
    d = Path(w["dir"])
    return {
        **{k: w[k] for k in ("id", "session_id", "recorded_at", "source_name", "kind", "club", "note",
                             "favorite", "clicked", "title", "name", "status", "error", "upload_id", "auto_star", "drill")},
        "drill_name": drills.DRILLS[w["drill"]]["name"] if w["drill"] in drills.DRILLS else None,
        "drill_result": rep.get("drill"),
        **progress.swing_summary(w),
        "finding": w["id"] in _finding,
        "fps": rep.get("fps"),
        "warnings": warnings_of(rep),
        "faults_detail": progress.fault_details(w),
        "tempo_known": bool(rep) and progress.tempo_known(rep),
        "outdated": bool(rep) and progress.outdated(rep),
        "has_original": store.original_file(w["id"]) is not None,
        "metrics": rep.get("metrics"),
        "phases_time_s": rep.get("phases_time_s"),
        "sync": video_sync(rep),
        "pose": media_url(w, "pose.json"),
        "video": media_url(w, "annotated.mp4"),
        "clean": media_url(w, "clean.mp4"),
        "thumb": media_url(w, "thumb.jpg"),
        "stills": {p.stem: media_url(w, f"stills/{p.name}") for p in sorted((d / "stills").glob("*.jpg"))}
        if (d / "stills").exists() else {},
    }


def active_out():
    """The session that new videos join unless a new one is started."""
    s = store.active_session()
    if not s:
        return None
    minutes = int((store.now() - datetime.fromisoformat(s["active_at"])).total_seconds() // 60)
    return {"id": s["id"], "name": s["name"], "n": len(store.session_swings(s["id"])), "minutes_ago": max(0, minutes)}


# ---------------------------------------------------------------- API
@app.get("/api/status")
def status(request: Request):
    return {"ok": True, "queue": _jobs.qsize(), "remote": not is_this_pc(request), "finding": len(_finding),
            "pending": [w["id"] for w in store.pending_swings()], "active": active_out(),
            "storage_mb": round(store.storage_bytes() / 1e6, 1), "config": store.config()}


@app.post("/api/upload")
async def upload(file: UploadFile = File(...), session_id: int | None = Form(None),
                 kind: str = Form("swing"), club: str = Form(""), drill: str = Form(""),
                 last_modified: int | None = Form(None)):
    if drill and drill not in drills.DRILLS:
        raise HTTPException(400, "Unknown drill.")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in VIDEO_EXT:
        raise HTTPException(400, f"Not a video file: {file.filename}")
    dest = store.INBOX / f"{uuid.uuid4().hex}{ext}"
    with dest.open("wb") as f:
        while chunk := await file.read(1 << 20):
            f.write(chunk)
    t, source_fps = await run_in_threadpool(probe_video, dest, last_modified)
    sid = session_id if session_id and store.get_session(session_id) else store.session_for_upload()
    wid = store.add_swing(sid, t, file.filename, dest, kind="drill" if drill or kind == "drill" else "swing",
                          club=club, drill=drill or None)
    _jobs.put(wid)
    return {**swing_out(store.get_swing(wid)), "source_fps": source_fps,
            "session": {"id": sid, "name": store.get_session(sid)["name"]}}


@app.get("/api/drills")
def drill_list():
    return drills.listing()


# ---------------------------------------------------------------- phone
def lan_ip():
    """This PC's address on the home network (a UDP connect picks the route; nothing is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return None


def tailscale_ip():
    """This PC's Tailscale address, which a phone signed in to the same Tailscale account can reach from anywhere."""
    exe = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    if not Path(exe).exists():
        return None
    try:
        out = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=5,
                             creationflags=0x08000000 if os.name == "nt" else 0)
        ip = out.stdout.strip().splitlines()[0] if out.returncode == 0 and out.stdout.strip() else None
        return ip if ip and ip.startswith("100.") else None
    except (OSError, subprocess.SubprocessError):
        return None


@app.get("/phone")
def phone_page():
    return FileResponse(STATIC / "phone.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/phone-link")   # this PC only: contains the key
def phone_link(request: Request):
    away = tailscale_ip()
    ip = away or lan_ip()
    if not ip:
        raise HTTPException(503, "This PC is not connected to a network.")
    base = f"http://{ip}:{request.url.port or 80}/phone"
    # The key sits after '#', so browsers never put it in a request line or log.
    qr = segno.make(f"{base}#{store.phone_key()}", error="m")
    return {"address": base, "away": away, "qr": qr.svg_inline(scale=6, border=3, dark="#000", light="#fff")}


@app.get("/api/phone/check")
def phone_check(response: Response):
    """Connects a phone: from here on its cookie lets it open the rest of the app."""
    response.set_cookie(PHONE_COOKIE, phone_token(), max_age=365 * 86400, httponly=True, samesite="lax")
    return {"ok": True, "active": active_out()}


@app.get("/api/uploads/{wid}")
def upload_result(wid: int):
    """How a video you sent is doing: what was found in it, and the verdict once everything is measured."""
    w = store.get_swing(wid)
    if not w:
        raise HTTPException(404)
    ws = store.upload_swings(w["upload_id"]) if w["upload_id"] else [w]
    done = [x for x in ws if x["status"] == "done"]
    return {"finding": wid in _finding, "finished": all(x["status"] in ("done", "error") for x in ws),
            "split": bool(w["upload_id"]), "session_id": w["session_id"], "n": len(ws), "n_done": len(done),
            "error": next((x["error"] for x in ws if x["status"] == "error"), None),
            "warnings": sorted({t for x in done for t in warnings_of(x["report"] or {})}),
            "best": progress.best_of(ws), "focus": progress.focus(done), "drill": progress.drill_review(ws),
            "swings": [{"id": x["id"], "name": x["name"], "status": x["status"], "pose": media_url(x, "pose.json"), "thumb": media_url(x, "thumb.jpg"),
                        "auto_star": x["auto_star"], **progress.swing_summary(x)} for x in ws]}


@app.get("/api/sessions")
def sessions():
    out = []
    for s in store.list_sessions():
        swings = store.session_swings(s["id"])
        st = progress.session_stats(swings)
        out.append({**s, "score": st["score"], "top_fault": (progress.focus(swings) or {}).get("fault"),
                    "n_clicked": sum(1 for w in swings if w["clicked"]), "n_starred": sum(1 for w in swings if w["favorite"]),
                    "thumbs": [media_url(w, "thumb.jpg") for w in swings if w["status"] == "done"][:8]})
    return out


class SessionIn(BaseModel):
    title: str | None = None
    notes: str | None = None
    favorite: int | None = None
    clicked: int | None = None


@app.post("/api/sessions")
def create_session():
    return store.get_session(store.start_session())


@app.get("/api/compare-sessions")
def compare_sessions(a: int, b: int):
    """Averages and faults of any two sessions, plus a warning when they can't be compared fairly."""
    out, swings = [], []
    for sid in (a, b):
        s = store.get_session(sid)
        if not s:
            raise HTTPException(404, "That session no longer exists.")
        ws = store.session_swings(sid)
        best = progress.session_stats(ws)["best_swing_id"]
        swings.append(ws)
        out.append({**s, "stats": progress.session_stats(ws), "focus": progress.focus(ws),
                    "best": next((swing_out(w) for w in ws if w["id"] == best), None)})
    problem = progress.compare_problem(swings[1], swings[0], out[0]["name"])
    return {"a": out[0], "b": out[1], "problem": problem and problem.replace("This session", out[1]["name"])}


@app.get("/api/sessions/{sid}")
def session_detail(sid: int):
    s = store.get_session(sid)
    if not s:
        raise HTTPException(404)
    rc = progress.recap(sid)
    swings = store.session_swings(sid)
    day = [{"id": x["id"], "name": x["name"], "n_swings": x["n_swings"]}
           for x in reversed(store.list_sessions()) if x["started_at"][:10] == s["started_at"][:10]]
    return {**s, "swings": [swing_out(w) for w in swings], "recap": rc["lines"], "problem": rc["problem"],
            "focus": progress.focus(swings), "best": progress.best_of(swings), "uploads": progress.uploads_of(swings),
            "day_sessions": day,
            "stats": rc["stats"], "prev_stats": rc["prev_stats"], "prev_session": rc["prev_session"]}


@app.patch("/api/sessions/{sid}")
def patch_session(sid: int, body: SessionIn):
    store.update_session(sid, **body.model_dump(exclude_none=True))
    return store.get_session(sid)


@app.delete("/api/sessions/{sid}")
def remove_session(sid: int):
    store.set_deleted("sessions", sid, True)
    return {"ok": True}


@app.get("/api/swings")
def swings_index():
    """Every analyzed swing, oldest session first."""
    order = {s["id"]: (i, s["name"]) for i, s in enumerate(reversed(store.list_sessions()))}
    return [{**{k: w[k] for k in ("id", "session_id", "recorded_at", "kind", "club", "note", "favorite", "clicked", "name",
                                  "status", "auto_star", "drill")},
             "session_name": order[w["session_id"]][1], "thumb": media_url(w, "thumb.jpg"), **progress.swing_summary(w)}
            for w in sorted(store.all_done_swings(), key=lambda w: (order[w["session_id"]][0], w["n"]))]


class MoveIn(BaseModel):
    ids: list[int]
    session_id: int | None = None   # None = a new session


@app.post("/api/swings/move")
def move_swings(body: MoveIn):
    if body.session_id is not None and not store.get_session(body.session_id):
        raise HTTPException(404, "That session no longer exists.")
    sid = store.move_swings(body.ids, body.session_id)
    if sid is None:
        raise HTTPException(400, "No swings to move.")
    return store.get_session(sid)


@app.get("/api/trash")
def trash():
    sessions, swings = store.trash()
    return {"days": store.TRASH_DAYS, "sessions": sessions,
            "swings": [{**swing_out(w), "deleted_at": w["deleted_at"]} for w in swings]}


def _known_table(table):
    if table not in store.TABLES:
        raise HTTPException(404)


@app.post("/api/trash/{table}/{item_id}/restore")
def restore(table: str, item_id: int):
    _known_table(table)
    store.set_deleted(table, item_id, False)
    return {"ok": True}


@app.delete("/api/trash/{table}/{item_id}")
def purge(table: str, item_id: int):
    _known_table(table)
    store.purge(table, item_id)
    return {"ok": True}


@app.get("/api/swings/{wid}")
def swing_detail(wid: int):
    w = store.get_swing(wid)
    if not w:
        raise HTTPException(404)
    return swing_out(w)


class SwingIn(BaseModel):
    kind: str | None = None
    club: str | None = None
    note: str | None = None
    title: str | None = None
    favorite: int | None = None
    clicked: int | None = None


@app.patch("/api/swings/{wid}")
def patch_swing(wid: int, body: SwingIn):
    store.update_swing(wid, **body.model_dump(exclude_none=True))
    return swing_out(store.get_swing(wid))


@app.delete("/api/swings/{wid}")
def remove_swing(wid: int):
    store.set_deleted("swings", wid, True)
    return {"ok": True}


@app.post("/api/swings/{wid}/retry")
def retry_swing(wid: int):
    w = store.get_swing(wid)
    if not w or not w["inbox_file"] or not Path(w["inbox_file"]).exists():
        raise HTTPException(400, "The original video is no longer available.")
    store.set_status(wid, "queued")
    _jobs.put(wid)
    return swing_out(store.get_swing(wid))


@app.post("/api/swings/{wid}/reanalyze")
def reanalyze(wid: int):
    """Measure a swing again from its kept original video."""
    w, src = store.get_swing(wid), store.original_file(wid)
    if not w or not src:
        raise HTTPException(400, "The original video wasn't kept for this swing.")
    if w["status"] in ("queued", "processing"):
        raise HTTPException(409, "This swing is already being analyzed.")
    _queue_again(wid, src)
    return {"ok": True}


@app.get("/api/progress")
def progress_api():
    return {"metrics": progress.metric_defs(), "sessions": progress.trends()}


class ConfigIn(BaseModel):
    keep_originals: bool | None = None
    lefty: bool | None = None


@app.patch("/api/config")
def patch_config(body: ConfigIn):
    store.save_config(body.model_dump(exclude_none=True))
    return store.config()


@app.get("/media/{wid}/{path:path}")
def media(wid: int, path: str):
    base = (store.SWINGS / str(wid)).resolve()
    f = (base / path).resolve()
    if base not in f.parents or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-cache"})   # recheck: files change when measured again


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
