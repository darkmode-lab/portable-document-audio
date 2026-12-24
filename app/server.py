"""PDA (Portable Document Audio): reads PDFs, e-books and library articles aloud with the Kokoro voice.

Runs in its own container on the NOMAD network. Everything stays on the NOMAD box.
Copyright (C) 2026 the PDA authors. Licensed under the GNU AGPL v3; the source is served at /api/source.
"""
import hashlib
import hmac
import io
import json
import mimetypes
import os
import secrets
import signal
import tarfile
import tempfile
import threading
import time
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import library
import sources
from library import CONVERTER
from speech import DEFAULT_VOICE, VOICE_NAMES, Speaker

VERSION = "0.1.5"
APP = Path(__file__).resolve().parent
STATIC = APP / "static"
PORT = int(os.environ.get("PORT", "8520"))
PASSWORD = os.environ.get("PDA_PASSWORD", "")
MAX_UPLOAD = 300 * 1024 * 1024

library.setup()
SPEAKER = Speaker()
CONVERTER.start(SPEAKER)

_secret_file = library.DATA / ".session-secret"
if not _secret_file.exists():
    _secret_file.write_text(secrets.token_hex(32))
SECRET = _secret_file.read_text().strip().encode()
SESSION = hmac.new(SECRET, ("pda:" + PASSWORD).encode(), hashlib.sha256).hexdigest()

_kiwix_seen = {"at": 0.0, "ok": False}


def kiwix_ok():
    if time.time() - _kiwix_seen["at"] > 60:
        _kiwix_seen.update(at=time.time(), ok=sources.kiwix_available())
    return _kiwix_seen["ok"]


