"""Solano Uploader - publish finished short videos to TikTok on a schedule.

Runs a small local web app on http://localhost:3455/ (the same port as the Login Kit
desktop redirect URI). Tokens and the queue live in %APPDATA%\\SolanoUploader.
"""
import base64, hashlib, json, mimetypes, os, re, secrets, threading, time, urllib.error
import urllib.parse, urllib.request, webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 3455
REDIRECT = f"http://localhost:{PORT}/callback/"
SCOPES = "user.info.basic,video.publish,video.upload"
API = "https://open.tiktokapis.com/v2/"
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.environ.get("APPDATA", HERE), "SolanoUploader")
CRED_FILE = os.environ.get("SOLANO_CRED", os.path.expanduser(r"~\.secrets\tiktok_solano.txt"))
os.makedirs(DATA, exist_ok=True)
TOK_FILE = os.path.join(DATA, "tokens.json")
QUEUE_FILE = os.path.join(DATA, "queue.json")
LOCK = threading.Lock()
PENDING = {}  # oauth state -> code_verifier


def creds():
    key, secret = [l.strip() for l in open(CRED_FILE, encoding="utf8").read().splitlines()[:2]]
    return key, secret


def load(path, default):
    try:
        return json.load(open(path, encoding="utf8"))
    except (OSError, ValueError):
        return default


def save(path, obj):
    tmp = path + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf8"), indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def http(url, data=None, headers=None, method=None, form=False):
    h = dict(headers or {})
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode()
            h["Content-Type"] = "application/json; charset=UTF-8"
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except ValueError:
            return {"error": {"code": str(e.code), "message": e.reason}}


# ---------- OAuth (Login Kit for Desktop, PKCE S256 with hex-encoded SHA256) ----------
def auth_url():
    key, _ = creds()
    verifier = secrets.token_urlsafe(48)
    challenge = hashlib.sha256(verifier.encode()).hexdigest()
    state = secrets.token_urlsafe(16)
    PENDING[state] = verifier
    q = dict(client_key=key, scope=SCOPES, response_type="code", redirect_uri=REDIRECT,
             state=state, code_challenge=challenge, code_challenge_method="S256")
    return "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode(q)


def store_tokens(r):
    if "access_token" not in r:
        raise RuntimeError(r.get("error_description") or r.get("error") or str(r))
    now = time.time()
    tok = dict(access_token=r["access_token"], refresh_token=r["refresh_token"], open_id=r.get("open_id"),
               scope=r.get("scope"), expires_at=now + r["expires_in"] - 120,
               refresh_expires_at=now + r.get("refresh_expires_in", 0))
    save(TOK_FILE, tok)
    return tok


def exchange_code(code, state):
    verifier = PENDING.pop(state, None)
    if not verifier:
        raise RuntimeError("Login expired, please try again.")
    key, secret = creds()
    r = http(API + "oauth/token/", dict(client_key=key, client_secret=secret, code=code,
             grant_type="authorization_code", redirect_uri=REDIRECT, code_verifier=verifier), form=True)
    return store_tokens(r)


def token():
    tok = load(TOK_FILE, None)
    if not tok:
        return None
    if time.time() > tok["expires_at"]:
        key, secret = creds()
        r = http(API + "oauth/token/", dict(client_key=key, client_secret=secret, grant_type="refresh_token",
                 refresh_token=tok["refresh_token"]), form=True)
        tok = store_tokens(r)  # TikTok rotates the refresh token: always keep the newest
    return tok["access_token"]


def disconnect():
    tok = load(TOK_FILE, None)
    if tok:
        key, secret = creds()
        http(API + "oauth/revoke/", dict(client_key=key, client_secret=secret, token=tok["access_token"]), form=True)
        os.replace(TOK_FILE, TOK_FILE + ".revoked")


def api(path, body=None):
    t = token()
    if not t:
        raise RuntimeError("Not connected to TikTok.")
    return http(API + path, body if body is not None else {}, {"Authorization": "Bearer " + t})


