"""iRun Campaign Clips: cuts ready-to-post 9:16 clips for paid clipping campaigns (Content Rewards).

For each campaign it reads the brand's public brief (Google Doc), pulls the source footage the brand
provides (Google Drive, Dropbox, YouTube), finds the loudest / busiest moments, and renders vertical
1080x1920 clips with a hook line and any logo the brand requires. Clips and their captions are saved
to Supabase storage (irun-media/contentrewards/...) for review. Nothing is ever posted or submitted.

Usage: python engine/campaign_clips.py [slug ...]   (no slug = every campaign below)
"""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import db  # noqa: E402
except Exception:  # pragma: no cover
    db = None

WORK = Path(os.environ.get("CLIPS_WORK", "/tmp/campaign_clips"))
OUT = Path(os.environ.get("CLIPS_OUT", "out/campaign_clips"))
DAY = time.strftime("%Y-%m-%d")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}

CAMPAIGNS = [
    {
        "slug": "trollheim",
        "name": "TrollHeim: Gnomes Clipping",
        "url": "https://contentrewards.com/c/campaigns/8d3ea365-38c8-4aec-aa03-cd1f97a3fad3",
        "docs": ["1uJEZdE07wd1QKXJalEcpOFXinlUYnm08EU-wWxI6_AA"],
        "sources": ["https://drive.google.com/drive/folders/1EwkbPmq9FpW3jbVP50vZKib30IC819uD"],
        "hooks": ["POV: your squad tries to survive one night", "These gnomes are NOT friendly", "The worst survival plan ever"],
        "captions": {
            "all": "We did NOT survive this one 💀 TrollHeim: Gnomes is the craziest co-op survival game to play with your friends. #TrollHeim #gaming #survivalgame #coopgames",
        },
        "clips": 4, "len": 24,
    },
    {
        "slug": "modo-rips",
        "name": "Modo Rips Clipping",
        "url": "https://contentrewards.com/c/campaigns/20d56579-a0c2-46dd-96d3-3f68df810602",
        "docs": ["1uHOujAi6Nc5vrwXtKed_YMPeFQmySu64kZ1hm7Evp7k"],
        "sources": [],
        "only_provided": True,
        "hooks": ["Pikachu just pulled a GRAIL", "The pull that broke the theater", "Wait for the last pack"],
        "captions": {
            "all": "The whole theater lost it on this pull 😳 Chasing grails on Modo Rips. #ModoRips #packopening #pokemon #grail",
        },
        "clips": 4, "len": 22,
    },
    {
        "slug": "sega-sth",
        "name": "SEGA - STRANGER THAN HEAVEN Minami Story Trailer",
        "url": "https://contentrewards.com/c/campaigns/aa0b3e29-0080-42c8-9e0d-a1cce1d3a738",
        "docs": ["11Za6R1ttRXVhpP-G0Y9CAbOyy8TRULwZMJU8o29l6e0"],
        "sources": ["steam:4260840:Minami", "ytsearch1:STRANGER THAN HEAVEN Minami Story Trailer"],
        "logo": "https://crusercontent.com/organizations/a581a2a2-b79c-5f3c-b374-bab179ed49dc/campaigns/references/assets/97e582dc-7fa3-4e3c-8ec5-80b768c1a179.png",
        "hooks": ["SEGA's darkest story yet", "This trailer gave me chills", "Minami's story hits different"],
        "captions": {
            "instagram": "This trailer gave me chills 🔥 Pre-order or Wishlist STRANGER THAN HEAVEN now for XBOX Series/Game Pass/Cloud/PC PlayStation 5 or Steam and play on January 15th. @sth_game #Ad #StrangerThanHeaven #SEGA",
            "youtube": "This trailer gave me chills 🔥 Pre-order or Wishlist STRANGER THAN HEAVEN now for XBOX Series/Game Pass/Cloud/PC PlayStation 5 or Steam and play on January 15th. @SEGA_West #Ad #StrangerThanHeaven #SEGA",
        },
        "clips": 3, "len": 20,
    },
    {
        "slug": "colossal",
        "name": "Bringing Extinct Animals Back to Life",
        "url": "https://contentrewards.com/c/campaigns/edf90ec0-6bcc-41ba-b97a-3d61fd421467",
        "docs": [],
        "sources": ["ytsearch2:Ben Lamm Colossal Biosciences de-extinction interview"],
        "hooks": ["They're bringing the woolly mammoth back", "Scientists can now revive extinct animals", "This changes everything about extinction"],
        "captions": {
            "all": "Could this research help animals alive today? Ben Lamm shares how Colossal got started. A look at the conservation work behind @colossal. #science #deextinction #wildlife #mammoth",
        },
        "clips": 4, "len": 30,
    },
    {
        "slug": "gta6-foltyn",
        "name": "GTA 6 x Foltyn",
        "url": "https://contentrewards.com/c/campaigns/9e1b1db7-348a-4818-897e-3baf9590a71e",
        "docs": ["1Ty8QZVEyLbMRrT0X9doqrSs2DLACPbEEa3GGtRdsYzo"],
        "sources": ["ytsearch2:Foltyn GTA 6"],
        "hooks": ["GTA 6 details nobody noticed", "Rockstar hid THIS in GTA 6", "GTA 6 is going to be insane"],
        "captions": {
            "all": "GTA 6 is going to be insane 🔥 (via Foltyn) #GTA6 #GTAVI #Foltyn #gaming #rockstar",
        },
        "clips": 3, "len": 28,
    },
]