def source_tarball():
    """AGPL: anyone using PDA over the network can download its exact source from the app."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for p in sorted(APP.rglob("*")):
            rel = p.relative_to(APP)
            if p.is_file() and rel.parts[0] not in ("models", "__pycache__") and p.suffix != ".pyc":
                tar.add(p, arcname=f"portable-document-audio-{VERSION}/{rel}")
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    server_version = f"PDA/{VERSION}"

    def log_message(self, fmt, *args):
        pass

    # -- responses
    def send(self, code, body=b"", ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_file(self, path, ctype, filename):
        size = path.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        quoted = "".join(c if c.isascii() and c not in '"\\' else "_" for c in filename)
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"{quoted}\"; filename*=UTF-8''{_pct(filename)}")
        self.end_headers()
        with open(path, "rb") as f:
            while chunk := f.read(1 << 16):
                self.wfile.write(chunk)

    def error(self, code, msg):
        self.send(code, {"error": msg})

    def body(self, limit=MAX_UPLOAD):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("That file is too large (300 MB maximum).")
        return self.rfile.read(n) if n else b""

    def upload(self, name):
        """Add the file being sent. It goes straight to disk, so a big one doesn't fill the memory."""
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError("That file is too large (300 MB maximum).")
        with tempfile.NamedTemporaryFile(suffix=Path(name).suffix.lower()[:8]) as f:
            while n > 0:
                chunk = self.rfile.read(min(n, 1 << 20))
                if not chunk:
                    raise ValueError("The upload was cut off. Try again.")
                f.write(chunk)
                n -= len(chunk)
            f.flush()
            return library.add_file(Path(f.name), name)

    def json_body(self):
        try:
            return json.loads(self.body(1 << 20) or b"{}")
        except ValueError:
            return {}

    # -- routing
    def do_GET(self):
        self.route("GET")

    def do_HEAD(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def do_DELETE(self):
        self.route("DELETE")

    def authed(self):
        if not PASSWORD:
            return True
        c = SimpleCookie(self.headers.get("Cookie") or "")
        return "pda_session" in c and hmac.compare_digest(c["pda_session"].value, SESSION)

    def route(self, method):
        url = urlparse(self.path)
        # Writes must come from PDA's own page (stops other web pages posting to it).
        if method != "GET":
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != (self.headers.get("Host") or ""):
                return self.error(403, "forbidden")
        parts = [unquote(p) for p in url.path.strip("/").split("/") if p]
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/healthz":
                return self.send(200, {"ok": True, "ready": SPEAKER.ready})
            if parts == ["api", "login"] and method == "POST":
                return self.login()
            if not self.authed():
                if parts and parts[0] == "api":
                    return self.error(401, "login required")
                if url.path in ("/style.css", "/icon.png"):
                    return self.static(url.path)
                return self.static("/login.html")
            if not parts or parts[0] != "api":
                return self.static(url.path)
            return self.api(method, parts[1:], q)
        except KeyError:
            return self.error(404, "not found")
        except ValueError as e:
            return self.error(400, str(e))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # noqa: BLE001
            full = library.disk_full_error(e)
            if not full:
                traceback.print_exc()
            try:
                self.error(507 if full else 500, library.DISK_FULL if full else f"{type(e).__name__}: {e}")
            except Exception:  # noqa: BLE001
                pass

    def login(self):
        if not PASSWORD:
            return self.send(200, {"ok": True})
        given = str(self.json_body().get("password", ""))
        if not hmac.compare_digest(given.encode(), PASSWORD.encode()):
            time.sleep(1)
            return self.error(403, "Wrong password.")
        cookie = f"pda_session={SESSION}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"
        return self.send(200, {"ok": True}, extra={"Set-Cookie": cookie})

    def api(self, method, api, q):
        if api == ["status"]:
            return self.send(200, {
                "version": VERSION, "ready": SPEAKER.ready, "error": SPEAKER.error,
                "voices": SPEAKER.voices(), "default_voice": DEFAULT_VOICE,
                "model": SPEAKER.model_name, "threads": SPEAKER.threads, "speed": SPEAKER.speed,
                "listeners_waiting": SPEAKER.listeners_waiting,
                "converting": CONVERTER.status(), "books": sources.books_available(),
                "kiwix": kiwix_ok(), "password": bool(PASSWORD)})
        if api == ["library"] and method == "GET":
            return self.send(200, library.library_list())
        if api == ["open"] and method == "POST":
            name = unquote(self.headers.get("X-Filename") or "document.txt")
            return self.send(200, {"id": self.upload(name)})
        if api == ["tts"] and method == "GET":
            return self.tts(q)
        if api == ["source"] and method == "GET":
            return self.send(200, source_tarball(), "application/gzip",
                             {"Content-Disposition": f'attachment; filename="portable-document-audio-{VERSION}-source.tar.gz"'})
        if api == ["books"] and method == "GET":
            return self.send(200, sources.list_books())
        if api == ["books", "open"] and method == "POST":
            book = sources.book_file(str(self.json_body().get("path", "")))
            return self.send(200, {"id": library.add_file(book, book.name)})
        if api == ["kiwix", "books"] and method == "GET":
            return self.send(200, sources.kiwix_books())
        if api == ["kiwix", "search"] and method == "GET":
            return self.send(200, sources.kiwix_search(q.get("book", ""), q.get("q", "")))
        if api == ["kiwix", "browse"] and method == "GET":
            return self.send(200, sources.kiwix_browse(q.get("book", ""), q.get("letter", ""), int(q.get("start") or 0)))
        if api == ["kiwix", "open"] and method == "POST":
            doc, key = sources.kiwix_article(str(self.json_body().get("path", "")))
            return self.send(200, {"id": library.add_built(doc, key)})
        if len(api) >= 2 and api[0] == "doc":
            return self.doc(method, api[1], api[2:], q)
        return self.error(404, "not found")

    def doc(self, method, doc_id, rest, q):
        library.doc_dir(doc_id)
        if not rest:
            if method == "GET":
                st = library.update_state(doc_id, opened=time.time())
                CONVERTER.wake()
                return self.send(200, {"id": doc_id, **library.load_doc(doc_id), "state": st})
            if method == "DELETE":
                library.delete_doc(doc_id)
                return self.send(200, {"ok": True})
        if rest == ["state"] and method in ("PUT", "POST"):   # POST: sendBeacon on page close
            body = self.json_body()
            changes = {k: v for k, v in body.items() if k in ("pos", "rate")}
            old = library.load_state(doc_id)
            if "pos" in changes:
                changes["pos"] = max(0, int(changes["pos"] or 0))
                if changes["pos"] != old.get("pos"):
                    changes["moved"] = time.time()
            if body.get("voice") in VOICE_NAMES:
                changes["voice"] = body["voice"]
                if old.get("convert") and changes["voice"] != library.doc_voice(doc_id):
                    changes["convert"] = None   # don't silently start a long conversion over
            library.update_state(doc_id, **changes)
            CONVERTER.wake()
            return self.send(200, {"ok": True})
        if rest == ["notes"]:
            p = library.doc_dir(doc_id) / "notes.md"
            if method == "GET":
                return self.send(200, p.read_text() if p.exists() else "", "text/plain; charset=utf-8")
            if method == "PUT":
                p.write_bytes(self.body(5 << 20))
                return self.send(200, {"ok": True})
        if rest == ["audio"] and method == "GET":
            voice = library.doc_voice(doc_id)
            n = len(library.load_doc(doc_id)["sentences"])
            have = library.converted(doc_id, voice)
            return self.send(200, {"voice": voice, "done": "".join("1" if i in have else "0" for i in range(n)),
                                   "speed": SPEAKER.speed,
                                   "parts": (library.load_state(doc_id).get("convert") or {}).get("parts", [])})
        if rest == ["convert"] and method == "POST":     # convert the whole book, or one chapter
            library.request_convert(doc_id, self.chapter(self.json_body().get("chapter")))
            return self.send(200, {"ok": True})
        if rest == ["convert"] and method == "DELETE":
            library.cancel_convert(doc_id)
            return self.send(200, {"ok": True})
        if rest == ["export"] and method == "POST":      # put the MP3 together; ask again until ready
            return self.send(200, library.prepare_export(doc_id, self.chapter(self.json_body().get("chapter"))))
        if rest == ["download"] and method == "GET":
            path, name = library.export_mp3(doc_id, self.chapter(q.get("chapter")))
            return self.send_file(path, "audio/mpeg", name)
        return self.error(404, "not found")

    @staticmethod
    def chapter(value):
        return None if value in (None, "") else int(value)

    def tts(self, q):
        if not SPEAKER.ready:
            return self.error(503, SPEAKER.error or "The voice is still loading…")
        doc_id, i = q.get("doc", ""), int(q.get("i", "0"))
        voice = q.get("voice") or DEFAULT_VOICE
        if voice not in VOICE_NAMES:
            voice = DEFAULT_VOICE
        doc = library.load_doc(doc_id)
        if not 0 <= i < len(doc["sentences"]):
            return self.error(404, "no such sentence")
        data = library.sentence_mp3(SPEAKER, doc_id, voice, i, listener=True)
        return self.send(200, data, "audio/mpeg")

    def static(self, path):
        rel = path.lstrip("/") or "index.html"
        f = (STATIC / rel).resolve()
        if STATIC not in f.parents or not f.is_file():
            return self.error(404, "not found")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
            ctype += "; charset=utf-8"
        return self.send(200, f.read_bytes(), ctype)


def _pct(s):
    from urllib.parse import quote
    return quote(s, safe="")


def main():
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    httpd.daemon_threads = True
    # Stop at once when NOMAD stops or updates PDA. Everything on disk is always in a finished state.
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    print(f"PDA {VERSION} listening on port {PORT}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
