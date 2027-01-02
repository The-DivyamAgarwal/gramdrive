#!/usr/bin/env python3
"""GramDrive — a self-hosted, Drive-like file manager where Telegram
stores the file bytes.

First run walks through setup: create a username, password and user id,
create a Telegram bot with BotFather, then paste the bot token. Files are
uploaded to that bot's chat (your user id, or a private channel the bot
administers); this server keeps only an index (name -> Telegram file id)
in SQLite. The bot token never leaves the server.

Python 3.9+ standard library only. Run:  python3 app.py
Environment: PORT (default 8080), DATA_DIR (default ./data),
             TELEGRAM_API_BASE (default https://api.telegram.org),
             SHEETS_SYNC_FILE (default ./sheets-sync.txt)
"""
import hashlib
import base64
import io
import re
import shutil
import subprocess
import zipfile
from xml.sax.saxutils import escape as xml_escape
import hmac
import json
import mimetypes
import os
import secrets
import threading
import sqlite3
import time
import urllib.request
import urllib.error
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(
    os.path.abspath(__file__)), "data"))
API_BASE = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org")
SESSION_TTL = 7 * 24 * 3600
VERSION = "1.1.1"
UPDATE_REPO = os.environ.get("UPDATE_REPO", "The-DivyamAgarwal/gramdrive")
UPDATE_API_BASE = os.environ.get("UPDATE_API_BASE",
                                 "https://api.github.com")
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", 2 * 1024 ** 3))
# Files above the Bot API limits are split into chunks of this size
# (under the 20 MB bot download cap) and joined again on open/download.
CHUNK_BYTES = int(os.environ.get("CHUNK_BYTES", 19 * 1024 * 1024))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Google Sheets sync link, kept in a plain text file next to app.py so it
# survives a server restart or a move to a new server: paste the link into
# sheets-sync.txt, carry that one file over, and GramDrive picks it up on
# startup. No digging through settings on a fresh install.
SHEETS_SYNC_FILE = os.environ.get(
    "SHEETS_SYNC_FILE", os.path.join(BASE_DIR, "sheets-sync.txt"))
SHEETS_SYNC_TEMPLATE = """# GramDrive - Google Sheets sync link
#
# Paste your Google Sheets backup link (the Apps Script web app /exec URL
# from the README) on its own line below, then restart GramDrive.
#
# GramDrive reads this file on startup, so if the server restarts or you
# move GramDrive to a new server, just carry this file over with the rest
# of the folder - no need to set the link up again in signup or Settings.
# Saving a link in signup or Settings writes it here too.
#
# Lines starting with # are ignored. Keep this file private: anyone with
# the link can read/write that sheet's index backup.

"""


