"""iRun Self-Check: after every build, iRun opens what it built, checks it and fixes its own work before anything is
marked ready.

  images  opens it (a broken file fails), Instagram size (1080x1350 feed, 1080x1920 story/Reel, 1080x1080 square),
          not blank, HSW365 Media logo present, QR decodes and opens the right page
          fixes: wrong size -> fitted onto the right canvas (blurred fill, nothing cropped); no logo -> logo added;
                 QR missing or pointing at the wrong page (when the sign-up link is known) -> correct QR added
  videos  opens it, vertical 1080x1920, has sound, no black gaps, logo on frames, end-card QR decodes
          fixes: wrong size -> scaled and padded to 1080x1920; no logo -> logo burned in; QR missing -> QR added on
                 the last 4 seconds; web playback flag (faststart) set
  pages   (HTML) title, description, logo, every local file it uses exists, no "undefined"/"lorem ipsum"/"NaN",
          links answer (with --online), copy scored by the iRun Human Writer
          fixes: invisible characters stripped
  text    caption/script/email: links answer (with --online), Human Writer pass

Anything still failing after its fix is written to selfcheck.json as NOT READY, and the posting preflight
(preflight_url) refuses to publish a broken or wrong-shaped file.

  python engine/selfcheck.py assets/ads/services/calltwin --fix --link https://hsw365.github.io/calltwin/signup.html
  python engine/selfcheck.py --changed --fix          what this workflow run built (new/changed files in git)
  python engine/selfcheck.py igagents.html --online
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
LOGO = os.path.join(ROOT, "assets", "brand", "hsw365media-logo.jpg")
REPORT = os.path.join(ROOT, "selfcheck.json")

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")
VID_EXT = (".mp4", ".mov", ".m4v")
PAGE_EXT = (".html",)
SIZES = {"feed": (1080, 1350), "story": (1080, 1920), "square": (1080, 1080)}
# Folders whose images are ads/flyers that must carry the logo + QR. Others (stills, references, photos) only get
# the open / size / blank checks, so iRun never stamps a logo on a raw scene still or a person's photo.
AD_DIRS = ("assets/ads/", "assets/flyers/", "assets/facebook/", "assets/youtube/", "books/flyers", "content/ads/")
SKIP_DIRS = ("content/shots/", "assets/ads/people/", "node_modules/", ".git/", "assets/voice/", "assets/hsw/",
             "assets/fonts/", "assets/brand/", "/refs/", "/stills/", "/frames/", "/work/", "out/")

BAD_COPY = re.compile(r"\b(undefined|lorem ipsum|NaN|\[object Object\]|TODO|FIXME|PLACEHOLDER)\b")


def rel(p):
    return os.path.relpath(os.path.abspath(p), ROOT).replace(os.sep, "/")


class Check:
    def __init__(self, path, kind):
        self.d = {"file": rel(path), "kind": kind, "checks": [], "fixed": [], "ready": None}

    def add(self, name, ok, detail="", hard=True):
        self.d["checks"].append({"check": name, "ok": ok, "detail": detail, "hard": hard})
        return ok

    def fix(self, what):
        self.d["fixed"].append(what)

    def finish(self):
        self.d["ready"] = not any(c["hard"] and c["ok"] is False for c in self.d["checks"])
        return self.d


# ---------------------------------------------------------------- helpers
def _studio():
    import studio
    return studio


_SIFT = {}


def logo_found(im):
    """How strongly the HSW365 Media logo shows up anywhere on the image: SIFT keypoints of the logo matched into the
    image and confirmed by a homography (RANSAC inliers). Ads with the logo score 70-105; photos and stills without it
    score 0-7. Returns the inlier count, or None when OpenCV is missing (then nothing is stamped)."""
    try:
        import cv2
    except ImportError:
        return None
    if not _SIFT:
        lg = cv2.imread(LOGO, cv2.IMREAD_GRAYSCALE)
        s = 400 / max(lg.shape)
        lg = cv2.resize(lg, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        _SIFT["sift"] = cv2.SIFT_create(nfeatures=4000)
        _SIFT["kl"], _SIFT["dl"] = _SIFT["sift"].detectAndCompute(lg, None)
        _SIFT["bf"] = cv2.BFMatcher()
    g = np.asarray(im.convert("L"))
    s = 1400 / max(g.shape)
    if s < 1:
        g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    best = 0
    for img in (g, cv2.resize(g, None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC)):
        k, d = _SIFT["sift"].detectAndCompute(img, None)
        if d is None or len(k) < 10:
            continue
        pairs = [x for x in _SIFT["bf"].knnMatch(_SIFT["dl"], d, k=2) if len(x) == 2]
        good = [a for a, b in pairs if a.distance < 0.75 * b.distance]
        if len(good) >= 8:
            src = np.float32([_SIFT["kl"][a.queryIdx].pt for a in good])
            dst = np.float32([k[a.trainIdx].pt for a in good])
            _h, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
            best = max(best, int(mask.sum()) if mask is not None else 0)
        if best >= LOGO_MIN:
            break
    return best


LOGO_MIN = 15   # inliers: at or above = logo present
LOGO_MISS = 8   # below = logo definitely missing (only then is one added)


def qr_values(im):
    try:
        return _studio().qr_decode(im)
    except Exception:  # noqa: BLE001
        return None


def url_ok(url, timeout=12):
    import requests
    try:
        r = requests.head(url, allow_redirects=True, timeout=timeout)
        if r.status_code in (403, 405) or r.status_code >= 500:
            r = requests.get(url, allow_redirects=True, timeout=timeout, stream=True)
        return r.status_code < 400, r.status_code
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:60]


def logo_tile(h):
    try:
        import service_batch as sb
        return sb.logo_tile(h)
    except Exception:  # noqa: BLE001
        lg = Image.open(LOGO).convert("RGBA")
        return lg.resize((int(lg.width * h / lg.height), h), Image.LANCZOS)


def qr_card(url, size):
    try:
        import service_batch as sb
        return sb.qr_img(url, size)
    except Exception:  # noqa: BLE001
        import segno
        buf = io.BytesIO()
        segno.make(url, error="m").save(buf, kind="png", scale=10, border=2)
        return Image.open(buf).convert("RGBA").resize((size, size), Image.NEAREST)


def nearest_size(w, h):
    r = h / w
    return min(SIZES.values(), key=lambda s: abs(s[1] / s[0] - r))


def fit_canvas(im, size):
    """Fit the whole image onto the right canvas over a blurred, darkened copy of itself (no cropping)."""
    W, H = size
    bg = im.copy().resize((W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(40))
    bg = Image.blend(bg, Image.new("RGB", (W, H), (8, 8, 12)), 0.45)
    s = min(W / im.width, H / im.height)
    fg = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    bg.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
    return bg


AD_NAME = re.compile(r"(feed|story|flyer|poster|square|promo|(^|[-_])ad([-_.]|$)|reel)", re.I)


def is_ad(path):
    """A finished ad or flyer (must carry the logo + QR): inside an ad folder AND named like one (feed.png,
    story.png, *-flyer.jpg, reel.mp4). Scene stills, heroes and backgrounds in the same folders are left alone."""
    r = rel(path)
    return any(r.startswith(d) or d in r for d in AD_DIRS) and bool(AD_NAME.search(os.path.basename(r)))


def skipped(path):
    r = rel(path)
    return any(d in r or r.startswith(d) for d in SKIP_DIRS)


# ---------------------------------------------------------------- images
def check_image(path, link=None, fix=False, ad=None):
    c = Check(path, "image")
    ad = is_ad(path) if ad is None else ad
    try:
        im = Image.open(path)
        im.load()
        im = im.convert("RGB")
    except Exception as e:  # noqa: BLE001
        c.add("opens", False, str(e)[:80])
        return c.finish()
    c.add("opens", True, f"{im.width}x{im.height}")
    g = np.asarray(im.convert("L").resize((270, max(1, int(270 * im.height / im.width)))), np.float32)
    c.add("not blank", float(g.std()) >= 12, f"contrast {g.std():.0f}")
    changed = False
    if ad:
        want = nearest_size(*im.size)
        if im.size != want:
            if fix:
                im, changed = fit_canvas(im, want), True
                c.fix(f"resized onto {want[0]}x{want[1]}")
                c.add("Instagram size", True, f"{want[0]}x{want[1]} (fixed)")
            else:
                c.add("Instagram size", False, f"{im.width}x{im.height}, want {want[0]}x{want[1]}")
        else:
            c.add("Instagram size", True, f"{want[0]}x{want[1]}")
        score = logo_found(im)
        if score is None:
            c.add("HSW365 Media logo", None, "OpenCV not installed", hard=False)
        elif score < LOGO_MISS:
            if fix:
                t = logo_tile(max(64, im.width // 12))
                im.paste(t, (int(im.width * 0.04), int(im.height * 0.035)), t if t.mode == "RGBA" else None)
                changed = True
                c.fix("added the HSW365 Media logo")
                c.add("HSW365 Media logo", True, f"match {score} -> added")
            else:
                c.add("HSW365 Media logo", False, f"match {score}")
        else:
            c.add("HSW365 Media logo", True if score >= LOGO_MIN else None, f"match {score}", hard=False)
        vals = qr_values(im)
        if vals is None:
            c.add("QR", None, "no QR decoder on this machine", hard=False)
        elif link:
            if link in vals:
                c.add("QR opens the sign-up", True, link)
            elif fix:
                q = qr_card(link, max(150, im.width // 6))
                im.paste(q, (im.width - q.width - int(im.width * 0.04), im.height - q.height - int(im.height * 0.035)), q)
                changed = True
                c.fix(f"added a QR to {link}")
                c.add("QR opens the sign-up", link in (qr_values(im) or []), link)
            else:
                c.add("QR opens the sign-up", False, f"found {vals or 'none'}, want {link}")
        elif vals:
            codes = [url_ok(v) for v in vals if v.startswith("http")]
            dead = [code for ok, code in codes if not ok]
            # a page that answers 4xx is a broken QR; a network error here is not proof the page is down
            c.add("QR link answers", not dead, ", ".join(vals) + (f" ({dead})" if dead else ""),
                  hard=any(isinstance(x, int) for x in dead))
        else:
            c.add("QR", False, "no QR found (every post needs one; pass --link to add it)", hard=False)
    if changed:
        if path.lower().endswith(".png"):
            im.save(path, optimize=True)
        else:
            im.save(path, quality=92, optimize=True, progressive=True)
    return c.finish()


# ---------------------------------------------------------------- videos
def _ff(args):
    return subprocess.run(args, capture_output=True, text=True)


def check_video(path, link=None, fix=False, ad=None):
    c = Check(path, "video")
    st = _studio()
    try:
        p = st.probe(path)
    except Exception as e:  # noqa: BLE001
        c.add("opens", False, str(e)[:80])
        return c.finish()
    if not p.get("w") or not p.get("dur"):
        c.add("opens", False, "no video stream")
        return c.finish()
    c.add("opens", True, f"{p['w']}x{p['h']} {p['dur']:.1f}s {p['fps']}fps")
    ad = is_ad(path) if ad is None else ad
    filters, inputs, notes = [], [], []
    vertical = (p["w"], p["h"]) == (1080, 1920)
    if ad and not vertical:
        if fix:
            filters.append("scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=0x08080c,setsar=1")
            notes.append("fitted to 1080x1920")
        else:
            c.add("vertical 1080x1920", False, f"{p['w']}x{p['h']}")
    elif ad:
        c.add("vertical 1080x1920", True)
    c.add("has sound", bool(p["audio"]), "", hard=False)
    blacks = [b for b in st.black_spans(path) if b[0] > 0.3]
    c.add("no black gaps", not blacks, str(blacks[:2]), hard=False)
    tmp = tempfile.mkdtemp(prefix="selfcheck")
    if ad:
        frames = [st.frame_at(path, t, os.path.join(tmp, f"f{i}.png"))
                  for i, t in enumerate(np.linspace(1.0, max(1.2, p["dur"] - 1.0), 3))]
        frames = [f for f in frames if f is not None]
        scores = [x for x in (logo_found(f) for f in frames) if x is not None]
        has_logo = (not scores) or max(scores) >= LOGO_MISS
        if not has_logo and fix:
            lp = os.path.join(tmp, "logo.png")
            logo_tile(110).save(lp)
            inputs += ["-i", lp]
            notes.append("logo burned in")
        else:
            c.add("HSW365 Media logo", has_logo, f"best match {max(scores) if scores else 'n/a'}")
        end = st.frame_at(path, max(0.0, p["dur"] - 0.6), os.path.join(tmp, "end.png"))
        vals = qr_values(end) if end is not None else None
        if link and vals is not None and link not in vals:
            if fix:
                qp = os.path.join(tmp, "qr.png")
                qr_card(link, 260).save(qp)
                inputs += ["-i", qp]
                notes.append(f"QR to {link} on the last 4 s")
            else:
                c.add("end-card QR opens the sign-up", False, f"found {vals or 'none'}")
        elif link and vals is not None:
            c.add("end-card QR opens the sign-up", True, link)
        elif vals:
            dead = [code for ok, code in (url_ok(v) for v in vals if v.startswith("http")) if not ok]
            c.add("end-card QR link answers", not dead, ", ".join(vals) + (f" ({dead})" if dead else ""),
                  hard=any(isinstance(x, int) for x in dead))
    if fix and (filters or inputs):
        chain, last = [], "0:v"
        if filters:
            chain.append(f"[{last}]{filters[0]}[v0]")
            last = "v0"
        n = 1
        if any("logo" in x for x in notes):
            chain.append(f"[{last}][{n}:v]overlay=40:60[v{n}]")
            last, n = f"v{n}", n + 1
        if any("QR" in x for x in notes):
            t0 = max(0.0, p["dur"] - 4.0)
            chain.append(f"[{last}][{n}:v]overlay=W-w-60:H-h-140:enable='gte(t,{t0:.2f})'[v{n}]")
            last = f"v{n}"
        out = path + ".fixed.mp4"
        r = _ff(["ffmpeg", "-y", "-v", "error", "-i", path, *inputs, "-filter_complex", ";".join(chain), "-map", f"[{last}]",
                 "-map", "0:a?", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                 "-c:a", "copy", "-movflags", "+faststart", out])
        if r.returncode == 0 and os.path.getsize(out) > 0:
            os.replace(out, path)
            for x in notes:
                c.fix(x)
            c.add("fixes applied", True, "; ".join(notes))
        else:
            c.add("fixes applied", False, r.stderr[-200:])
            if os.path.exists(out):
                os.remove(out)
    return c.finish()


# ---------------------------------------------------------------- pages
def check_page(path, online=False, fix=False):
    c = Check(path, "page")
    html = open(path, encoding="utf-8", errors="replace").read()
    c.add("title", bool(re.search(r"<title>[^<]{8,}</title>", html, re.I)))
    c.add("description", bool(re.search(r'<meta\s+name="description"\s+content="[^"]{30,}"', html, re.I)), hard=False)
    c.add("HSW365 Media logo", "hsw365media-logo" in html or "logo" in html.lower(), hard=False)
    base = os.path.dirname(path)
    missing = []
    for ref in re.findall(r'(?:src|href)="([^"#?]+)', html):
        if (re.match(r"^(https?:|mailto:|tel:|sms:|data:|blob:|javascript:|//|\$|\{)", ref) or ref.endswith("/")
                or not ref.strip() or re.search(r"['+\s{}<>`]", ref)):  # skip links built by the page's own script
            continue
        if not os.path.exists(os.path.normpath(os.path.join(base, ref))):
            missing.append(ref)
    c.add("local files exist", not missing, ", ".join(sorted(set(missing))[:8]))
    visible = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
    visible = re.sub(r"(?s)<[^>]+>", " ", visible)
    bad = sorted(set(BAD_COPY.findall(visible)))
    c.add("no broken copy", not bad, ", ".join(bad))
    try:
        import humanize
        words = " ".join(visible.split())[:6000]
        sc = humanize.score(words)
        c.add("reads human", sc is None or sc >= 45, f"human score {sc}", hard=False)
    except Exception:  # noqa: BLE001
        pass
    inv = re.findall(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]", html)
    if inv and fix:
        open(path, "w", encoding="utf-8").write(re.sub(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]", "", html))
        c.fix(f"removed {len(inv)} invisible characters")
    if online:
        bad_links = []
        for u in sorted(set(re.findall(r'href="(https?://[^"]+)"', html)))[:40]:
            ok, code = url_ok(u)
            if not ok:
                bad_links.append(f"{u} ({code})")
        c.add("links answer", not bad_links, "; ".join(bad_links[:5]), hard=False)
    return c.finish()


# ---------------------------------------------------------------- text
def check_text(text, online=True):
    """Caption / script / email copy: Human Writer pass and dead-link check. Returns (clean_text, report)."""
    import humanize
    clean, rep = humanize.clean(text, kind="post")
    dead = []
    if online:
        for u in sorted(set(re.findall(r"https?://[^\s)\"']+", clean))):
            ok, code = url_ok(u.rstrip(".,"))
            if not ok:
                dead.append(f"{u} ({code})")
    return clean, {"score": rep.get("score"), "fixes": rep.get("changes"), "dead_links": dead}


# ---------------------------------------------------------------- posting preflight
def preflight_url(url, kind="image"):
    """Before a post goes out: download the media and make sure it opens and has a shape Instagram accepts.
    Raises RuntimeError with a plain reason when it would fail on Instagram or look broken."""
    import requests
    if os.environ.get("IRUN_SELFCHECK_OFF") == "1":
        return {"skipped": True}
    if kind == "video":
        try:
            r = requests.head(url, allow_redirects=True, timeout=30)
            if r.status_code in (400, 403, 405):
                r = requests.get(url, headers={"Range": "bytes=0-1023"}, allow_redirects=True, timeout=30, stream=True)
        except Exception as e:  # noqa: BLE001 - a network hiccup here is not proof the file is broken
            return {"unchecked": str(e)[:80]}
        if r.status_code == 404 or r.status_code == 410:
            raise RuntimeError(f"Self-check: the video link answers {r.status_code}, not posting a broken file")
        size = int(r.headers.get("content-length") or 0) if r.status_code == 200 else 0
        if size and size < 50_000:
            raise RuntimeError(f"Self-check: the video is only {size} bytes, not posting a broken file")
        return {"ok": True, "bytes": size}
    try:
        r = requests.get(url, timeout=60)
    except Exception as e:  # noqa: BLE001
        return {"unchecked": str(e)[:80]}
    if r.status_code in (404, 410):
        raise RuntimeError(f"Self-check: the image link answers {r.status_code}, not posting a broken file")
    if r.status_code >= 400:
        return {"unchecked": f"HTTP {r.status_code}"}
    try:
        im = Image.open(io.BytesIO(r.content))
        im.load()
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"Self-check: the image does not open ({str(e)[:60]}), not posting it")
    ratio = im.width / im.height
    ok = kind == "story" or 0.79 <= ratio <= 1.92  # Instagram feed accepts 4:5 to 1.91:1; stories take any shape
    if not ok:
        raise RuntimeError(f"Self-check: {im.width}x{im.height} is the wrong shape for an Instagram {kind}")
    g = np.asarray(im.convert("L").resize((90, max(1, int(90 / ratio)))), np.float32)
    if g.std() < 8:
        raise RuntimeError("Self-check: the image is blank, not posting it")
    return {"ok": True, "size": [im.width, im.height]}


# ---------------------------------------------------------------- runner
def changed_files():
    r = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT, capture_output=True,
                       text=True)
    out = []
    for line in r.stdout.splitlines():
        p = line[3:].strip().strip('"')
        if " -> " in p:
            p = p.split(" -> ", 1)[1]
        if line[:2].strip() != "D":
            out.append(os.path.join(ROOT, p))
    return out


def expand(paths):
    for p in paths:
        if os.path.isdir(p):
            for d, _, fs in os.walk(p):
                for f in fs:
                    yield os.path.join(d, f)
        elif os.path.exists(p):
            yield p


def run(paths, link=None, fix=False, online=False, links=None, ad=None):
    """links: {"<folder or file>": "<sign-up url>"} from a build, so each ad's QR is checked against its own page."""
    results = []
    for p in expand(paths):
        low = p.lower()
        if skipped(p) or low.endswith(".fixed.mp4"):
            continue
        lk = link
        for k, v in (links or {}).items():
            if rel(p).startswith(k):
                lk = v
        try:
            if low.endswith(IMG_EXT):
                results.append(check_image(p, lk, fix, ad))
            elif low.endswith(VID_EXT):
                results.append(check_video(p, lk, fix, ad))
            elif low.endswith(PAGE_EXT):
                results.append(check_page(p, online, fix))
        except Exception as e:  # noqa: BLE001 - a checker crash is reported, never hides the file
            results.append({"file": rel(p), "kind": "error", "checks": [{"check": "self-check ran", "ok": False,
                            "detail": str(e)[:160], "hard": True}], "fixed": [], "ready": False})
    return results