def user_info():
    t = token()
    return http(API + "user/info/?fields=open_id,avatar_url,display_name,username", None,
                {"Authorization": "Bearer " + t})


def creator_info():
    return api("post/publish/creator_info/query/")


# ---------- Upload (Direct Post, FILE_UPLOAD) ----------
MB = 1024 * 1024


def chunk_plan(size):
    # Media Transfer Guide: chunks 5-64 MB, the last chunk may be bigger (up to 128 MB);
    # files under 5 MB go up as one chunk.
    if size < 5 * MB:
        return size, 1
    chunk = 10 * MB
    return chunk, max(1, size // chunk)


def publish(item, log):
    size = os.path.getsize(item["path"])
    chunk, count = chunk_plan(size)
    source = dict(source="FILE_UPLOAD", video_size=size, chunk_size=chunk, total_chunk_count=count)
    draft = item.get("mode") == "draft"
    if draft:  # video.upload: goes to the creator's TikTok inbox as a draft
        r = api("post/publish/inbox/video/init/", dict(source_info=source))
    else:
        r = direct_init(item, source)
    if r.get("error", {}).get("code") != "ok":
        raise RuntimeError(f"init failed: {r.get('error')}")
    return send_and_wait(item, r, size, chunk, count, log, draft)


def direct_init(item, source):
    info = creator_info()
    if info.get("error", {}).get("code") not in (None, "ok"):
        raise RuntimeError("Creator can't post now: " + info["error"].get("message", ""))
    post_info = dict(title=item["caption"], privacy_level=item["privacy"],
                     disable_comment=not item["allow_comment"], disable_duet=not item["allow_duet"],
                     disable_stitch=not item["allow_stitch"],
                     brand_content_toggle=item["branded"], brand_organic_toggle=item["your_brand"])
    return api("post/publish/video/init/", dict(post_info=post_info, source_info=source))


def send_and_wait(item, r, size, chunk, count, log, draft):
    pid, url = r["data"]["publish_id"], r["data"]["upload_url"]
    item["publish_id"] = pid
    log(f"Uploading in {count} part(s)")
    mime = mimetypes.guess_type(item["path"])[0] or "video/mp4"
    with open(item["path"], "rb") as f:
        for i in range(count):
            start = i * chunk
            end = size - 1 if i == count - 1 else start + chunk - 1
            f.seek(start)
            data = f.read(end - start + 1)
            req = urllib.request.Request(url, data=data, method="PUT", headers={
                "Content-Type": mime, "Content-Length": str(len(data)),
                "Content-Range": f"bytes {start}-{end}/{size}"})
            urllib.request.urlopen(req, timeout=600).read()
            log(f"Part {i + 1}/{count} sent")
    for _ in range(120):
        s = api("post/publish/status/fetch/", dict(publish_id=pid))
        st = s.get("data", {}).get("status")
        item["tiktok_status"] = st
        if st == "PUBLISH_COMPLETE" or (draft and st == "SEND_TO_USER_INBOX"):
            return s["data"]
        if st == "FAILED":
            raise RuntimeError("TikTok: " + s["data"].get("fail_reason", "failed"))
        time.sleep(5)
    return {"status": st}


# ---------- Queue and scheduler ----------
def queue():
    return load(QUEUE_FILE, [])


def update(item_id, **kw):
    with LOCK:
        q = queue()
        for it in q:
            if it["id"] == item_id:
                it.update(kw)
        save(QUEUE_FILE, q)


def run_item(it):
    def log(msg):
        update(it["id"], log=(it.setdefault("log_lines", []) + [msg])[-1])
    update(it["id"], state="posting", log="Starting")
    try:
        res = publish(it, log)
        update(it["id"], state="posted", log="Sent to TikTok inbox" if it.get("mode") == "draft" else "Posted", result=res, publish_id=it.get("publish_id"),
               posted_at=datetime.now(timezone.utc).isoformat())
    except Exception as e:  # keep the queue alive, show the error in the UI
        update(it["id"], state="failed", log=str(e))


def scheduler():
    while True:
        now = time.time()
        due = [it for it in queue() if it["state"] == "scheduled" and it["at"] <= now]
        for it in due:
            run_item(it)
        time.sleep(20)


# ---------- HTTP ----------
def page(name):
    return open(os.path.join(HERE, "ui", name), "rb").read()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, url):
        self.send_response(302)
        self.send_header("Location", url)
        self.end_headers()

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        try:
            if u.path == "/":
                return self.send(200, page("index.html"), "text/html; charset=utf-8")
            if u.path in ("/app.css", "/app.js", "/icon.png"):
                ct = {"css": "text/css", "js": "text/javascript", "png": "image/png"}[u.path.rsplit(".", 1)[1]]
                return self.send(200, page(u.path[1:]), ct)
            if u.path == "/login":
                return self.redirect(auth_url())
            if u.path == "/callback/":
                if "error" in q:
                    return self.redirect("/?error=" + urllib.parse.quote(q.get("error_description", q["error"])))
                exchange_code(q["code"], q["state"])
                return self.redirect("/")
            if u.path == "/api/me":
                if not load(TOK_FILE, None):
                    return self.send(200, {"connected": False})
                return self.send(200, {"connected": True, "user": user_info().get("data", {}).get("user", {}),
                                       "creator": creator_info()})
            if u.path == "/api/queue":
                return self.send(200, queue())
            if u.path == "/api/files":
                folder = q.get("folder", "")
                files = sorted(f for f in os.listdir(folder) if f.lower().endswith((".mp4", ".mov", ".webm")))
                caps = captions(folder)
                return self.send(200, [{"path": os.path.join(folder, f), "name": f,
                                        "caption": caps.get(f[:2], ""),
                                        "size": os.path.getsize(os.path.join(folder, f))} for f in files])
            if u.path == "/media":
                return self.stream(q["path"])
        except Exception as e:
            return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})

    def stream(self, path):
        size = os.path.getsize(path)
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            start = int(m.group(1) or 0)
            end = int(m.group(2)) if m.group(2) else min(size - 1, start + 4 * MB)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            self.wfile.write(f.read(end - start + 1))

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == "/api/schedule":
                b = self.body()
                if b.get("mode") == "draft":
                    need = ["path", "at"]
                else:
                    need = ["path", "caption", "privacy", "at", "allow_comment", "allow_duet", "allow_stitch",
                            "disclose", "your_brand", "branded", "consent"]
                if any(k not in b for k in need) or (b.get("mode") != "draft" and (not b["privacy"] or not b["consent"])):
                    return self.send(400, {"error": "Missing a required choice."})
                if b.get("branded") and b.get("privacy") == "SELF_ONLY":
                    return self.send(400, {"error": "Branded content can't be private."})
                it = dict(b, id=secrets.token_hex(6), state="scheduled", log="Waiting",
                          created=datetime.now(timezone.utc).isoformat())
                with LOCK:
                    q = queue()
                    q.append(it)
                    save(QUEUE_FILE, q)
                return self.send(200, it)
            if u.path == "/api/cancel":
                b = self.body()
                update(b["id"], state="cancelled", log="Cancelled")
                return self.send(200, {"ok": True})
            if u.path == "/api/disconnect":
                disconnect()
                return self.send(200, {"ok": True})
        except Exception as e:
            return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})


def captions(folder):
    """Read "NN caption" lines from an _UPLOAD LIST.txt next to (or above) the videos, if any."""
    for p in (os.path.join(folder, "_UPLOAD LIST.txt"), os.path.join(os.path.dirname(folder), "_UPLOAD LIST.txt")):
        if os.path.exists(p):
            out = {}
            for l in open(p, encoding="utf8"):
                m = re.match(r"^(\d\d) (?:\(trim\) )?(.+)$", l.strip())
                if m:
                    out[m.group(1)] = m.group(2)
            return out
    return {}


if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"Solano Uploader running on http://localhost:{PORT}/")
    if os.environ.get("SOLANO_NO_BROWSER") != "1":
        webbrowser.open(f"http://localhost:{PORT}/")
    srv.serve_forever()