def db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(os.path.join(DATA_DIR, "index.db"),
                           timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS nodes (
            id TEXT PRIMARY KEY, parent_id TEXT, name TEXT NOT NULL,
            kind TEXT NOT NULL,            -- 'folder' or 'file'
            tg_file_id TEXT, tg_message_id INTEGER,
            size INTEGER DEFAULT 0, mime TEXT DEFAULT '',
            created INTEGER, modified INTEGER);
        CREATE TABLE IF NOT EXISTS shares (
            token TEXT PRIMARY KEY, node_id TEXT NOT NULL,
            expires INTEGER DEFAULT 0, pw_salt TEXT, pw_hash TEXT,
            created INTEGER);
        CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER,
            event TEXT, detail TEXT);
    """)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(nodes)")]
    if "trashed_at" not in cols:
        conn.execute("ALTER TABLE nodes ADD COLUMN trashed_at INTEGER DEFAULT 0")
    if "chunks" not in cols:
        conn.execute("ALTER TABLE nodes ADD COLUMN chunks TEXT")
    if "hash" not in cols:
        conn.execute("ALTER TABLE nodes ADD COLUMN hash TEXT")
    if "ocr_text" not in cols:
        conn.execute("ALTER TABLE nodes ADD COLUMN ocr_text TEXT")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS versions (
            id INTEGER PRIMARY KEY, node_id TEXT, tg_file_id TEXT,
            tg_message_id INTEGER, chunks TEXT, size INTEGER, hash TEXT,
            author TEXT, created INTEGER);
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY, node_id TEXT, author TEXT, body TEXT,
            resolved INTEGER DEFAULT 0, created INTEGER);
    """)
    for col, ddl in (
            ("starred", "ALTER TABLE nodes ADD COLUMN starred "
                        "INTEGER DEFAULT 0"),
            ("device", "ALTER TABLE nodes ADD COLUMN device TEXT"),
            ("taken_at", "ALTER TABLE nodes ADD COLUMN taken_at REAL"),
            ("lat", "ALTER TABLE nodes ADD COLUMN lat REAL"),
            ("lon", "ALTER TABLE nodes ADD COLUMN lon REAL"),
            ("place", "ALTER TABLE nodes ADD COLUMN place TEXT"),
            ("immich_sync", "ALTER TABLE nodes ADD COLUMN immich_sync "
                            "TEXT DEFAULT ''")):
        if col not in cols:
            conn.execute(ddl)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY, name TEXT, ua TEXT,
            first_seen INTEGER, last_seen INTEGER);
        CREATE TABLE IF NOT EXISTS media_tags (
            node_id TEXT, kind TEXT, name TEXT,
            PRIMARY KEY (node_id, kind, name));
        CREATE TABLE IF NOT EXISTS mcp_servers (
            token TEXT PRIMARY KEY, node_id TEXT, created INTEGER);
    """)
    mcols = [r[1] for r in conn.execute("PRAGMA table_info(mcp_servers)")]
    if "mode" not in mcols:
        conn.execute("ALTER TABLE mcp_servers ADD COLUMN mode "
                     "TEXT DEFAULT 'read'")
    scols = [r[1] for r in conn.execute("PRAGMA table_info(shares)")]
    if "permission" not in scols:
        conn.execute("ALTER TABLE shares ADD COLUMN permission "
                     "TEXT DEFAULT 'view'")
    return conn


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    conn.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                                 200_000).hex()
    return salt, digest


def check_password(conn, password):
    salt = get_setting(conn, "pw_salt")
    digest = get_setting(conn, "pw_hash")
    if not salt or not digest:
        return False
    _, candidate = hash_password(password, salt)
    return hmac.compare_digest(candidate, digest)


def session_secret(conn):
    secret = get_setting(conn, "session_secret")
    if not secret:
        secret = secrets.token_hex(32)
        set_setting(conn, "session_secret", secret)
        conn.commit()
    return secret


def make_session(conn):
    expiry = str(int(time.time()) + SESSION_TTL)
    sig = hmac.new(session_secret(conn).encode(), expiry.encode(),
                   hashlib.sha256).hexdigest()
    return expiry + "." + sig


def valid_session(conn, token):
    if not token or "." not in token:
        return False
    expiry, sig = token.rsplit(".", 1)
    expected = hmac.new(session_secret(conn).encode(), expiry.encode(),
                        hashlib.sha256).hexdigest()
    try:
        return hmac.compare_digest(sig, expected) and \
            int(expiry) > time.time()
    except ValueError:
        return False



def device_name_from_ua(ua):
    ua = ua or ""
    for needle, label in (("Android", "Android"), ("iPhone", "iPhone"),
                          ("iPad", "iPad"), ("Windows", "Windows"),
                          ("Macintosh", "Mac"), ("Linux", "Linux")):
        if needle in ua:
            platform = label
            break
    else:
        platform = "Device"
    for needle, label in (("Edg/", "Edge"), ("OPR/", "Opera"),
                          ("Firefox/", "Firefox"), ("Chrome/", "Chrome"),
                          ("Safari/", "Safari")):
        if needle in ua:
            return "%s · %s" % (platform, label)
    return platform


def record_device(conn, ua):
    """Upsert this browser/device; returns its id for the cookie."""
    ua = (ua or "")[:300]
    row = conn.execute("SELECT id FROM devices WHERE ua=?", (ua,)).fetchone()
    now = int(time.time())
    if row:
        conn.execute("UPDATE devices SET last_seen=? WHERE id=?",
                     (now, row["id"]))
        conn.commit()
        return row["id"]
    device_id = uuid.uuid4().hex[:16]
    conn.execute(
        "INSERT INTO devices (id, name, ua, first_seen, last_seen) "
        "VALUES (?,?,?,?,?)",
        (device_id, device_name_from_ua(ua), ua, now, now))
    conn.commit()
    return device_id

# ---------- Telegram Bot API (server-side only) ----------

def tg_call(conn, method, fields=None, file_field=None, file_name=None,
            file_bytes=None):
    token = get_setting(conn, "bot_token")
    if not token:
        raise RuntimeError("Bot token is not configured")
    url = "%s/bot%s/%s" % (API_BASE, token, method)
    fields = fields or {}
    if file_field is not None:
        boundary = "----tgdrive" + secrets.token_hex(8)
        body = b""
        for k, v in fields.items():
            body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n"
                     "%s\r\n" % (boundary, k, v)).encode()
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; "
                 "filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                 % (boundary, file_field, file_name)).encode()
        body += file_bytes + ("\r\n--%s--\r\n" % boundary).encode()
        req = urllib.request.Request(url, data=body, headers={
            "Content-Type": "multipart/form-data; boundary=" + boundary})
    else:
        req = urllib.request.Request(
            url, data=json.dumps(fields).encode(),
            headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode())
        except Exception:
            raise RuntimeError("Telegram API error (HTTP %s)" % e.code)
    if not payload.get("ok"):
        raise RuntimeError("Telegram: %s" % payload.get("description", "error"))
    return payload["result"]


def tg_upload(conn, name, data):
    chat_id = get_setting(conn, "chat_id") or get_setting(conn, "user_id")
    result = tg_call(conn, "sendDocument", {"chat_id": chat_id},
                     file_field="document", file_name=name, file_bytes=data)
    doc = result.get("document") or {}
    return doc.get("file_id"), result.get("message_id")


def tg_download(conn, file_id):
    token = get_setting(conn, "bot_token")
    info = tg_call(conn, "getFile", {"file_id": file_id})
    url = "%s/file/bot%s/%s" % (API_BASE, token, info["file_path"])
    with urllib.request.urlopen(url, timeout=120) as resp:
        return resp.read()


def tg_delete(conn, message_id):
    if not message_id:
        return
    chat_id = get_setting(conn, "chat_id") or get_setting(conn, "user_id")
    try:
        tg_call(conn, "deleteMessage",
                {"chat_id": chat_id, "message_id": message_id})
    except Exception:
        pass  # index removal is authoritative; old messages may be undeletable


def audit(conn, event, detail=""):
    """Audit log: who/what/when for the owner's eyes. Never secrets -
    no passwords, codes, tokens or Telegram ids are recorded."""
    try:
        conn.execute("INSERT INTO audit(ts,event,detail) VALUES(?,?,?)",
                     (int(time.time()), event, str(detail)[:300]))
        conn.execute("DELETE FROM audit WHERE id NOT IN "
                     "(SELECT id FROM audit ORDER BY id DESC LIMIT 1000)")
        conn.commit()
    except Exception:
        pass


def store_file(conn, filename, data):
    """Upload bytes to Telegram. Above CHUNK_BYTES the file is split
    into chunks (each under the Bot API caps) and the chunk list is
    stored on the node; joining happens on open/download."""
    if len(data) <= CHUNK_BYTES:
        file_id, message_id = tg_upload(conn, filename, data)
        return file_id, message_id, None
    chunks = []
    for i in range(0, len(data), CHUNK_BYTES):
        part = data[i:i + CHUNK_BYTES]
        file_id, message_id = tg_upload(
            conn, "%s.part%03d" % (filename, len(chunks) + 1), part)
        chunks.append({"file_id": file_id, "message_id": message_id,
                       "size": len(part)})
    return None, None, json.dumps(chunks)


def node_chunks(node):
    try:
        return json.loads(node["chunks"]) if node["chunks"] else []
    except Exception:
        return []


def fetch_node_bytes(conn, node):
    chunks = node_chunks(node)
    if chunks:
        return b"".join(cached_download(conn, c["file_id"]) for c in chunks)
    return cached_download(conn, node["tg_file_id"])


def insert_node(conn, parent, name, kind, file_id=None, message_id=None,
                size=0, mime="", chunks=None, node_id=None,
                trashed_at=0, created=None, modified=None, hash=None):
    node_id = node_id or uuid.uuid4().hex
    now = int(time.time())
    conn.execute(
        "INSERT OR REPLACE INTO nodes(id,parent_id,name,kind,tg_file_id,"
        "tg_message_id,size,mime,created,modified,trashed_at,chunks,hash) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (node_id, parent, name, kind, file_id, message_id, size, mime,
         created or now, modified or now, trashed_at or 0, chunks, hash))
    return node_id


def descendants(conn, node):
    out, stack, seen = [], [node], set()
    while stack:
        cur = stack.pop()
        if cur["id"] in seen:
            continue
        seen.add(cur["id"]); out.append(cur)
        stack.extend(conn.execute(
            "SELECT * FROM nodes WHERE parent_id=?", (cur["id"],)).fetchall())
    return out


def permanent_delete(conn, node):
    for cur in descendants(conn, node):
        if cur["kind"] == "file":
            tg_delete(conn, cur["tg_message_id"])
            for c in node_chunks(cur):
                tg_delete(conn, c.get("message_id"))
        conn.execute("DELETE FROM shares WHERE node_id=?", (cur["id"],))
        conn.execute("DELETE FROM nodes WHERE id=?", (cur["id"],))


def parse_exif(data):
    """Minimal JPEG EXIF: DateTimeOriginal + GPS lat/lon. Stdlib only."""
    import struct
    out = {}
    try:
        if data[:2] != b"\xff\xd8":
            return out
        i = 2
        while i < len(data) - 4:
            if data[i] != 0xFF:
                break
            marker, size = data[i + 1], struct.unpack(
                ">H", data[i + 2:i + 4])[0]
            seg = data[i + 4:i + 2 + size]
            if marker == 0xE1 and seg[:6] == b"Exif\x00\x00":
                tiff = seg[6:]
                endian = "<" if tiff[:2] == b"II" else ">"
                def u16(o): return struct.unpack(endian + "H",
                                                 tiff[o:o + 2])[0]
                def u32(o): return struct.unpack(endian + "I",
                                                 tiff[o:o + 4])[0]
                def entries(off):
                    n = u16(off)
                    for k in range(n):
                        e = off + 2 + k * 12
                        yield u16(e), u16(e + 2), u32(e + 4), e + 8
                def val(typ, count, voff):
                    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8}
                    total = sizes.get(typ, 1) * count
                    raw = tiff[voff:voff + 4] if total <= 4 else \
                        tiff[u32(voff):u32(voff) + total]
                    return raw
                def rationals(raw):
                    return [struct.unpack(endian + "I", raw[j:j + 4])[0] /
                            max(1, struct.unpack(
                                endian + "I", raw[j + 4:j + 8])[0])
                            for j in range(0, len(raw) - 7, 8)]
                exif_ifd = gps_ifd = None
                for tag, typ, count, voff in entries(u32(4)):
                    if tag == 0x8769:
                        exif_ifd = u32(voff)
                    elif tag == 0x8825:
                        gps_ifd = u32(voff)
                    elif tag == 0x0132:
                        out.setdefault("taken", val(typ, count, voff))
                if exif_ifd:
                    for tag, typ, count, voff in entries(exif_ifd):
                        if tag == 0x9003:
                            out["taken"] = val(typ, count, voff)
                if gps_ifd:
                    gps = {}
                    for tag, typ, count, voff in entries(gps_ifd):
                        gps[tag] = val(typ, count, voff)
                    def dms(raw):
                        r = rationals(raw)
                        return r[0] + r[1] / 60 + r[2] / 3600 \
                            if len(r) >= 3 else None
                    if 2 in gps and 4 in gps:
                        lat, lon = dms(gps[2]), dms(gps[4])
                        if lat is not None and lon is not None:
                            if gps.get(1, b"N")[:1] == b"S":
                                lat = -lat
                            if gps.get(3, b"E")[:1] == b"W":
                                lon = -lon
                            out["lat"], out["lon"] = lat, lon
                break
            i += 2 + size
    except Exception:
        return {}
    if "taken" in out:
        try:
            text = out.pop("taken").decode("ascii", "ignore").strip("\x00 ")
            import datetime
            out["taken_at"] = datetime.datetime.strptime(
                text, "%Y:%m:%d %H:%M:%S").replace(
                tzinfo=datetime.timezone.utc).timestamp()
        except Exception:
            out.pop("taken", None)
    return out


def apply_exif(conn, node_id, name, data):
    if not name.lower().endswith((".jpg", ".jpeg")):
        return
    meta = parse_exif(data)
    if meta:
        conn.execute(
            "UPDATE nodes SET taken_at=COALESCE(?,taken_at), "
            "lat=COALESCE(?,lat), lon=COALESCE(?,lon) WHERE id=?",
            (meta.get("taken_at"), meta.get("lat"), meta.get("lon"),
             node_id))
        conn.commit()


def file_category(name, mime):
    mime = mime or mimetypes.guess_type(name)[0] or ""
    ext = os.path.splitext(name)[1].lower()
    if mime.startswith("video/") or ext in (".mkv", ".avi", ".mov", ".webm"):
        return "video"
    if mime.startswith("image/"):
        return "photos"
    if mime.startswith("audio/") or ext in (".mp3", ".flac", ".wav", ".ogg", ".m4a"):
        return "music"
    if mime.startswith("text/") or ext in (
            ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
            ".txt", ".md", ".csv", ".odt", ".rtf"):
        return "documents"
    return "other"

TRASH_RETENTION_DAYS = int(os.environ.get("TRASH_RETENTION_DAYS", "30"))


def node_path(conn, node):
    parts, cur, seen = [], node, set()
    while cur is not None and cur["id"] not in seen:
        seen.add(cur["id"]); parts.append(cur["name"])
        cur = conn.execute("SELECT * FROM nodes WHERE id=?",
                           (cur["parent_id"],)).fetchone()
    return "/".join(reversed(parts))


def purge_old_trash(conn):
    """30-day bin: permanently delete trash older than the retention."""
    cutoff = int(time.time()) - TRASH_RETENTION_DAYS * 86400
    rows = conn.execute(
        "SELECT * FROM nodes WHERE COALESCE(trashed_at,0)>0 "
        "AND trashed_at<?", (cutoff,)).fetchall()
    ids = {r["id"] for r in rows}
    purged = 0
    for r in rows:
        if r["parent_id"] not in ids:
            permanent_delete(conn, r); purged += 1
    if purged:
        conn.commit()
        audit(conn, "trash-auto-purge", "%d item(s) over %d days"
              % (purged, TRASH_RETENTION_DAYS))
    return purged


def find_duplicates(conn):
    """Duplicate groups by content hash. Same-size files without a
    stored hash are hashed on demand (bytes fetched once, hash kept)."""
    rows = conn.execute(
        "SELECT * FROM nodes WHERE kind='file' "
        "AND COALESCE(trashed_at,0)=0 AND size>0").fetchall()
    by_size = {}
    for r in rows:
        by_size.setdefault(r["size"], []).append(r)
    groups = {}
    for size, same in by_size.items():
        if len(same) < 2:
            continue
        for r in same:
            digest = r["hash"]
            if not digest:
                try:
                    digest = hashlib.sha256(
                        fetch_node_bytes(conn, r)).hexdigest()
                except Exception:
                    continue
                conn.execute("UPDATE nodes SET hash=? WHERE id=?",
                             (digest, r["id"]))
            groups.setdefault((size, digest), []).append(r)
    conn.commit()
    out = []
    for (size, digest), members in groups.items():
        if len(members) < 2:
            continue
        members.sort(key=lambda r: r["created"] or 0)
        out.append({"size": size, "hash": digest[:12],
                    "wasted": size * (len(members) - 1),
                    "files": [{"id": r["id"], "name": r["name"],
                               "path": node_path(conn, r),
                               "created": r["created"]} for r in members]})
    out.sort(key=lambda g: -g["wasted"])
    return out

# ---------- Index backup (folder structure -> Telegram) ----------

def message_link(chat_id, message_id):
    """t.me link for a message in a private channel (-100...), else None.
    Bot chats have no public link; the backup still carries chat/message/
    file ids as the address."""
    chat = str(chat_id or "")
    if chat.startswith("-100") and message_id:
        return "https://t.me/c/%s/%s" % (chat[4:], message_id)
    return None


def build_backup(conn):
    chat_id = get_setting(conn, "chat_id") or get_setting(conn, "user_id")
    rows = conn.execute("SELECT * FROM nodes").fetchall()
    by_id = {r["id"]: r for r in rows}
    def path_of(row):
        parts, cur, seen = [], row, set()
        while cur is not None and cur["id"] not in seen:
            seen.add(cur["id"]); parts.append(cur["name"])
            cur = by_id.get(cur["parent_id"])
        return "/".join(reversed(parts))
    nodes = []
    for r in rows:
        nodes.append({
            "id": r["id"], "parent_id": r["parent_id"], "name": r["name"],
            "kind": r["kind"], "path": path_of(r),
            "tg_file_id": r["tg_file_id"],
            "tg_message_id": r["tg_message_id"],
            "chat_id": chat_id,
            "message_link": message_link(chat_id, r["tg_message_id"]),
            "size": r["size"], "mime": r["mime"],
            "created": r["created"], "modified": r["modified"],
            "trashed_at": r["trashed_at"] or 0, "chunks": r["chunks"],
            "hash": r["hash"]})
    nodes.sort(key=lambda n: n["path"])
    # Hashed password rides along so a rebuilt server keeps the same login.
    # Never the plain password, never the bot token. The hash is
    # PBKDF2-HMAC-SHA256 (200k rounds, salted), so a leaked backup still
    # needs a strong password to resist offline guessing.
    backup = {"format": "gramdrive-index-backup", "version": 2,
            "generated_at": int(time.time()), "chat_id": chat_id,
            "auth": {"username": get_setting(conn, "username"),
                     "pw_salt": get_setting(conn, "pw_salt"),
                     "pw_hash": get_setting(conn, "pw_hash"),
                     "hash_algo": "pbkdf2-hmac-sha256-200000"},
            "nodes": nodes}
    backup["sig"] = backup_signature(conn, backup)
    return backup


def backup_signature(conn, backup):
    """HMAC over the backup, keyed by the bot token. The Sheet link
    alone cannot forge it; a shifted server re-enters the same bot
    token at signup, so legitimate restores still verify."""
    body = {k: v for k, v in backup.items() if k != "sig"}
    key = hashlib.sha256(
        (get_setting(conn, "bot_token") or "").encode()).digest()
    return hmac.new(key, json.dumps(
        body, sort_keys=True, separators=(",", ":")).encode(),
        hashlib.sha256).hexdigest()


def backup_signature_ok(conn, backup, require=False):
    sig = backup.get("sig") if isinstance(backup, dict) else None
    if not sig:
        return not require
    return hmac.compare_digest(str(sig), backup_signature(conn, backup))


def read_sheets_sync_file(path=None):
    """Link pasted into sheets-sync.txt, or "" if none. Blank lines and
    # comments are ignored; a bare URL or sheets_url=<url> both work."""
    try:
        with open(path or SHEETS_SYNC_FILE, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return ""
    for line in lines:
        line = line.strip().strip("\"'")
        if not line or line.startswith("#"):
            continue
        if "=" in line and not line.startswith(("http://", "https://")):
            line = line.split("=", 1)[1].strip().strip("\"'")
        if line.startswith(("http://", "https://")):
            return line
    return ""


def write_sheets_sync_file(url, path=None):
    """Mirror a link saved in signup/Settings into sheets-sync.txt so it
    survives a restart or server move. Best effort: a read-only folder
    must never break signup or Settings."""
    try:
        with open(path or SHEETS_SYNC_FILE, "w", encoding="utf-8") as fh:
            fh.write(SHEETS_SYNC_TEMPLATE)
            if url:
                fh.write(url.strip() + "\n")
        return True
    except OSError:
        return False


def sheets_backup_url(conn):
    # The text file wins over the database: it is the copy that travels
    # with the folder when the server shifts, and editing it + restarting
    # is the documented way to change the link.
    return read_sheets_sync_file() or \
        (get_setting(conn, "sheets_url") or "").strip()


def sheets_url_source(conn):
    if read_sheets_sync_file():
        return "sheets-sync.txt"
    return "settings" if (get_setting(conn, "sheets_url") or "").strip() \
        else ""


def post_sheets_backup(conn, backup):
    """Mirror the index backup to the user's Google Sheet (Apps Script
    web app). Best effort; pinned Telegram backup remains fallback."""
    url = sheets_backup_url(conn)
    if not url:
        return False
    req = urllib.request.Request(
        url, data=json.dumps(
            {"format": backup["format"], "backup": json.dumps(backup)}
        ).encode(), headers={"Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()
    return True


def fetch_sheets_backup(conn):
    url = sheets_backup_url(conn)
    if not url:
        return None
    read_url = url + ("&" if "?" in url else "?") + "action=read"
    with urllib.request.urlopen(read_url, timeout=20) as resp:
        payload = json.loads(resp.read().decode())
    raw = payload.get("backup") if isinstance(payload, dict) else payload
    backup = json.loads(raw) if isinstance(raw, str) else raw
    if isinstance(backup, dict) and backup.get("format") in (
            "telegram-drive-index-backup", "teledrive-index-backup",
            "gramdrive-index-backup") \
            and backup_signature_ok(conn, backup, require=True):
        return backup
    return None


def send_backup(conn):
    backup = build_backup(conn)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(backup["generated_at"]))
    name = "gramdrive-index-backup-%s.json" % stamp
    caption = ("GramDrive index backup: %d item(s). Keep this file - "
               "restore it in Settings to rebuild the folder index if the "
               "server database is lost." % len(backup["nodes"]))
    result = tg_call(conn, "sendDocument",
                     {"chat_id": backup["chat_id"], "caption": caption},
                     file_field="document", file_name=name,
                     file_bytes=json.dumps(backup, indent=1).encode())
    try:
        post_sheets_backup(conn, backup)
    except Exception as exc:
        set_setting(conn, "last_sheets_error", str(exc))
    set_setting(conn, "last_backup_at", str(backup["generated_at"]))
    set_setting(conn, "last_backup_error", "")
    set_setting(conn, "last_backup_message_id",
                str(result.get("message_id") or ""))
    set_setting(conn, "last_backup_file_id",
                str((result.get("document") or {}).get("file_id") or ""))
    conn.commit()
    # Pin it: the pinned message is how a restarted server finds the last
    # backup the bot sent (Bot API has no chat-history read). Best effort -
    # pinning may be unavailable in some chats; the recorded file id above
    # is the fallback while the database survives.
    try:
        tg_call(conn, "pinChatMessage",
                {"chat_id": backup["chat_id"],
                 "message_id": result.get("message_id"),
                 "disable_notification": True})
    except Exception:
        pass
    return {"ok": True, "items": len(backup["nodes"]),
            "message_id": result.get("message_id"),
            "message_link": message_link(backup["chat_id"],
                                         result.get("message_id"))}


def auto_backup_enabled(conn):
    return (get_setting(conn, "auto_backup") or "1") != "0"


_backup_timer = None
_backup_lock = threading.Lock()


def schedule_backup():
    """Debounced: a folder upload is many uploads but one backup, sent
    BACKUP_DEBOUNCE_SECONDS (default 15) after the last change."""
    global _backup_timer
    delay = float(os.environ.get("BACKUP_DEBOUNCE_SECONDS", "15"))
    with _backup_lock:
        if _backup_timer:
            _backup_timer.cancel()
        _backup_timer = threading.Timer(delay, _run_scheduled_backup)
        _backup_timer.daemon = True
        _backup_timer.start()


def _run_scheduled_backup():
    try:
        conn = db()
        try:
            if get_setting(conn, "username") and \
                    get_setting(conn, "bot_token") and \
                    auto_backup_enabled(conn):
                try:
                    send_backup(conn)
                except Exception as exc:
                    set_setting(conn, "last_backup_error", str(exc))
                    conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def mark_changed(conn):
    """Index changed (upload/folder/rename/move/delete): stamp it and
    queue a debounced backup. No 6-hour wait, no per-file spam."""
    set_setting(conn, "last_change_at", str(int(time.time())))
    conn.commit()
    if auto_backup_enabled(conn):
        schedule_backup()


def apply_backup_nodes(conn, backup):
    conn.execute("DELETE FROM nodes")
    for n in backup.get("nodes") or []:
        if n.get("kind") not in ("folder", "file") or not n.get("id") \
                or not n.get("name"):
            continue
        insert_node(conn, n.get("parent_id") or "root", n["name"],
                    n["kind"], n.get("tg_file_id"), n.get("tg_message_id"),
                    n.get("size") or 0, n.get("mime") or "",
                    chunks=n.get("chunks"), node_id=n["id"],
                    trashed_at=n.get("trashed_at") or 0,
                    created=n.get("created"), modified=n.get("modified"),
                    hash=n.get("hash"))
    conn.commit()
    return conn.execute("SELECT COUNT(*) c FROM nodes").fetchone()["c"]


def fetch_last_backup(conn):
    """The last backup message this bot sent: pinned message first (that
    survives a lost database), recorded file id as fallback."""
    file_id = None
    for chat_id in (get_setting(conn, "chat_id"),
                    get_setting(conn, "user_id")):
        if not chat_id or file_id:
            continue
        try:
            chat = tg_call(conn, "getChat", {"chat_id": chat_id})
            pinned = (chat or {}).get("pinned_message") or {}
            doc = pinned.get("document") or {}
            if "index-backup" in (doc.get("file_name") or "index-backup"):
                file_id = doc.get("file_id")
        except Exception:
            pass
    file_id = file_id or get_setting(conn, "last_backup_file_id")
    if not file_id:
        return None
    backup = json.loads(tg_download(conn, file_id).decode())
    if backup.get("format") not in ("telegram-drive-index-backup",
                                    "teledrive-index-backup",
                                    "gramdrive-index-backup") \
            or not backup_signature_ok(conn, backup):
        return None
    return backup


def check_last_backup():
    """On server start and on login: look at the last backup message the
    bot sent. Restore the index from it if the index is missing or the
    backup is newer than every local change; if local changes are newer
    than the last backup (server was down), send a fresh backup instead.
    Auth is not touched here - manual restore is the path for that."""
    try:
        conn = db()
        try:
            if not get_setting(conn, "username") or \
                    not get_setting(conn, "bot_token"):
                print("GramDrive backup check: skipped, not set up yet "
                      "(setup restores the pinned backup)", flush=True)
                return
            backup = fetch_last_backup(conn)
            if not backup:
                print("GramDrive backup check: skipped, no pinned "
                      "backup found in channel/user chat", flush=True)
                return
            local = conn.execute(
                "SELECT COUNT(*) c FROM nodes").fetchone()["c"]
            last_change = float(get_setting(conn, "last_change_at") or 0)
            generated = float(backup.get("generated_at") or 0)
            if backup.get("nodes") and (local == 0 or
                                        generated > last_change):
                # Empty local index always restores: a fresh setup stamps
                # last_change_at=now, which must not outrank the backup.
                if local == 0 or {n.get("id") for n in backup["nodes"]} != \
                        {r["id"] for r in conn.execute(
                            "SELECT id FROM nodes")}:
                    apply_backup_nodes(conn, backup)
                    set_setting(conn, "last_backup_at", str(int(generated)))
                    conn.commit()
                    print("GramDrive backup check: restored %d item(s) "
                          "from pinned backup" % len(backup["nodes"]),
                          flush=True)
                    return
            print("GramDrive backup check: skipped restore, local "
                  "index current (%d item(s))" % local, flush=True)
            last_backup = float(get_setting(conn, "last_backup_at") or 0)
            if local and last_change > last_backup and \
                    auto_backup_enabled(conn):
                send_backup(conn)
        except Exception as exc:
            try:
                set_setting(conn, "last_backup_error", str(exc))
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    except Exception:
        pass


# ---------- Public share links (opaque token, server proxy only) ----------
# A share page/response must never reveal chat id, user id, bot token,
# Telegram file id or message id: recipients see only names/sizes, and
# downloads are proxy-streamed by this server under the opaque token.

def share_items(conn, node):
    """Files reachable from a shared node, with display paths. Internal
    ids stay server-side; recipients address items by list index."""
    if node["kind"] == "file":
        return [(node, node["name"])]
    out, stack = [], [(node, node["name"])]
    while stack:
        current, prefix = stack.pop()
        for child in conn.execute(
                "SELECT * FROM nodes WHERE parent_id=? "
                "ORDER BY kind DESC, name COLLATE NOCASE",
                (current["id"],)).fetchall():
            if child["trashed_at"]:
                continue
            path = prefix + "/" + child["name"]
            if child["kind"] == "folder":
                stack.append((child, path))
            else:
                out.append((child, path))
    out.sort(key=lambda item: item[1].lower())
    return out


def get_share(conn, token):
    share = conn.execute("SELECT * FROM shares WHERE token=?",
                         (token,)).fetchone()
    if not share:
        return None, None
    if share["expires"] and share["expires"] < time.time():
        return None, None
    node = conn.execute("SELECT * FROM nodes WHERE id=?",
                        (share["node_id"],)).fetchone()
    if not node or node["trashed_at"]:
        return None, None
    return share, node


def share_unlock_cookie(conn, token):
    expiry = str(int(time.time()) + 24 * 3600)
    sig = hmac.new(session_secret(conn).encode(),
                   ("share:" + token + ":" + expiry).encode(),
                   hashlib.sha256).hexdigest()
    return expiry + "." + sig


def share_unlocked(conn, token, cookie_header):
    name = "share_" + token[:12] + "="
    for part in (cookie_header or "").split(";"):
        part = part.strip()
        if part.startswith(name) and "." in part:
            expiry, sig = part[len(name):].rsplit(".", 1)
            expected = hmac.new(
                session_secret(conn).encode(),
                ("share:" + token + ":" + expiry).encode(),
                hashlib.sha256).hexdigest()
            return hmac.compare_digest(sig, expected) and \
                int(expiry) > time.time()
    return False


def share_tree(conn, node):
    """Folder+file entries for the shared-folder interface. Files carry
    their download index; folders are navigation only. No internal ids."""
    files = share_items(conn, node)
    index_of = {item["id"]: i for i, (item, _) in enumerate(files)}
    if node["kind"] == "file":
        return [{"name": node["name"], "path": node["name"], "kind": "file",
                 "size": node["size"], "mime": node["mime"], "i": 0}]
    out, stack = [], [(node, node["name"])]
    while stack:
        current, prefix = stack.pop()
        for child in conn.execute(
                "SELECT * FROM nodes WHERE parent_id=? "
                "ORDER BY kind DESC, name COLLATE NOCASE",
                (current["id"],)).fetchall():
            if child["trashed_at"]:
                continue
            path = prefix + "/" + child["name"]
            out.append({"name": child["name"], "path": path,
                        "kind": child["kind"], "size": child["size"],
                        "mime": child["mime"],
                        "i": index_of.get(child["id"], -1)})
            if child["kind"] == "folder":
                stack.append((child, path))
    out.sort(key=lambda e: e["path"].lower())
    return out

# ---------- Telegram OTP (alternative verification) ----------
# One-time codes sent via the owner's own bot to the configured user id,
# usable instead of the password for login, settings changes and restore.
# Hashed server-side, 10-minute expiry, 5 attempts, 1 request/minute,
# single-use, and scoped to one purpose so a login code cannot be
# replayed for a settings change.

OTP_PURPOSES = ("login", "settings", "restore")


def issue_otp(conn, purpose):
    last = float(get_setting(conn, "otp_%s_last_at" % purpose) or 0)
    if time.time() - last < 60:
        return 429, "Wait a minute before requesting another code"
    code = "%06d" % secrets.randbelow(1000000)
    salt, digest = hash_password(code)
    set_setting(conn, "otp_%s_salt" % purpose, salt)
    set_setting(conn, "otp_%s_hash" % purpose, digest)
    set_setting(conn, "otp_%s_expires" % purpose,
                str(int(time.time()) + 600))
    set_setting(conn, "otp_%s_attempts" % purpose, "0")
    set_setting(conn, "otp_%s_last_at" % purpose, str(time.time()))
    conn.commit()
    try:
        tg_call(conn, "sendMessage", {
            "chat_id": get_setting(conn, "user_id"),
            "text": "GramDrive %s code: %s\nIt expires in 10 minutes "
                    "and works once. If you did not request this, "
                    "ignore it." % (purpose, code)})
    except Exception:
        return 502, ("Could not send the code via Telegram. Check the "
                     "bot is started and the user id in setup is yours.")
    return 200, None


def verify_otp(conn, purpose, code):
    if purpose not in OTP_PURPOSES or not code:
        return False
    expires = float(get_setting(conn, "otp_%s_expires" % purpose) or 0)
    attempts = int(get_setting(conn, "otp_%s_attempts" % purpose) or 0)
    if not expires or expires < time.time() or attempts >= 5:
        return False
    _, candidate = hash_password(
        str(code).strip(), get_setting(conn, "otp_%s_salt" % purpose))
    if not hmac.compare_digest(
            candidate, get_setting(conn, "otp_%s_hash" % purpose) or ""):
        set_setting(conn, "otp_%s_attempts" % purpose, str(attempts + 1))
        conn.commit()
        return False
    for suffix in ("salt", "hash", "expires", "attempts"):
        set_setting(conn, "otp_%s_%s" % (purpose, suffix), "")
    conn.commit()
    return True


def verified(conn, data, purpose):
    """Password OR a valid purpose-scoped OTP."""
    if check_password(conn, str(data.get("password") or "")):
        return True
    return verify_otp(conn, purpose, data.get("otp"))


# ---------- Inline preview (range streaming, no ids exposed) ----------

_preview_cache = {}
_share_fails = {}
_login_fails = {}
_preview_lock = threading.Lock()
_TEXT_EXTS = {".txt", ".md", ".py", ".js", ".ts", ".json", ".css", ".html",
              ".htm", ".xml", ".csv", ".log", ".sh", ".c", ".cpp", ".h",
              ".java", ".rs", ".go", ".yml", ".yaml", ".toml", ".ini"}


def preview_mime(node):
    """Mime for inline viewing. HTML and other text/code are served as
    text/plain so a previewed file can never run script in this origin."""
    ext = os.path.splitext(node["name"])[1].lower()
    if ext in _TEXT_EXTS:
        return "text/plain; charset=utf-8"
    guessed = mimetypes.guess_type(node["name"])[0]
    mime = node["mime"] or guessed or "application/octet-stream"
    if mime in ("text/html", "application/xhtml+xml"):
        return "text/plain; charset=utf-8"
    return mime


def cached_download(conn, file_id):
    """Small in-memory cache so video/audio range requests (seeking)
    don't refetch the whole file from Telegram every time. Bot API has
    no range support, so the server fetches once and serves ranges."""
    with _preview_lock:
        if file_id in _preview_cache:
            return _preview_cache[file_id]
    data = tg_download(conn, file_id)
    with _preview_lock:
        total = sum(len(v) for v in _preview_cache.values())
        if total + len(data) <= 64 * 1024 * 1024:
            _preview_cache[file_id] = data
    return data


# ---------- Addons (rclone / Immich / Nextcloud / Plex / Kodi / OCR) ----------
# Core stays light: one WebDAV surface serves rclone, Nextcloud external
# storage and Kodi; a media library route + playlist serve Plex/Kodi;
# a photos route serves Immich-style import/view; OCR search indexes
# text from documents and, when tesseract is installed, photos/PDFs.

def extract_text(name, data):
    """Best-effort searchable text. Plain text/code directly; PDF text
    streams crudely; images/PDFs via tesseract OCR when installed."""
    ext = os.path.splitext(name)[1].lower()
    if ext in _TEXT_EXTS or ext in (".txt", ".md", ".csv", ".log"):
        return data[:200000].decode("utf-8", "replace")
    if ext == ".pdf":
        text = " ".join(re.findall(rb"\(([^()]{2,})\)", data[:2000000]))
        text = text.decode("latin-1", "replace")
        if len(text) > 40:
            return text[:200000]
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".pdf") \
            and shutil.which("tesseract"):
        try:
            proc = subprocess.run(
                ["tesseract", "stdin", "stdout"],
                input=data, capture_output=True, timeout=60)
            return proc.stdout.decode("utf-8", "replace")[:200000]
        except Exception:
            return ""
    return ""


def index_text(conn, node_id, name, data):
    try:
        text = extract_text(name, data)
    except Exception:
        text = ""
    if text:
        conn.execute("UPDATE nodes SET ocr_text=? WHERE id=?",
                     (text, node_id))


def resolve_path(conn, path):
    """WebDAV path -> node (None for root)."""
    parts = [p for p in path.split("/") if p]
    if not parts:
        return None
    parent, node = "root", None
    for part in parts:
        node = conn.execute(
            "SELECT * FROM nodes WHERE parent_id=? AND name=? "
            "AND COALESCE(trashed_at,0)=0", (parent, part)).fetchone()
        if not node:
            return False
        parent = node["id"]
    return node


def ensure_path(conn, path):
    parts = [p for p in path.split("/") if p]
    parent = "root"
    for part in parts:
        row = conn.execute(
            "SELECT * FROM nodes WHERE parent_id=? AND name=? "
            "AND kind='folder' AND COALESCE(trashed_at,0)=0",
            (parent, part)).fetchone()
        parent = row["id"] if row else insert_node(conn, parent, part,
                                                   "folder")
    conn.commit()
    return parent

def check_addon_token(conn, token):
    stored = get_setting(conn, "addon_token_hash")
    return bool(stored and token) and hmac.compare_digest(
        stored, hashlib.sha256(token.encode()).hexdigest())


def find_subtitle(conn, node):
    base = os.path.splitext(node["name"])[0].lower()
    for ext in (".vtt", ".srt"):
        row = conn.execute(
            "SELECT * FROM nodes WHERE parent_id=? AND kind='file' "
            "AND COALESCE(trashed_at,0)=0 AND lower(name)=?",
            (node["parent_id"], base + ext)).fetchone()
        if row:
            return row
    return None


def to_vtt(name, data):
    text = data.decode("utf-8", "replace")
    if name.lower().endswith(".vtt"):
        return text if text.startswith("WEBVTT") else "WEBVTT\n\n" + text
    # SRT -> VTT: comma decimal separator becomes a dot
    text = re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", text)
    return "WEBVTT\n\n" + text


GDRIVE_API_BASE = os.environ.get(
    "GDRIVE_API_BASE", "https://www.googleapis.com/drive/v3")
ONEDRIVE_API_BASE = os.environ.get(
    "ONEDRIVE_API_BASE", "https://graph.microsoft.com/v1.0")
DROPBOX_API_BASE = os.environ.get(
    "DROPBOX_API_BASE", "https://api.dropboxapi.com/2")
DROPBOX_CONTENT_BASE = os.environ.get(
    "DROPBOX_CONTENT_BASE", "https://content.dropboxapi.com/2")
BOX_API_BASE = os.environ.get("BOX_API_BASE", "https://api.box.com/2.0")
PCLOUD_API_BASE = os.environ.get(
    "PCLOUD_API_BASE", "https://api.pcloud.com")


def import_list(provider, token):
    """List importable files with the user's own OAuth access token.
    The token is request-scoped only, never stored."""
    headers = {"Authorization": "Bearer " + token}
    if provider == "gdrive":
        out, page_token = [], None
        for _ in range(100):
            url = (GDRIVE_API_BASE + "/files?pageSize=1000&fields="
                   "nextPageToken,files(id,name,size,mimeType)"
                   "&q=trashed%3Dfalse")
            if page_token:
                url += "&pageToken=" + quote(page_token)
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
            out += [{"id": f["id"], "name": f["name"],
                     "size": int(f.get("size") or 0)}
                    for f in data.get("files", [])
                    if f.get("mimeType") !=
                    "application/vnd.google-apps.folder"]
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return out
    if provider == "onedrive":
        out = []
        url = ONEDRIVE_API_BASE + "/me/drive/root/children?$top=1000"
        for _ in range(100):
            if not url.startswith(ONEDRIVE_API_BASE):
                raise ValueError("Unexpected pagination host")
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
            out += [{"id": f["id"], "name": f["name"],
                     "size": int(f.get("size") or 0)}
                    for f in data.get("value", []) if "file" in f]
            url = data.get("@odata.nextLink")
            if not url:
                break
        return out
    if provider == "dropbox":
        out = []
        endpoint, payload = "/files/list_folder", \
            {"path": "", "recursive": True}
        for _ in range(100):
            req = urllib.request.Request(
                DROPBOX_API_BASE + endpoint,
                data=json.dumps(payload).encode(),
                headers={**headers, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
            out += [{"id": f["path_lower"], "name": f["name"],
                     "size": int(f.get("size") or 0)}
                    for f in data.get("entries", [])
                    if f.get(".tag") == "file"]
            if not data.get("has_more"):
                break
            endpoint = "/files/list_folder/continue"
            payload = {"cursor": data.get("cursor")}
        return out
    if provider == "box":
        out, offset = [], 0
        for _ in range(100):
            url = (BOX_API_BASE +
                   "/folders/0/items?limit=1000&offset=%d" % offset)
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
            entries = data.get("entries", [])
            out += [{"id": f["id"], "name": f["name"],
                     "size": int(f.get("size") or 0)}
                    for f in entries if f.get("type") == "file"]
            offset += len(entries)
            if not entries or offset >= int(data.get("total_count")
                                             or 0):
                break
        return out
    if provider == "pcloud":
        url = PCLOUD_API_BASE + "/listfolder?path=/&recursive=1"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        out = []

        def walk(meta):
            for item in meta.get("contents", []):
                if item.get("isfolder"):
                    walk(item)
                else:
                    out.append({"id": str(item["fileid"]),
                                "name": item["name"],
                                "size": int(item.get("size") or 0)})

        walk(data.get("metadata", {}))
        return out
    raise ValueError("Unknown provider")


def import_download(provider, token, file_id):
    headers = {"Authorization": "Bearer " + token}
    if provider == "gdrive":
        url = "%s/files/%s?alt=media" % (GDRIVE_API_BASE, quote(file_id))
    elif provider == "onedrive":
        url = "%s/me/drive/items/%s/content" % (
            ONEDRIVE_API_BASE, quote(file_id))
    elif provider == "box":
        url = "%s/files/%s/content" % (BOX_API_BASE, quote(file_id))
    elif provider == "pcloud":
        link_url = PCLOUD_API_BASE + "/getfilelink?fileid=" + quote(file_id)
        req = urllib.request.Request(link_url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            link = json.load(resp)
        scheme = PCLOUD_API_BASE.split("://")[0]
        url = scheme + "://" + link["hosts"][0] + link["path"]
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.read(MAX_UPLOAD_BYTES + 1)
    elif provider == "dropbox":
        req = urllib.request.Request(
            DROPBOX_CONTENT_BASE + "/files/download",
            data=b"",
            headers={**headers, "Dropbox-API-Arg":
                     json.dumps({"path": file_id})})
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.read(MAX_UPLOAD_BYTES + 1)
    else:
        raise ValueError("Unknown provider")
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read(MAX_UPLOAD_BYTES + 1)

# ---------- Bundled File openers ----------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_template(name):
    with open(os.path.join(BASE_DIR, "templates", name),
              encoding="utf-8") as fh:
        return fh.read()


OPENER_PAGE = _load_template("opener.html")


def office_text(name, data):
    """Extract paragraph/slide text from docx/pptx (zip of XML)."""
    import xml.etree.ElementTree as ET
    out = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = sorted(n for n in z.namelist()
                           if n.startswith("word/document")
                           or (n.startswith("ppt/slides/slide")
                               and n.endswith(".xml")))
            for n in names:
                raw_xml = z.read(n)
                if len(raw_xml) > 20000000 or \
                        b"<!DOCTYPE" in raw_xml[:2000]:
                    continue
                root = ET.fromstring(raw_xml)
                paras = []
                for para in root.iter():
                    if para.tag.endswith("}p"):
                        text = "".join(t.text or "" for t in para.iter()
                                       if t.tag.endswith("}t"))
                        if text:
                            paras.append(text)
                out.append("\n".join(paras))
    except Exception:
        return ""
    return "\n\n".join(out)


def make_docx(text):
    """Minimal valid .docx with one paragraph per line."""
    from xml.sax.saxutils import escape
    paras = "".join(
        "<w:p><w:r><w:t xml:space=\"preserve\">%s</w:t></w:r></w:p>"
        % escape(line) for line in text.split("\n"))
    document = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/'
                'wordprocessingml/2006/main"><w:body>%s</w:body>'
                '</w:document>' % paras)
    types = ('<?xml version="1.0" encoding="UTF-8"?>'
             '<Types xmlns="http://schemas.openxmlformats.org/package/'
             '2006/content-types"><Default Extension="rels" ContentType='
             '"application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/word/document.xml" ContentType='
             '"application/vnd.openxmlformats-officedocument.'
             'wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/'
            'package/2006/relationships"><Relationship Id="rId1" Type='
            '"http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
    return buf.getvalue()


# ---------- Opener web-app integration ----------
OPENERS = {
    "document": ("Document Opener", {".doc", ".docx", ".odt", ".rtf", ".txt",
                                ".md"}),
    "video": ("Video Opener", {".mp4", ".webm", ".mov", ".mkv", ".avi"}),
    "pdf": ("PDF Opener", {".pdf"}),
    "spreadsheet": ("Spreadsheet Opener", {".xls", ".xlsx", ".ods", ".csv"}),
    "ppt": ("PPT Opener", {".ppt", ".pptx", ".odp"}),
}


LEGACY_OPENER_KEYS = {"document": "wordcraft", "spreadsheet": "gridcraft",
                      "pdf": "pdfcraft", "ppt": "deskcraft",
                      "video": "filmcraft"}


def opener_for(name):
    ext = os.path.splitext(name)[1].lower()
    for key, (label, exts) in OPENERS.items():
        if ext in exts:
            return key, label
    return None, None


def opener_token(conn, node_id, ttl=3600):
    expiry = int(time.time()) + ttl
    payload = "%s.%d" % (node_id, expiry)
    sig = hmac.new(session_secret(conn).encode(),
                   payload.encode(), hashlib.sha256).hexdigest()
    return payload + "." + sig


def opener_node(conn, token):
    try:
        node_id, expiry, sig = token.rsplit(".", 2)
    except ValueError:
        return None
    payload = "%s.%s" % (node_id, expiry)
    expect = hmac.new(session_secret(conn).encode(),
                      payload.encode(), hashlib.sha256).hexdigest()
    try:
        expired = int(expiry) < time.time()
    except ValueError:
        return None
    if not hmac.compare_digest(sig, expect) or expired:
        return None
    return conn.execute(
        "SELECT * FROM nodes WHERE id=? AND COALESCE(trashed_at,0)=0",
        (node_id,)).fetchone()

PRESENCE = {}  # node_id -> {name: {cursor, seen}}


def snapshot_version(conn, node, author):
    """Keep the current content as a restorable version before overwrite."""
    if node["kind"] != "file":
        return
    conn.execute(
        "INSERT INTO versions (node_id, tg_file_id, tg_message_id, "
        "chunks, size, hash, author, created) VALUES (?,?,?,?,?,?,?,?)",
        (node["id"], node["tg_file_id"], node["tg_message_id"],
         node["chunks"], node["size"], node["hash"], author,
         int(time.time())))
    # keep last 20 versions per file
    conn.execute(
        "DELETE FROM versions WHERE node_id=? AND id NOT IN "
        "(SELECT id FROM versions WHERE node_id=? "
        "ORDER BY created DESC, id DESC LIMIT 20)",
        (node["id"], node["id"]))


def active_presence(node_id):
    now = time.time()
    people = PRESENCE.get(node_id, {})
    return [{"name": name, "cursor": info.get("cursor")}
            for name, info in people.items()
            if now - info.get("seen", 0) < 30]

# ---------- HTTP layer ----------

def parse_multipart(body, content_type):
    """Parse multipart/form-data. Parts are split only on a boundary
    at the start of a line (CRLF + --boundary), so boundary bytes
    inside binary data do not corrupt the file, and file data ending
    in -- is preserved. Filenames with ; or quotes are parsed with
    the email package's header parser."""
    boundary = None
    for part in content_type.split(";"):
        part = part.strip()
        if part.startswith("boundary="):
            boundary = part[len("boundary="):].strip('"')
    if not boundary:
        raise ValueError("Missing multipart boundary")
    from email.message import Message
    marker = ("--" + boundary).encode()
    if body.startswith(marker):
        body = body[len(marker):]
    chunks = body.split(b"\r\n" + marker)
    fields, files = {}, {}
    for chunk in chunks:
        if chunk.startswith(b"--"):
            break  # closing delimiter; epilogue ignored
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        head, sep, data = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        msg = Message()
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if ":" in line:
                key, _, value = line.partition(":")
                msg[key.strip()] = value.strip()
        name = msg.get_param("name", header="content-disposition")
        filename = msg.get_param("filename",
                                 header="content-disposition")
        if name is None:
            continue
        if filename:
            files[name] = (filename, data)
        else:
            fields[name] = data.decode("utf-8", "replace")
    return fields, files

def immich_call(conn, method, path, body=None):
    base = (get_setting(conn, "immich_url") or "").rstrip("/")
    key = get_setting(conn, "immich_api_key") or ""
    if not base or not key:
        return None
    req = urllib.request.Request(
        base + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"x-api-key": key, "Accept": "application/json",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read(), resp.headers.get_content_type()


def immich_remote(conn):
    """Photos/people from the user's own Immich server, if configured.
    The API key stays server-side; the tab only sees asset ids."""
    if not get_setting(conn, "immich_url") or \
            not get_setting(conn, "immich_api_key"):
        return {"configured": False, "assets": [], "people": []}
    try:
        raw, _ = immich_call(conn, "POST", "/api/search/metadata",
                             {"size": 500, "withPeople": True})
        found = json.loads(raw)
        items = (found.get("assets") or {}).get("items") or []
    except Exception:
        try:
            raw, _ = immich_call(conn, "GET", "/api/assets?size=500")
            items = json.loads(raw)
            if isinstance(items, dict):
                items = items.get("assets") or []
        except Exception as exc:
            return {"configured": True, "assets": [], "people": [],
                    "error": "Immich server unreachable: %s" % exc}
    assets = [{"id": a.get("id"), "type": a.get("type"),
               "created": a.get("fileCreatedAt") or a.get("createdAt"),
               "people": [p.get("id") for p in a.get("people") or []]}
              for a in items if a.get("id")]
    people = []
    try:
        raw, _ = immich_call(conn, "GET", "/api/people")
        found = json.loads(raw)
        rows = found.get("people") if isinstance(found, dict) else found
        people = [{"id": p.get("id"), "name": p.get("name") or "Unnamed"}
                  for p in rows or [] if p.get("id")]
    except Exception:
        pass
    return {"configured": True, "assets": assets, "people": people,
            "url": get_setting(conn, "immich_url")}


def immich_thumb(conn, asset_id):
    if not asset_id or "/" in asset_id:
        return None, None
    try:
        return immich_call(
            conn, "GET",
            "/api/assets/%s/thumbnail?size=preview" % asset_id)
    except Exception:
        return None, None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    # -- helpers --
    def send_json(self, obj, status=200, cookie=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if cookie:
            for one in (cookie if isinstance(cookie, list) else [cookie]):
                self.send_header("Set-Cookie", one)
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, html):
        body = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Bad Content-Length")
        if length < 0 or length > MAX_UPLOAD_BYTES + 1048576:
            raise ValueError("Request body too large")
        return self.rfile.read(length) if length else b""

    def read_json(self):
        raw = self.read_body()
        try:
            data = json.loads(raw.decode() or "{}")
        except (ValueError, UnicodeDecodeError):
            raise ValueError("Invalid JSON body")
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def authed(self, conn):
        cookie = self.headers.get("Cookie") or ""
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("session="):
                return valid_session(conn, part[len("session="):])
        return False

    def device_id(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            part = part.strip()
            if part.startswith("td_device="):
                return part[len("td_device="):]
        return None

    def require_auth(self, conn):
        if not self.authed(conn):
            self.send_json({"error": "Not logged in"}, 401)
            return False
        return True

    def serve_file(self, conn, node, inline):
        data = fetch_node_bytes(conn, node)
        mime = preview_mime(node) if inline else \
            (node["mime"] or "application/octet-stream")
        disposition = "inline" if inline else "attachment"
        start, end, status = 0, len(data) - 1, 200
        range_header = self.headers.get("Range") or ""
        if inline and range_header.startswith("bytes="):
            try:
                first, _, last = range_header[6:].partition("-")
                if first:
                    start = int(first)
                    end = int(last) if last else len(data) - 1
                elif last:  # suffix range: last N bytes
                    start = max(0, len(data) - int(last))
                end = min(end, len(data) - 1)
                if start > end or start >= len(data):
                    self.send_response(416)
                    self.send_header("Content-Range",
                                     "bytes */%d" % len(data))
                    self.end_headers()
                    return
                status = 206
            except ValueError:
                start, end, status = 0, len(data) - 1, 200
        chunk = data[start:end + 1]
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(chunk)))
        self.send_header("Content-Disposition",
                         "%s; filename*=UTF-8''%s"
                         % (disposition, quote(node["name"])))
        self.send_header("Access-Control-Allow-Origin", "*")
        if inline:
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "sandbox")
            if status == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d"
                                 % (start, end, len(data)))
        self.end_headers()
        self.wfile.write(chunk)

    def basic_authed(self, conn, write=False):
        """Addon token is read-only: it authenticates reads (DAV GET/
        PROPFIND, library/playlist) but never writes. Writes need the
        account password or a logged-in session."""
        header = self.headers.get("Authorization") or ""
        if header.startswith("Basic "):
            try:
                user, _, password = base64.b64decode(
                    header[6:]).decode().partition(":")
            except Exception:
                return False
            if user != get_setting(conn, "username"):
                return False
            if check_password(conn, password):
                return True
            return not write and check_addon_token(conn, password)
        if header.startswith("Bearer "):
            return not write and check_addon_token(conn, header[7:])
        return self.authed(conn)

    def dav_auth(self, conn, write=False):
        if self.basic_authed(conn, write=write):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="GramDrive"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def dav_propfind(self, conn, path):
        node = resolve_path(conn, path)
        if node is False:
            return self.send_json({"error": "Not found"}, 404)
        base = "/dav" + ("/" + path.strip("/") if path.strip("/") else "")
        entries = [(base + "/", node["name"] if node else "GramDrive",
                    True, 0, node["modified"] if node else int(time.time()))]
        if node is None or node["kind"] == "folder":
            parent = node["id"] if node else "root"
            for child in conn.execute(
                    "SELECT * FROM nodes WHERE parent_id=? "
                    "AND COALESCE(trashed_at,0)=0 ORDER BY name",
                    (parent,)).fetchall():
                href = base + "/" + quote(child["name"]) + \
                    ("/" if child["kind"] == "folder" else "")
                entries.append((href, child["name"],
                                child["kind"] == "folder",
                                child["size"] or 0, child["modified"]))
        body = ['<?xml version="1.0" encoding="utf-8"?>'
                '<d:multistatus xmlns:d="DAV:">']
        for href, name, is_dir, size, modified in entries:
            body.append(
                "<d:response><d:href>%s</d:href><d:propstat><d:prop>"
                "<d:displayname>%s</d:displayname>"
                "<d:resourcetype>%s</d:resourcetype>"
                "<d:getcontentlength>%d</d:getcontentlength>"
                "<d:getlastmodified>%s</d:getlastmodified>"
                "</d:prop><d:status>HTTP/1.1 200 OK</d:status>"
                "</d:propstat></d:response>" % (
                    xml_escape(href), xml_escape(name),
                    "<d:collection/>" if is_dir else "", size,
                    time.strftime("%a, %d %b %Y %H:%M:%S GMT",
                                  time.gmtime(modified or 0))))
        body.append("</d:multistatus>")
        raw = "".join(body).encode()
        self.send_response(207)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_mcp(self, conn, token):
        """Folder-scoped MCP server over HTTP JSON-RPC for AI clients.
        Read tools: list_files, list_tree, read_file (text),
        search_files. Write tools, all scoped inside the same folder:
        create_folder, upload_file (small, 1 MB cap), rename, move,
        trash (never hard delete), create_share, revoke_share.
        Paths are relative to the MCP folder; ".." and absolute paths
        are rejected, so nothing outside the folder is reachable.
        Every write is audit-logged."""
        row = conn.execute("SELECT * FROM mcp_servers WHERE token=?",
                           (token,)).fetchone()
        if not row:
            return self.send_json({"error": "Unknown MCP link"}, 404)
        folder = conn.execute("SELECT * FROM nodes WHERE id=?",
                              (row["node_id"],)).fetchone()
        if not folder or folder["trashed_at"]:
            return self.send_json({"error": "Folder gone"}, 404)
        mode = row["mode"] if row["mode"] in ("read", "write") else "read"
        req = self.read_json()
        method, req_id = req.get("method"), req.get("id")
        params = req.get("params") or {}
        if not isinstance(params, dict):
            params = {}

        def reply(result):
            return self.send_json({"jsonrpc": "2.0", "id": req_id,
                                   "result": result})

        def fail(code, message):
            return self.send_json({"jsonrpc": "2.0", "id": req_id,
                                   "error": {"code": code,
                                             "message": message}})
        if method == "initialize":
            return reply({
                "protocolVersion": params.get("protocolVersion",
                                              "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "gramdrive-" + folder["name"],
                               "version": "1.1.0"}})
        if method == "notifications/initialized":
            return self.send_json({"ok": True})
        tools = [
            {"name": "list_files",
             "description": "List files in this GramDrive folder",
             "inputSchema": {"type": "object", "properties": {}}},
            {"name": "list_tree",
             "description": "List every file and folder with its path "
                            "relative to this folder (use these paths "
                            "for the write tools)",
             "inputSchema": {"type": "object", "properties": {}}},
            {"name": "read_file",
             "description": "Read a text file by name from this folder",
             "inputSchema": {"type": "object",
                             "properties": {"name": {"type": "string"}},
                             "required": ["name"]}},
            {"name": "search_files",
             "description": "Search file names and indexed content",
             "inputSchema": {"type": "object",
                             "properties": {"query": {"type": "string"}},
                             "required": ["query"]}},
            {"name": "create_folder",
             "description": "Create a folder at a path relative to "
                            "this folder, e.g. notes/2027 (parent must "
                            "already exist)",
             "inputSchema": {"type": "object",
                             "properties": {"path": {"type": "string"}},
                             "required": ["path"]}},
            {"name": "upload_file",
             "description": "Create or replace a small file (1 MB cap) "
                            "at a relative path. Give content as text "
                            "or content_base64 for binary. Replacing "
                            "keeps the old content as a version.",
             "inputSchema": {"type": "object",
                             "properties": {
                                 "path": {"type": "string"},
                                 "content": {"type": "string"},
                                 "content_base64": {"type": "string"}},
                             "required": ["path"]}},
            {"name": "rename",
             "description": "Rename a file or folder at a relative "
                            "path (new_name is a plain name, no slashes)",
             "inputSchema": {"type": "object",
                             "properties": {"path": {"type": "string"},
                                            "new_name": {"type": "string"}},
                             "required": ["path", "new_name"]}},
            {"name": "move",
             "description": "Move a file or folder to another folder "
                            "inside this folder (destination is a "
                            "relative folder path, empty = this folder)",
             "inputSchema": {"type": "object",
                             "properties": {
                                 "path": {"type": "string"},
                                 "destination": {"type": "string"}},
                             "required": ["path", "destination"]}},
            {"name": "trash",
             "description": "Move a file or folder at a relative path "
                            "to Trash (recoverable there; there is no "
                            "permanent delete over MCP)",
             "inputSchema": {"type": "object",
                             "properties": {"path": {"type": "string"}},
                             "required": ["path"]}},
            {"name": "create_share",
             "description": "Create a share link for a file or folder "
                            "at a relative path. permission view "
                            "(default) or edit, expires_days default 7 "
                            "(0 = never), optional password.",
             "inputSchema": {"type": "object",
                             "properties": {
                                 "path": {"type": "string"},
                                 "permission": {"type": "string"},
                                 "expires_days": {"type": "number"},
                                 "password": {"type": "string"}},
                             "required": ["path"]}},
            {"name": "revoke_share",
             "description": "Revoke a share link by its token (only "
                            "shares of items inside this folder)",
             "inputSchema": {"type": "object",
                             "properties": {"token": {"type": "string"}},
                             "required": ["token"]}}]
        write_tools = {"create_folder", "upload_file", "rename",
                       "move", "trash", "create_share", "revoke_share"}
        if method == "tools/list":
            visible = tools if mode == "write" else [
                t for t in tools if t["name"] not in write_tools]
            return reply({"tools": visible})
        if method != "tools/call":
            return fail(-32601, "Unknown method")
        name = params.get("name")
        if name in write_tools and mode != "write":
            return fail(-32001, "This MCP link is readable only; "
                                "create a writeable link to make changes")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return fail(-32602, "arguments must be an object")
        members = [n for n in descendants(conn, folder)
                   if n["kind"] == "file" and not n["trashed_at"]]
        if name == "list_files":
            text = "\n".join(
                "%s (%d bytes)" % (n["name"], n["size"])
                for n in members) or "(empty folder)"
            return reply({"content": [{"type": "text", "text": text}],
                          "isError": False})
        if name == "search_files":
            q = str(args.get("query") or "").lower()
            hits = [n for n in members if q in n["name"].lower()
                    or q in (n["ocr_text"] or "").lower()]
            text = "\n".join(n["name"] for n in hits) or "No matches"
            return reply({"content": [{"type": "text", "text": text}],
                          "isError": False})
        if name == "read_file":
            target = next((n for n in members
                           if n["name"] == args.get("name")), None)
            if not target:
                return fail(-32602, "File not in this folder")
            if target["size"] > 512 * 1024:
                return fail(-32602, "File too large to read as text")
            text = fetch_node_bytes(conn, target).decode(
                "utf-8", "replace")
            return reply({"content": [{"type": "text", "text": text}],
                          "isError": False})

        # ---- scoped path resolution for tree + write tools ----
        def scoped():
            return {n["id"]: n for n in descendants(conn, folder)
                    if not n["trashed_at"]}

        def rel_path(node, by_id):
            parts, cur = [], node
            while cur["id"] != folder["id"]:
                parts.append(cur["name"])
                cur = by_id.get(cur["parent_id"])
                if cur is None:
                    return None
            return "/".join(reversed(parts))

        def resolve(path, by_id):
            """Relative path -> node inside the folder, or None.
            Empty path is the folder itself. '..', absolute paths and
            empty segments never resolve."""
            if path is None:
                return None
            path = str(path).strip()
            if path.startswith("/"):
                return None
            path = path.strip("/")
            if path in ("", "."):
                return folder
            if "\\" in path:
                return None
            cur = folder
            for seg in path.split("/"):
                if seg in ("", ".", ".."):
                    return None
                nxt = next((n for n in by_id.values()
                            if n["parent_id"] == cur["id"]
                            and n["name"] == seg), None)
                if nxt is None:
                    return None
                cur = nxt
            return cur

        def split_parent(path, by_id):
            """Relative path -> (parent node, leaf name) or (None, msg)."""
            path = str(path or "").strip()
            if path.startswith("/"):
                return None, "Paths are relative to this folder"
            path = path.strip("/")
            if not path or "\\" in path:
                return None, "Path required, no backslashes"
            parent_path, _, leaf = path.rpartition("/")
            if leaf in ("", ".", ".."):
                return None, "Bad name"
            parent = resolve(parent_path, by_id)
            if parent is None or parent["kind"] != "folder":
                return None, "Parent folder not in this folder"
            clash = next((n for n in by_id.values()
                          if n["parent_id"] == parent["id"]
                          and n["name"] == leaf), None)
            return (parent, leaf) if clash is None else (clash, leaf)

        def done(text, tool, detail):
            audit(conn, "mcp-write", "%s %s" % (tool, detail))
            mark_changed(conn)
            return reply({"content": [{"type": "text", "text": text}],
                          "isError": False})

        by_id = scoped()
        if name == "list_tree":
            lines = []
            for n in sorted(by_id.values(),
                            key=lambda x: rel_path(x, by_id) or ""):
                if n["id"] == folder["id"]:
                    continue
                rp = rel_path(n, by_id)
                if rp:
                    lines.append("%s %s%s" % (
                        "folder" if n["kind"] == "folder" else "file",
                        rp, "" if n["kind"] == "folder"
                        else " (%d bytes)" % n["size"]))
            text = "\n".join(lines) or "(empty folder)"
            return reply({"content": [{"type": "text", "text": text}],
                          "isError": False})
        if name == "create_folder":
            got, leaf = split_parent(args.get("path"), by_id)
            if got is None:
                return fail(-32602, leaf)
            if got["parent_id"] is not None and got["id"] != folder["id"] \
                    and got["name"] == leaf and \
                    resolve(str(args.get("path")).strip().strip("/"),
                            by_id) is not None:
                return fail(-32602, "Already exists")
            insert_node(conn, got["id"], leaf, "folder")
            conn.commit()
            return done("Created folder %s" % args.get("path"),
                        name, str(args.get("path")))
        if name == "upload_file":
            if args.get("content_base64") is not None:
                import base64
                try:
                    data = base64.b64decode(
                        str(args["content_base64"]), validate=True)
                except Exception:
                    return fail(-32602, "content_base64 is not valid "
                                        "base64")
            elif args.get("content") is not None:
                data = str(args["content"]).encode()
            else:
                return fail(-32602, "Give content or content_base64")
            if len(data) > 1024 * 1024:
                return fail(-32602, "Over the 1 MB MCP upload cap")
            got, leaf = split_parent(args.get("path"), by_id)
            if got is None:
                return fail(-32602, leaf)
            existing = got if got["name"] == leaf and \
                got["id"] != folder["id"] and \
                resolve(str(args.get("path")).strip().strip("/"),
                        by_id) is not None else None
            if existing is not None and existing["kind"] != "file":
                return fail(-32602, "A folder already has that name")
            file_id, message_id, chunks = store_file(conn, leaf, data)
            mime = mimetypes.guess_type(leaf)[0] or \
                "application/octet-stream"
            if existing is not None:
                snapshot_version(conn, existing, "MCP")
                conn.execute(
                    "UPDATE nodes SET tg_file_id=?, tg_message_id=?, "
                    "chunks=?, size=?, mime=?, hash=?, modified=? "
                    "WHERE id=?",
                    (file_id, message_id, chunks, len(data), mime,
                     hashlib.sha256(data).hexdigest(),
                     int(time.time()), existing["id"]))
                index_text(conn, existing["id"], leaf, data)
                verb = "Replaced"
            else:
                node_id = insert_node(
                    conn, got["id"], leaf, "file", file_id, message_id,
                    len(data), mime, chunks=chunks,
                    hash=hashlib.sha256(data).hexdigest())
                index_text(conn, node_id, leaf, data)
                verb = "Uploaded"
            conn.commit()
            return done("%s %s (%d bytes)" % (verb, args.get("path"),
                                              len(data)),
                        name, str(args.get("path")))
        if name == "rename":
            node = resolve(args.get("path"), by_id)
            new_name = str(args.get("new_name") or "").strip()
            if node is None or node["id"] == folder["id"]:
                return fail(-32602, "Not in this folder")
            if not new_name or "/" in new_name or "\\" in new_name:
                return fail(-32602, "Name required, no slashes")
            clash = next((n for n in by_id.values()
                          if n["parent_id"] == node["parent_id"]
                          and n["name"] == new_name
                          and n["id"] != node["id"]), None)
            if clash is not None:
                return fail(-32602, "That name is taken")
            conn.execute("UPDATE nodes SET name=?, modified=? WHERE id=?",
                         (new_name, int(time.time()), node["id"]))
            conn.commit()
            return done("Renamed %s to %s" % (args.get("path"), new_name),
                        name, "%s -> %s" % (args.get("path"), new_name))
        if name == "move":
            node = resolve(args.get("path"), by_id)
            dest = resolve(args.get("destination"), by_id)
            if node is None or node["id"] == folder["id"]:
                return fail(-32602, "Not in this folder")
            if dest is None or dest["kind"] != "folder":
                return fail(-32602, "Destination folder not in this "
                                    "folder")
            if dest["id"] in {d["id"] for d in
                              descendants(conn, node)}:
                return fail(-32602, "Cannot move a folder into itself "
                                    "or its own subfolder")
            clash = next((n for n in by_id.values()
                          if n["parent_id"] == dest["id"]
                          and n["name"] == node["name"]
                          and n["id"] != node["id"]), None)
            if clash is not None:
                return fail(-32602, "That name is taken there")
            conn.execute(
                "UPDATE nodes SET parent_id=?, modified=? WHERE id=?",
                (dest["id"], int(time.time()), node["id"]))
            conn.commit()
            return done("Moved %s to %s" % (
                args.get("path"), args.get("destination") or "."),
                name, "%s -> %s" % (args.get("path"),
                                    args.get("destination") or "."))
        if name == "trash":
            node = resolve(args.get("path"), by_id)
            if node is None or node["id"] == folder["id"]:
                return fail(-32602, "Not in this folder")
            now = int(time.time())
            for cur in descendants(conn, node):
                conn.execute("UPDATE nodes SET trashed_at=? WHERE id=?",
                             (now, cur["id"]))
            conn.commit()
            return done("Moved %s to Trash (recoverable there)"
                        % args.get("path"), name, str(args.get("path")))
        if name == "create_share":
            node = resolve(args.get("path"), by_id)
            if node is None:
                return fail(-32602, "Not in this folder")
            try:
                days = float(args.get("expires_days", 7))
            except (TypeError, ValueError):
                return fail(-32602, "expires_days must be a number")
            if days < 0:
                return fail(-32602, "expires_days cannot be negative")
            expires = int(time.time() + days * 86400) if days > 0 else 0
            salt = digest = None
            if args.get("password"):
                salt, digest = hash_password(str(args["password"]))
            share_token = secrets.token_urlsafe(24)
            permission = ("edit" if args.get("permission") == "edit"
                          else "view")
            conn.execute(
                "INSERT INTO shares (token, node_id, expires, "
                "pw_salt, pw_hash, created, permission) "
                "VALUES (?,?,?,?,?,?,?)",
                (share_token, node["id"], expires, salt, digest,
                 int(time.time()), permission))
            conn.commit()
            return done("Share link /s/%s (%s, %s)" % (
                share_token, permission,
                "never expires" if not expires else
                "expires in %g day(s)" % days),
                name, str(args.get("path") or "."))
        if name == "revoke_share":
            share = conn.execute(
                "SELECT * FROM shares WHERE token=?",
                (str(args.get("token") or ""),)).fetchone()
            if not share or share["node_id"] not in by_id:
                return fail(-32602, "Share not found in this folder")
            conn.execute("DELETE FROM shares WHERE token=?",
                         (share["token"],))
            conn.commit()
            return done("Share revoked", name,
                        rel_path(by_id[share["node_id"]], by_id) or ".")
        return fail(-32601, "Unknown tool")

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("DAV", "1, 2")
        self.send_header("Allow", "OPTIONS, GET, PUT, DELETE, MKCOL, "
                                  "PROPFIND, MOVE")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods",
                         "GET, PUT, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_PROPFIND(self):
        conn = db()
        try:
            if not self.dav_auth(conn):
                return
            path = urlparse(self.path).path
            if not path.startswith("/dav"):
                return self.send_json({"error": "Not found"}, 404)
            from urllib.parse import unquote
            self.dav_propfind(conn, unquote(path[4:]))
        finally:
            conn.close()

    def do_PUT(self):
        self.normalize_legacy_path()
        conn = db()
        try:
            if urlparse(self.path).path.startswith("/opener/save/"):
                pass  # token checked below
            elif not self.dav_auth(conn, write=True):
                return
            from urllib.parse import unquote
            path = unquote(urlparse(self.path).path)
            if path.startswith("/opener/save/"):
                node = opener_node(conn, path[len("/opener/save/"):])
                if not node:
                    return self.send_json(
                        {"error": "Link expired; reopen from GramDrive"}, 403)
                data = self.read_body()
                if len(data) > MAX_UPLOAD_BYTES:
                    return self.send_json({"error": "Over upload limit"}, 413)
                snapshot_version(conn, node, "Opener")
                file_id, message_id, chunks = store_file(
                    conn, node["name"], data)
                conn.execute(
                    "UPDATE nodes SET tg_file_id=?, tg_message_id=?, "
                    "chunks=?, size=?, hash=?, modified=? WHERE id=?",
                    (file_id, message_id, chunks, len(data),
                     hashlib.sha256(data).hexdigest(),
                     int(time.time()), node["id"]))
                index_text(conn, node["id"], node["name"], data)
                conn.commit()
                audit(conn, "upload", node["name"] + " saved back (Opener)")
                mark_changed(conn)
                return self.send_json({"ok": True, "size": len(data)})
            if not path.startswith("/dav/"):
                return self.send_json({"error": "Not found"}, 404)
            rel = path[5:]
            parent_path, _, name = rel.rpartition("/")
            data = self.read_body()
            if len(data) > MAX_UPLOAD_BYTES:
                return self.send_json({"error": "Over upload limit"}, 413)
            if not name:
                return self.send_json({"error": "File name required"}, 400)
            parent = ensure_path(conn, parent_path)
            existing = conn.execute(
                "SELECT * FROM nodes WHERE parent_id=? AND name=? "
                "AND COALESCE(trashed_at,0)=0", (parent, name)).fetchone()
            # Store the new bytes FIRST: if Telegram fails, the old
            # file must still be there, not deleted-then-lost.
            file_id, message_id, chunks = store_file(conn, name, data)
            if existing:
                permanent_delete(conn, existing)
            node_id = insert_node(
                conn, parent, name, "file", file_id, message_id, len(data),
                mimetypes.guess_type(name)[0] or "application/octet-stream",
                chunks=chunks, hash=hashlib.sha256(data).hexdigest())
            index_text(conn, node_id, name, data)
            conn.commit()
            audit(conn, "upload", name + " (WebDAV)")
            mark_changed(conn)
            self.send_response(201)
            self.send_header("Content-Length", "0")
            self.end_headers()
        finally:
            conn.close()

    def do_MKCOL(self):
        conn = db()
        try:
            if not self.dav_auth(conn, write=True):
                return
            from urllib.parse import unquote
            path = unquote(urlparse(self.path).path)
            if not path.startswith("/dav/"):
                return self.send_json({"error": "Not found"}, 404)
            ensure_path(conn, path[5:])
            mark_changed(conn)
            self.send_response(201)
            self.send_header("Content-Length", "0")
            self.end_headers()
        finally:
            conn.close()

    def do_DELETE(self):
        conn = db()
        try:
            if not self.dav_auth(conn, write=True):
                return
            from urllib.parse import unquote
            path = unquote(urlparse(self.path).path)
            if not path.startswith("/dav/"):
                return self.send_json({"error": "Not found"}, 404)
            node = resolve_path(conn, path[5:])
            if not node:
                return self.send_json({"error": "Not found"}, 404)
            now = int(time.time())
            for cur in descendants(conn, node):
                conn.execute("UPDATE nodes SET trashed_at=? WHERE id=?",
                             (now, cur["id"]))
            conn.commit()
            audit(conn, "trash", node["name"] + " (WebDAV)")
            mark_changed(conn)
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
        finally:
            conn.close()

    def do_MOVE(self):
        conn = db()
        try:
            if not self.dav_auth(conn, write=True):
                return
            from urllib.parse import unquote
            path = unquote(urlparse(self.path).path)
            dest = unquote(urlparse(
                self.headers.get("Destination") or "").path)
            if not path.startswith("/dav/") or not dest.startswith("/dav/"):
                return self.send_json({"error": "Bad destination"}, 400)
            node = resolve_path(conn, path[5:])
            if not node:
                return self.send_json({"error": "Not found"}, 404)
            parent_path, _, name = dest[5:].rpartition("/")
            if not name:
                return self.send_json({"error": "Bad destination"}, 400)
            parent = ensure_path(conn, parent_path)
            if parent == node["id"] or parent in {
                    d["id"] for d in descendants(conn, node)}:
                return self.send_json(
                    {"error": "Cannot move a folder into itself"}, 400)
            clash = conn.execute(
                "SELECT * FROM nodes WHERE parent_id=? AND name=? "
                "AND id<>? AND COALESCE(trashed_at,0)=0",
                (parent, name, node["id"])).fetchone()
            if clash:
                return self.send_json(
                    {"error": "Destination already exists"}, 409)
            conn.execute("UPDATE nodes SET parent_id=?, name=?, "
                         "modified=? WHERE id=?",
                         (parent, name, int(time.time()), node["id"]))
            conn.commit()
            mark_changed(conn)
            self.send_response(201)
            self.send_header("Content-Length", "0")
            self.end_headers()
        finally:
            conn.close()

    # -- routing --
    def normalize_legacy_path(self):
        # Pre-rename links keep working: old editor routes map to openers.
        legacy = {"/craft-app/wordcraft": "/opener-app/document",
                  "/craft-app/gridcraft": "/opener-app/spreadsheet",
                  "/craft-app/pdfcraft": "/opener-app/pdf",
                  "/craft-app/deskcraft": "/opener-app/ppt",
                  "/craft-app/filmcraft": "/opener-app/video"}
        path, sep, query = self.path.partition("?")
        for old, new in legacy.items():
            if path == old:
                path = new
                break
        else:
            if path.startswith("/api/craft/"):
                path = "/api/opener/" + path[len("/api/craft/"):]
            elif path.startswith("/craft/"):
                path = "/opener/" + path[len("/craft/"):]
        self.path = path + sep + query

    def do_GET(self):
        self.normalize_legacy_path()
        parsed = urlparse(self.path)
        path, qs = parsed.path, parse_qs(parsed.query)
        conn = db()
        try:
            if path.startswith("/static/"):
                name = os.path.basename(path)
                name = {"craft.css": "opener.css",
                        "craft.js": "opener.js"}.get(name, name)
                if name not in ("style.css", "app.js", "opener.css",
                                "opener.js", "share.css", "share.js"):
                    return self.send_json({"error": "Not found"}, 404)
                with open(os.path.join(BASE_DIR, "static", name),
                          "rb") as fh:
                    body = fh.read()
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "text/css; charset=utf-8" if name.endswith(".css")
                    else "text/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/":
                return self.send_html(PAGE)
            if path == "/api/state":
                configured = bool(get_setting(conn, "username"))
                return self.send_json({
                    "configured": configured,
                    "logged_in": configured and self.authed(conn),
                    # Identity only for a logged-in session; an
                    # unauthenticated caller learns nothing but
                    # whether setup is done.
                    "username": get_setting(conn, "username")
                    if configured and self.authed(conn) else None,
                    "full_name": (get_setting(conn, "full_name") or
                                  get_setting(conn, "username"))
                    if configured and self.authed(conn) else None,
                    # Fresh install on a shifted server: offer the link
                    # from sheets-sync.txt in signup, already filled in.
                    # Prefill only for a local signup: the link is a
                    # backup read/write credential, never broadcast.
                    "sheets_url": "" if configured or
                    self.client_address[0] not in
                    ("127.0.0.1", "::1") else
                    read_sheets_sync_file(),
                    "sheets_url_source": "" if configured else
                    ("sheets-sync.txt" if read_sheets_sync_file()
                     else "")})
            if path.startswith("/dav"):
                if not self.dav_auth(conn):
                    return
                from urllib.parse import unquote
                node = resolve_path(conn, unquote(path[4:]))
                if not node or node["kind"] != "file":
                    return self.send_json({"error": "Not found"}, 404)
                return self.serve_file(conn, node, inline=True)
            if path == "/addons":
                if not self.require_auth(conn):
                    return
                return self.send_json({"addons": {
                    "webdav": {"url": "/dav/", "auth": "username + password",
                               "works_with": ["rclone", "Nextcloud "
                                              "external storage", "Kodi"]},
                    "media_library": {"url": "/addons/library",
                                      "playlist": "/addons/playlist.m3u",
                                      "works_with": ["Plex via rclone "
                                                     "mount", "Kodi"]},
                    "photos": {"url": "/addons/photos",
                               "works_with": ["Immich external library "
                                              "via WebDAV mount"]},
                    "jellyfin": {"strm_zip": "/addons/jellyfin.zip",
                                 "webdav_read_only": "/dav/",
                                 "auth": "username + addon token"},
                    "import": {"providers": ["gdrive", "onedrive"],
                               "auth": "your own OAuth access token, "
                                       "never stored"},
                    "opener": {k: {"label": v[0],
                                  "extensions": sorted(v[1])}
                              for k, v in OPENERS.items()},
                    "ocr_search": {"url": "/api/search?q=...&ocr=1",
                                   "tesseract_installed":
                                       bool(shutil.which("tesseract"))}}})
            if path in ("/addons/library", "/addons/photos"):
                if not self.basic_authed(conn):
                    return self.send_json({"error": "Not logged in"}, 401)
                rows = conn.execute(
                    "SELECT * FROM nodes WHERE kind='file' "
                    "AND COALESCE(trashed_at,0)=0").fetchall()
                items = []
                for r in rows:
                    cat = file_category(r["name"], r["mime"])
                    if path == "/addons/photos" and cat != "photos":
                        continue
                    if path == "/addons/photos":
                        parent = conn.execute(
                            "SELECT immich_sync FROM nodes WHERE id=?",
                            (r["parent_id"],)).fetchone()
                        mode = parent["immich_sync"] if parent else ""
                        if mode in ("videos", "off"):
                            continue
                    if False:
                        continue
                    if path == "/addons/library" and cat not in \
                            ("video", "music", "photos"):
                        continue
                    items.append({"name": r["name"],
                                  "path": node_path(conn, r),
                                  "size": r["size"], "category": cat,
                                  "stream": "/dav/" + quote(
                                      node_path(conn, r))})
                return self.send_json({"items": items})
            if path == "/addons/playlist.m3u":
                if not self.basic_authed(conn):
                    return self.send_json({"error": "Not logged in"}, 401)
                lines = ["#EXTM3U"]
                for r in conn.execute(
                        "SELECT * FROM nodes WHERE kind='file' "
                        "AND COALESCE(trashed_at,0)=0").fetchall():
                    if file_category(r["name"], r["mime"]) in \
                            ("video", "music"):
                        lines.append("#EXTINF:-1," + r["name"])
                        lines.append("/dav/" + quote(node_path(conn, r)))
                raw = ("\n".join(lines) + "\n").encode()
                self.send_response(200)
                self.send_header("Content-Type", "audio/x-mpegurl")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/api/subtitle":
                if not self.require_auth(conn):
                    return
                node = conn.execute(
                    "SELECT * FROM nodes WHERE id=? "
                    "AND COALESCE(trashed_at,0)=0",
                    (qs.get("id", [""])[0],)).fetchone()
                sub = find_subtitle(conn, node) if node else None
                if not sub:
                    return self.send_json({"error": "No subtitles"}, 404)
                raw = to_vtt(sub["name"],
                             fetch_node_bytes(conn, sub)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/vtt; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/addons/jellyfin.zip":
                if not self.basic_authed(conn):
                    return self.send_json({"error": "Not logged in"}, 401)
                host = self.headers.get("Host") or "localhost:8080"
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as zf:
                    for r in conn.execute(
                            "SELECT * FROM nodes WHERE kind='file' "
                            "AND COALESCE(trashed_at,0)=0").fetchall():
                        if file_category(r["name"], r["mime"]) != "video":
                            continue
                        rel = node_path(conn, r)
                        zf.writestr(
                            os.path.splitext(rel)[0] + ".strm",
                            "http://%s/dav/%s\n" % (host, quote(rel)))
                        sub = find_subtitle(conn, r)
                        if sub:
                            zf.writestr(
                                os.path.splitext(rel)[0]
                                + os.path.splitext(sub["name"])[1],
                                fetch_node_bytes(conn, sub))
                raw = buf.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition",
                                 'attachment; filename="jellyfin-strm.zip"')
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/api/opener/open":
                if not self.require_auth(conn):
                    return
                node = conn.execute(
                    "SELECT * FROM nodes WHERE id=? "
                    "AND COALESCE(trashed_at,0)=0",
                    (qs.get("id", [""])[0],)).fetchone()
                if not node or node["kind"] != "file":
                    return self.send_json({"error": "Not found"}, 404)
                key, label = opener_for(node["name"])
                if not key:
                    return self.send_json(
                        {"error": "No bundled editor for this file "
                                  "type"}, 400)
                if True:  # bundled editors only, integrated directly
                    audit(conn, "download",
                          node["name"] + " opened in bundled " + label)
                    self.send_response(302)
                    self.send_header(
                        "Location",
                        "/opener-app/%s?id=%s" % (key, node["id"]))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            if path.startswith("/opener-app/"):
                if not self.require_auth(conn):
                    return
                raw = OPENER_PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/api/opener/text":
                if not self.require_auth(conn):
                    return
                node = conn.execute(
                    "SELECT * FROM nodes WHERE id=? "
                    "AND COALESCE(trashed_at,0)=0",
                    (qs.get("id", [""])[0],)).fetchone()
                if not node or node["kind"] != "file":
                    return self.send_json({"error": "Not found"}, 404)
                name = node["name"]
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                if ext in ("docx", "pptx"):
                    data = fetch_node_bytes(conn, node)
                    note = ("Editing extracted text; saving writes a fresh "
                            ".docx with the same paragraphs."
                            if ext == "docx" else
                            "Slide text shown for editing; saving stores "
                            "the edited text back as a .txt beside the "
                            "original format is not rewritten.")
                    return self.send_json(
                        {"name": name, "text": office_text(name, data),
                         "note": note,
                         "author": get_setting(conn, "full_name")
                         or get_setting(conn, "username") or "Me"})
                if ext in ("txt", "md", "csv", "rtf", "log"):
                    data = fetch_node_bytes(conn, node)
                    return self.send_json(
                        {"name": name,
                         "text": data.decode("utf-8", "replace"),
                         "author": get_setting(conn, "full_name")
                         or get_setting(conn, "username") or "Me"})
                return self.send_json(
                    {"name": name, "text": "",
                     "author": get_setting(conn, "full_name")
                     or get_setting(conn, "username") or "Me"})
            if path.startswith("/opener/stream/"):
                node = opener_node(conn, path[len("/opener/stream/"):])
                if not node:
                    return self.send_json(
                        {"error": "Link expired; reopen from GramDrive"}, 403)
                return self.serve_file(conn, node, inline=True)
            if path in ("/api/versions", "/api/comments",
                        "/api/collab/presence"):
                if not self.require_auth(conn):
                    return
                node_id = qs.get("id", [""])[0]
                if path == "/api/versions":
                    rows = conn.execute(
                        "SELECT id, size, hash, author, created FROM "
                        "versions WHERE node_id=? ORDER BY created DESC",
                        (node_id,)).fetchall()
                    return self.send_json(
                        {"versions": [dict(r) for r in rows]})
                if path == "/api/comments":
                    rows = conn.execute(
                        "SELECT id, author, body, resolved, created FROM "
                        "comments WHERE node_id=? ORDER BY created",
                        (node_id,)).fetchall()
                    return self.send_json(
                        {"comments": [dict(r) for r in rows]})
                return self.send_json(
                    {"presence": active_presence(node_id)})
            if path.startswith("/opener/comments/"):
                node = opener_node(conn, path[len("/opener/comments/"):])
                if not node:
                    return self.send_json({"error": "Link expired"}, 403)
                rows = conn.execute(
                    "SELECT id, author, body, resolved, created FROM "
                    "comments WHERE node_id=? ORDER BY created",
                    (node["id"],)).fetchall()
                return self.send_json(
                    {"comments": [dict(r) for r in rows],
                     "presence": active_presence(node["id"])})
            if path in ("/api/home", "/api/recents", "/api/starred",
                        "/api/immich", "/api/devices",
                        "/api/shared-with-me"):
                if not self.require_auth(conn):
                    return
                def clean(rows):
                    out = []
                    for r in rows:
                        entry = dict(r)
                        entry.pop("ocr_text", None)
                        out.append(entry)
                    return out
                if path == "/api/recents":
                    rows = conn.execute(
                        "SELECT * FROM nodes WHERE kind='file' AND "
                        "COALESCE(trashed_at,0)=0 ORDER BY modified DESC "
                        "LIMIT 50").fetchall()
                    return self.send_json({"nodes": clean(rows)})
                if path == "/api/starred":
                    rows = conn.execute(
                        "SELECT * FROM nodes WHERE starred=1 AND "
                        "COALESCE(trashed_at,0)=0 ORDER BY modified DESC"
                    ).fetchall()
                    return self.send_json({"nodes": clean(rows)})
                if path == "/api/immich":
                    rows = conn.execute(
                        "SELECT * FROM nodes WHERE kind='file' AND "
                        "COALESCE(trashed_at,0)=0 ORDER BY created DESC"
                    ).fetchall()
                    media = [r for r in rows if file_category(
                        r["name"], r["mime"]) in ("photos", "video")]
                    nodes = clean(media)
                    tags = {}
                    for t in conn.execute("SELECT * FROM media_tags"):
                        tags.setdefault(t["node_id"], []).append(
                            {"kind": t["kind"], "name": t["name"]})
                    for n in nodes:
                        n["tags"] = tags.get(n["id"], [])
                    albums = {}
                    for n in nodes:
                        albums[n.get("parent_id")] = \
                            albums.get(n.get("parent_id"), 0) + 1
                    album_list = []
                    for pid, count in albums.items():
                        row = conn.execute(
                            "SELECT name FROM nodes WHERE id=?",
                            (pid,)).fetchone() if pid else None
                        album_list.append({
                            "id": pid, "count": count,
                            "name": row["name"] if row else "My Drive"})
                    people = sorted({t["name"] for v in tags.values()
                                     for t in v if t["kind"] == "people"})
                    pets = sorted({t["name"] for v in tags.values()
                                   for t in v if t["kind"] == "pets"})
                    places = sorted({n["place"] for n in nodes
                                     if n.get("place")})
                    return self.send_json({
                        "nodes": nodes, "albums": album_list,
                        "people": people, "pets": pets, "places": places})
                if path == "/api/devices":
                    current_id = record_device(
                        conn, self.headers.get("User-Agent"))
                    devices = []
                    for d in conn.execute(
                            "SELECT * FROM devices ORDER BY last_seen DESC"):
                        uploads = conn.execute(
                            "SELECT id, name, size, created FROM nodes "
                            "WHERE device=? AND COALESCE(trashed_at,0)=0 "
                            "ORDER BY created DESC LIMIT 50",
                            (d["id"],)).fetchall()
                        entry = dict(d)
                        entry.pop("ua", None)
                        entry["uploads"] = [dict(u) for u in uploads]
                        entry["current"] = d["id"] == current_id
                        devices.append(entry)
                    return self.send_json(
                        {"devices": devices},
                        cookie="td_device=%s; Path=/; SameSite=Lax; "
                               "Max-Age=31536000" % current_id)
                if path == "/api/shared-with-me":
                    rows = conn.execute(
                        "SELECT shares.token, shares.expires, "
                        "shares.permission, shares.created, nodes.name, "
                        "nodes.kind FROM shares JOIN nodes ON "
                        "nodes.id=shares.node_id ORDER BY shares.created DESC"
                    ).fetchall()
                    return self.send_json({"shares": [
                        {**dict(r), "path": "/s/" + r["token"]}
                        for r in rows]})
                # /api/home
                recents = conn.execute(
                    "SELECT * FROM nodes WHERE kind='file' AND "
                    "COALESCE(trashed_at,0)=0 ORDER BY modified DESC "
                    "LIMIT 12").fetchall()
                starred = conn.execute(
                    "SELECT * FROM nodes WHERE starred=1 AND "
                    "COALESCE(trashed_at,0)=0 ORDER BY modified DESC "
                    "LIMIT 12").fetchall()
                return self.send_json({"recents": clean(recents),
                                       "starred": clean(starred)})
            if path.startswith("/mcp/"):
                token = path[len("/mcp/"):]
                row = conn.execute(
                    "SELECT * FROM mcp_servers WHERE token=?",
                    (token,)).fetchone()
                if not row:
                    return self.send_json({"error": "Unknown MCP link"}, 404)
                folder = conn.execute(
                    "SELECT * FROM nodes WHERE id=?",
                    (row["node_id"],)).fetchone()
                mode = row["mode"] if row["mode"] in ("read", "write") \
                    else "read"
                tools = ["list_files", "list_tree", "read_file",
                         "search_files"]
                if mode == "write":
                    tools += ["create_folder", "upload_file", "rename",
                              "move", "trash", "create_share",
                              "revoke_share"]
                return self.send_json({
                    "name": "gramdrive-" + (folder["name"] if folder
                                            else "folder"),
                    "mode": "writeable" if mode == "write" else "readable",
                    "transport": "streamable-http (POST JSON-RPC to "
                                 "this URL)",
                    "tools": tools})
            if path == "/api/folders":
                if not self.require_auth(conn):
                    return
                rows = conn.execute(
                    "SELECT id, parent_id, name FROM nodes "
                    "WHERE kind='folder' AND COALESCE(trashed_at,0)=0"
                ).fetchall()
                by_id = {r["id"]: r for r in rows}
                def folder_path(r):
                    parts = [r["name"]]
                    seen = {r["id"]}
                    while r["parent_id"] in by_id and \
                            r["parent_id"] not in seen:
                        r = by_id[r["parent_id"]]
                        seen.add(r["id"])
                        parts.append(r["name"])
                    return " / ".join(reversed(parts))
                return self.send_json({"folders": sorted(
                    ({"id": r["id"], "path": folder_path(r)}
                     for r in rows), key=lambda f: f["path"].lower())})
            if path == "/api/list":
                if not self.require_auth(conn):
                    return
                parent = qs.get("parent", ["root"])[0]
                rows = conn.execute(
                    "SELECT * FROM nodes WHERE parent_id=? "
                    "AND COALESCE(trashed_at,0)=0 "
                    "ORDER BY kind DESC, name COLLATE NOCASE", (parent,)).fetchall()
                out = []
                for r in rows:
                    entry = dict(r); entry.pop("ocr_text", None)
                    out.append(entry)
                return self.send_json({"nodes": out})
            if path == "/api/search":
                if not self.require_auth(conn):
                    return
                q = "%" + qs.get("q", [""])[0] + "%"
                if qs.get("ocr", [""])[0] == "1":
                    rows = conn.execute(
                        "SELECT * FROM nodes WHERE COALESCE(trashed_at,0)=0 "
                        "AND (name LIKE ? OR ocr_text LIKE ?) "
                        "ORDER BY kind DESC, name COLLATE NOCASE",
                        (q, q)).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM nodes WHERE name LIKE ? "
                        "AND COALESCE(trashed_at,0)=0 "
                        "ORDER BY kind DESC, name COLLATE NOCASE",
                        (q,)).fetchall()
                wanted = qs.get("type", ["all"])[0]
                out = []
                for r in rows:
                    if wanted == "folders" and r["kind"] != "folder":
                        continue
                    if wanted == "files" and r["kind"] != "file":
                        continue
                    if wanted in ("photos", "video", "documents",
                                  "music") and (
                            r["kind"] != "file" or file_category(
                                r["name"], r["mime"]) != wanted):
                        continue
                    entry = dict(r)
                    entry.pop("ocr_text", None)
                    out.append(entry)
                return self.send_json({"nodes": out})
            if path == "/api/stats":
                if not self.require_auth(conn):
                    return
                cats = {c: {"count": 0, "size": 0} for c in
                        ("video", "photos", "documents", "music", "other")}
                total = trash_size = trash_count = 0
                for r in conn.execute(
                        "SELECT * FROM nodes WHERE kind='file'").fetchall():
                    if r["trashed_at"]:
                        trash_size += r["size"] or 0; trash_count += 1
                        continue
                    cat = file_category(r["name"], r["mime"])
                    cats[cat]["count"] += 1
                    cats[cat]["size"] += r["size"] or 0
                    total += r["size"] or 0
                return self.send_json({"total": total, "categories": cats,
                                       "trash_size": trash_size,
                                       "trash_count": trash_count})
            if path == "/api/duplicates":
                if not self.require_auth(conn):
                    return
                groups = find_duplicates(conn)
                return self.send_json({
                    "groups": groups,
                    "wasted": sum(g["wasted"] for g in groups)})
            if path == "/api/trash":
                if not self.require_auth(conn):
                    return
                purge_old_trash(conn)
                rows = conn.execute(
                    "SELECT * FROM nodes WHERE COALESCE(trashed_at,0)>0 "
                    "ORDER BY trashed_at DESC").fetchall()
                trashed_ids = {r["id"] for r in rows}
                top = []
                for r in rows:
                    if r["parent_id"] in trashed_ids:
                        continue
                    entry = dict(r)
                    entry["days_left"] = max(0, TRASH_RETENTION_DAYS - int(
                        (time.time() - (r["trashed_at"] or 0)) // 86400))
                    top.append(entry)
                return self.send_json(
                    {"nodes": top, "retention_days": TRASH_RETENTION_DAYS})
            if path == "/api/audit":
                if not self.require_auth(conn):
                    return
                rows = conn.execute(
                    "SELECT ts,event,detail FROM audit ORDER BY id DESC "
                    "LIMIT 200").fetchall()
                return self.send_json({"entries": [dict(r) for r in rows]})
            if path in ("/api/download", "/api/preview"):
                if not self.require_auth(conn):
                    return
                node = conn.execute("SELECT * FROM nodes WHERE id=?",
                                    (qs.get("id", [""])[0],)).fetchone()
                if not node or node["kind"] != "file" or node["trashed_at"]:
                    return self.send_json({"error": "File not found"}, 404)
                if path == "/api/download":
                    audit(conn, "download", node["name"])
                return self.serve_file(conn, node,
                                       inline=path == "/api/preview")
            if path.startswith("/s/") and (path.endswith("/download")
                                           or path.endswith("/preview")):
                inline = path.endswith("/preview")
                token = path[3:].rsplit("/", 1)[0]
                share, node = get_share(conn, token)
                if not share:
                    return self.send_json(
                        {"error": "This share link is invalid or expired"},
                        404)
                if share["pw_hash"] and not share_unlocked(
                        conn, token, self.headers.get("Cookie")):
                    return self.send_json(
                        {"error": "This share is password protected"}, 401)
                items = share_items(conn, node)
                try:
                    index = int(qs.get("i", ["0"])[0])
                    if index < 0:
                        raise IndexError(index)
                    target = items[index][0]
                except (ValueError, IndexError):
                    return self.send_json({"error": "File not found"}, 404)
                if not inline:
                    audit(conn, "share-download", target["name"])
                return self.serve_file(conn, target, inline=inline)
            if path.startswith("/s/"):
                return self.send_html(SHARE_PAGE)
            if path.startswith("/api/share/"):
                token = path[len("/api/share/"):]
                share, node = get_share(conn, token)
                if not share:
                    return self.send_json(
                        {"error": "This share link is invalid or expired"},
                        404)
                if share["pw_hash"] and not share_unlocked(
                        conn, token, self.headers.get("Cookie")):
                    return self.send_json({"name": node["name"],
                                           "kind": node["kind"],
                                           "password_required": True})
                items = share_items(conn, node)
                return self.send_json({
                    "name": node["name"], "kind": node["kind"],
                    "password_required": False,
                    "expires": share["expires"] or None,
                    "permission": share["permission"] or "view",
                    "items": share_tree(conn, node)})
            if path == "/api/shares":
                if not self.require_auth(conn):
                    return
                rows = conn.execute(
                    "SELECT s.token, s.expires, s.pw_hash, s.created, "
                    "n.name, n.kind FROM shares s "
                    "LEFT JOIN nodes n ON n.id = s.node_id "
                    "ORDER BY s.created DESC").fetchall()
                return self.send_json({"shares": [{
                    "token": r["token"], "name": r["name"],
                    "kind": r["kind"], "expires": r["expires"] or None,
                    "has_password": bool(r["pw_hash"]),
                    "created": r["created"]} for r in rows]})
            if path == "/api/immich-remote":
                if not self.require_auth(conn):
                    return
                return self.send_json(immich_remote(conn))
            if path == "/api/immich-remote/thumb":
                if not self.require_auth(conn):
                    return
                asset = (qs.get("id") or [""])[0]
                data, ctype = immich_thumb(conn, asset)
                if data is None:
                    return self.send_json(
                        {"error": "Immich thumbnail unavailable"}, 502)
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "private, max-age=3600")
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/mcp/list":
                if not self.require_auth(conn):
                    return
                rows = conn.execute(
                    "SELECT m.token, m.created, m.mode, n.name "
                    "FROM mcp_servers m "
                    "LEFT JOIN nodes n ON n.id=m.node_id "
                    "ORDER BY m.created DESC").fetchall()
                return self.send_json({"servers": [
                    {"path": "/mcp/" + r["token"],
                     "folder": r["name"] or "(deleted)",
                     "mode": "writeable" if r["mode"] == "write"
                     else "readable",
                     "created": r["created"]} for r in rows]})
            if path == "/api/settings":
                if not self.require_auth(conn):
                    return
                return self.send_json({
                    "username": get_setting(conn, "username"),
                    "full_name": get_setting(conn, "full_name") or
                    get_setting(conn, "username"),
                    "user_id": get_setting(conn, "user_id"),
                    "chat_id": get_setting(conn, "chat_id") or "",
                    "bot_configured": bool(get_setting(conn, "bot_token")),
                    "auto_backup": auto_backup_enabled(conn),
                    "auto_update": auto_update_enabled(conn),
                    "version": VERSION,
                    "sheets_url": sheets_backup_url(conn),
                    "sheets_url_source": sheets_url_source(conn),
                    "opener_urls": {
                        k: get_setting(conn, k + "_url", "") or
                        get_setting(conn, LEGACY_OPENER_KEYS.get(k, k)
                                    + "_url", "")
                        for k in OPENERS},
                    "immich_url": get_setting(conn, "immich_url", ""),
                    "immich_key_configured": bool(
                        get_setting(conn, "immich_api_key")),
                    "last_backup_at": int(float(
                        get_setting(conn, "last_backup_at") or 0)),
                    "last_backup_error":
                        get_setting(conn, "last_backup_error") or ""})
            return self.send_json({"error": "Not found"}, 404)
        except Exception as exc:
            return self.send_json({"error": str(exc)}, 500)
        finally:
            conn.close()

    def do_POST(self):
        self.normalize_legacy_path()
        path = urlparse(self.path).path
        conn = db()
        try:
            if path == "/api/setup":
                if get_setting(conn, "username"):
                    return self.send_json({"error": "Already set up"}, 409)
                data = self.read_json()
                full_name = str(data.get("full_name") or "").strip()
                username = str(data.get("username") or "").strip() \
                    or full_name
                password = str(data.get("password") or "")
                user_id = str(data.get("user_id") or "").strip()
                bot_token = str(data.get("bot_token") or "").strip()
                chat_id = str(data.get("chat_id") or "").strip()
                sheets_url = str(data.get("sheets_url") or "").strip() \
                    or read_sheets_sync_file()
                if not username or len(password) < 8 or not user_id or not bot_token:
                    return self.send_json({"error": "Username, a password of 8+ "
                                           "characters, user id and bot token "
                                           "are all required"}, 400)
                salt, digest = hash_password(password)
                for k, v in [("username", username),
                             ("full_name", full_name or username),
                             ("user_id", user_id),
                             ("bot_token", bot_token), ("chat_id", chat_id),
                             ("sheets_url", sheets_url),
                             ("pw_salt", salt), ("pw_hash", digest)]:
                    set_setting(conn, k, v)
                conn.commit()
                if sheets_url:
                    write_sheets_sync_file(sheets_url)
                # Verify the bot token works before finishing setup.
                try:
                    me = tg_call(conn, "getMe")
                except Exception as exc:
                    conn.execute("DELETE FROM settings")
                    conn.commit()
                    return self.send_json({"error": "Bot check failed: %s" % exc}, 400)
                # Fresh install with an existing channel: pull the pinned
                # backup in now, before the first backup would pin an
                # empty index over it.
                try:
                    existing = fetch_sheets_backup(conn) \
                        or fetch_last_backup(conn)
                    if existing and existing.get("nodes"):
                        apply_backup_nodes(conn, existing)
                        conn.commit()
                        print("GramDrive setup: restored %d item(s) "
                              "from pinned backup"
                              % len(existing["nodes"]), flush=True)
                except Exception as exc:
                    print("GramDrive setup: pinned backup restore "
                          "skipped: %s" % exc, flush=True)
                mark_changed(conn)
                device_id = record_device(
                    conn, self.headers.get("User-Agent"))
                cookie = ["session=%s; Path=/; HttpOnly; SameSite=Lax" % make_session(conn), "td_device=%s; Path=/; SameSite=Lax; Max-Age=31536000" % device_id]
                return self.send_json({"ok": True, "bot": me.get("username")},
                                      cookie=cookie)
            if path == "/api/login":
                data = self.read_json()
                fail_key = (self.client_address[0],
                            str(data.get("username") or ""))
                fails = [t for t in _login_fails.get(fail_key, [])
                         if t > time.time() - 600]
                if len(fails) >= 10:
                    return self.send_json(
                        {"error": "Too many login attempts; "
                                  "try again later"}, 429)
                if (str(data.get("username") or "") != get_setting(conn, "username")
                        or not verified(conn, data, "login")):
                    fails.append(time.time())
                    _login_fails[fail_key] = fails
                    audit(conn, "login-failed",
                          str(data.get("username") or ""))
                    return self.send_json(
                        {"error": "Wrong username, password or code"}, 401)
                _login_fails.pop(fail_key, None)
                audit(conn, "login", get_setting(conn, "username"))
                device_id = record_device(
                    conn, self.headers.get("User-Agent"))
                purge_old_trash(conn)
                mark_changed(conn)
                cookie = ["session=%s; Path=/; HttpOnly; SameSite=Lax" % make_session(conn), "td_device=%s; Path=/; SameSite=Lax; Max-Age=31536000" % device_id]
                threading.Thread(target=check_last_backup,
                                 daemon=True).start()
                return self.send_json({"ok": True}, cookie=cookie)
            if path == "/api/logout":
                return self.send_json({"ok": True},
                                      cookie="session=; Path=/; Max-Age=0")
            if path.startswith("/s/") and path.endswith("/unlock"):
                token = path[3:-len("/unlock")]
                share, node = get_share(conn, token)
                if not share:
                    return self.send_json(
                        {"error": "This share link is invalid or expired"},
                        404)
                data = self.read_json()
                fail_key = token + "|" + self.client_address[0]
                fails = [t for t in _share_fails.get(fail_key, [])
                         if time.time() - t < 600]
                if len(fails) >= 10:
                    return self.send_json(
                        {"error": "Too many attempts; try again later"},
                        429)
                ok = True
                if share["pw_hash"]:
                    _, candidate = hash_password(
                        str(data.get("password") or ""), share["pw_salt"])
                    ok = hmac.compare_digest(candidate, share["pw_hash"])
                if not ok:
                    fails.append(time.time())
                    _share_fails[fail_key] = fails
                    return self.send_json({"error": "Wrong password"}, 401)
                _share_fails.pop(fail_key, None)
                body = json.dumps({"ok": True}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header(
                    "Set-Cookie",
                    "share_%s=%s; HttpOnly; Path=/; Max-Age=86400"
                    % (token[:12], share_unlock_cookie(conn, token)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path.startswith("/s/") and path.endswith("/upload"):
                token = path[3:-len("/upload")]
                share, node = get_share(conn, token)
                if not share:
                    return self.send_json(
                        {"error": "This share link is invalid or "
                                  "expired"}, 404)
                if (share["permission"] or "view") != "edit":
                    return self.send_json(
                        {"error": "This share link is view-only"}, 403)
                if share["pw_hash"] and not share_unlocked(
                        conn, token, self.headers.get("Cookie")):
                    return self.send_json(
                        {"error": "Unlock this share first"}, 401)
                if node["kind"] != "folder":
                    return self.send_json(
                        {"error": "Uploads need a shared folder"}, 400)
                fields, files = parse_multipart(
                    self.read_body(),
                    self.headers.get("Content-Type") or "")
                if "file" not in files:
                    return self.send_json({"error": "No file"}, 400)
                filename, data = files["file"]
                filename = filename.replace("\\", "/") \
                    .rsplit("/", 1)[-1].strip()
                if not filename:
                    return self.send_json(
                        {"error": "File name required"}, 400)
                if len(data) > MAX_UPLOAD_BYTES:
                    return self.send_json(
                        {"error": "File too large"}, 413)
                tg_file_id, tg_message_id, chunks = store_file(
                    conn, filename, data)
                now = int(time.time())
                node_id = uuid.uuid4().hex
                conn.execute(
                    "INSERT INTO nodes (id, parent_id, name, kind, "
                    "tg_file_id, tg_message_id, size, mime, created, "
                    "modified, chunks, hash) VALUES "
                    "(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (node_id, node["id"], filename, "file",
                     tg_file_id, tg_message_id, len(data),
                     mimetypes.guess_type(filename)[0]
                     or "application/octet-stream", now, now,
                     chunks,
                     hashlib.sha256(data).hexdigest()))
                conn.commit()
                audit(conn, "share-upload", filename)
                mark_changed(conn)
                return self.send_json({"ok": True, "name": filename})
            if path == "/api/otp/request":
                data = self.read_json()
                purpose = str(data.get("purpose") or "")
                if purpose not in OTP_PURPOSES:
                    return self.send_json({"error": "Unknown purpose"}, 400)
                if not get_setting(conn, "username"):
                    return self.send_json({"ok": True})
                if purpose != "login" and not self.authed(conn):
                    return self.send_json({"error": "Not logged in"}, 401)
                status, error = issue_otp(conn, purpose)
                if error:
                    return self.send_json({"error": error}, status)
                return self.send_json({"ok": True})
            if path == "/api/forgot/request":
                # Extra verification: a one-time code goes to the owner's
                # Telegram via the bot; only someone holding that account
                # can reset. Generic response either way.
                if not get_setting(conn, "username"):
                    return self.send_json({"ok": True})
                last = float(get_setting(conn, "forgot_last_at") or 0)
                if time.time() - last < 60:
                    return self.send_json(
                        {"error": "Wait a minute before requesting "
                                  "another code"}, 429)
                code = "%06d" % secrets.randbelow(1000000)
                salt, digest = hash_password(code)
                set_setting(conn, "forgot_salt", salt)
                set_setting(conn, "forgot_hash", digest)
                set_setting(conn, "forgot_expires",
                            str(int(time.time()) + 600))
                set_setting(conn, "forgot_attempts", "0")
                set_setting(conn, "forgot_last_at", str(time.time()))
                conn.commit()
                try:
                    tg_call(conn, "sendMessage", {
                        "chat_id": get_setting(conn, "user_id"),
                        "text": "GramDrive password reset code: %s\n"
                                "It expires in 10 minutes. If you did not "
                                "request this, ignore it." % code})
                except Exception:
                    return self.send_json(
                        {"error": "Could not send the code via Telegram. "
                                  "Check the bot is started and the user "
                                  "id in setup is yours."}, 502)
                return self.send_json({"ok": True})
            if path == "/api/forgot/reset":
                data = self.read_json()
                expires = float(get_setting(conn, "forgot_expires") or 0)
                attempts = int(get_setting(conn, "forgot_attempts") or 0)
                if not expires or expires < time.time() or attempts >= 5:
                    return self.send_json(
                        {"error": "Code expired or too many attempts. "
                                  "Request a new one."}, 401)
                _, candidate = hash_password(
                    str(data.get("code") or "").strip(),
                    get_setting(conn, "forgot_salt"))
                if not hmac.compare_digest(
                        candidate, get_setting(conn, "forgot_hash") or ""):
                    set_setting(conn, "forgot_attempts", str(attempts + 1))
                    conn.commit()
                    return self.send_json({"error": "Wrong code"}, 401)
                new_password = str(data.get("new_password") or "")
                if len(new_password) < 8:
                    return self.send_json(
                        {"error": "New password must be 8+ characters"}, 400)
                salt, digest = hash_password(new_password)
                set_setting(conn, "pw_salt", salt)
                set_setting(conn, "pw_hash", digest)
                for key in ("forgot_salt", "forgot_hash", "forgot_expires",
                            "forgot_attempts"):
                    set_setting(conn, key, "")
                # Rotate the session secret: every old session dies.
                set_setting(conn, "session_secret", secrets.token_hex(32))
                conn.commit()
                mark_changed(conn)
                return self.send_json({"ok": True})
            if not path.startswith(("/opener/", "/mcp/")) and \
                    not self.require_auth(conn):
                return
            if path == "/api/folder":
                data = self.read_json()
                name = str(data.get("name") or "").strip()
                if not name:
                    return self.send_json({"error": "Folder name required"}, 400)
                parent = data.get("parent") or "root"
                if data.get("ensure"):
                    existing = conn.execute(
                        "SELECT id FROM nodes WHERE parent_id=? AND name=? "
                        "AND kind='folder'", (parent, name)).fetchone()
                    if existing:
                        return self.send_json({"ok": True, "id": existing["id"],
                                               "existed": True})
                node_id = insert_node(conn, parent, name, "folder")
                conn.commit()
                mark_changed(conn)
                return self.send_json({"ok": True, "id": node_id})
            if path == "/api/upload":
                body = self.read_body()
                fields, files = parse_multipart(
                    body, self.headers.get("Content-Type") or "")
                if "file" not in files:
                    return self.send_json({"error": "No file in upload"}, 400)
                filename, data_bytes = files["file"]
                filename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
                if not filename:
                    return self.send_json({"error": "No file name"}, 400)
                if len(data_bytes) > MAX_UPLOAD_BYTES:
                    return self.send_json(
                        {"error": "%s is %.1f MB — over the %.0f MB "
                                  "GramDrive upload limit"
                                  % (filename, len(data_bytes) / 1048576,
                                     MAX_UPLOAD_BYTES / 1048576)}, 413)
                parent = fields.get("parent") or "root"
                file_id, message_id, chunks = store_file(
                    conn, filename, data_bytes)
                mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
                node_id = insert_node(
                    conn, parent, filename, "file", file_id, message_id,
                    len(data_bytes), mime, chunks=chunks)
                conn.execute(
                    "UPDATE nodes SET hash=?, device=? WHERE id=?",
                    (hashlib.sha256(data_bytes).hexdigest(),
                     self.device_id(), node_id))
                index_text(conn, node_id, filename, data_bytes)
                apply_exif(conn, node_id, filename, data_bytes)
                conn.commit()
                n_chunks = len(json.loads(chunks)) if chunks else 1
                audit(conn, "upload", "%s (%d bytes%s)" % (
                    filename, len(data_bytes),
                    ", %d chunks" % n_chunks if chunks else ""))
                mark_changed(conn)
                return self.send_json({"ok": True, "id": node_id,
                                       "name": filename,
                                       "size": len(data_bytes),
                                       "chunks": n_chunks})
            if path == "/api/rename":
                data = self.read_json()
                name = str(data.get("name") or "").strip()
                if not name or "/" in name or "\\" in name:
                    return self.send_json(
                        {"error": "Name required, no slashes"}, 400)
                node = conn.execute(
                    "SELECT * FROM nodes WHERE id=? "
                    "AND COALESCE(trashed_at,0)=0",
                    (data.get("id"),)).fetchone()
                if not node:
                    return self.send_json({"error": "Not found"}, 404)
                clash = conn.execute(
                    "SELECT id FROM nodes WHERE parent_id=? AND name=? "
                    "AND id<>? AND COALESCE(trashed_at,0)=0",
                    (node["parent_id"], name, node["id"])).fetchone()
                if clash:
                    return self.send_json(
                        {"error": "That name is taken"}, 409)
                conn.execute("UPDATE nodes SET name=?, modified=? WHERE id=?",
                             (name, int(time.time()), data.get("id")))
                conn.commit()
                mark_changed(conn)
                return self.send_json({"ok": True})
            if path == "/api/move":
                data = self.read_json()
                if data.get("id") == data.get("parent"):
                    return self.send_json({"error": "Cannot move into itself"}, 400)
                node = conn.execute("SELECT * FROM nodes WHERE id=?",
                                    (data.get("id"),)).fetchone()
                if not node:
                    return self.send_json({"error": "Not found"}, 404)
                if data.get("parent") not in (None, "", "root"):
                    dest = conn.execute(
                        "SELECT * FROM nodes WHERE id=? AND kind='folder' "
                        "AND COALESCE(trashed_at,0)=0",
                        (data.get("parent"),)).fetchone()
                    if not dest:
                        return self.send_json(
                            {"error": "Destination folder not found"}, 404)
                    if dest["id"] in {d["id"] for d in
                                      descendants(conn, node)}:
                        return self.send_json(
                            {"error": "Cannot move a folder into itself "
                                      "or its own subfolder"}, 400)
                clash = conn.execute(
                    "SELECT id FROM nodes WHERE parent_id=? AND name=? "
                    "AND id<>? AND COALESCE(trashed_at,0)=0",
                    (data.get("parent") or "root", node["name"],
                     node["id"])).fetchone()
                if clash:
                    return self.send_json(
                        {"error": "That name is taken"}, 409)
                conn.execute("UPDATE nodes SET parent_id=?, modified=? WHERE id=?",
                             (data.get("parent") or "root", int(time.time()),
                              data.get("id")))
                conn.commit()
                mark_changed(conn)
                return self.send_json({"ok": True})
            if path == "/api/delete":
                # Delete moves to Trash; permanent removal is separate.
                data = self.read_json()
                node = conn.execute("SELECT * FROM nodes WHERE id=?",
                                    (data.get("id"),)).fetchone()
                if not node:
                    return self.send_json({"error": "Not found"}, 404)
                now = int(time.time())
                for cur in descendants(conn, node):
                    conn.execute("UPDATE nodes SET trashed_at=? WHERE id=?",
                                 (now, cur["id"]))
                conn.commit()
                audit(conn, "trash", node["name"])
                mark_changed(conn)
                return self.send_json({"ok": True, "trashed": True})
            if path in ("/api/trash/restore", "/api/trash/delete",
                        "/api/trash/empty"):
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                if path == "/api/trash/empty":
                    rows = conn.execute(
                        "SELECT * FROM nodes WHERE COALESCE(trashed_at,0)>0"
                    ).fetchall()
                    ids = {r["id"] for r in rows}
                    for r in rows:
                        if r["parent_id"] not in ids:
                            permanent_delete(conn, r)
                    conn.commit()
                    audit(conn, "trash-empty", "%d item(s)" % len(rows))
                    mark_changed(conn)
                    return self.send_json({"ok": True})
                node = conn.execute("SELECT * FROM nodes WHERE id=?",
                                    (data.get("id"),)).fetchone()
                if not node:
                    return self.send_json({"error": "Not found"}, 404)
                if path == "/api/trash/restore":
                    for cur in descendants(conn, node):
                        conn.execute(
                            "UPDATE nodes SET trashed_at=0 WHERE id=?",
                            (cur["id"],))
                    conn.commit()
                    audit(conn, "trash-restore", node["name"])
                else:
                    permanent_delete(conn, node)
                    conn.commit()
                    audit(conn, "delete-permanent", node["name"])
                mark_changed(conn)
                return self.send_json({"ok": True})
            if path == "/api/update/check":
                if not self.require_auth(conn):
                    return
                try:
                    return self.send_json(check_for_update(conn))
                except Exception as exc:
                    return self.send_json(
                        {"error": "Update check failed: %s" % exc,
                         "current": VERSION}, 502)
            if path == "/api/addon-token":
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                if not verified(conn, data, "settings"):
                    return self.send_json(
                        {"error": "Enter your password or OTP"}, 401)
                token = secrets.token_urlsafe(24)
                set_setting(conn, "addon_token_hash",
                            hashlib.sha256(token.encode()).hexdigest())
                conn.commit()
                audit(conn, "settings", "addon token generated")
                return self.send_json({"token": token})
            if path in ("/api/import/list", "/api/import/run"):
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                provider = data.get("provider") or ""
                token = (data.get("access_token") or "").strip()
                if provider not in ("gdrive", "onedrive", "dropbox", "box",
                                    "pcloud") or not token:
                    return self.send_json(
                        {"error": "Pick a provider and paste your own "
                                  "OAuth access token"}, 400)
                try:
                    if path == "/api/import/list":
                        return self.send_json(
                            {"files": import_list(provider, token)})
                    wanted = data.get("files") or []
                    parent = ensure_path(
                        conn, data.get("folder") or "Imported")
                    imported = []
                    for item in wanted[:50]:
                        payload = import_download(
                            provider, token, item["id"])
                        if len(payload) > MAX_UPLOAD_BYTES:
                            continue
                        name = os.path.basename(item["name"]) or "imported"
                        file_id, message_id, chunks = store_file(
                            conn, name, payload)
                        node_id = insert_node(
                            conn, parent, name, "file", file_id, message_id,
                            len(payload),
                            mimetypes.guess_type(name)[0]
                            or "application/octet-stream", chunks=chunks,
                            hash=hashlib.sha256(payload).hexdigest())
                        index_text(conn, node_id, name, payload)
                        imported.append(name)
                    conn.commit()
                    audit(conn, "upload",
                          "imported %d file(s) from %s"
                          % (len(imported), provider))
                    mark_changed(conn)
                    return self.send_json({"imported": imported})
                except Exception as exc:
                    return self.send_json(
                        {"error": "Import failed: %s. Check the token "
                                  "is fresh and has Drive/Files read "
                                  "scope." % exc}, 502)
            if path.startswith("/opener/save/"):
                node = opener_node(conn, path[len("/opener/save/"):])
                if not node:
                    return self.send_json(
                        {"error": "Link expired; reopen from GramDrive"}, 403)
                data = self.read_body()
                if len(data) > MAX_UPLOAD_BYTES:
                    return self.send_json({"error": "Over upload limit"}, 413)
                snapshot_version(conn, node, "Opener")
                file_id, message_id, chunks = store_file(
                    conn, node["name"], data)
                conn.execute(
                    "UPDATE nodes SET tg_file_id=?, tg_message_id=?, "
                    "chunks=?, size=?, hash=?, modified=? WHERE id=?",
                    (file_id, message_id, chunks, len(data),
                     hashlib.sha256(data).hexdigest(),
                     int(time.time()), node["id"]))
                index_text(conn, node["id"], node["name"], data)
                conn.commit()
                audit(conn, "upload", node["name"] + " saved back (Opener)")
                mark_changed(conn)
                return self.send_json({"ok": True, "size": len(data)})
            if path == "/api/opener/save-direct":
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                node = conn.execute(
                    "SELECT * FROM nodes WHERE id=? "
                    "AND COALESCE(trashed_at,0)=0",
                    (data.get("id"),)).fetchone()
                if not node or node["kind"] != "file":
                    return self.send_json({"error": "Not found"}, 404)
                text = data.get("text") or ""
                ext = (node["name"].rsplit(".", 1)[-1].lower()
                       if "." in node["name"] else "")
                if ext not in ("docx", "pptx", "txt", "md", "csv",
                               "rtf", "log", ""):
                    return self.send_json(
                        {"error": "This format is view-only in the "
                                  "bundled editor; saving would corrupt "
                                  "the original file"}, 400)
                if ext == "pptx":
                    raw = text.encode()
                    file_id, message_id, chunks = store_file(
                        conn, node["name"] + ".txt", raw)
                    insert_node(
                        conn, node["parent_id"], node["name"] + ".txt",
                        "file", file_id, message_id, len(raw),
                        "text/plain", chunks,
                        hash=hashlib.sha256(raw).hexdigest())
                    conn.commit()
                    audit(conn, "upload",
                          node["name"] + " slide text saved (PPT Opener)")
                    mark_changed(conn)
                    return self.send_json({"ok": True, "size": len(raw)})
                raw = make_docx(text) if ext == "docx" else text.encode()
                if len(raw) > MAX_UPLOAD_BYTES:
                    return self.send_json({"error": "Too large"}, 413)
                snapshot_version(conn, node, "Opener")
                file_id, message_id, chunks = store_file(
                    conn, node["name"], raw)
                conn.execute(
                    "UPDATE nodes SET tg_file_id=?, tg_message_id=?, "
                    "chunks=?, size=?, hash=?, modified=? WHERE id=?",
                    (file_id, message_id, chunks, len(raw),
                     hashlib.sha256(raw).hexdigest(),
                     int(time.time()), node["id"]))
                index_text(conn, node["id"], node["name"], raw)
                conn.commit()
                audit(conn, "upload",
                      node["name"] + " saved back (bundled Opener)")
                mark_changed(conn)
                return self.send_json({"ok": True, "size": len(raw)})
            if path in ("/api/comments", "/api/comments/resolve",
                        "/api/collab/presence", "/api/versions/restore"):
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                if path == "/api/comments":
                    body = (data.get("body") or "").strip()[:2000]
                    if not body:
                        return self.send_json({"error": "Empty comment"}, 400)
                    conn.execute(
                        "INSERT INTO comments (node_id, author, body, "
                        "created) VALUES (?,?,?,?)",
                        (data.get("id"), data.get("author") or "Owner",
                         body, int(time.time())))
                    conn.commit()
                    return self.send_json({"ok": True})
                if path == "/api/comments/resolve":
                    conn.execute("UPDATE comments SET resolved=1 WHERE id=?",
                                 (data.get("comment_id"),))
                    conn.commit()
                    return self.send_json({"ok": True})
                if path == "/api/collab/presence":
                    name = (data.get("name") or "Owner")[:60]
                    PRESENCE.setdefault(data.get("id"), {})[name] = {
                        "cursor": data.get("cursor"), "seen": time.time()}
                    return self.send_json(
                        {"presence": active_presence(data.get("id"))})
                # versions/restore
                version = conn.execute(
                    "SELECT * FROM versions WHERE id=?",
                    (data.get("version_id"),)).fetchone()
                node = conn.execute(
                    "SELECT * FROM nodes WHERE id=?",
                    (version["node_id"],)).fetchone() if version else None
                if not version or not node:
                    return self.send_json({"error": "Not found"}, 404)
                snapshot_version(conn, node, "restore")
                conn.execute(
                    "UPDATE nodes SET tg_file_id=?, tg_message_id=?, "
                    "chunks=?, size=?, hash=?, modified=? WHERE id=?",
                    (version["tg_file_id"], version["tg_message_id"],
                     version["chunks"], version["size"], version["hash"],
                     int(time.time()), node["id"]))
                conn.commit()
                audit(conn, "upload", node["name"] + " version restored")
                mark_changed(conn)
                return self.send_json({"ok": True})
            if path.startswith("/opener/comments/"):
                node = opener_node(conn, path[len("/opener/comments/"):])
                if not node:
                    return self.send_json({"error": "Link expired"}, 403)
                data = self.read_json()
                body = (data.get("body") or "").strip()[:2000]
                if not body:
                    return self.send_json({"error": "Empty comment"}, 400)
                conn.execute(
                    "INSERT INTO comments (node_id, author, body, created) "
                    "VALUES (?,?,?,?)",
                    (node["id"], (data.get("author") or "Guest")[:60],
                     body, int(time.time())))
                conn.commit()
                return self.send_json({"ok": True})
            if path.startswith("/opener/presence/"):
                node = opener_node(conn, path[len("/opener/presence/"):])
                if not node:
                    return self.send_json({"error": "Link expired"}, 403)
                data = self.read_json()
                name = (data.get("name") or "Guest")[:60]
                PRESENCE.setdefault(node["id"], {})[name] = {
                    "cursor": data.get("cursor"), "seen": time.time()}
                return self.send_json(
                    {"presence": active_presence(node["id"])})
            if path in ("/api/star", "/api/folder/immich",
                        "/api/mcp/create", "/api/mcp/revoke", "/api/addons/jellyfin/setup",
                        "/api/immich/tag", "/api/immich/place"):
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                if path in ("/api/immich/tag", "/api/immich/place"):
                    node = conn.execute(
                        "SELECT * FROM nodes WHERE id=?",
                        (data.get("id"),)).fetchone()
                    if not node:
                        return self.send_json({"error": "Not found"}, 404)
                    if path == "/api/immich/tag":
                        kind = data.get("kind")
                        name = str(data.get("name") or "").strip()
                        if kind not in ("people", "pets") or not name:
                            return self.send_json(
                                {"error": "kind people/pets and name required"},
                                400)
                        conn.execute(
                            "INSERT OR IGNORE INTO media_tags VALUES (?,?,?)",
                            (node["id"], kind, name))
                    else:
                        conn.execute(
                            "UPDATE nodes SET place=? WHERE id=?",
                            (str(data.get("place") or "").strip() or None,
                             node["id"]))
                    conn.commit()
                    mark_changed(conn)
                    return self.send_json({"ok": True})
                if path == "/api/star":
                    conn.execute(
                        "UPDATE nodes SET starred=1-COALESCE(starred,0) "
                        "WHERE id=?", (data.get("id"),))
                    conn.commit()
                    row = conn.execute(
                        "SELECT starred FROM nodes WHERE id=?",
                        (data.get("id"),)).fetchone()
                    return self.send_json(
                        {"ok": True, "starred": bool(row and row["starred"])})
                if path == "/api/folder/immich":
                    mode = data.get("mode")
                    if mode not in ("", "photos", "videos", "both"):
                        return self.send_json({"error": "Bad mode"}, 400)
                    conn.execute(
                        "UPDATE nodes SET immich_sync=? WHERE id=? "
                        "AND kind='folder'", (mode, data.get("id")))
                    conn.commit()
                    mark_changed(conn)
                    return self.send_json({"ok": True, "mode": mode})
                if path == "/api/mcp/create":
                    folder = conn.execute(
                        "SELECT * FROM nodes WHERE id=? AND kind='folder' "
                        "AND COALESCE(trashed_at,0)=0",
                        (data.get("id"),)).fetchone()
                    if not folder:
                        return self.send_json(
                            {"error": "Folder not found"}, 404)
                    token = secrets.token_urlsafe(24)
                    mode = data.get("mode")
                    mode = mode if mode in ("read", "write") else "read"
                    conn.execute(
                        "INSERT INTO mcp_servers (token, node_id, "
                        "created, mode) VALUES (?,?,?,?)",
                        (token, folder["id"], int(time.time()), mode))
                    conn.commit()
                    audit(conn, "share-create",
                          folder["name"] + " (MCP server)")
                    return self.send_json(
                        {"ok": True, "path": "/mcp/" + token,
                         "folder": folder["name"],
                         "mode": "writeable" if mode == "write"
                         else "readable"})
                if path == "/api/mcp/revoke":
                    token = str(data.get("path") or "").rsplit("/", 1)[-1]
                    conn.execute("DELETE FROM mcp_servers WHERE token=?",
                                 (token,))
                    conn.commit()
                    return self.send_json({"ok": True})
                # jellyfin setup: Movies + Shows folders
                made = []
                for name in ("Movies", "Shows"):
                    existing = conn.execute(
                        "SELECT id FROM nodes WHERE parent_id='root' "
                        "AND name=? AND kind='folder' AND "
                        "COALESCE(trashed_at,0)=0", (name,)).fetchone()
                    if not existing:
                        insert_node(conn, "root", name, "folder")
                        made.append(name)
                conn.commit()
                if made:
                    mark_changed(conn)
                return self.send_json({"ok": True, "created": made})
            if path.startswith("/mcp/"):
                return self.handle_mcp(conn, path[len("/mcp/"):])
            if path == "/api/extract":
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                node = conn.execute("SELECT * FROM nodes WHERE id=?",
                                    (data.get("id"),)).fetchone()
                if not node or node["kind"] != "file" or node["trashed_at"]:
                    return self.send_json({"error": "File not found"}, 404)
                try:
                    archive = zipfile.ZipFile(
                        io.BytesIO(fetch_node_bytes(conn, node)))
                    infos = [i for i in archive.infolist()
                             if not i.is_dir()]
                except Exception:
                    return self.send_json(
                        {"error": "Not a readable zip file"}, 400)
                if len(infos) > 500:
                    return self.send_json(
                        {"error": "Zip has over 500 files"}, 400)
                total = sum(i.file_size for i in infos)
                if total > 500 * 1024 * 1024:
                    return self.send_json(
                        {"error": "Zip expands to over 500 MB"}, 400)
                for info in infos:  # zip-slip guard
                    name = info.filename.replace("\\", "/")
                    if name.startswith("/") or ".." in name.split("/"):
                        return self.send_json(
                            {"error": "Unsafe path in zip: " + info.filename},
                            400)
                base = os.path.splitext(node["name"])[0] or "extracted"
                folder_id = insert_node(conn, node["parent_id"], base,
                                        "folder")
                folder_cache = {"": folder_id}
                def folder_for(rel_dir):
                    if rel_dir in folder_cache:
                        return folder_cache[rel_dir]
                    parent_dir, _, leaf = rel_dir.rpartition("/")
                    fid = insert_node(conn, folder_for(parent_dir), leaf,
                                      "folder")
                    folder_cache[rel_dir] = fid
                    return fid
                extracted = 0
                for info in infos:
                    rel = info.filename.replace("\\", "/")
                    rel_dir, _, leaf = rel.rpartition("/")
                    if not leaf:
                        continue
                    payload = archive.read(info)
                    fid, mid, chunks = store_file(conn, leaf, payload)
                    new_id = insert_node(
                        conn, folder_for(rel_dir), leaf, "file", fid, mid,
                        len(payload),
                        mimetypes.guess_type(leaf)[0]
                        or "application/octet-stream", chunks=chunks)
                    conn.execute("UPDATE nodes SET hash=? WHERE id=?",
                                 (hashlib.sha256(payload).hexdigest(), new_id))
                    index_text(conn, new_id, leaf, payload)
                    extracted += 1
                conn.commit()
                audit(conn, "extract", "%s -> %s/ (%d files)"
                      % (node["name"], base, extracted))
                mark_changed(conn)
                return self.send_json({"ok": True, "folder": base,
                                       "files": extracted})
            if path == "/api/share":
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                node = conn.execute("SELECT * FROM nodes WHERE id=?",
                                    (str(data.get("id") or ""),)).fetchone()
                if not node:
                    return self.send_json({"error": "Item not found"}, 404)
                try:
                    days = float(data.get("expires_days", 7))
                except (TypeError, ValueError):
                    return self.send_json(
                        {"error": "Expiry must be a number of days"}, 400)
                expires = int(time.time() + days * 86400) if days > 0 else 0
                salt = digest = None
                if data.get("password"):
                    salt, digest = hash_password(str(data["password"]))
                token = secrets.token_urlsafe(24)
                permission = ("edit" if data.get("permission") == "edit"
                              else "view")
                conn.execute(
                    "INSERT INTO shares (token, node_id, expires, "
                    "pw_salt, pw_hash, created, permission) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (token, node["id"], expires, salt, digest,
                     int(time.time()), permission))
                conn.commit()
                audit(conn, "share-create", node["name"])
                return self.send_json({"ok": True, "token": token,
                                       "path": "/s/" + token,
                                       "expires": expires or None,
                                       "has_password": bool(digest)})
            if path == "/api/share/revoke":
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                conn.execute("DELETE FROM shares WHERE token=?",
                             (str(data.get("token") or ""),))
                conn.commit()
                audit(conn, "share-revoke", "")
                return self.send_json({"ok": True})
            if path == "/api/backup":
                if not self.require_auth(conn):
                    return
                return self.send_json(send_backup(conn))
            if path == "/api/restore-pinned":
                if not self.require_auth(conn):
                    return
                self.read_json()
                backup = fetch_last_backup(conn)
                if not backup or not backup.get("nodes"):
                    return self.send_json(
                        {"error": "No pinned backup found in your "
                                  "channel or bot chat"}, 404)
                apply_backup_nodes(conn, backup)
                conn.commit()
                audit(conn, "restore",
                      "%d item(s) from pinned backup"
                      % len(backup["nodes"]))
                return self.send_json({"ok": True,
                                       "items": len(backup["nodes"])})
            if path == "/api/restore-sheets":
                if not self.require_auth(conn):
                    return
                self.read_json()
                try:
                    backup = fetch_sheets_backup(conn)
                except Exception as exc:
                    return self.send_json(
                        {"error": "Sheets read failed: %s" % exc}, 502)
                if not backup or not backup.get("nodes"):
                    return self.send_json(
                        {"error": "No backup found in your Google Sheet"},
                        404)
                items = apply_backup_nodes(conn, backup)
                audit(conn, "restore", "index from Google Sheet")
                return self.send_json({"ok": True, "items": items})
            if path == "/api/restore":
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                backup = data.get("backup") or {}
                nodes = backup.get("nodes")
                if backup.get("format") not in ("telegram-drive-index-backup",
                                        "teledrive-index-backup",
                                        "gramdrive-index-backup") \
                        or not isinstance(nodes, list) \
                        or not backup_signature_ok(conn, backup):
                    return self.send_json(
                        {"error": "Not a GramDrive index backup, or its "
                                  "signature does not verify"}, 400)
                conn.execute("DELETE FROM nodes")
                for n in nodes:
                    if n.get("kind") not in ("folder", "file") \
                            or not n.get("id") or not n.get("name"):
                        continue
                    insert_node(conn, n.get("parent_id") or "root",
                                n["name"], n["kind"], n.get("tg_file_id"),
                                n.get("tg_message_id"), n.get("size") or 0,
                                n.get("mime") or "", chunks=n.get("chunks"),
                                node_id=n["id"],
                                trashed_at=n.get("trashed_at") or 0,
                                created=n.get("created"),
                                modified=n.get("modified"),
                                hash=n.get("hash"))
                auth = backup.get("auth") or {}
                if auth.get("pw_salt") and auth.get("pw_hash") and \
                        verified(conn, data, "restore"):
                    set_setting(conn, "pw_salt", str(auth["pw_salt"]))
                    set_setting(conn, "pw_hash", str(auth["pw_hash"]))
                    if auth.get("username"):
                        set_setting(conn, "username", str(auth["username"]))
                conn.commit()
                count = conn.execute(
                    "SELECT COUNT(*) c FROM nodes").fetchone()["c"]
                audit(conn, "restore", "%d item(s)" % count)
                return self.send_json({"ok": True, "items": count,
                                       "auth_restored": bool(
                                           auth.get("pw_hash"))})
            if path == "/api/settings":
                # Autosave: logged-in session is enough, no password/code.
                if not self.require_auth(conn):
                    return
                data = self.read_json()
                # Ordinary autosave needs no password (Divyam's rule),
                # but changing the password, bot token or Immich key
                # requires the current password or a settings OTP, so
                # a borrowed logged-in browser cannot lock the owner
                # out or swap the bot.
                sensitive = bool(data.get("new_password")
                                 or data.get("bot_token")
                                 or data.get("immich_api_key"))
                if sensitive and not verified(
                        conn, {"password": data.get("current_password")
                               or data.get("password"),
                               "otp": data.get("otp")}, "settings"):
                    return self.send_json(
                        {"error": "Enter your current password (or a "
                                  "settings OTP) to change the password, "
                                  "bot token or Immich key"}, 403)
                if "username" in data:
                    uname = str(data["username"] or "").strip()
                    if not uname:
                        return self.send_json(
                            {"error": "Username cannot be empty"}, 400)
                    set_setting(conn, "username", uname)
                if data.get("full_name"):
                    set_setting(conn, "full_name", str(data["full_name"]))
                if "user_id" in data:
                    uid = str(data["user_id"] or "").strip()
                    if not uid:
                        return self.send_json(
                            {"error": "Telegram user id cannot be "
                                      "empty"}, 400)
                    set_setting(conn, "user_id", uid)
                if "chat_id" in data:
                    set_setting(conn, "chat_id", str(data["chat_id"] or "").strip())
                if data.get("bot_token"):
                    old = get_setting(conn, "bot_token")
                    set_setting(conn, "bot_token", str(data["bot_token"]).strip())
                    conn.commit()
                    try:
                        tg_call(conn, "getMe")
                    except Exception as exc:
                        set_setting(conn, "bot_token", old)
                        conn.commit()
                        return self.send_json(
                            {"error": "New bot token rejected: %s" % exc}, 400)
                if "auto_backup" in data:
                    set_setting(conn, "auto_backup",
                                "1" if data["auto_backup"] else "0")
                if "auto_update" in data:
                    set_setting(conn, "auto_update",
                                "1" if data["auto_update"] else "0")
                if "immich_url" in data:
                    iurl = (data.get("immich_url") or "").strip().rstrip("/")
                    if iurl and not iurl.startswith(("http://", "https://")):
                        return self.send_json(
                            {"error": "Immich URL must start with "
                                      "http:// or https://"}, 400)
                    set_setting(conn, "immich_url", iurl)
                if "sheets_url" in data:
                    surl = (data.get("sheets_url") or "").strip()
                    if surl and not surl.startswith(("http://", "https://")):
                        return self.send_json(
                            {"error": "Sheets URL must start with "
                                      "http:// or https://"}, 400)
                    set_setting(conn, "sheets_url", surl)
                    write_sheets_sync_file(surl)
                if data.get("immich_api_key"):
                    set_setting(conn, "immich_api_key",
                                str(data["immich_api_key"]).strip())
                for key in OPENERS:
                    if key + "_url" not in data:
                        continue
                    url = (data.get(key + "_url") or "").strip()
                    if url and not url.startswith(("http://", "https://")):
                        return self.send_json(
                            {"error": OPENERS[key][0] +
                             " URL must start with http:// or https://"}, 400)
                    set_setting(conn, key + "_url", url)
                if data.get("new_password"):
                    if len(str(data["new_password"])) < 8:
                        return self.send_json(
                            {"error": "New password must be 8+ characters"}, 400)
                    salt, digest = hash_password(str(data["new_password"]))
                    set_setting(conn, "pw_salt", salt)
                    set_setting(conn, "pw_hash", digest)
                    # Revoke every existing session on password change.
                    set_setting(conn, "session_secret",
                                secrets.token_hex(32))
                conn.commit()
                audit(conn, "settings", "password changed"
                      if data.get("new_password") else "settings saved")
                # Settings/password changes back up too, same debounced
                # event backup as uploads - the new hashed password must
                # reach Telegram, not wait for the next file change.
                mark_changed(conn)
                return self.send_json({"ok": True})
            return self.send_json({"error": "Not found"}, 404)
        except Exception as exc:
            return self.send_json({"error": str(exc)}, 500)
        finally:
            conn.close()


PAGE = _load_template("index.html")


SHARE_PAGE = _load_template("share.html")



def version_tuple(v):
    parts = []
    for piece in str(v).lstrip("v").split("."):
        digits = "".join(c for c in piece if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def auto_update_enabled(conn):
    return (get_setting(conn, "auto_update") or "1") != "0"


def check_for_update(conn):
    """Latest GitHub release vs VERSION. Returns dict, never raises."""
    url = "%s/repos/%s/releases/latest" % (UPDATE_API_BASE, UPDATE_REPO)
    req = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json",
                      "User-Agent": "GramDrive"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        release = json.load(resp)
    latest = str(release.get("tag_name") or "").lstrip("v")
    asset = next((a for a in release.get("assets", [])
                  if a.get("name", "").endswith(".zip")), None)
    digest = (asset or {}).get("digest") or ""
    return {"current": VERSION, "latest": latest,
            "update_available": bool(latest) and
            version_tuple(latest) > version_tuple(VERSION),
            "sha256": digest[7:] if digest.startswith("sha256:")
            else None,
            "download_url": (asset or {}).get("browser_download_url")
            or release.get("zipball_url")}


def apply_update(conn, zip_bytes, app_path=None, expected_sha256=None):
    if expected_sha256:
        actual = hashlib.sha256(zip_bytes).hexdigest()
        if not hmac.compare_digest(actual, expected_sha256.lower()):
            raise ValueError(
                "Update checksum mismatch; refusing to apply")
    """Back up data + current app/templates/static, swap in the new
    tree after a syntax check, roll back on any failure. Data and
    settings untouched (DATA_DIR, migrations run on next start)."""
    app_path = app_path or os.path.abspath(__file__)
    base = os.path.dirname(app_path)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    backup_dir = os.path.join(DATA_DIR, "backups", stamp)
    os.makedirs(backup_dir, exist_ok=True)
    db_file = os.path.join(DATA_DIR, "index.db")
    if os.path.exists(db_file):
        shutil.copy2(db_file, os.path.join(backup_dir, "index.db"))
    shutil.copy2(app_path, os.path.join(backup_dir, "app.py"))
    for folder in ("templates", "static"):
        src_dir = os.path.join(base, folder)
        if os.path.isdir(src_dir):
            shutil.copytree(src_dir, os.path.join(backup_dir, folder))
    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
        names = [n for n in archive.namelist()
                 if n.endswith("app.py") and "test" not in n]
        if not names:
            raise ValueError("No app.py in update package")
        app_name = sorted(names, key=len)[0]
        prefix = app_name[:-len("app.py")]
        new_code = archive.read(app_name)
        compile(new_code, "app.py", "exec")  # syntax check before swap
        # Validate the whole tree before swapping anything: a package
        # missing templates/static would crash at import with the new
        # app.py already in place.
        names_set = set(archive.namelist())
        for required in ("templates/index.html", "static/app.js",
                         "static/style.css"):
            if prefix + required not in names_set:
                raise ValueError(
                    "Update package missing " + required)
        version_match = re.search(
            rb'VERSION\s*=\s*"([0-9.]+)"', new_code)
        if version_match and version_tuple(
                version_match.group(1).decode()) <= \
                version_tuple(VERSION):
            raise ValueError(
                "Update package version is not newer; refusing")
        for folder in ("templates", "static"):
            members = [n for n in archive.namelist()
                       if n.startswith(prefix + folder + "/")
                       and not n.endswith("/")]
            for member in members:
                rel = member[len(prefix):]
                if ".." in rel.split("/"):
                    raise ValueError("Unsafe path in update: " + member)
                dest = os.path.join(base, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest + ".new", "wb") as fh:
                    fh.write(archive.read(member))
                os.replace(dest + ".new", dest)
        tmp_path = app_path + ".new"
        with open(tmp_path, "wb") as fh:
            fh.write(new_code)
        os.replace(tmp_path, app_path)
    except Exception:
        shutil.copy2(os.path.join(backup_dir, "app.py"), app_path)
        for folder in ("templates", "static"):
            saved = os.path.join(backup_dir, folder)
            if os.path.isdir(saved):
                dest_dir = os.path.join(base, folder)
                shutil.rmtree(dest_dir, ignore_errors=True)
                shutil.copytree(saved, dest_dir)
        raise
    set_setting(conn, "last_update_backup", backup_dir)
    conn.commit()
    return backup_dir


def run_auto_update():
    """Startup check: update + restart when a newer release exists."""
    try:
        conn = db()
        if not auto_update_enabled(conn):
            return
        info = check_for_update(conn)
        if not info["update_available"] or not info["download_url"]:
            return
        req = urllib.request.Request(
            info["download_url"], headers={"User-Agent": "GramDrive"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = resp.read()
        apply_update(conn, payload,
                     expected_sha256=info.get("sha256"))
        audit(conn, "settings", "auto-updated to " + info["latest"])
        os.execv(sys.executable, [sys.executable] +
                 [os.path.abspath(__file__)] + sys.argv[1:])
    except Exception as exc:  # never block startup on update trouble
        print("Auto-update skipped: %s" % exc)

class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A browser cancelling an image/video load is normal, not a bug.
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError,
                            ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


def load_sheets_sync_file():
    """Startup: adopt the link from sheets-sync.txt into settings, so a
    shifted server with a fresh database syncs without any setup step.
    The URL itself is a secret - log only that it loaded, never the link."""
    url = read_sheets_sync_file()
    if not url:
        # First run: leave the template behind so there is a file to
        # paste into. Never overwrite an existing file.
        if not os.path.exists(SHEETS_SYNC_FILE):
            write_sheets_sync_file("")
        return ""
    conn = db()
    try:
        if (get_setting(conn, "sheets_url") or "").strip() != url:
            set_setting(conn, "sheets_url", url)
            conn.commit()
    finally:
        conn.close()
    print("GramDrive: Google Sheets sync link loaded from %s"
          % os.path.basename(SHEETS_SYNC_FILE), flush=True)
    return url


def main():
    port = int(os.environ.get("PORT", "8080"))
    load_sheets_sync_file()
    threading.Thread(target=check_last_backup, daemon=True).start()
    threading.Thread(target=run_auto_update, daemon=True).start()
    server = Server(("0.0.0.0", port), Handler)
    print("GramDrive on http://localhost:%d" % port)
    server.serve_forever()


if __name__ == "__main__":
    main()