def sh(cmd, check=True, **kw):
    print("+", " ".join(str(c) for c in cmd)[:300], flush=True)
    return subprocess.run(cmd, check=check, text=True, capture_output=True, **kw)


# ---------- brief + source links ----------
def doc_links(doc_id):
    """Public Google Doc -> (plain text, list of outbound links)."""
    try:
        r = requests.get(f"https://docs.google.com/document/d/{doc_id}/export?format=html", headers=UA, timeout=60)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        print(f"  doc {doc_id} unreadable: {e}")
        return "", []
    page = r.text
    links = []
    for href in re.findall(r'href="([^"]+)"', page):
        href = html.unescape(href)
        if "google.com/url" in href:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("q")
            if q:
                href = q[0]
        links.append(href)
    links += re.findall(r'https?://[^\s<>"]+', re.sub(r"<[^>]+>", " ", page))
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    seen, out = set(), []
    for l in links:
        l = l.rstrip(").,;")
        if l not in seen and re.search(r"drive\.google|dropbox\.com|youtu\.?be|vimeo|wetransfer|mega\.nz", l):
            seen.add(l)
            out.append(l)
    return re.sub(r"\s+", " ", text), out


def download(src, dest):
    dest.mkdir(parents=True, exist_ok=True)
    try:
        if src.startswith("steam:"):
            _, appid, want = (src.split(":", 2) + [""])[:3]
            j = requests.get(f"https://store.steampowered.com/api/appdetails?appids={appid}", headers=UA, timeout=60).json()
            movies = (j.get(appid, {}).get("data") or {}).get("movies") or []
            movies.sort(key=lambda m: want.lower() not in m.get("name", "").lower())
            for k, mv in enumerate(movies[:2]):
                u = (mv.get("mp4") or {}).get("max") or mv.get("hls_h264") or (mv.get("webm") or {}).get("max")
                print("  steam movie:", mv.get("name"), bool(u))
                if u:
                    sh(["ffmpeg", "-y", "-v", "error", "-i", u, "-c", "copy", str(dest / f"steam{k}.mp4")], timeout=1800)
        elif src.startswith("ytsearch") or re.search(r"youtu\.?be|vimeo", src):
            sh(["yt-dlp", "--no-playlist", "--js-runtimes", "node", "--playlist-items", "1:3", "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
                "--merge-output-format", "mp4", "--max-filesize", "1500M", "-o", str(dest / "%(id)s.%(ext)s"), src],
               timeout=1800)
        elif "drive.google.com/drive/folders" in src:
            fid = re.search(r"folders/([A-Za-z0-9_-]+)", src).group(1)
            sh(["gdown", "--folder", "-O", str(dest), f"https://drive.google.com/drive/folders/{fid}"],
               timeout=3000)
        elif "drive.google.com" in src or "docs.google.com/file" in src:
            m = re.search(r"/d/([A-Za-z0-9_-]+)", src) or re.search(r"id=([A-Za-z0-9_-]+)", src)
            f = dest / f"{m.group(1)}.mp4"
            sh(["curl", "-sSL", "-A", UA["User-Agent"], "-o", str(f),
                f"https://drive.usercontent.google.com/download?id={m.group(1)}&export=download&confirm=t"], timeout=3000)
            kind = sh(["file", "-b", str(f)]).stdout
            print("  drive file type:", kind.strip()[:60], f.stat().st_size)
            if "HTML" in kind:
                f.unlink()
                sh(["gdown", "-O", str(dest) + "/", f"https://drive.google.com/uc?id={m.group(1)}"], timeout=3000)
        elif "dropbox.com" in src:
            u = re.sub(r"([?&])dl=0", r"\1dl=1", src)
            if "dl=1" not in u:
                u += ("&" if "?" in u else "?") + "dl=1"
            f = dest / "dropbox.bin"
            kind = ""
            for cand in (u, re.sub(r"([?&])dl=1", r"\1raw=1", u),
                         u.replace("www.dropbox.com", "dl.dropboxusercontent.com")):
                sh(["curl", "-sSL", "-A", UA["User-Agent"], "-o", str(f), cand], timeout=3000)
                kind = sh(["file", "-b", str(f)]).stdout
                print("  dropbox file type:", kind.strip()[:80], f.stat().st_size)
                if "HTML" not in kind and "text" not in kind.lower():
                    break
            if "Zip" in kind:
                sh(["unzip", "-o", "-q", str(f), "-d", str(dest)])
                f.unlink()
            else:
                f.rename(dest / "dropbox.mp4")
        else:
            print(f"  skip unknown source {src}")
    except subprocess.CalledProcessError as e:
        print(f"  download failed {src}: {(e.stderr or '')[-600:]}")
    except subprocess.TimeoutExpired:
        print(f"  download timed out {src}")


