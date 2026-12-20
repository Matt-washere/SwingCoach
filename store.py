"""Swing library: SQLite database + per-swing output folders under data/."""
import json
import os
import secrets
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("SWINGTRAINER_DATA", ROOT / "data"))   # override for testing
SWINGS = DATA / "swings"
INBOX = DATA / "inbox"
DB = DATA / "swingtrainer.db"
CONFIG = DATA / "config.json"

SESSION_GAP = timedelta(minutes=90)   # videos sent after a longer pause than this start a new session
TRASH_DAYS = 30                       # deleted items can be restored for this long
DEFAULT_CONFIG = {"keep_originals": False, "lefty": False}


NEW_COLUMNS = {
    # active_at: when a video was last sent to the session; number: the N in "Session N", never reused
    "sessions": {"number": "INTEGER", "favorite": "INTEGER DEFAULT 0", "clicked": "INTEGER DEFAULT 0",
                 "active_at": "TEXT", "deleted_at": "TEXT"},
    "swings": {"title": "TEXT DEFAULT ''", "clicked": "INTEGER DEFAULT 0", "added_at": "TEXT", "deleted_at": "TEXT",
               # upload_id: shared by swings cut from the same video; auto_star: picked by the app as that video's best
               "upload_id": "INTEGER", "auto_star": "INTEGER DEFAULT 0",
               "drill": "TEXT"},   # which drill a rep is of (a key of drills.DRILLS)
}


def _next_number(c):
    return c.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM sessions").fetchone()[0]


def _conn():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


def init():
    for d in (DATA, SWINGS, INBOX):
        d.mkdir(parents=True, exist_ok=True)
    with _conn() as c:
        c.execute("PRAGMA journal_mode = WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY,
            started_at TEXT NOT NULL,
            title TEXT,
            notes TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS swings (
            id INTEGER PRIMARY KEY,
            session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            recorded_at TEXT NOT NULL,
            source_name TEXT,
            kind TEXT DEFAULT 'swing',
            club TEXT DEFAULT '',
            note TEXT DEFAULT '',
            favorite INTEGER DEFAULT 0,
            status TEXT DEFAULT 'queued',
            error TEXT,
            inbox_file TEXT,
            report TEXT
        );
        CREATE INDEX IF NOT EXISTS swings_session ON swings(session_id, recorded_at);
        """)
        for table, cols in NEW_COLUMNS.items():   # upgrade libraries made by older versions
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for name, kind in cols.items():
                if name not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        for r in c.execute("SELECT id FROM sessions WHERE number IS NULL ORDER BY id").fetchall():
            c.execute("UPDATE sessions SET number=? WHERE id=?", (_next_number(c), r["id"]))


def config():
    if CONFIG.exists():
        return {**DEFAULT_CONFIG, **json.loads(CONFIG.read_text())}
    return dict(DEFAULT_CONFIG)


def save_config(cfg):
    CONFIG.write_text(json.dumps({**config(), **cfg}, indent=2))


def phone_key():
    """Secret the phone must send; it travels inside the QR code."""
    f = DATA / "phone_key.txt"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(18))
    return f.read_text().strip()


def now():
    return datetime.now().replace(microsecond=0)


def iso(dt):
    return dt.replace(microsecond=0).isoformat()


# ---------------------------------------------------------------- sessions
def _session(r):
    if r is None:
        return None
    d = dict(r)
    d["name"] = d["title"] or f"Session {d['number']}"
    return d


def new_session(title=None, started_at=None):
    started = started_at or now()
    with _conn() as c:
        cur = c.execute("INSERT INTO sessions (started_at, title, number, active_at) VALUES (?, ?, ?, ?)",
                        (iso(started), title, _next_number(c), iso(now())))
        return cur.lastrowid


def start_session():
    """A fresh session that the next videos go to. Reuses one that was started but never used."""
    with _conn() as c:
        r = c.execute("""SELECT id FROM sessions s WHERE deleted_at IS NULL AND COALESCE(title,'')='' AND COALESCE(notes,'')=''
                         AND NOT EXISTS (SELECT 1 FROM swings w WHERE w.session_id=s.id) ORDER BY id DESC""").fetchone()
        if r:
            c.execute("UPDATE sessions SET started_at=?, active_at=? WHERE id=?", (iso(now()), iso(now()), r["id"]))
            return r["id"]
    return new_session()


def active_session():
    """The session videos are being sent to right now, or None after a long enough pause."""
    with _conn() as c:
        return _session(c.execute("""SELECT * FROM sessions WHERE deleted_at IS NULL AND active_at >= ?
                                     ORDER BY active_at DESC, id DESC LIMIT 1""", (iso(now() - SESSION_GAP),)).fetchone())


def session_for_upload():
    s = active_session()
    return s["id"] if s else start_session()


def list_sessions():
    """Newest first."""
    with _conn() as c:
        rows = c.execute("""
            SELECT s.*, COUNT(w.id) n_swings, SUM(w.status='done') n_done
            FROM sessions s LEFT JOIN swings w ON w.session_id = s.id AND w.deleted_at IS NULL
            WHERE s.deleted_at IS NULL
            GROUP BY s.id ORDER BY s.started_at DESC, s.id DESC""").fetchall()
        return [_session(r) for r in rows]


def get_session(sid):
    with _conn() as c:
        return _session(c.execute("SELECT * FROM sessions WHERE id=? AND deleted_at IS NULL", (sid,)).fetchone())


def update_session(sid, **fields):
    allowed = {k: v for k, v in fields.items() if k in ("title", "notes", "favorite", "clicked")}
    if allowed:
        with _conn() as c:
            c.execute(f"UPDATE sessions SET {', '.join(f'{k}=?' for k in allowed)} WHERE id=?",
                      (*allowed.values(), sid))


def previous_session(sid):
    """The last session before this one that has analyzed swings."""
    s = get_session(sid)
    with _conn() as c:
        return _session(c.execute("""
            SELECT * FROM sessions s WHERE deleted_at IS NULL AND (started_at, id) < (?, ?)
            AND EXISTS (SELECT 1 FROM swings w WHERE w.session_id=s.id AND w.status='done' AND w.deleted_at IS NULL)
            ORDER BY started_at DESC, id DESC LIMIT 1""", (s["started_at"], sid)).fetchone())


# ---------------------------------------------------------------- swings
def _row(r):
    if r is None:
        return None
    d = dict(r)
    d["report"] = json.loads(d["report"]) if d.get("report") else None
    d["dir"] = str(SWINGS / str(d["id"]))
    d["name"] = d["title"] or f"Swing {d['n']}"
    return d


# n is the swing's place in its session ("Swing 3"); deleted swings keep theirs so names don't shift.
_SWINGS = """(SELECT w.*, ROW_NUMBER() OVER (PARTITION BY w.session_id ORDER BY w.recorded_at, w.id) n,
                     s.deleted_at session_deleted_at FROM swings w JOIN sessions s ON s.id = w.session_id)"""
_LIVE = "deleted_at IS NULL AND session_deleted_at IS NULL"


def _day_start(added, recorded):
    """When a session began: when its videos were sent, or when filmed if that was an earlier day."""
    return recorded if recorded[:10] < added[:10] else added


def add_swing(session_id, recorded_at, source_name, inbox_file, kind="swing", club="", drill=None):
    t, added = iso(recorded_at), iso(now())
    with _conn() as c:
        if not c.execute("SELECT 1 FROM swings WHERE session_id=?", (session_id,)).fetchone():
            c.execute("UPDATE sessions SET started_at=? WHERE id=?", (_day_start(added, t), session_id))
        c.execute("UPDATE sessions SET active_at=? WHERE id=?", (added, session_id))
        cur = c.execute("""INSERT INTO swings (session_id, recorded_at, added_at, source_name, inbox_file, kind, club, drill)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (session_id, t, added, source_name, str(inbox_file), kind, club, drill))
        return cur.lastrowid