def summary(results):
    ready = sum(1 for r in results if r.get("ready"))
    fixed = sum(1 for r in results if r.get("fixed"))
    lines = [f"Self-check: {len(results)} file(s), {ready} ready, {fixed} fixed, {len(results) - ready} not ready"]
    for r in results:
        if r.get("fixed") or not r.get("ready"):
            fails = [f"{c['check']}: {c['detail']}" for c in r["checks"] if c["ok"] is False]
            lines.append(f"- {r['file']}: " + ("fixed " + ", ".join(r["fixed"]) if r.get("fixed") else "")
                         + (("; NOT READY " + "; ".join(fails)) if not r.get("ready") else ""))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="iRun Self-Check")
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--changed", action="store_true", help="check the files this run created or changed")
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--link", help="the sign-up link every QR must open")
    ap.add_argument("--online", action="store_true", help="also test links over the network")
    ap.add_argument("--strict", action="store_true", help="exit 1 when anything is not ready")
    ap.add_argument("--ad", action="store_true", help="treat every image/video given as a finished ad (logo + QR)")
    a = ap.parse_args()
    paths = list(a.paths) + (changed_files() if a.changed else [])
    if not paths:
        print("Self-check: nothing to check")
        return 0
    res = run(paths, a.link, a.fix, a.online, ad=True if a.ad else None)
    text = summary(res)
    print(text)
    for r in res:
        if not r.get("ready"):
            fails = "; ".join(f"{c['check']}: {c['detail']}" for c in r["checks"] if c["ok"] is False)
            print(f"::warning file={r['file']}::Self-check NOT READY: {fails}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write("### iRun Self-Check\n\n" + text.replace("\n- ", "\n\n- ") + "\n")
    try:
        old = json.load(open(REPORT)) if os.path.exists(REPORT) else {}
    except ValueError:
        old = {}
    old.update({r["file"]: {"ready": r["ready"], "fixed": r["fixed"],
                            "fails": [c["check"] for c in r["checks"] if c["ok"] is False]} for r in res})
    with open(REPORT, "w") as f:
        json.dump(dict(sorted(old.items())[-3000:]), f, indent=1)
    return 1 if a.strict and any(not r.get("ready") for r in res) else 0


if __name__ == "__main__":
    sys.exit(main())
