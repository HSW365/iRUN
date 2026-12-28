"""Single-owner iRUN Edit Studio for this machine. No cloud credentials or outbound API."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
import webbrowser

# For a standalone download, fetch only the public editor files at this revision.
SOURCE = "33b9655782e90782fb07a45cc64c0d397ef2e8c1"
FILES = {
    "assets/brand/hsw365media-logo.jpg": "a700e59526e73fd2f0bd1e978591140a4eab0669",
    "assets/fonts/BarlowCondensed-ExtraBold.ttf": "d5a6c7505459f142b20d65d3579e1b840462b75f",
    "assets/fonts/Inter-Bold.otf": "58a38073e8106029d2c50cf09a4c3b9fed36149f",
    "assets/fonts/Inter-ExtraBold.otf": "66cd95228c0ed187ebe352bf928a4c41fe342827",
    "assets/fonts/Inter-SemiBold.otf": "52c84550ba03fa5543f14c5cb215b9b2c72946cb",
    "assets/fonts/SpaceMono-Bold.ttf": "2c4f2682f915d988e7314544ff7c9e38c8c733f5",
    "assets/hsw/fonts/barlow-condensed-latin-600-normal.woff2": "da60c9a90e758f7924dfac415f24961ee74c59c9",
    "assets/hsw/fonts/barlow-condensed-latin-800-normal.woff2": "33c8a26ee2cd79dc94efb1b5a0364b250693d47e",
    "assets/hsw/fonts/barlow-condensed-latin-900-normal.woff2": "aaf01af0dd34a7789e312ceeb208d8682313716e",
    "assets/hsw/fonts/inter-latin-wght-normal.woff2": "d15208de03cd1ad7c5199f0a0ce915fe841e4722",
    "assets/hsw/fonts/space-mono-latin-400-normal.woff2": "2752f605c1ece3797d3285191f5ffebe3c2873e1",
    "assets/hsw/fonts/space-mono-latin-700-normal.woff2": "6563bad69c80c737252e98378763276116c17a3a",
    "assets/hsw/hsw.css": "2915e4f35f7c609feff294f579730ba4a9e56d14",
    "editor.html": "ed6b8a57c169de99db317424408e2fd0ff274969",
    "engine/editor.py": "d8f9ee61f48ca6092ba2882c3e8a27d628716ab1",
    "engine/vocalchain.py": "974d800fe1612c0151cfe9edbb53e9e21cc51eb7",
}


def matches(data, blob):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == blob


def prepare(root):
    pending = []
    for name, blob in FILES.items():
        f = root / name
        if not f.is_file() or not matches(f.read_bytes(), blob):
            pending.append(name)
    if not pending:
        return
    print("iRUN Local needs the editor and fonts from github.com/HSW365/iRUN (about 3 MB).")
    if input("Download the checked files into your local iRUN folder? [y/N] ").lower() != "y":
        raise SystemExit("Setup cancelled.")
    for name in pending:
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://raw.githubusercontent.com/HSW365/iRUN/{SOURCE}/{name}"
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read(2_000_000)
        if not matches(data, FILES[name]):
            raise RuntimeError("Source mismatch: " + name)
        tmp = f.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(f)


def start():
    import importlib.util
    import venv

    if sys.version_info < (3, 10):
        raise SystemExit("Use Python 3.10 or newer.")
    if not all(shutil.which(name) for name in ("ffmpeg", "ffprobe")):
        raise RuntimeError("Install FFmpeg including ffprobe on PATH from https://ffmpeg.org/download.html then reopen iRUN.")
    cache = Path.home() / "iRUN-Local" / "runtime"
    env = cache / "venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not all(importlib.util.find_spec(pkg) for pkg in ("PIL", "numpy")):
        if sys.prefix == str(env) or not python.is_file():
            if input("Install Pillow and NumPy from PyPI into an isolated iRUN environment? [y/N] ").lower() != "y":
                raise SystemExit("No packages installed.")
            if not python.is_file():
                venv.create(env, with_pip=True)
            subprocess.run([str(python), "-m", "pip", "install", "--only-binary=:all:",
                            "Pillow>=10", "numpy>=1.26"], check=True)
        if sys.prefix != str(env):
            raise SystemExit(subprocess.call([str(python), "-I", str(Path(__file__).resolve())]))
    folder = cache / SOURCE
    prepare(folder)
    return folder


def locate():
    checkout = Path(__file__).resolve().parents[1]
    if (Path(__file__).parent.name == "engine" and (checkout / "editor.html").is_file()
            and (checkout / "engine/editor.py").is_file()):
        return checkout
    if __name__ != "__main__":
        raise ImportError("Import local_studio from the iRUN checkout.")
    return start()


def pause_on_error(exc_type, exc, tb):
    sys.__excepthook__(exc_type, exc, tb)
    if sys.stdin.isatty():
        input("Press Enter to close.")


if __name__ == "__main__" and os.name == "nt":
    sys.excepthook = pause_on_error

ROOT = locate()
sys.path.insert(0, str(ROOT / "engine"))
import editor  # noqa: E402
MAX = 500 * 1024 * 1024
EXT = r"mp4|mov|m4v|webm|mkv|jpe?g|png|webp|mp3|wav|m4a|aac|ogg"
INPUT = re.compile(r"edit/[0-9a-f]{32}\.(?:" + EXT + ")")
OUTPUT = re.compile(r"renders/[0-9a-f]{32}/edit-[0-9.x]+\.(?:mp4|jpg)")
STATIC = re.compile(r"assets/(?:brand/hsw365media-logo\.jpg|hsw/hsw\.css|hsw/fonts/[\w-]+\.woff2)")


def page():
    """Adapt the existing editor only in the loopback response. Fail closed on template drift."""
    html = (ROOT / "editor.html").read_text(encoding="utf-8")
    changes = [
        (r'<script src="owner-login\.js[^"]*"></script>', ''),
        (r'var API = "https://[^"]+/functions/v1/irun-edit";', 'var API = "api";'),
        (r'var token = function .*', ''),
        (r'body.token = token\(\);', ''),
        (r'  \(window\.HSW_OWNER_READY .*', '  unlock();'),
        (r'  window.addEventListener\("hsw-owner".*', ''),
        (r'    // \?add=.*?[\s\S]*?    // refill', '    // refill'),
        (r'iRun <span>Edit</span>', 'iRun <span>Local</span>'),
        (r'href="index.html" title="iRun home"', 'href="./" title="Local editor"'),
        (r'irun_edit_project_v1', 'irun_local_project_v1'),
        (r'setTimeout\(loadJobs, 15000\)', 'setTimeout(loadJobs, 2500)'),
        (r'Finished episodes and ads show here\.', 'Completed exports on this computer appear here.'),
    ]
    for pattern, replacement in changes:
        html, n = re.subn(pattern, replacement, html)
        if n != 1:
            raise RuntimeError("The local adapter needs an editor template update: " + pattern)
    if "supabase.co" in html or "hsw_owner" in html or "token()" in html:
        raise RuntimeError("Cloud reference in local mode")
    return html.encode()


def inspect_media(path, kind):
    """Limit the editor to ordinary local media containers, excluding playlists and URLs."""
    formats = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav,aac,ogg,jpeg_pipe,png_pipe,webp_pipe"
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-format_whitelist", formats,
           "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)]
    res = subprocess.run(cmd, capture_output=True, timeout=45)
    if res.returncode or kind.encode() not in res.stdout.splitlines():
        raise ValueError("Use a supported local " + kind + " file.")


class Studio:
    def __init__(self, folder):
        self.root = Path(folder).resolve()
        (self.root / "edit").mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = self.root / "studio.sqlite"
        self.worker = ThreadPoolExecutor(max_workers=1)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, title TEXT, spec TEXT, status TEXT, pct INTEGER DEFAULT 0,
                progress TEXT DEFAULT '', error TEXT DEFAULT '', outputs TEXT DEFAULT '[]')""")
            db.execute("""UPDATE jobs SET status='failed', error='Interrupted. Retry the render.'
                          WHERE status IN ('rendering','queued')""")

    @contextlib.contextmanager
    def connect(self):
        with contextlib.closing(sqlite3.connect(self.db, timeout=15)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def media(self, name):
        if not isinstance(name, str) or not (INPUT.fullmatch(name) or OUTPUT.fullmatch(name)):
            raise ValueError("Only media imported on this computer can be used.")
        path = self.root / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("Missing local media. Import it again.")
        return path

    def jobs(self):
        with self.connect() as db:
            rows = db.execute("""SELECT id,title,status,pct,progress,error,outputs
                                 FROM jobs WHERE status!='hidden' ORDER BY rowid DESC""").fetchall()
        return [dict(r, outputs=json.loads(r["outputs"])) for r in rows]

    def action(self, req):
        action = req.get("a")
        if action == "upload":
            suffix = Path(req["name"]).suffix.lower()
            if not re.fullmatch(r"\.(?:" + EXT + ")", suffix) or not 0 < int(req["size"]) <= MAX:
                raise ValueError("Use a supported media file up to 500 MB.")
            src = "edit/" + secrets.token_hex(16) + suffix
            return {"path": src, "url": src}
        if action == "sign":
            urls = {}
            for src in req["paths"]:
                if isinstance(src, str) and INPUT.fullmatch(src) and (self.root / src).is_file():
                    urls[src] = src
            return {"urls": urls}
        if action == "list":
            return {"jobs": self.jobs()}
        if action == "library":
            return {"items": [dict(o, name=j["title"], studio="Local exports")
                              for j in self.jobs() if j["status"] == "done" for o in j["outputs"]]}
        key = str(req.get("id", ""))
        with self.connect() as db:
            if action == "delete":
                # Keep the exported files. Another timeline may reference them.
                db.execute("UPDATE jobs SET status='hidden' WHERE id=? AND status!='rendering'", (key,))
                return {"ok": True}
            if action == "retry":
                if not db.execute("""UPDATE jobs SET status='queued',pct=0,error='',progress=''
                                     WHERE id=? AND status='failed'""", (key,)).rowcount:
                    raise ValueError("Only failed jobs can be retried.")
            elif action == "create":
                spec = editor.sanitize(req["spec"])
                for item in spec["clips"] + spec["audio"]:
                    self.media(item["src"])
                key = secrets.token_hex(16)
                db.execute("INSERT INTO jobs(id,title,spec,status) VALUES(?,?,?,'queued')",
                           (key, spec["title"], json.dumps(spec)))
            else:
                raise ValueError("Unknown local action.")
        self.worker.submit(self.run, key)
        return {"id": key}

    def run(self, key):
        def progress(pct, msg):
            with self.connect() as db:
                db.execute("UPDATE jobs SET pct=?, progress=? WHERE id=?", (pct, msg, key))

        with self.connect() as db:
            if not db.execute("UPDATE jobs SET status='rendering' WHERE id=? AND status='queued'", (key,)).rowcount:
                return
            spec = json.loads(db.execute("SELECT spec FROM jobs WHERE id=?", (key,)).fetchone()[0])
        try:
            for section, kind in (("clips", "video"), ("audio", "audio")):
                for src in {c["src"] for c in spec[section]}:
                    inspect_media(self.media(src), kind)
            dest = self.root / "renders" / key
            with tempfile.TemporaryDirectory(dir=self.root, prefix="work-") as tmp:
                # The CLI starts in the private data directory. Relative filter paths also work on Windows.
                work = Path(tmp).name if Path.cwd() == self.root else tmp
                renders = editor.render(spec, lambda src, _: str(self.media(src)), str(dest),
                                        Path(work).as_posix(), progress)
            outputs = [{"aspect": o["aspect"], "seconds": o["seconds"],
                        "url": Path(o["path"]).relative_to(self.root).as_posix()} for o in renders]
            with self.connect() as db:
                db.execute("UPDATE jobs SET status='done',pct=100,outputs=? WHERE id=?",
                           (json.dumps(outputs), key))
        except Exception as exc:
            print("Local render failed:", str(exc)[-500:])
            with self.connect() as db:
                db.execute("""UPDATE jobs SET status='failed',error=? WHERE id=?""",
                           ("Check the source media, free space and FFmpeg. Details in the terminal.", key))


def byte_range(header, size):
    if header is None:
        return 0, size - 1
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
    if match and any(match.groups()):
        a, b = match.groups()
        start = int(a) if a else max(0, size - int(b))
        end = min(int(b), size - 1) if a and b else size - 1
        if 0 <= start <= end < size:
            return start, end
    raise ValueError("Bad byte range")


class Handler(BaseHTTPRequestHandler):
    timeout = 60

    def log_message(self, *args):
        pass  # Do not record the per-launch URL or media names.

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; "
                         "font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        super().end_headers()

    def reply(self, data, status=200, content_type="application/json"):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def allowed(self):
        srv = self.server
        if (self.headers.get("Host") != srv.host or not self.path.startswith(srv.prefix)
                or self.headers.get("Origin", srv.origin if self.command == "GET" else "") != srv.origin):
            self.reply({"error": "Use the private link printed by the local launcher."}, 403)
            return False
        self.name = self.path[len(srv.prefix):]
        return True

    def do_GET(self):
        if not self.allowed():
            return
        if not self.name:
            return self.reply(self.server.html, content_type="text/html; charset=utf-8")
        try:
            path = ROOT / self.name if STATIC.fullmatch(self.name) else self.server.studio.media(self.name)
            stream = path.open("rb")
        except (OSError, ValueError):
            return self.reply({"error": "Missing local file."}, 404)
        with stream:
            size = os.fstat(stream.fileno()).st_size
            header = self.headers.get("Range")
            try:
                start, end = byte_range(header, size)
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206 if header else 200)
            if header:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", mimetypes.guess_type(str(path))[0] or "application/octet-stream")
            left = end - start + 1
            self.send_header("Content-Length", str(left))
            self.end_headers()
            stream.seek(start)
            with contextlib.suppress(BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                while left:
                    part = stream.read(min(left, 256 * 1024))
                    if not part:
                        break
                    self.wfile.write(part)
                    left -= len(part)

    def length(self, maximum):
        count = int(self.headers.get("Content-Length", "0"))
        if not 0 < count <= maximum or self.headers.get("Transfer-Encoding"):
            raise ValueError("Invalid upload length.")
        return count

    def do_PUT(self):
        if not self.allowed():
            return
        if not INPUT.fullmatch(self.name):
            return self.reply({"error": "Invalid name."}, 400)
        path = self.server.studio.root / self.name
        try:
            left = self.length(MAX)
            with path.open("xb") as out:
                try:
                    while left:
                        part = self.rfile.read(min(left, 256 * 1024))
                        if not part:
                            raise ValueError("Short upload.")
                        out.write(part)
                        left -= len(part)
                except Exception:
                    out.close()
                    path.unlink(missing_ok=True)
                    raise
        except (OSError, ValueError):
            return self.reply({"error": "Could not save that file."}, 400)
        self.reply({"ok": True})

    def do_POST(self):
        if not self.allowed():
            return
        if self.name != "api" or self.headers.get_content_type() != "application/json":
            return self.reply({"error": "Invalid API request."}, 400)
        try:
            req = json.loads(self.rfile.read(self.length(2 * 1024**2)))
            if not isinstance(req, dict):
                raise ValueError("Expected an object.")
            result = self.server.studio.action(req)
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError, RecursionError, OSError, sqlite3.Error):
            return self.reply({"error": "Check media, free disk space and project settings. Use local files only."}, 400)
        self.reply(result)


def serve(folder, port=8765):
    html = page()
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.host = "127.0.0.1:" + str(http.server_port)
    http.origin = "http://" + http.host
    http.prefix = "/" + secrets.token_urlsafe(32) + "/"
    http.html = html
    http.studio = Studio(folder)
    return http


def main():
    if not all(shutil.which(name) for name in ("ffmpeg", "ffprobe")):
        raise SystemExit("Install FFmpeg with ffprobe on PATH. See LOCAL.md.")
    import numpy  # noqa: F401
    from PIL import Image  # noqa: F401
    home = Path.home() / "iRUN-Local"
    home.mkdir(mode=0o700, exist_ok=True)
    os.chdir(home)
    with serve(home) as http:
        url = http.origin + http.prefix
        print("iRUN Local | Keep this window open. Press Ctrl+C when finished.")
        print("Private media directory:", home)
        print("Open on this computer only:", url)
        webbrowser.open(url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            print("Finishing queued work before exit.")
        finally:
            http.studio.worker.shutdown()


if __name__ == "__main__":
    main()