def get_swing(wid, include_deleted=False):
    with _conn() as c:
        return _row(c.execute(f"SELECT * FROM {_SWINGS} WHERE id=?" + ("" if include_deleted else f" AND {_LIVE}"),
                              (wid,)).fetchone())


def session_swings(sid):
    with _conn() as c:
        return [_row(r) for r in c.execute(
            f"SELECT * FROM {_SWINGS} WHERE session_id=? AND deleted_at IS NULL ORDER BY recorded_at, id", (sid,))]


def all_done_swings():
    with _conn() as c:
        return [_row(r) for r in c.execute(
            f"SELECT * FROM {_SWINGS} WHERE status='done' AND {_LIVE} ORDER BY recorded_at, id")]


def pending_swings():
    with _conn() as c:
        return [_row(r) for r in c.execute(
            f"SELECT * FROM {_SWINGS} WHERE status IN ('queued','processing') AND {_LIVE} ORDER BY id")]


def move_swings(ids, session_id=None):
    """Move swings to another session (None = a new one). Returns the session id."""
    moving = [w for w in map(get_swing, ids) if w]
    if not moving:
        return None
    if session_id is None:
        session_id = new_session(started_at=datetime.fromisoformat(
            min(_day_start(w["added_at"] or w["recorded_at"], w["recorded_at"]) for w in moving)))
    with _conn() as c:
        c.executemany("UPDATE swings SET session_id=? WHERE id=?", [(session_id, w["id"]) for w in moving])
    return session_id


def set_inbox_file(wid, path):
    with _conn() as c:
        c.execute("UPDATE swings SET inbox_file=? WHERE id=?", (str(path), wid))