def videos_in(folder):
    exts = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
    vids = [p for p in folder.rglob("*") if p.suffix.lower() in exts and p.stat().st_size > 200_000]
    return sorted(vids, key=lambda p: -p.stat().st_size)


# ---------- highlight finding ----------
def duration(path):
    r = sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], check=False)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def loudness_curve(path, step=0.5):
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                       capture_output=True)
    a = np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32)
    if a.size == 0:
        return np.zeros(1)
    n = int(8000 * step)
    k = a.size // n
    a = a[: k * n].reshape(k, n)
    rms = np.sqrt((a ** 2).mean(axis=1) + 1e-6)
    return 20 * np.log10(rms + 1e-6)


def scene_curve(path, total, step=0.5):
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(path), "-an", "-vf",
                        "scale=320:-2,select='gt(scene,0.32)',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True)
    ts = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", r.stderr)]
    c = np.zeros(max(1, int(total / step) + 1))
    for t in ts:
        c[min(len(c) - 1, int(t / step))] += 1
    return c


def pick_windows(path, n, length):
    total = duration(path)
    print(f"  {path.name}: {total:.1f}s")
    if total <= 0:
        return []
    if total <= length + 4:
        return [(0.0, total)]
    step = 0.5
    loud = loudness_curve(path, step)
    scene = scene_curve(path, total, step)
    m = min(len(loud), len(scene))
    loud, scene = loud[:m], scene[:m]
    z = lambda x: (x - x.mean()) / (x.std() + 1e-6)  # noqa: E731
    score = z(loud) + 0.7 * z(scene)
    win = int(length / step)
    if m <= win:
        return [(0.0, min(total, length))]
    csum = np.convolve(score, np.ones(win), "valid")
    skip = int(3 / step)  # skip intros / outros
    order = np.argsort(-csum)
    chosen = []
    for i in order:
        if i < skip or i > len(csum) - skip:
            continue
        if all(abs(i - j) >= win for j in chosen):
            chosen.append(i)
        if len(chosen) >= n:
            break
    return sorted((i * step, length) for i in chosen)


# ---------- render ----------
def esc(t):
    return t.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019").replace("%", "\\%")


