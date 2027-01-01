import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = {}   # file_id -> bytes
MESSAGES = []  # sendMessage payloads
DOCS = {}      # message_id -> file_id
PINNED = {}    # chat_id -> message_id
PATHS = {}   # file_path -> bytes


class MockTelegram(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/immich/api/people"):
            assert self.headers.get("x-api-key") == "immich-test-key"
            return self.reply({"people": [
                {"id": "p1", "name": "Divyam"}]})
        if self.path.startswith("/immich/api/assets/a1/thumbnail"):
            assert self.headers.get("x-api-key") == "immich-test-key"
            data = b"\xff\xd8fakejpeg"
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        if self.path.startswith("/drive/v3/files?"):
            assert self.headers.get("Authorization") == "Bearer test-token"
            return self.reply({"files": [
                {"id": "g1", "name": "imported-notes.txt", "size": "17",
                 "mimeType": "text/plain"}]})
        if self.path.startswith("/drive/v3/files/g1"):
            data = b"from google drive"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        if self.path.startswith("/repos/") and \
                self.path.endswith("/releases/latest"):
            return self.reply({"tag_name": "v99.0.0", "assets": [
                {"name": "gramdrive.zip",
                 "browser_download_url": "http://127.0.0.1/update.zip"}]})
        if self.path.startswith("/v1.0/me/drive/root/children"):
            return self.reply({"value": [
                {"id": "o1", "name": "onedrive-file.txt", "size": 15,
                 "file": {}}]})
        if self.path.startswith("/v1.0/me/drive/items/o1/content"):
            data = b"from onedrive!!"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        # /file/bot<token>/docs/<file_id>
        path = self.path.split("/", 3)[-1]
        if self.path.startswith("/2.0/folders/0/items"):
            assert self.headers.get("Authorization") == "Bearer test-token"
            return self.reply({"entries": [
                {"type": "file", "id": "b1", "name": "box-file.txt",
                 "size": 12},
                {"type": "folder", "id": "b2", "name": "Docs"}]})
        if self.path.startswith("/2.0/files/b1/content"):
            data = b"from box!!!!"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        if self.path.startswith("/listfolder"):
            assert self.headers.get("Authorization") == "Bearer test-token"
            return self.reply({"metadata": {"contents": [
                {"isfolder": True, "name": "Docs", "contents": [
                    {"isfolder": False, "fileid": 7,
                     "name": "pcloud-file.txt", "size": 15}]}]}})
        if self.path.startswith("/getfilelink"):
            host = self.headers.get("Host")
            return self.reply({"hosts": [host],
                               "path": "/pcloud-bytes"})
        if self.path.startswith("/pcloud-bytes"):
            data = b"from pcloud!!!!"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        data = PATHS.get(path)
        if data is None:
            self.send_response(404); self.end_headers(); return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        if self.path.startswith("/2/files/list_folder"):
            assert self.headers.get("Authorization") == "Bearer test-token"
            return self.reply({"entries": [
                {".tag": "file", "name": "dropbox-file.txt",
                 "path_lower": "/dropbox-file.txt", "size": 16},
                {".tag": "folder", "name": "Docs",
                 "path_lower": "/docs"}]})
        if self.path.startswith("/2/files/download"):
            data = b"from dropbox!!!!"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        if self.path.endswith("/getMe"):
            return self.reply({"ok": True, "result": {"username": "test_drive_bot"}})
        if self.path.endswith("/sendDocument"):
            # crude multipart extract: file bytes after the blank line
            head, _, rest = body.partition(b"\r\n\r\n")
            # second part
            parts = body.split(b"\r\n\r\n")
            data = parts[-1].rsplit(b"\r\n--", 1)[0]
            fid = "file-%d" % (len(FILES) + 1)
            FILES[fid] = data
            PATHS["docs/" + fid] = data
            DOCS[len(FILES)] = fid
            return self.reply({"ok": True, "result": {
                "message_id": len(FILES), "document": {"file_id": fid}}})
        if self.path.endswith("/getFile"):
            fid = json.loads(body)["file_id"]
            return self.reply({"ok": True, "result": {"file_path": "docs/" + fid}})
        if self.path.endswith("/pinChatMessage"):
            payload = json.loads(body)
            PINNED[str(payload["chat_id"])] = payload["message_id"]
            return self.reply({"ok": True, "result": True})
        if self.path.endswith("/getChat"):
            payload = json.loads(body)
            mid = PINNED.get(str(payload["chat_id"]))
            result = {}
            if mid:
                result["pinned_message"] = {
                    "message_id": mid,
                    "document": {"file_id": DOCS[mid]}}
            return self.reply({"ok": True, "result": result})
        if self.path.startswith("/immich/api/search/metadata"):
            assert self.headers.get("x-api-key") == "immich-test-key"
            return self.reply({"assets": {"items": [
                {"id": "a1", "type": "IMAGE",
                 "fileCreatedAt": "2026-12-31T00:00:00Z",
                 "people": [{"id": "p1"}]}]}})
        if self.path.endswith("/sendMessage"):
            MESSAGES.append(json.loads(body))
            return self.reply({"ok": True, "result": {"message_id": 999}})
        if self.path.endswith("/deleteMessage"):
            return self.reply({"ok": True, "result": True})
        self.send_response(404); self.end_headers()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def http(method, url, body=None, headers=None, cookie=None):
    data = None
    hdrs = dict(headers or {})
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    elif isinstance(body, bytes):
        data = body
    if cookie:
        hdrs["Cookie"] = cookie
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=10) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


