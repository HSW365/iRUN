"""Local server contract and real local render. No cloud services required."""
import http.client
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import local_studio as local


class LocalTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.http = local.serve(self.root, 0)
        threading.Thread(target=self.http.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(self.http.studio.worker.shutdown)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def request(self, method, name, body=None, status=200, **headers):
        conn = http.client.HTTPConnection(self.http.host, timeout=10)
        try:
            conn.request(method, self.http.prefix + name, body, {"Origin": self.http.origin, **headers})
            r = conn.getresponse()
            self.assertEqual(r.status, status)
            return r.read()
        finally:
            conn.close()

    def api(self, action, status=200, **args):
        data = json.dumps(dict(a=action, **args)).encode()
        return json.loads(self.request("POST", "api", data, status, **{"Content-Type": "application/json"}))

    def upload(self, content):
        u = self.api("upload", name="clip.mp4", size=len(content))
        self.request("PUT", u["url"], content)
        return u["path"]

    def test_standalone_setup(self):
        blob = local.FILES["engine/editor.py"]
        data = (local.ROOT / "engine/editor.py").read_bytes()
        self.assertTrue(local.matches(data, blob))
        files = {"engine/editor.py": blob}
        with patch.object(local, "FILES", files), patch("builtins.input", return_value="y"), \
                patch.object(local.urllib.request, "urlopen", side_effect=[io.BytesIO(b"wrong"), io.BytesIO(data)]) as get:
            with self.assertRaises(RuntimeError):
                local.prepare(self.root)
            self.assertFalse((self.root / "engine/editor.py").exists())
            local.prepare(self.root)
            local.prepare(self.root)
            self.assertEqual(get.call_count, 2)
            self.assertEqual((self.root / "engine/editor.py").read_bytes(), data)

    def test_local_only(self):
        html = self.request("GET", "")
        for value in (b"supabase.co", b"owner-login.js", b"hsw_owner"):
            self.assertNotIn(value, html)
        self.assertIn(b'var API = "api"', html)
        self.request("GET", "", Host="other.example", status=403)
        self.request("POST", "api", Origin="https://other.example", status=403)
        self.request("GET", "../studio.sqlite", status=404)
        self.request("GET", "studio.sqlite", status=404)
        self.request("PUT", "edit/a.html", b"x", status=400)
        self.api("upload", name="bad.js", size=3, status=400)
        self.api("upload", name="bad.mp4", size=local.MAX+1, status=400)
        for name in ("https://example.com/x.mp4", "../a.mp4", "file:///x", "edit/unknown.mp4"):
            self.api("create", status=400, spec={"clips": [{"src": name}]})
        self.assertEqual(self.api("list")["jobs"], [])

    def test_media(self):
        p = self.upload(b"1234567")
        self.request("PUT", p, b"x", status=400)
        self.assertEqual(self.api("sign", paths=[p,"../bad"])["urls"], {p:p})
        self.assertEqual(self.request("GET", p, Range="bytes=2-4", status=206), b"345")
        self.assertEqual(self.request("GET", p, Range="bytes=-3", status=206), b"567")
        self.request("GET", p, Range="bytes=7-", status=416)
        self.assertEqual(self.request("GET", p), b"1234567")

    def test_restart(self):
        with self.http.studio.connect() as db:
            db.execute("INSERT INTO jobs(id,title,spec,status) VALUES('1','Test','{}','rendering')")
        restarted = local.Studio(self.root)
        self.assertEqual(restarted.jobs()[0]["status"], "failed")
        restarted.worker.shutdown()
        self.api("delete", id="1")
        self.assertEqual(self.api("list")["jobs"], [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_export(self):
        clip = self.root / "test.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=192x128:r=24:d=1",
                        "-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-shortest",
                        "-c:v","libx264","-c:a","aac",str(clip)], check=True)
        p = self.upload(clip.read_bytes())
        spec = {"clips":[{"src":p}], "title":"Preview", "exports":["1:1"], "logo":False}
        job = self.api("create", spec=spec)
        self.http.studio.worker.shutdown()
        info = self.api("list")["jobs"][0]
        self.assertEqual(info["status"], "done", info)
        self.assertEqual(info["id"], job["id"])
        out = self.api("library")["items"][0]
        self.assertGreater(out["seconds"], 0.8)
        self.assertEqual(out["aspect"], "1:1")
        self.assertIn(b"ftyp", self.request("GET", out["url"], Range="bytes=0-31", status=206))
        media = local.editor.probe(str(self.http.studio.media(out["url"])))
        self.assertTrue(media["video"] and media["audio"])
        self.api("delete", id=job["id"])
        self.assertTrue(self.http.studio.media(out["url"]).exists())


if __name__ == "__main__":
    unittest.main()