def render(src, start, length, hook, out, logo=None):
    wrapped = hook.upper()
    if len(wrapped) > 22:
        words, lines, cur = wrapped.split(), [], ""
        for w in words:
            if len(cur) + len(w) + 1 > 22 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        lines.append(cur)
        wrapped = "\n".join(lines)
    lines = wrapped.split("\n")
    txts = []
    for k, line in enumerate(lines):
        t = out.with_name(f"{out.stem}_l{k}.txt")
        t.write_text(line)
        txts.append(t)
    draw = ",".join(
        f"drawtext=fontfile={FONT}:textfile='{t}':fontsize=76:fontcolor=white:borderw=3:bordercolor=black:"
        f"box=1:boxcolor=black@0.62:boxborderw=22:x=(w-text_w)/2:y={210 + k * 112}:enable='lt(t,4.5)'"
        for k, t in enumerate(txts))
    vf = (
        "[0:v]split[a][b];"
        "[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=28:2,eq=brightness=-0.18:saturation=1.2[bg];"
        "[b]scale='if(gt(a,9/16),1080,-2)':'if(gt(a,9/16),-2,1920)'[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,"
        f"{draw}[v0]"
    )
    inputs = ["-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", str(src)]
    if logo:
        inputs += ["-i", str(logo)]
        vf += ";[1:v]scale=320:-1[lg];[v0][lg]overlay=W-w-48:1920-h-260[v]"
    else:
        vf += ";[v0]null[v]"
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", vf, "-map", "[v]", "-map", "0:a?",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30",
           "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-movflags", "+faststart", str(out)]
    sh(cmd, timeout=1200)
    for t in txts:
        t.unlink(missing_ok=True)


def run_campaign(c):
    print(f"\n=== {c['name']} ===", flush=True)
    folder = WORK / c["slug"]
    outdir = OUT / c["slug"]
    if folder.exists():
        shutil.rmtree(folder)
    outdir.mkdir(parents=True, exist_ok=True)
    brief, found = "", []
    for d in c.get("docs", []):
        t, links = doc_links(d)
        brief += t[:4000] + "\n"
        found += links
    sources = list(dict.fromkeys(found + c.get("sources", [])))
    if c.get("only_provided"):
        sources = [s for s in sources if not s.startswith("ytsearch")]
    (outdir / "brief.txt").write_text(brief)
    print("  sources:", sources)
    for i, s in enumerate(sources[:6]):
        download(s, folder / f"src{i}")
    vids = videos_in(folder)[:4] if folder.exists() else []
    print("  videos:", [v.name for v in vids])
    logo = None
    if c.get("logo"):
        try:
            lp = folder / "logo.png"
            folder.mkdir(parents=True, exist_ok=True)
            lp.write_bytes(requests.get(c["logo"], timeout=60).content)
            logo = lp
        except Exception as e:  # noqa: BLE001
            print("  logo failed", e)
    made = []
    if not vids:
        return {"slug": c["slug"], "name": c["name"], "campaign": c["url"], "clips": [], "error": "no source footage downloaded",
                "sources": sources}
    per = max(1, -(-c["clips"] // len(vids)))
    n = 0
    for v in vids:
        for start, length in pick_windows(v, per, c["len"]):
            if n >= c["clips"]:
                break
            hook = c["hooks"][n % len(c["hooks"])]
            out = outdir / f"{c['slug']}-{n + 1}.mp4"
            try:
                render(v, start, length, hook, out, logo)
            except Exception as e:  # noqa: BLE001
                print("  render failed", e)
                continue
            item = {"file": out.name, "source": v.name, "start": round(start, 1), "seconds": round(length, 1),
                    "hook": hook, "captions": c["captions"]}
            if db is not None and db.enabled():
                try:
                    item["url"] = db.upload_public(str(out), f"contentrewards/{DAY}/{c['slug']}/{out.name}")
                except Exception as e:  # noqa: BLE001
                    print("  upload failed", e)
            made.append(item)
            n += 1
    return {"slug": c["slug"], "name": c["name"], "campaign": c["url"], "clips": made, "sources": sources}


def main():
    want = set(sys.argv[1:])
    OUT.mkdir(parents=True, exist_ok=True)
    report = []
    for c in CAMPAIGNS:
        if want and c["slug"] not in want:
            continue
        try:
            report.append(run_campaign(c))
        except Exception as e:  # noqa: BLE001
            report.append({"slug": c["slug"], "name": c["name"], "clips": [], "error": str(e)[:300]})
    path = OUT / "manifest.json"
    path.write_text(json.dumps(report, indent=2))
    if db is not None and db.enabled():
        try:
            url = db.upload_public(str(path), f"contentrewards/{DAY}/manifest.json", content_type="application/json")
            print("MANIFEST", url)
        except Exception as e:  # noqa: BLE001
            print("manifest upload failed", e)
    for r in report:
        print(f"{r['slug']}: {len(r['clips'])} clips {r.get('error', '')}")


if __name__ == "__main__":
    main()