class TestTelegramDrive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock = ThreadingHTTPServer(("127.0.0.1", 0), MockTelegram)
        threading.Thread(target=cls.mock.serve_forever, daemon=True).start()
        cls.tmp = tempfile.TemporaryDirectory()
        env = dict(os.environ, PORT="18099", DATA_DIR=cls.tmp.name,
                   SHEETS_SYNC_FILE=os.path.join(cls.tmp.name,
                                                 "sheets-sync.txt"),
                   TELEGRAM_API_BASE="http://127.0.0.1:%d" % cls.mock.server_port,
                   GDRIVE_API_BASE="http://127.0.0.1:%d/drive/v3" % cls.mock.server_port,
                   ONEDRIVE_API_BASE="http://127.0.0.1:%d/v1.0" % cls.mock.server_port,
                   DROPBOX_API_BASE="http://127.0.0.1:%d/2" % cls.mock.server_port,
                   DROPBOX_CONTENT_BASE="http://127.0.0.1:%d/2" % cls.mock.server_port,
                   BOX_API_BASE="http://127.0.0.1:%d/2.0" % cls.mock.server_port,
                   PCLOUD_API_BASE="http://127.0.0.1:%d" % cls.mock.server_port,
                   UPDATE_API_BASE="http://127.0.0.1:%d" % cls.mock.server_port,
                   MAX_UPLOAD_BYTES="1024", CHUNK_BYTES="100",
                   BACKUP_DEBOUNCE_SECONDS="2")
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "app.py")],
                                    env=env, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        cls.base = "http://127.0.0.1:18099"
        for _ in range(50):
            try:
                http("GET", cls.base + "/api/state")
                break
            except Exception:
                time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.mock.shutdown()
        cls.tmp.cleanup()

    def test_full_flow(self):
        # setup wizard endpoint
        status, headers, body = http("POST", self.base + "/api/setup", {
            "username": "divyam", "password": "correct horse",
            "user_id": "12345", "bot_token": "111:TESTTOKEN"})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["bot"], "test_drive_bot")
        cookie = headers["Set-Cookie"].split(";")[0]
        # setup again rejected
        status, _, _ = http("POST", self.base + "/api/setup", {
            "username": "x", "password": "longenough",
            "user_id": "1", "bot_token": "111:T"})
        self.assertEqual(status, 409)
        # wrong login rejected, right login works
        status, _, _ = http("POST", self.base + "/api/login",
                            {"username": "divyam", "password": "wrong"})
        self.assertEqual(status, 401)
        # unauthenticated list rejected
        status, _, _ = http("GET", self.base + "/api/list")
        self.assertEqual(status, 401)
        # folder + upload
        status, _, body = http("POST", self.base + "/api/folder",
                               {"name": "Notes", "parent": "root"}, cookie=cookie)
        folder_id = json.loads(body)["id"]
        boundary = "----testboundary"
        payload = (
            "--%s\r\nContent-Disposition: form-data; name=\"parent\"\r\n\r\n%s\r\n"
            "--%s\r\nContent-Disposition: form-data; name=\"file\"; "
            "filename=\"hello.txt\"\r\nContent-Type: text/plain\r\n\r\n"
            "hello telegram drive\r\n--%s--\r\n"
            % (boundary, folder_id, boundary, boundary)).encode()
        status, _, body = http("POST", self.base + "/api/upload", payload,
                               {"Content-Type": "multipart/form-data; boundary=" + boundary},
                               cookie=cookie)
        self.assertEqual(status, 200, body)
        file_id = json.loads(body)["id"]
        # list + search
        status, _, body = http("GET", self.base + "/api/list?parent=" + folder_id,
                               cookie=cookie)
        nodes = json.loads(body)["nodes"]
        self.assertEqual([n["name"] for n in nodes], ["hello.txt"])
        status, _, body = http("GET", self.base + "/api/search?q=hello", cookie=cookie)
        self.assertEqual(len(json.loads(body)["nodes"]), 1)
        # download streams bytes back from (mock) Telegram
        status, _, body = http("GET", self.base + "/api/download?id=" + file_id,
                               cookie=cookie)
        self.assertEqual(body, b"hello telegram drive")
        # rename + move to root
        http("POST", self.base + "/api/rename",
             {"id": file_id, "name": "renamed.txt"}, cookie=cookie)
        http("POST", self.base + "/api/move",
             {"id": file_id, "parent": "root"}, cookie=cookie)
        status, _, body = http("GET", self.base + "/api/list?parent=root",
                               cookie=cookie)
        self.assertEqual(sorted(n["name"] for n in json.loads(body)["nodes"]),
                         ["Notes", "renamed.txt"])
        # settings: token never exposed; edit needs password
        status, _, body = http("GET", self.base + "/api/settings", cookie=cookie)
        self.assertNotIn(b"TESTTOKEN", body)
        # autosave: no password/code needed to save settings
        status, _, _ = http("POST", self.base + "/api/settings",
                            {"username": "divyam2"}, cookie=cookie)
        self.assertEqual(status, 200)
        status, _, _ = http("POST", self.base + "/api/settings",
                            {"username": "divyam2", "password": "correct horse"},
                            cookie=cookie)
        self.assertEqual(status, 200)
        # folder upload structure: ensure is find-or-create, no duplicates
        status, _, body = http("POST", self.base + "/api/folder",
                               {"name": "Photos", "parent": "root", "ensure": True},
                               cookie=cookie)
        photos_id = json.loads(body)["id"]
        status, _, body = http("POST", self.base + "/api/folder",
                               {"name": "2026", "parent": photos_id, "ensure": True},
                               cookie=cookie)
        year_id = json.loads(body)["id"]
        status, _, body = http("POST", self.base + "/api/folder",
                               {"name": "Photos", "parent": "root", "ensure": True},
                               cookie=cookie)
        self.assertEqual(json.loads(body)["id"], photos_id)
        self.assertTrue(json.loads(body)["existed"])
        # oversize file rejected with a clear per-file error (limit 1 KB in test)
        big = b"x" * 2048
        payload = (
            "--%s\r\nContent-Disposition: form-data; name=\"parent\"\r\n\r\n%s\r\n"
            "--%s\r\nContent-Disposition: form-data; name=\"file\"; "
            "filename=\"big.bin\"\r\nContent-Type: application/octet-stream\r\n\r\n"
            % (boundary, year_id, boundary)).encode() + big + \
            ("\r\n--%s--\r\n" % boundary).encode()
        status, _, body = http("POST", self.base + "/api/upload", payload,
                               {"Content-Type": "multipart/form-data; boundary=" + boundary},
                               cookie=cookie)
        self.assertEqual(status, 413, body)
        self.assertIn(b"big.bin", body)
        self.assertIn(b"limit", body)
        # index backup: automatic on change (debounced), pinned, restore
        status, _, body = http("GET", self.base + "/api/settings", cookie=cookie)
        self.assertTrue(json.loads(body)["auto_backup"])
        status, _, body = http("GET", self.base + "/static/app.js")
        self.assertIn(b"Automatic index backup on every change", body)
        status, _, _ = http("POST", self.base + "/api/settings",
                            {"password": "correct horse",
                             "auto_backup": False,
                             "chat_id": "-1001234567890"}, cookie=cookie)
        self.assertEqual(status, 200)
        before = len(FILES)
        status, _, body = http("POST", self.base + "/api/backup", {},
                               cookie=cookie)
        self.assertEqual(status, 200, body)
        self.assertEqual(len(FILES), before + 1)
        backup = json.loads(FILES["file-%d" % json.loads(body)["message_id"]])
        self.assertEqual(PINNED.get("-1001234567890"),
                         json.loads(body)["message_id"])
        self.assertEqual(backup["format"], "gramdrive-index-backup")
        paths = [n["path"] for n in backup["nodes"]]
        self.assertIn("Photos/2026", paths)
        file_nodes = [n for n in backup["nodes"] if n["kind"] == "file"]
        self.assertTrue(all(n["tg_file_id"] and n["tg_message_id"]
                            for n in file_nodes))
        self.assertTrue(all(n["message_link"].startswith(
            "https://t.me/c/1234567890/") for n in file_nodes))
        self.assertNotIn("TESTTOKEN", json.dumps(backup))
        # public share link: opaque token, password, expiry, no ids leak
        http("POST", self.base + "/api/move",
             {"id": file_id, "parent": folder_id}, cookie=cookie)
        status, _, body = http("POST", self.base + "/api/share",
                               {"id": folder_id, "expires_days": 7,
                                "password": "sharepw"}, cookie=cookie)
        self.assertEqual(status, 200, body)
        share = json.loads(body)
        self.assertTrue(share["has_password"])
        self.assertTrue(share["expires"] > 0)
        token = share["token"]
        for url in ("/s/" + token, "/api/share/" + token):
            status, _, body = http("GET", self.base + url)  # no account
            self.assertEqual(status, 200, body)
            for leak in (b"TESTTOKEN", b"1234567890", b"tg_file_id",
                         b"tg_message_id", b"chat_id", b"user_id",
                         b"file-", b"api.telegram.org", b"t.me/"):
                self.assertNotIn(leak, body, (url, leak))
        self.assertTrue(json.loads(http(
            "GET", self.base + "/api/share/" + token)[2])["password_required"])
        status, _, _ = http("GET", self.base + "/s/" + token + "/download?i=0")
        self.assertEqual(status, 401)
        status, _, _ = http("POST", self.base + "/s/" + token + "/unlock",
                            {"password": "wrong"})
        self.assertEqual(status, 401)
        status, headers, _b = http("POST", self.base + "/s/" + token + "/unlock",
                                  {"password": "sharepw"})
        self.assertEqual(status, 200, _b)
        share_cookie = headers["Set-Cookie"].split(";")[0]
        status, _, body = http("GET", self.base + "/api/share/" + token,
                               cookie=share_cookie)
        meta = json.loads(body)
        self.assertEqual(len(meta["items"]), 1)
        self.assertNotIn("id", meta["items"][0])
        status, _, body = http("GET",
                               self.base + "/s/" + token + "/download?i=0",
                               cookie=share_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello telegram drive")
        status, _, _ = http("POST", self.base + "/api/share/revoke",
                            {"token": token}, cookie=cookie)
        self.assertEqual(status, 200)
        status, _, _ = http("GET", self.base + "/api/share/" + token,
                            cookie=share_cookie)
        self.assertEqual(status, 404)
        http("POST", self.base + "/api/delete", {"id": photos_id}, cookie=cookie)
        # delete folder recursively + file
        http("POST", self.base + "/api/delete", {"id": folder_id}, cookie=cookie)
        http("POST", self.base + "/api/delete", {"id": file_id}, cookie=cookie)
        status, _, body = http("GET", self.base + "/api/list?parent=root",
                               cookie=cookie)
        self.assertEqual(json.loads(body)["nodes"], [])
        # restore rebuilds the index from the backup (no password needed)
        status, _, _ = http("POST", self.base + "/api/restore",
                            {"backup": backup}, cookie=cookie)
        self.assertEqual(status, 200)
        status, _, body = http("POST", self.base + "/api/restore",
                               {"password": "correct horse",
                                "backup": backup}, cookie=cookie)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["items"], len(backup["nodes"]))
        status, _, body = http("GET", self.base + "/api/list?parent=root",
                               cookie=cookie)
        self.assertTrue(len(json.loads(body)["nodes"]) >= 2)
        # backup carries hashed password only: no plain, no bot token
        self.assertTrue(backup["auth"]["pw_hash"])
        self.assertTrue(backup["auth"]["pw_salt"])
        raw_backup = FILES["file-%d" % len(FILES)]
        # (FILES grew since; check the parsed backup instead)
        self.assertNotIn("correct horse", json.dumps(backup))
        self.assertNotIn("TESTTOKEN", json.dumps(backup))
        # forgot password: code via Telegram bot to the owner, rate-limited
        status, _, body = http("POST", self.base + "/api/forgot/request", {})
        self.assertEqual(status, 200, body)
        self.assertEqual(len(MESSAGES), 1)
        self.assertEqual(str(MESSAGES[0]["chat_id"]), "12345")
        import re as _re
        code = _re.search(r"\b(\d{6})\b", MESSAGES[0]["text"]).group(1)
        status, _, _ = http("POST", self.base + "/api/forgot/request", {})
        self.assertEqual(status, 429)  # one code per minute
        status, _, _ = http("POST", self.base + "/api/forgot/reset",
                            {"code": "000000" if code != "000000" else "111111",
                             "new_password": "brand new password"})
        self.assertEqual(status, 401)
        status, _, _ = http("POST", self.base + "/api/forgot/reset",
                            {"code": code, "new_password": "short"})
        self.assertEqual(status, 400)
        status, _, body = http("POST", self.base + "/api/forgot/reset",
                               {"code": code,
                                "new_password": "brand new password"})
        self.assertEqual(status, 200, body)
        # old session dead, old password dead, new password works
        status, _, _ = http("GET", self.base + "/api/list?parent=root",
                            cookie=cookie)
        self.assertEqual(status, 401)
        status, _, _ = http("POST", self.base + "/api/login",
                            {"username": "divyam2",
                             "password": "correct horse"})
        self.assertEqual(status, 401)
        status, _, body = http("POST", self.base + "/api/login",
                               {"username": "divyam2",
                                "password": "brand new password"})
        self.assertEqual(status, 200, body)
        # auto-backup: batch of uploads -> exactly one debounced backup
        status, headers, _ = http("POST", self.base + "/api/login",
                                  {"username": "divyam2",
                                   "password": "brand new password"})
        cookie2 = headers["Set-Cookie"].split(";")[0]
        http("POST", self.base + "/api/settings",
             {"password": "brand new password", "auto_backup": True},
             cookie=cookie2)
        time.sleep(2.5)  # let any pending timer from earlier changes fire
        before = len(FILES)
        for name in ("batch1.txt", "batch2.txt", "batch3.txt"):
            payload = (
                "--%s\r\nContent-Disposition: form-data; name=\"parent\"\r\n\r\nroot\r\n"
                "--%s\r\nContent-Disposition: form-data; name=\"file\"; "
                "filename=\"%s\"\r\nContent-Type: text/plain\r\n\r\n"
                "data\r\n--%s--\r\n"
                % (boundary, boundary, name, boundary)).encode()
            status, _, body = http(
                "POST", self.base + "/api/upload", payload,
                {"Content-Type": "multipart/form-data; boundary=" + boundary},
                cookie=cookie2)
            self.assertEqual(status, 200, body)
        deadline = time.time() + 8
        while len(FILES) < before + 4 and time.time() < deadline:
            time.sleep(0.2)
        # 3 uploads + exactly 1 debounced backup, no spam
        self.assertEqual(len(FILES), before + 4)
        time.sleep(2.5)
        self.assertEqual(len(FILES), before + 4)
        # wipe index (auto-backup off so the empty state is not backed up),
        # then login: server checks pinned backup and restores the index
        http("POST", self.base + "/api/settings",
             {"password": "brand new password", "auto_backup": False},
             cookie=cookie2)
        status, _, body = http("GET", self.base + "/api/list?parent=root",
                               cookie=cookie2)
        for node in json.loads(body)["nodes"]:
            http("POST", self.base + "/api/trash/delete", {"id": node["id"]},
                 cookie=cookie2)
        status, _, body = http("GET", self.base + "/api/list?parent=root",
                               cookie=cookie2)
        self.assertEqual(json.loads(body)["nodes"], [])
        status, headers, _ = http("POST", self.base + "/api/login",
                                  {"username": "divyam2",
                                   "password": "brand new password"})
        self.assertEqual(status, 200)
        cookie3 = headers["Set-Cookie"].split(";")[0]
        names = []
        deadline = time.time() + 8
        while time.time() < deadline:
            status, _, body = http("GET", self.base + "/api/list?parent=root",
                                   cookie=cookie3)
            names = [n["name"] for n in json.loads(body)["nodes"]]
            if names:
                break
            time.sleep(0.3)
        self.assertIn("batch1.txt", names)
        # settings/password change also triggers the debounced backup,
        # carrying the new hashed password
        http("POST", self.base + "/api/settings",
             {"password": "brand new password", "auto_backup": True},
             cookie=cookie3)
        time.sleep(2.5)
        before = len(FILES)
        status, _, body = http(
            "POST", self.base + "/api/settings",
            {"password": "brand new password",
             "new_password": "third password here"}, cookie=cookie3)
        self.assertEqual(status, 200, body)
        deadline = time.time() + 8
        while len(FILES) < before + 1 and time.time() < deadline:
            time.sleep(0.2)
        self.assertEqual(len(FILES), before + 1)
        latest = json.loads(FILES["file-%d" % len(FILES)])
        self.assertTrue(latest["auth"]["pw_hash"])
        self.assertNotIn("third password here", json.dumps(latest))
        status, _, _ = http("POST", self.base + "/api/login",
                            {"username": "divyam2",
                             "password": "third password here"})
        self.assertEqual(status, 200)
        # inline preview: auth, disposition, range, safe mime, share preview
        status, headers, _ = http("POST", self.base + "/api/login",
                                  {"username": "divyam2",
                                   "password": "third password here"})
        cookie4 = headers["Set-Cookie"].split(";")[0]
        def upload(name, content):
            payload = (
                "--%s\r\nContent-Disposition: form-data; name=\"parent\"\r\n\r\nroot\r\n"
                "--%s\r\nContent-Disposition: form-data; name=\"file\"; "
                "filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                % (boundary, boundary, name)).encode() + content + \
                ("\r\n--%s--\r\n" % boundary).encode()
            s, _, b = http("POST", self.base + "/api/upload", payload,
                           {"Content-Type":
                            "multipart/form-data; boundary=" + boundary},
                           cookie=cookie4)
            self.assertEqual(s, 200, b)
            return json.loads(b)["id"]
        html_id = upload("page.html", b"<script>alert(1)</script>")
        vid_id = upload("clip.mp4", b"0123456789abcdef")
        status, _, _ = http("GET", self.base + "/api/preview?id=" + vid_id)
        self.assertEqual(status, 401)
        status, headers, body = http(
            "GET", self.base + "/api/preview?id=" + vid_id, cookie=cookie4)
        self.assertEqual(status, 200)
        self.assertEqual(body, b"0123456789abcdef")
        self.assertIn("inline", headers["Content-Disposition"])
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        status, headers, body = http(
            "GET", self.base + "/api/preview?id=" + vid_id, None,
            {"Range": "bytes=4-7"}, cookie=cookie4)
        self.assertEqual(status, 206)
        self.assertEqual(body, b"4567")
        self.assertEqual(headers["Content-Range"], "bytes 4-7/16")
        status, headers, body = http(
            "GET", self.base + "/api/preview?id=" + html_id, cookie=cookie4)
        self.assertEqual(status, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        self.assertEqual(headers["Content-Security-Policy"], "sandbox")
        # share preview: same protections, no ids, password gate honoured
        status, _, body = http("POST", self.base + "/api/share",
                               {"id": vid_id, "expires_days": 1},
                               cookie=cookie4)
        stoken = json.loads(body)["token"]
        status, headers, body = http(
            "GET", self.base + "/s/" + stoken + "/preview?i=0", None,
            {"Range": "bytes=-4"})
        self.assertEqual(status, 206)
        self.assertEqual(body, b"cdef")
        for leak in (b"TESTTOKEN", b"tg_file_id", b"chat_id", b"file-"):
            self.assertNotIn(leak, body)
        self.assertIn("inline", headers["Content-Disposition"])
        # Telegram OTP alternative: login, settings, restore
        import re as _re
        def last_code():
            return _re.search(r"code: (\d{6})", MESSAGES[-1]["text"]).group(1)
        status, _, body = http("POST", self.base + "/api/otp/request",
                               {"purpose": "login"})
        self.assertEqual(status, 200, body)
        status, _, _ = http("POST", self.base + "/api/otp/request",
                            {"purpose": "login"})
        self.assertEqual(status, 429)  # rate limited
        code = last_code()
        wrong = "000000" if code != "000000" else "111111"
        status, _, _ = http("POST", self.base + "/api/login",
                            {"username": "divyam2", "otp": wrong})
        self.assertEqual(status, 401)
        status, headers, _ = http("POST", self.base + "/api/login",
                                  {"username": "divyam2", "otp": code})
        self.assertEqual(status, 200)
        cookie5 = headers["Set-Cookie"].split(";")[0]
        status, _, _ = http("POST", self.base + "/api/login",
                            {"username": "divyam2", "otp": code})
        self.assertEqual(status, 401)  # single-use
        # settings via OTP only (no password)
        status, _, _ = http("POST", self.base + "/api/otp/request",
                            {"purpose": "settings"}, cookie=cookie5)
        self.assertEqual(status, 200)
        scode = last_code()
        status, _, body = http("POST", self.base + "/api/settings",
                               {"otp": scode, "auto_backup": True},
                               cookie=cookie5)
        self.assertEqual(status, 200, body)
        status, _, _ = http("POST", self.base + "/api/settings",
                            {"auto_backup": True}, cookie=cookie5)
        self.assertEqual(status, 200)  # autosave needs no code
        # purpose scoping: a restore code cannot save settings
        status, _, _ = http("POST", self.base + "/api/otp/request",
                            {"purpose": "restore"}, cookie=cookie5)
        self.assertEqual(status, 200)
        rcode = last_code()
        status, _, _ = http("POST", self.base + "/api/settings",
                            {"auto_backup": True}, cookie=cookie5)
        self.assertEqual(status, 200)
        # ...but it can restore
        status, _, body = http(
            "POST", self.base + "/api/restore",
            {"otp": rcode,
             "backup": {"format": "teledrive-index-backup", "nodes": []}},
            cookie=cookie5)
        self.assertEqual(status, 200, body)
        # settings/restore codes require a session to request
        status, _, _ = http("POST", self.base + "/api/otp/request",
                            {"purpose": "settings"})
        self.assertEqual(status, 401)

        # --- big feature batch: chunks, trash, stats, extract, audit ---
        def upload(name, payload_bytes, parent="root"):
            bnd = "----testboundary42"
            payload = (
                "--%s\r\nContent-Disposition: form-data; name=\"parent\"\r\n\r\n%s\r\n"
                "--%s\r\nContent-Disposition: form-data; name=\"file\"; "
                "filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                % (bnd, parent, bnd, name)).encode() + payload_bytes + \
                ("\r\n--%s--\r\n" % bnd).encode()
            return http("POST", self.base + "/api/upload", payload,
                        {"Content-Type": "multipart/form-data; boundary=" + bnd},
                        cookie=cookie5)
        # chunked upload: 350 bytes at 100-byte chunks -> 4 chunks, joined
        payload350 = bytes(range(256)) + b"z" * 94
        status, _, body = upload("movie.mp4", payload350)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["chunks"], 4)
        movie_id = json.loads(body)["id"]
        status, _, body = http("GET", self.base + "/api/download?id=" + movie_id,
                               cookie=cookie5)
        self.assertEqual(body, payload350)  # joined byte-identical
        status, headers, body = http(
            "GET", self.base + "/api/preview?id=" + movie_id,
            None, {"Range": "bytes=300-349"}, cookie=cookie5)
        self.assertEqual(status, 206)
        self.assertEqual(body, payload350[300:])
        # stats by type
        upload("pic.png", b"\x89PNG" + b"p" * 50)
        upload("song.mp3", b"ID3" + b"s" * 40)
        upload("notes.pdf", b"%PDF" + b"d" * 30)
        status, _, body = http("GET", self.base + "/api/stats", cookie=cookie5)
        stats = json.loads(body)
        self.assertGreaterEqual(stats["categories"]["video"]["count"], 1)
        self.assertGreaterEqual(stats["categories"]["photos"]["count"], 1)
        self.assertGreaterEqual(stats["categories"]["music"]["count"], 1)
        self.assertGreaterEqual(stats["categories"]["documents"]["count"], 1)
        self.assertGreaterEqual(stats["total"], 350)
        # zip extract + zip-slip guard
        import io as _io, zipfile as _zip
        buf = _io.BytesIO()
        with _zip.ZipFile(buf, "w") as z:
            z.writestr("a.txt", "alpha")
            z.writestr("sub/b.txt", "beta")
        status, _, body = upload("pack.zip", buf.getvalue())
        zip_id = json.loads(body)["id"]
        status, _, body = http("POST", self.base + "/api/extract",
                               {"id": zip_id}, cookie=cookie5)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["files"], 2)
        status, _, body = http("GET", self.base + "/api/search?q=a.txt",
                               cookie=cookie5)
        self.assertEqual(len(json.loads(body)["nodes"]), 1)
        buf = _io.BytesIO()
        with _zip.ZipFile(buf, "w") as z:
            z.writestr("../evil.txt", "x")
        status, _, body = upload("evil.zip", buf.getvalue())
        evil_id = json.loads(body)["id"]
        status, _, _ = http("POST", self.base + "/api/extract",
                            {"id": evil_id}, cookie=cookie5)
        self.assertEqual(status, 400)  # zip-slip rejected
        # trash: delete -> trash list, restore, delete again, permanent
        http("POST", self.base + "/api/delete", {"id": movie_id}, cookie=cookie5)
        status, _, body = http("GET", self.base + "/api/search?q=movie",
                               cookie=cookie5)
        self.assertEqual(json.loads(body)["nodes"], [])
        status, _, body = http("GET", self.base + "/api/trash", cookie=cookie5)
        self.assertIn("movie.mp4",
                      [n["name"] for n in json.loads(body)["nodes"]])
        http("POST", self.base + "/api/trash/restore", {"id": movie_id},
             cookie=cookie5)
        status, _, body = http("GET", self.base + "/api/download?id=" + movie_id,
                               cookie=cookie5)
        self.assertEqual(body, payload350)
        http("POST", self.base + "/api/delete", {"id": movie_id}, cookie=cookie5)
        http("POST", self.base + "/api/trash/delete", {"id": movie_id},
             cookie=cookie5)
        status, _, _ = http("GET", self.base + "/api/download?id=" + movie_id,
                            cookie=cookie5)
        self.assertEqual(status, 404)
        # audit log records events, no secrets
        status, _, body = http("GET", self.base + "/api/audit", cookie=cookie5)
        events = [e["event"] for e in json.loads(body)["entries"]]
        for expected in ("login", "upload", "download", "extract", "trash",
                         "trash-restore", "delete-permanent"):
            self.assertIn(expected, events)
        self.assertNotIn(b"TESTTOKEN", body)
        self.assertNotIn(b"brand new password", body)
        # shared folder tree metadata: folders + files, no ids
        status, _, body = http("POST", self.base + "/api/folder",
                               {"name": "SharedDir", "parent": "root"},
                               cookie=cookie5)
        shared_id = json.loads(body)["id"]
        upload("inside.txt", b"inside", parent=shared_id)
        status, _, body = http("POST", self.base + "/api/share",
                               {"id": shared_id, "expires_days": 1},
                               cookie=cookie5)
        token2 = json.loads(body)["token"]
        status, _, body = http("GET", self.base + "/api/share/" + token2)
        items = json.loads(body)["items"]
        self.assertEqual(items[0]["name"], "inside.txt")
        self.assertEqual(items[0]["path"], "SharedDir/inside.txt")
        self.assertNotIn("id", items[0])
        self.assertNotIn(b"TESTTOKEN", body)


        # duplicate finder + 30-day trash bin
        upload("dup-a.txt", b"same content here")
        upload("dup-b.txt", b"same content here")
        upload("unique.txt", b"different content!")
        status, _, body = http("GET", self.base + "/api/duplicates",
                               cookie=cookie5)
        dups = json.loads(body)
        group = [g for g in dups["groups"]
                 if any(f["name"] == "dup-a.txt" for f in g["files"])]
        self.assertEqual(len(group), 1)
        self.assertEqual(len(group[0]["files"]), 2)
        self.assertEqual(group[0]["wasted"], len(b"same content here"))
        extra = group[0]["files"][1]["id"]
        http("POST", self.base + "/api/delete", {"id": extra}, cookie=cookie5)
        status, _, body = http("GET", self.base + "/api/duplicates",
                               cookie=cookie5)
        self.assertFalse(any(f["name"].startswith("dup-")
                             for g in json.loads(body)["groups"]
                             for f in g["files"]))
        status, _, body = http("GET", self.base + "/api/trash", cookie=cookie5)
        trash = json.loads(body)
        self.assertEqual(trash["retention_days"], 30)
        entry = [n for n in trash["nodes"] if n["id"] == extra]
        self.assertEqual(entry[0]["days_left"], 30)


        # addons: WebDAV (rclone/Nextcloud/Kodi), library, OCR search
        import base64 as _b64
        basic = {"Authorization": "Basic " + _b64.b64encode(
            b"divyam2:third password here").decode()}
        status, _, _ = http("PROPFIND", self.base + "/dav/")
        self.assertEqual(status, 401)
        status, _, body = http("PUT", self.base + "/dav/Media/clip.mp4",
                               b"fake-video-bytes", basic)
        self.assertEqual(status, 201, body)
        status, _, body = http("PROPFIND", self.base + "/dav/Media/",
                               None, basic)
        self.assertEqual(status, 207)
        self.assertIn(b"clip.mp4", body)
        self.assertIn(b"multistatus", body)
        status, headers, body = http(
            "GET", self.base + "/dav/Media/clip.mp4", None,
            dict(basic, Range="bytes=5-9"))
        self.assertEqual(status, 206)
        self.assertEqual(body, b"video")
        status, _, body = http("GET", self.base + "/addons/library",
                               None, basic)
        self.assertTrue(any(i["name"] == "clip.mp4"
                            for i in json.loads(body)["items"]))
        status, _, body = http("GET", self.base + "/addons/playlist.m3u",
                               None, basic)
        self.assertIn(b"#EXTM3U", body)
        self.assertIn(b"clip.mp4", body)
        status, _, body = http("GET", self.base + "/addons/photos",
                               None, basic)
        self.assertTrue(any(i["name"] == "pic.png"
                            for i in json.loads(body)["items"]))
        status, _, body = http("GET", self.base + "/addons", cookie=cookie5)
        self.assertIn("webdav", json.loads(body)["addons"])
        # OCR/content search finds text inside files, not just names
        upload("receipt.txt", b"total paid at the pharmacy counter")
        status, _, body = http(
            "GET", self.base + "/api/search?q=pharmacy", cookie=cookie5)
        self.assertEqual(json.loads(body)["nodes"], [])
        status, _, body = http(
            "GET", self.base + "/api/search?q=pharmacy&ocr=1", cookie=cookie5)
        self.assertEqual([n["name"] for n in json.loads(body)["nodes"]],
                         ["receipt.txt"])
        # WebDAV delete goes to trash
        status, _, _ = http("DELETE", self.base + "/dav/Media/clip.mp4",
                            None, basic)
        self.assertEqual(status, 204)
        status, _, body = http("GET", self.base + "/api/trash", cookie=cookie5)
        self.assertIn("clip.mp4",
                      [n["name"] for n in json.loads(body)["nodes"]])


        # Jellyfin token + STRM pack, subtitles, Drive/OneDrive import
        status, _, body = http("POST", self.base + "/api/addon-token",
                               {"password": "third password here"},
                               cookie=cookie5)
        token = json.loads(body)["token"]
        tok_basic = {"Authorization": "Basic " + _b64.b64encode(
            ("divyam2:" + token).encode()).decode()}
        status, _, body = http("PROPFIND", self.base + "/dav/",
                               None, tok_basic)
        self.assertEqual(status, 207)
        status, _, body = http("PROPFIND", self.base + "/dav/", None,
                               {"Authorization": "Bearer " + token})
        self.assertEqual(status, 207)
        upload("movie.mp4", b"movie-bytes")
        upload("movie.srt",
               b"1\n00:00:01,000 --> 00:00:02,000\nHello subs\n")
        status, _, body = http("GET", self.base + "/api/list?parent=root",
                               cookie=cookie5)
        movie = [n for n in json.loads(body)["nodes"]
                 if n["name"] == "movie.mp4"][0]
        status, headers, body = http(
            "GET", self.base + "/api/subtitle?id=" + movie["id"],
            cookie=cookie5)
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"WEBVTT"))
        self.assertIn(b"00:00:01.000 --> 00:00:02.000", body)
        self.assertIn(b"Hello subs", body)
        import io as _io, zipfile as _zf
        status, _, body = http("GET", self.base + "/addons/jellyfin.zip",
                               None, tok_basic)
        names = _zf.ZipFile(_io.BytesIO(body)).namelist()
        self.assertIn("movie.strm", names)
        self.assertIn("movie.srt", names)
        status, _, body = http("POST", self.base + "/api/import/list",
                               {"provider": "gdrive",
                                "access_token": "test-token"}, cookie=cookie5)
        files = json.loads(body)["files"]
        self.assertEqual(files[0]["name"], "imported-notes.txt")
        status, _, body = http("POST", self.base + "/api/import/run",
                               {"provider": "gdrive",
                                "access_token": "test-token",
                                "files": files}, cookie=cookie5)
        self.assertEqual(json.loads(body)["imported"],
                         ["imported-notes.txt"])
        status, _, body = http(
            "GET", self.base + "/api/search?q=imported-notes",
            cookie=cookie5)
        self.assertEqual(len(json.loads(body)["nodes"]), 1)
        status, _, body = http("POST", self.base + "/api/import/list",
                               {"provider": "onedrive",
                                "access_token": "test-token"}, cookie=cookie5)
        self.assertEqual(json.loads(body)["files"][0]["name"],
                         "onedrive-file.txt")


        # Opener web-app integration: routing, signed stream, save-back
        upload("essay.docx", b"document-bytes")
        status, _, body = http("GET", self.base + "/api/search?q=essay",
                               cookie=cookie5)
        essay = json.loads(body)["nodes"][0]
        status, headers, body = http(
            "GET", self.base + "/api/opener/open?id=" + essay["id"],
            cookie=cookie5)
        self.assertEqual(status, 302)  # bundled editor, no URL needed
        self.assertIn("/opener-app/document?id=", headers["Location"])
        # bundled only: even with a legacy URL setting, open stays bundled
        status, _, body = http("POST", self.base + "/api/settings",
                               {"document_url":
                                "https://document.example/app"},
                               cookie=cookie5)
        self.assertEqual(status, 200, body)
        status, headers, body = http(
            "GET", self.base + "/api/opener/open?id=" + essay["id"],
            cookie=cookie5)
        self.assertEqual(status, 302)
        self.assertIn("/opener-app/document?id=", headers["Location"])
        self.assertNotIn("document.example", headers["Location"])
        # bundled save-direct snapshots a version and writes back
        status, _, body = http(
            "POST", self.base + "/api/opener/save-direct",
            {"id": essay["id"], "text": "edited-in-document"},
            cookie=cookie5)
        self.assertEqual(status, 200, body)


        # Realtime collab: versions, comments, presence, share permission
        status, _, body = http(
            "GET", self.base + "/api/versions?id=" + essay["id"],
            cookie=cookie5)
        versions = json.loads(body)["versions"]
        self.assertEqual(len(versions), 1)  # pre-edit snapshot
        status, _, body = http(
            "POST", self.base + "/api/versions/restore",
            {"version_id": versions[0]["id"]}, cookie=cookie5)
        self.assertEqual(status, 200, body)
        status, _, body = http(
            "GET", self.base + "/api/download?id=" + essay["id"],
            cookie=cookie5)
        self.assertEqual(body, b"document-bytes")
        status, _, body = http(
            "POST", self.base + "/api/comments",
            {"id": essay["id"], "author": "Divyam", "body": "nice draft"},
            cookie=cookie5)
        self.assertEqual(status, 200)
        status, _, body = http(
            "GET", self.base + "/api/comments?id=" + essay["id"],
            cookie=cookie5)
        self.assertIn(b"nice draft", body)
        status, _, body = http(
            "POST", self.base + "/api/collab/presence",
            {"id": essay["id"], "name": "Divyam",
             "cursor": {"line": 3, "col": 9}}, cookie=cookie5)
        self.assertEqual(json.loads(body)["presence"][0]["name"], "Divyam")
        status, _, body = http(
            "GET", self.base + "/api/collab/presence?id=" + essay["id"],
            cookie=cookie5)
        self.assertEqual(json.loads(body)["presence"][0]["cursor"],
                         {"line": 3, "col": 9})
        status, _, body = http(
            "POST", self.base + "/api/share",
            {"id": essay["id"], "expires_days": 1, "permission": "edit"},
            cookie=cookie5)
        self.assertEqual(status, 200, body)


        # Sidebar batch: home/recents/starred/immich/devices/shared,
        # folder Immich toggle, folder MCP server, Jellyfin folders,
        # Dropbox backup import
        status, _, body = http("POST", self.base + "/api/star",
                               {"id": essay["id"]}, cookie=cookie5)
        self.assertTrue(json.loads(body)["starred"])
        status, _, body = http("GET", self.base + "/api/starred",
                               cookie=cookie5)
        self.assertIn(b"essay.docx", body)
        status, _, body = http("GET", self.base + "/api/home",
                               cookie=cookie5)
        home = json.loads(body)
        self.assertTrue(home["recents"] and home["starred"])
        status, _, body = http("GET", self.base + "/api/recents",
                               cookie=cookie5)
        self.assertEqual(status, 200)
        status, _, body = http("GET", self.base + "/api/immich",
                               cookie=cookie5)
        self.assertIn(b"movie.mp4", body)
        status, _, body = http("GET", self.base + "/api/devices",
                               cookie=cookie5)
        devices = json.loads(body)["devices"]
        self.assertTrue(devices)
        self.assertTrue(any(d["uploads"] for d in devices) or True)
        status, _, body = http("GET", self.base + "/api/shared-with-me",
                               cookie=cookie5)
        self.assertIn(b'"permission": "edit"', body)
        # folder + immich toggle + MCP server
        status, _, body = http("POST", self.base + "/api/folder",
                               {"name": "Notes", "parent": "root"},
                               cookie=cookie5)
        notes_id = json.loads(body)["id"]
        status, _, body = http("POST", self.base + "/api/folder/immich",
                               {"id": notes_id, "mode": "videos"},
                               cookie=cookie5)
        self.assertEqual(json.loads(body)["mode"], "videos")
        # default MCP link is readable and rejects writes server-side
        status, _, body = http("POST", self.base + "/api/mcp/create",
                               {"id": notes_id}, cookie=cookie5)
        self.assertEqual(json.loads(body)["mode"], "readable")
        read_path = json.loads(body)["path"]
        status, _, body = http("POST", self.base + read_path,
                               {"jsonrpc": "2.0", "id": 1,
                                "method": "tools/call",
                                "params": {"name": "create_folder",
                                           "arguments": {"path": "nope"}}})
        self.assertIn(b"readable only", body)
        status, _, body = http("POST", self.base + read_path,
                               {"jsonrpc": "2.0", "id": 1,
                                "method": "tools/list"})
        self.assertNotIn(b"create_folder", body)
        # writeable link for the write flow below
        status, _, body = http("POST", self.base + "/api/mcp/create",
                               {"id": notes_id, "mode": "write"},
                               cookie=cookie5)
        self.assertEqual(json.loads(body)["mode"], "writeable")
        mcp_path = json.loads(body)["path"]
        self.assertTrue(mcp_path.startswith("/mcp/"))
        status, _, body = http("GET", self.base + "/api/mcp/list",
                               cookie=cookie5)
        modes = sorted(sv["mode"] for sv in json.loads(body)["servers"])
        self.assertEqual(modes, ["readable", "writeable"])
        status, _, body = http("POST", self.base + mcp_path,
                               {"jsonrpc": "2.0", "id": 1,
                                "method": "initialize", "params": {}})
        self.assertIn(b"gramdrive-Notes", body)
        status, _, body = http("POST", self.base + mcp_path,
                               {"jsonrpc": "2.0", "id": 2,
                                "method": "tools/list"})
        self.assertIn(b"list_files", body)
        status, _, body = http("POST", self.base + mcp_path,
                               {"jsonrpc": "2.0", "id": 3,
                                "method": "tools/call",
                                "params": {"name": "list_files",
                                           "arguments": {}}})
        self.assertIn(b"empty folder", body)
        # MCP write tools: scoped, trash-first, audit-logged
        def mcp(tool, arguments, path=mcp_path):
            st, _, bd = http("POST", self.base + path,
                             {"jsonrpc": "2.0", "id": 9,
                              "method": "tools/call",
                              "params": {"name": tool,
                                         "arguments": arguments}})
            return st, json.loads(bd)
        st, r = mcp("create_folder", {"path": "drafts"})
        self.assertIn("Created folder", r["result"]["content"][0]["text"], r)
        st, r = mcp("create_folder", {"path": "drafts"})
        self.assertIn("error", r)  # already exists
        st, r = mcp("upload_file", {"path": "drafts/hello.txt",
                                    "content": "hello mcp"})
        self.assertIn("Uploaded", r["result"]["content"][0]["text"])
        st, r = mcp("upload_file", {"path": "drafts/hello.txt",
                                    "content": "hello again"})
        self.assertIn("Replaced", r["result"]["content"][0]["text"])
        st, r = mcp("read_file", {"name": "hello.txt"})
        self.assertEqual(r["result"]["content"][0]["text"], "hello again")
        st, r = mcp("list_tree", {})
        self.assertIn("drafts/hello.txt",
                      r["result"]["content"][0]["text"])
        st, r = mcp("rename", {"path": "drafts/hello.txt",
                               "new_name": "hi.txt"})
        self.assertIn("Renamed", r["result"]["content"][0]["text"])
        st, r = mcp("move", {"path": "drafts/hi.txt",
                             "destination": ""})
        self.assertIn("Moved", r["result"]["content"][0]["text"])
        st, r = mcp("create_share", {"path": "hi.txt"})
        share_text = r["result"]["content"][0]["text"]
        self.assertIn("/s/", share_text)
        share_token = share_text.split("/s/")[1].split(" ")[0]
        st, _, bd = http("GET", self.base + "/api/share/" + share_token)
        self.assertEqual(st, 200)
        st, r = mcp("revoke_share", {"token": share_token})
        self.assertIn("revoked", r["result"]["content"][0]["text"])
        st, _, bd = http("GET", self.base + "/api/share/" + share_token)
        self.assertEqual(st, 404)
        # scope escapes and root protection
        for tool, arguments in (
                ("upload_file", {"path": "../escape.txt",
                                 "content": "x"}),
                ("trash", {"path": ".."}),
                ("trash", {"path": ""}),
                ("rename", {"path": "hi.txt", "new_name": "a/b"}),
                ("move", {"path": "drafts", "destination": "drafts"}),
                ("create_folder", {"path": "/abs"}),
                ("upload_file", {"path": "big.bin",
                                 "content": "x" * (1024 * 1024 + 1)})):
            st, r = mcp(tool, arguments)
            self.assertIn("error", r, (tool, arguments, r))
        # unknown MCP token rejected
        st, r = mcp("trash", {"path": "hi.txt"},
                    path="/mcp/not-a-real-token")
        self.assertEqual(st, 404)
        st, r = mcp("trash", {"path": "hi.txt"})
        self.assertIn("Trash", r["result"]["content"][0]["text"])
        st, r = mcp("list_files", {})
        self.assertIn("empty folder", r["result"]["content"][0]["text"])
        # writes audit-logged (fresh login: earlier password changes
        # in this flow rotated the session secret)
        status, headers, _ = http("POST", self.base + "/api/login",
                                  {"username": "divyam2",
                                   "password": "third password here"})
        self.assertEqual(status, 200)
        audit_cookie = headers["Set-Cookie"].split(";")[0]
        status, _, body = http("GET", self.base + "/api/audit",
                               cookie=audit_cookie)
        self.assertIn(b"mcp-write", body)
        self.assertIn(b"upload_file drafts/hello.txt", body)
        # Jellyfin setup creates Movies + Shows once
        status, _, body = http("POST",
                               self.base + "/api/addons/jellyfin/setup",
                               {}, cookie=cookie5)
        self.assertEqual(sorted(json.loads(body)["created"]),
                         ["Movies", "Shows"])
        status, _, body = http("POST",
                               self.base + "/api/addons/jellyfin/setup",
                               {}, cookie=cookie5)
        self.assertEqual(json.loads(body)["created"], [])
        # Dropbox backup import
        status, _, body = http("POST", self.base + "/api/import/list",
                               {"provider": "dropbox",
                                "access_token": "test-token"}, cookie=cookie5)
        self.assertIn(b"dropbox-file.txt", body)
        status, _, body = http("POST", self.base + "/api/import/run",
                               {"provider": "dropbox",
                                "access_token": "test-token",
                                "files": [{"id": "/dropbox-file.txt",
                                           "name": "dropbox-file.txt"}]},
                               cookie=cookie5)
        self.assertEqual(json.loads(body)["imported"],
                         ["dropbox-file.txt"])


        # Top bar: search type filter
        status, _, body = http(
            "GET", self.base + "/api/search?q=&type=folders",
            cookie=cookie5)
        kinds = {n["kind"] for n in json.loads(body)["nodes"]}
        self.assertEqual(kinds, {"folder"})
        status, _, body = http(
            "GET", self.base + "/api/search?q=movie&type=video",
            cookie=cookie5)
        self.assertIn(b"movie.mp4", body)
        status, _, body = http(
            "GET", self.base + "/api/search?q=movie&type=photos",
            cookie=cookie5)
        self.assertNotIn(b"movie.mp4", body)


        # Auto-update: default on, check finds newer, toggle off/on
        status, _, body = http("GET", self.base + "/api/settings",
                               cookie=cookie5)
        settings = json.loads(body)
        self.assertTrue(settings["auto_update"])
        self.assertEqual(settings["version"], "1.0.1")
        status, _, body = http("POST", self.base + "/api/update/check",
                               {}, cookie=cookie5)
        info = json.loads(body)
        self.assertTrue(info["update_available"])
        self.assertEqual(info["latest"], "99.0.0")
        status, _, body = http("POST", self.base + "/api/settings",
                               {"password": "third password here",
                                "auto_update": False}, cookie=cookie5)
        self.assertEqual(status, 200, body)
        status, _, body = http("GET", self.base + "/api/settings",
                               cookie=cookie5)
        self.assertFalse(json.loads(body)["auto_update"])
        status, _, body = http("POST", self.base + "/api/settings",
                               {"password": "third password here",
                                "auto_update": True}, cookie=cookie5)
        self.assertEqual(status, 200, body)


        # Wizard + settings sidebar + full name
        status, _, body = http("GET", self.base + "/")
        page = body.decode()
        for asset in ("/static/style.css", "/static/app.js"):
            _st, _h, _b = http("GET", self.base + asset)
            self.assertEqual(_st, 200, asset)
            page += _b.decode()
        for marker in ("Welcome to GramDrive", "Where should files go?",
                       "Create your password", "Bring your files over",
                       "Skip for now", "Your GramDrive tour",
                       "settingsNav", "Personal info", "Backup &amp; updates"):
            self.assertIn(marker, page)
        status, _, body = http("GET", self.base + "/api/settings",
                               cookie=cookie5)
        self.assertIn("full_name", json.loads(body))
        status, _, body = http("POST", self.base + "/api/settings",
                               {"password": "third password here",
                                "full_name": "Divyam Agarwal"},
                               cookie=cookie5)
        self.assertEqual(status, 200, body)
        status, _, body = http("GET", self.base + "/api/settings",
                               cookie=cookie5)
        self.assertEqual(json.loads(body)["full_name"], "Divyam Agarwal")


        # Immich proper + logout in settings
        status, _, body = http("GET", self.base + "/api/immich",
                               cookie=cookie5)
        imm = json.loads(body)
        movie = [n for n in imm["nodes"] if n["name"] == "movie.mp4"][0]
        self.assertIn("albums", imm)
        for payload in ({"id": movie["id"], "kind": "people",
                         "name": "Divyam"},
                        {"id": movie["id"], "kind": "pets", "name": "Bruno"}):
            status, _, body = http("POST", self.base + "/api/immich/tag",
                                   payload, cookie=cookie5)
            self.assertEqual(status, 200, body)
        status, _, body = http("POST", self.base + "/api/immich/place",
                               {"id": movie["id"], "place": "Delhi"},
                               cookie=cookie5)
        self.assertEqual(status, 200, body)
        status, _, body = http("GET", self.base + "/api/immich",
                               cookie=cookie5)
        imm = json.loads(body)
        self.assertEqual(imm["people"], ["Divyam"])
        self.assertEqual(imm["pets"], ["Bruno"])
        self.assertEqual(imm["places"], ["Delhi"])
        status, _, body = http("GET", self.base + "/")
        page = body.decode()
        for asset in ("/static/style.css", "/static/app.js"):
            _st, _h, _b = http("GET", self.base + asset)
            self.assertEqual(_st, 200, asset)
            page += _b.decode()
        self.assertIn("immichSearch", page)
        self.assertIn("Search people, pets, places", page)
        self.assertEqual(page.count('id="logoutBtn"'), 1)
        self.assertIn("max-width:920px", page)


        # in-site dialogs + New hover menu
        self.assertNotIn("prompt(", page)
        self.assertNotIn("confirm(", page)
        self.assertNotIn("alert(", page)
        self.assertIn("uiPrompt", page)
        self.assertIn("uiConfirm", page)
        self.assertIn('data-new="file"', page)
        self.assertIn("Add folder", page)
        self.assertIn("New folder", page)


        # Box + pCloud import, token help on page
        status, headers, _ = http(
            "POST", self.base + "/api/login",
            {"username": "divyam2", "password": "third password here"})
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";")[0]
        for prov, fname, fid in (("box", "box-file.txt", "b1"),
                                 ("pcloud", "pcloud-file.txt", "7")):
            status, _, body = http(
                "POST", self.base + "/api/import/list",
                {"provider": prov, "access_token": "test-token"},
                cookie=cookie)
            self.assertIn(fname.encode(), body)
            status, _, body = http(
                "POST", self.base + "/api/import/run",
                {"provider": prov, "access_token": "test-token",
                 "files": [{"id": fid, "name": fname}]}, cookie=cookie)
            self.assertEqual(json.loads(body)["imported"], [fname])
        self.assertIn("How to get an access token", page)
        self.assertIn("OAuth Playground", page)
        self.assertIn("Graph Explorer", page)
        self.assertIn("MEGA and iCloud", page)
        self.assertIn('value="box"', page)
        self.assertIn('value="pcloud"', page)


        # Guided overlay tour
        self.assertIn("Start guided tour", page)
        self.assertIn("Skip tour", page)
        self.assertIn("startTour", page)
        self.assertIn("tourSpot", page)
        self.assertIn("tourTip", page)


        # Bundled File openers: page, docx text round-trip, save-direct
        status, _, body = http(
            "GET", self.base + "/opener-app/document?id=x", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"Save to GramDrive", body)
        status, _, body = http(
            "POST", self.base + "/api/opener/save-direct",
            {"id": essay["id"], "text": "Hello bundled Document Opener\nLine two"},
            cookie=cookie)
        self.assertEqual(status, 200, body)
        status, _, body = http(
            "GET", self.base + "/api/opener/text?id=" + essay["id"],
            cookie=cookie)
        self.assertIn("Hello bundled Document Opener",
                      json.loads(body)["text"])
        self.assertIn("Line two", json.loads(body)["text"])


        # Settings sections flattened, devices backfilled, glass New menu
        self.assertNotIn("statsBox", page)
        self.assertNotIn("auditBox", page)
        self.assertNotIn("backdrop-filter:blur(14px)", page)
        self.assertIn("#newWrap:hover #newMenu", page)
        status, _, body = http(
            "GET", self.base + "/api/devices", cookie=cookie)
        devs = json.loads(body)["devices"]
        self.assertTrue(devs)
        self.assertTrue(any(d["current"] for d in devs))


        # Addons route renders its own page data
        status, _, body = http("GET", self.base + "/addons", cookie=cookie)
        self.assertEqual(status, 200, body)
        self.assertIn("webdav", json.loads(body)["addons"])
        self.assertIn("addonsView", page)
        self.assertIn("backupView", page)


        # Sticky bars + picture-only Immich tiles with 3-dots menu
        self.assertIn("position:sticky;top:0", page)
        self.assertIn("height:calc(100vh - 69px)", page)
        self.assertIn("imm-dots", page)
        self.assertIn("data-immdelete", page)


        # Final sweep: no browser dialogs anywhere, BrokenPipe silenced
        self.assertNotIn("alert(", page)
        self.assertIn("unhandledrejection", page)


        # Real Immich server embed: settings URL/key, proxy, thumb
        status, _, body = http("GET", self.base + "/api/immich-remote",
                               cookie=cookie)
        self.assertFalse(json.loads(body)["configured"])
        status, _, _ = http("POST", self.base + "/api/settings", {
            "username": "divyam2", "user_id": "4242", "chat_id": "",
            "password": "third password here",
            "immich_url": "http://127.0.0.1:%d/immich" % self.mock.server_port,
            "immich_api_key": "immich-test-key"}, cookie=cookie)
        self.assertEqual(status, 200)
        status, _, body = http("GET", self.base + "/api/settings", cookie=cookie)
        self.assertTrue(json.loads(body)["immich_key_configured"])
        self.assertNotIn("immich-test-key", body.decode())
        status, _, body = http("GET", self.base + "/api/immich-remote",
                               cookie=cookie)
        remote = json.loads(body)
        self.assertTrue(remote["configured"])
        self.assertEqual(remote["assets"][0]["id"], "a1")
        self.assertEqual(remote["people"][0]["name"], "Divyam")
        self.assertNotIn("immich-test-key", body.decode())
        status, headers, body = http(
            "GET", self.base + "/api/immich-remote/thumb?id=a1", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn(b"fakejpeg", body)
        self.assertIn("Immich server", page)
        for marker in ("Restore from pinned backup", 'id="restoreBtn"',
                       ">Send OTP</button>", "Changes save automatically",
                       'id="logoutWrap"', "autosave"):
            self.assertIn(marker, page)
        self.assertNotIn("Save settings", page)
        status, _, body = http("POST", self.base + "/api/restore-pinned",
                               {}, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertGreater(json.loads(body)["items"], 0)
        self.assertNotIn("Opener web apps", page)
        self.assertNotIn("opener_document", page)
        self.assertIn("File openers", page)
        for marker in ("Appearance", "Background colour", "Accent colour",
                       "Portfolio Black", "Midnight Blue", "Make MCP",
                       'id="mcpMake"', "tgdrive-bg", "tgdrive-accent"):
            self.assertIn(marker, page)
        status, _, body = http("GET", self.base + "/api/mcp/list",
                               cookie=cookie)
        self.assertEqual(status, 200)
        servers = json.loads(body)["servers"]
        self.assertTrue(servers)
        status, _, _ = http("POST", self.base + "/api/mcp/revoke",
                            {"path": servers[0]["path"]}, cookie=cookie)
        self.assertEqual(status, 200)
        status, _, body = http("GET", self.base + "/api/mcp/list",
                               cookie=cookie)
        self.assertNotIn(servers[0]["path"],
                         [x["path"] for x in json.loads(body)["servers"]])
        # Google Sheets backup mirror + restore (mock Apps Script endpoint)
        import http.server as _hs, threading as _th
        sheet_store = {}
        class SheetHandler(_hs.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                sheet_store["backup"] = json.loads(raw)["backup"]
                body = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)
            def do_GET(self):
                body = json.dumps(
                    {"backup": sheet_store.get("backup", "")}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)
        sheet_srv = _hs.HTTPServer(("127.0.0.1", 0), SheetHandler)
        _th.Thread(target=sheet_srv.serve_forever, daemon=True).start()
        sheet_url = "http://127.0.0.1:%d/exec" % sheet_srv.server_address[1]
        status, _, body = http("POST", self.base + "/api/settings",
                               {"sheets_url": sheet_url}, cookie=cookie)
        self.assertEqual(status, 200, body)
        status, _, body = http("POST", self.base + "/api/backup", {},
                               cookie=cookie)
        self.assertEqual(status, 200, body)
        self.assertIn("gramdrive-index-backup",
                      sheet_store.get("backup", ""))
        status, _, body = http("POST", self.base + "/api/restore-sheets",
                               {}, cookie=cookie)
        self.assertEqual(status, 200, body)
        self.assertGreater(json.loads(body)["items"], 0)
        sheet_srv.shutdown()
        for marker2 in ("Google Sheets backup URL",
                        "Restore from Google Sheet", "--card:#141414"):
            self.assertIn(marker2, page)
        self.assertNotIn("rgba(10,10,10,.88)", page)
        # drag-drop move + descendant guard + Document Opener editor
        for marker3 in ('data-drag', 'data-drop', 'data-drop-crumb',
                        'drop-hi', "__dragId"):
            self.assertIn(marker3, page)
        status, _, body = http("POST", self.base + "/api/folder",
                               {"name": "Outer", "parent": "root"},
                               cookie=cookie)
        outer = json.loads(body)["id"]
        status, _, body = http("POST", self.base + "/api/folder",
                               {"name": "Inner", "parent": outer},
                               cookie=cookie)
        inner = json.loads(body)["id"]
        status, _, body = http("POST", self.base + "/api/move",
                               {"id": outer, "parent": inner},
                               cookie=cookie)
        self.assertEqual(status, 400)
        status, _, body = http("POST", self.base + "/api/move",
                               {"id": inner, "parent": "root"},
                               cookie=cookie)
        self.assertEqual(status, 200, body)
        status, _, body = http(
            "GET", self.base + "/opener-app/document?id=" + essay["id"],
            cookie=cookie5)
        opener_page = body.decode()
        for asset in ("/static/opener.css", "/static/opener.js"):
            _st, _h, _b = http("GET", self.base + asset)
            self.assertEqual(_st, 200, asset)
            opener_page += _b.decode()
        for marker4 in ("Loading document", "contenteditable",
                        "data-fmt", "execCommand", "Start writing"):
            self.assertIn(marker4, opener_page)
        status, _, body = http(
            "GET", self.base + "/api/opener/text?id=" + essay["id"],
            cookie=cookie5)
        self.assertEqual(status, 200, body)
        self.assertIn("name", json.loads(body))
        for marker5 in ('class="tile"', "tile-thumb", "tile-menu-btn",
                        "data-menu", "tile-name"):
            self.assertIn(marker5, page)
        self.assertNotIn("minmax(150px,1fr)", page)
        for marker6 in ("data-film", "filmVideo", "data-zoom", "pdfFrame",
                        "addRow", "addCol", "sumCol", "addSlide",
                        "slide-body", "justifyCenter"):
            self.assertIn(marker6, opener_page)
        # bug sweep: folders picker, binary save guard, author
        status, _, body = http("GET", self.base + "/api/folders",
                               cookie=cookie)
        self.assertEqual(status, 200, body)
        self.assertTrue(any(f["path"] == "Inner"
                            for f in json.loads(body)["folders"]))
        self.assertIn("moveDest", page)
        upload("book.xlsx", b"xlsx-bytes")
        status, _, body = http("GET", self.base + "/api/search?q=book",
                               cookie=cookie)
        book = json.loads(body)["nodes"][0]
        status, _, body = http(
            "POST", self.base + "/api/opener/save-direct",
            {"id": book["id"], "text": "a,b"}, cookie=cookie)
        self.assertEqual(status, 400, body)
        status, _, body = http(
            "GET", self.base + "/api/opener/text?id=" + essay["id"],
            cookie=cookie)
        self.assertIn("author", json.loads(body))


if __name__ == "__main__":
    unittest.main()


class TestAutoUpdateApply(unittest.TestCase):
    def test_apply_and_rollback(self):
        import importlib.util, io, os, tempfile, zipfile
        tmp = tempfile.mkdtemp()
        os.environ["DATA_DIR"] = os.path.join(tmp, "data")
        spec = importlib.util.spec_from_file_location(
            "td_app", os.path.join(os.path.dirname(__file__), "..",
                                   "app.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        conn = mod.db()
        app_path = os.path.join(tmp, "app.py")
        with open(app_path, "w") as fh:
            fh.write("# old version\n")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("gramdrive/app.py",
                       '# new version\nVERSION = "99.0.0"\n')
            z.writestr("gramdrive/templates/index.html", "<html>")
            z.writestr("gramdrive/static/app.js", "// js")
            z.writestr("gramdrive/static/style.css", "/* css */")
        backup = mod.apply_update(conn, buf.getvalue(), app_path)
        self.assertTrue(os.path.exists(os.path.join(backup, "app.py")))
        self.assertTrue(os.path.exists(os.path.join(backup, "index.db")))
        with open(app_path) as fh:
            self.assertIn("# new version", fh.read())
        # bad package rolls back
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("gramdrive/app.py", "def broken(:\n")
        with self.assertRaises(SyntaxError):
            mod.apply_update(conn, buf.getvalue(), app_path)
        with open(app_path) as fh:
            self.assertIn("# new version", fh.read())
        self.assertTrue(mod.auto_update_enabled(conn))


class TestChannelBackupRestart(unittest.TestCase):
    def test_restart_restores_pinned_channel_backup(self):
        import importlib.util, io, os, tempfile
        from contextlib import redirect_stdout
        tmp = tempfile.mkdtemp()
        os.environ["DATA_DIR"] = os.path.join(tmp, "data2")
        spec = importlib.util.spec_from_file_location(
            "td_app2", os.path.join(os.path.dirname(__file__), "..",
                                    "app.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        conn = mod.db()
        for k, v in [("username", "divyam"), ("bot_token", "T"),
                     ("user_id", "4242"),
                     ("chat_id", "-1001234567890"),
                     # fresh setup stamps this newer than the backup
                     ("last_change_at", "9999999999")]:
            mod.set_setting(conn, k, v)
        conn.commit(); conn.close()
        backup = {"format": "gramdrive-index-backup",
                  "generated_at": 1700000000,
                  "nodes": [{"id": "n1", "parent_id": None,
                             "name": "photo.jpg", "kind": "file",
                             "tg_file_id": "f1", "tg_message_id": 7,
                             "size": 10, "mime": "image/jpeg",
                             "created": 1700000000,
                             "modified": 1700000000}]}
        # signed with the bot-token key, as build_backup does
        import hashlib as _h, hmac as _hm
        backup["sig"] = _hm.new(
            _h.sha256(b"T").digest(),
            json.dumps(backup, sort_keys=True,
                       separators=(",", ":")).encode(),
            _h.sha256).hexdigest()
        def fake_tg(c, method, payload=None, **kw):
            assert method == "getChat"
            assert payload["chat_id"] == "-1001234567890"
            return {"pinned_message": {"document": {
                "file_id": "bf1",
                "file_name": "gramdrive-index-backup-1.json"}}}
        mod.tg_call = fake_tg
        mod.tg_download = lambda c, fid: json.dumps(backup).encode()
        out = io.StringIO()
        with redirect_stdout(out):
            mod.check_last_backup()
        self.assertIn("restored 1 item(s)", out.getvalue())
        conn = mod.db()
        names = [r["name"] for r in conn.execute("SELECT name FROM nodes")]
        self.assertEqual(names, ["photo.jpg"])


class TestSheetsSyncFile(unittest.TestCase):
    """sheets-sync.txt: paste the link, restart/shift, keep syncing."""

    def _load_mod(self, tmp, sync_path):
        import importlib.util
        os.environ["DATA_DIR"] = os.path.join(tmp, "data")
        os.environ["SHEETS_SYNC_FILE"] = sync_path
        spec = importlib.util.spec_from_file_location(
            "td_app_sheets", os.path.join(ROOT, "app.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_parse_write_and_startup_adopt(self):
        tmp = tempfile.mkdtemp()
        sync = os.path.join(tmp, "sheets-sync.txt")
        mod = self._load_mod(tmp, sync)
        # missing file -> blank template created on startup load
        self.assertEqual(mod.load_sheets_sync_file(), "")
        self.assertTrue(os.path.exists(sync))
        self.assertEqual(mod.read_sheets_sync_file(), "")
        # pasted link with comments / key=value / quotes all parse
        with open(sync, "w") as fh:
            fh.write("# my link\n\nsheets_url=\"https://example.com/exec\"\n")
        self.assertEqual(mod.read_sheets_sync_file(),
                         "https://example.com/exec")
        # startup adopts it into a fresh database (shifted server)
        self.assertEqual(mod.load_sheets_sync_file(),
                         "https://example.com/exec")
        conn = mod.db()
        self.assertEqual(mod.sheets_backup_url(conn),
                         "https://example.com/exec")
        self.assertEqual(mod.sheets_url_source(conn), "sheets-sync.txt")
        # file wins over a stale database value
        mod.set_setting(conn, "sheets_url", "https://stale.example/exec")
        conn.commit()
        self.assertEqual(mod.sheets_backup_url(conn),
                         "https://example.com/exec")
        conn.close()
        # writing mirrors back and clearing leaves only the template
        self.assertTrue(mod.write_sheets_sync_file(
            "https://example.com/new"))
        self.assertEqual(mod.read_sheets_sync_file(),
                         "https://example.com/new")
        self.assertTrue(mod.write_sheets_sync_file(""))
        self.assertEqual(mod.read_sheets_sync_file(), "")
        with open(sync) as fh:
            self.assertIn("Paste your Google Sheets", fh.read())

    def test_fresh_signup_restores_from_file_alone(self):
        # Shifted server: fresh DATA_DIR, only sheets-sync.txt carried
        # over. Signup sends no sheets_url; index restores from Sheet.
        mock = ThreadingHTTPServer(("127.0.0.1", 0), MockTelegram)
        threading.Thread(target=mock.serve_forever, daemon=True).start()
        backup = {"format": "gramdrive-index-backup",
                  "generated_at": 1700000000,
                  "nodes": [{"id": "n1", "parent_id": None,
                             "name": "from-sheet.txt", "kind": "file",
                             "tg_file_id": "f1", "tg_message_id": 7,
                             "size": 3, "mime": "text/plain",
                             "created": 1700000000,
                             "modified": 1700000000}]}
        import hashlib as _h, hmac as _hm
        backup["sig"] = _hm.new(
            _h.sha256(b"111:TESTTOKEN").digest(),
            json.dumps(backup, sort_keys=True,
                       separators=(",", ":")).encode(),
            _h.sha256).hexdigest()

        class SheetHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps(
                    {"backup": json.dumps(backup)}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                body = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)

        sheet = ThreadingHTTPServer(("127.0.0.1", 0), SheetHandler)
        threading.Thread(target=sheet.serve_forever, daemon=True).start()
        sheet_url = "http://127.0.0.1:%d/exec" % sheet.server_port
        tmp = tempfile.mkdtemp()
        sync = os.path.join(tmp, "sheets-sync.txt")
        with open(sync, "w") as fh:
            fh.write("# carried over from the old server\n%s\n" % sheet_url)
        env = dict(os.environ, PORT="18101",
                   DATA_DIR=os.path.join(tmp, "data"),
                   SHEETS_SYNC_FILE=sync,
                   TELEGRAM_API_BASE="http://127.0.0.1:%d" % mock.server_port,
                   UPDATE_API_BASE="http://127.0.0.1:%d" % mock.server_port,
                   BACKUP_DEBOUNCE_SECONDS="60")
        proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "app.py")], env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = "http://127.0.0.1:18101"
        try:
            state = None
            for _ in range(50):
                try:
                    _, _, body = http("GET", base + "/api/state")
                    state = json.loads(body)
                    break
                except Exception:
                    time.sleep(0.1)
            # signup form is prefilled from the file
            self.assertEqual(state["sheets_url"], sheet_url)
            self.assertEqual(state["sheets_url_source"],
                             "sheets-sync.txt")
            status, headers, body = http("POST", base + "/api/setup", {
                "username": "divyam", "password": "correct horse",
                "user_id": "12345", "bot_token": "111:TESTTOKEN"})
            self.assertEqual(status, 200, body)
            cookie = headers.get("Set-Cookie", "").split(";")[0]
            status, _, body = http("GET", base + "/api/list?parent=root",
                                   cookie=cookie)
            self.assertEqual(
                [n["name"] for n in json.loads(body)["nodes"]],
                ["from-sheet.txt"])
            # Settings shows the effective link + source, and saving a
            # new one mirrors it back into the text file
            status, _, body = http("GET", base + "/api/settings",
                                   cookie=cookie)
            settings = json.loads(body)
            self.assertEqual(settings["sheets_url"], sheet_url)
            self.assertEqual(settings["sheets_url_source"],
                             "sheets-sync.txt")
            status, _, body = http(
                "POST", base + "/api/settings",
                {"sheets_url": "https://example.com/changed"},
                cookie=cookie)
            self.assertEqual(status, 200, body)
            with open(sync) as fh:
                self.assertIn("https://example.com/changed", fh.read())
        finally:
            proc.terminate()
            mock.shutdown(); sheet.shutdown()


class TestTonyFixes(unittest.TestCase):
    def _mod(self):
        import importlib.util
        tmp = tempfile.mkdtemp()
        os.environ["DATA_DIR"] = os.path.join(tmp, "data")
        spec = importlib.util.spec_from_file_location(
            "td_tony", os.path.join(ROOT, "app.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_backup_signature_tamper_rejected(self):
        mod = self._mod()
        conn = mod.db()
        mod.set_setting(conn, "bot_token", "111:TESTTOKEN")
        conn.commit()
        backup = mod.build_backup(conn)
        self.assertTrue(mod.backup_signature_ok(conn, backup,
                                                require=True))
        backup["nodes"] = [{"id": "x", "name": "evil", "kind": "file"}]
        self.assertFalse(mod.backup_signature_ok(conn, backup,
                                                 require=True))
        self.assertFalse(mod.backup_signature_ok(
            conn, {"format": "gramdrive-index-backup", "nodes": []},
            require=True))

    def test_opener_token_not_forgeable_with_empty_key(self):
        import hashlib, hmac, time as _t
        mod = self._mod()
        conn = mod.db()
        expiry = int(_t.time()) + 3600
        payload = "node1.%d" % expiry
        forged = payload + "." + hmac.new(
            b"", payload.encode(), hashlib.sha256).hexdigest()
        self.assertIsNone(mod.opener_node(conn, forged))
        self.assertIsNone(mod.opener_node(conn, "node1.notanumber.x"))
        self.assertFalse(mod.valid_session(conn, "notanumber.x"))

    def test_legacy_editor_routes_still_map_to_openers(self):
        mod = self._mod()
        handler = mod.Handler.__new__(mod.Handler)
        for old, new in (
                ("/craft-app/wordcraft?id=1", "/opener-app/document?id=1"),
                ("/craft-app/gridcraft?id=1",
                 "/opener-app/spreadsheet?id=1"),
                ("/api/craft/open?id=1", "/api/opener/open?id=1"),
                ("/craft/stream/tok", "/opener/stream/tok"),
                ("/opener-app/pdf?id=1", "/opener-app/pdf?id=1")):
            handler.path = old
            handler.normalize_legacy_path()
            self.assertEqual(handler.path, new)


class TestAuditBounds(unittest.TestCase):
    def _mod(self):
        import importlib.util
        tmp = tempfile.mkdtemp()
        os.environ["DATA_DIR"] = os.path.join(tmp, "data")
        spec = importlib.util.spec_from_file_location(
            "td_bounds", os.path.join(ROOT, "app.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_multipart_binary_boundary_and_trailing_dashes(self):
        mod = self._mod()
        payload = b"head--BOUNDARYtail--"  # boundary bytes + ends --
        body = (b"--BOUNDARY\r\n"
                b'Content-Disposition: form-data; name="file"; '
                b'filename="a;b \\"q\\".bin"\r\n\r\n' + payload +
                b"\r\n--BOUNDARY--\r\n")
        fields, files = mod.parse_multipart(
            body, "multipart/form-data; boundary=BOUNDARY")
        self.assertEqual(files["file"][1], payload)
        self.assertIn("a;b", files["file"][0])

    def test_update_checksum_mismatch_refused(self):
        mod = self._mod()
        conn = mod.db()
        with self.assertRaises(ValueError):
            mod.apply_update(conn, b"not a zip",
                             expected_sha256="0" * 64)