def set_status(wid, status, error=None, report=None, clear_inbox=False):
    with _conn() as c:
        c.execute("UPDATE swings SET status=?, error=?, report=COALESCE(?, report)"
                  + (", inbox_file=NULL" if clear_inbox else "") + " WHERE id=?",
                  (status, error, json.dumps(report) if report is not None else None, wid))


def update_swing(wid, **fields):
    allowed = {k: v for k, v in fields.items() if k in ("kind", "club", "note", "favorite", "clicked", "title")}
    if allowed:
        with _conn() as c:
            c.execute(f"UPDATE swings SET {', '.join(f'{k}=?' for k in allowed)} WHERE id=?",
                      (*allowed.values(), wid))


def split_upload(wid, clips):
    """Turn one uploaded video into a swing per clip. clips: [(file, seconds into the video)]. Returns the swing ids."""
    w = get_swing(wid, include_deleted=True)
    t0, ids = datetime.fromisoformat(w["recorded_at"]), []
    with _conn() as c:
        for k, (path, seconds) in enumerate(clips):
            t = iso(t0 + timedelta(seconds=int(seconds)))
            if k == 0:
                c.execute("UPDATE swings SET upload_id=?, inbox_file=?, recorded_at=?, status='queued' WHERE id=?", (wid, str(path), t, wid))
                ids.append(wid)
            else:
                ids.append(c.execute("""INSERT INTO swings (session_id, recorded_at, added_at, source_name, inbox_file, kind, club, drill, upload_id, deleted_at)
                                        SELECT session_id, ?, added_at, source_name, ?, kind, club, drill, ?, deleted_at FROM swings WHERE id=?""",
                                     (t, str(path), wid, wid)).lastrowid)
    return ids


def upload_swings(upload_id):
    with _conn() as c:
        return [_row(r) for r in c.execute(
            f"SELECT * FROM {_SWINGS} WHERE upload_id=? AND {_LIVE} ORDER BY recorded_at, id", (upload_id,))]


def auto_star(wid):
    """Star a video's best swing. Done once per video, so taking the star off again sticks."""
    with _conn() as c:
        c.execute("UPDATE swings SET favorite=1, auto_star=1 WHERE id=?", (wid,))


def upload_file(upload_id):
    """The full video that swings were cut from, if originals are kept."""
    return next(iter((DATA / "originals").glob(f"upload-{upload_id}.*")), None)


def original_file(wid):
    return next(iter((DATA / "originals").glob(f"{wid}.*")), None)


# ---------------------------------------------------------------- deleting: to the trash first, so it can be undone
TABLES = ("sessions", "swings")


def set_deleted(table, item_id, deleted):
    assert table in TABLES
    with _conn() as c:
        c.execute(f"UPDATE {table} SET deleted_at=? WHERE id=?", (iso(now()) if deleted else None, item_id))


def trash():
    """Deleted sessions, and swings deleted on their own."""
    with _conn() as c:
        sessions = [_session(r) for r in c.execute("""
            SELECT s.*, (SELECT COUNT(*) FROM swings w WHERE w.session_id=s.id AND w.deleted_at IS NULL) n_swings
            FROM sessions s WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC""")]
        swings = [_row(r) for r in c.execute(
            f"SELECT * FROM {_SWINGS} WHERE deleted_at IS NOT NULL AND session_deleted_at IS NULL ORDER BY deleted_at DESC")]
    return sessions, swings


def purge(table, item_id):
    """Permanently remove something that is already in the trash, with its files."""
    assert table in TABLES
    with _conn() as c:
        if not c.execute(f"SELECT 1 FROM {table} WHERE id=? AND deleted_at IS NOT NULL", (item_id,)).fetchone():
            return
        col = "session_id" if table == "sessions" else "id"
        swings = c.execute(f"SELECT id, inbox_file, upload_id FROM swings WHERE {col}=?", (item_id,)).fetchall()
        c.execute(f"DELETE FROM {table} WHERE id=?", (item_id,))
        unused = [u for u in {w["upload_id"] for w in swings if w["upload_id"]}
                  if not c.execute("SELECT 1 FROM swings WHERE upload_id=?", (u,)).fetchone()]
    for u in unused:
        if f := upload_file(u):
            f.unlink(missing_ok=True)
    for w in swings:
        shutil.rmtree(SWINGS / str(w["id"]), ignore_errors=True)
        for f in (w["inbox_file"], original_file(w["id"])):
            if f:
                Path(f).unlink(missing_ok=True)


def purge_old():
    cutoff = iso(now() - timedelta(days=TRASH_DAYS))
    for table in TABLES:
        with _conn() as c:
            old = [r["id"] for r in c.execute(f"SELECT id FROM {table} WHERE deleted_at < ?", (cutoff,))]
        for item_id in old:
            purge(table, item_id)


def storage_bytes():
    return sum(f.stat().st_size for f in DATA.rglob("*") if f.is_file())
