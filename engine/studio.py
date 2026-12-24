"""iRun Studio: one workflow that runs every iRun content agent in order, with a quality gate at the end.

Nothing leaves this pipeline unless it passes the gate. It never posts: passed ads land in
assets/ads/studio/<id>/ and are listed in assets/ads/studio/ready.json for a human (or the queue owner) to schedule.

  python engine/studio.py service calltwin             one service from config/service_ads.json (feed, story, Reel)
  python engine/studio.py service                      every service
  python engine/studio.py product neck-massager        a product from config/product_batch.json (12 statics)
  python engine/studio.py gate assets/ads/services/calltwin --link https://...   grade renders made elsewhere
  --offline   no network (drawn heroes, plain backdrops): layout / plumbing tests only, the gate will reject
  --tries N   full re-render attempts per ad when the gate rejects it (default 2)

The agents, in order (each one is an existing iRun engine; the Studio only orchestrates and checks):
  1  Brief      loads the service/product, live price and sign-up link (config + live page)
  2  Script     lints the micro-drama script: 3-5 scenes, short spoken lines, a hit word per caption, brand said, CTA
  3  Casting    picks this ad's own look and narrator voice; never repeats a recent combination (config/studio_ledger.json)
  4  Visuals    hero object + scene stills (service_batch / Pollinations); every still is graded (size, light, sharpness,
                no duplicate) and judged against its own script line with free CLIP (shows the action, adults not kids,
                no people in object-only shots); weak or off-script stills are re-rolled and the best one is kept
  5  Statics    feed 1080x1350 + story 1080x1920 (service_batch.static_ad / product_batch looks)
  6  Voice      narrator per scene (narrator.py, Kokoro blend), checked for silence and length
  7  Reel       captions, logo bug, beat bed, ducking, end card with QR (service_batch.reel)
  8  Master     editor.master: -14 LUFS, -1 dBTP, detail polish, H.264 high, faststart
  9  Brand      HSW365 Media logo found on every static and on Reel frames; QR decodes to the exact sign-up link
  10 Gate       format, length, loudness, black/frozen frames, sharpness, narration coverage, duplicate shots
  11 Package    copies the passing ad + caption + report; rejected ads keep their report and never reach ready.json
"""
import argparse
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

OUT = os.path.join(ROOT, "assets", "ads", "studio")
WORK = os.path.join(ROOT, "out", "studio")
LEDGER = os.path.join(ROOT, "config", "studio_ledger.json")
LOGO = os.path.join(ROOT, "assets", "brand", "hsw365media-logo.jpg")
REQUIRE_QR = os.environ.get("STUDIO_REQUIRE_QR") == "1"   # CI sets it: a QR we cannot decode is a fail there

# Each ad gets its own light and grade on top of the house 3D look. Casting never reuses one of the last few.
LOOKS = {
    "golden-hour": "warm golden hour light through windows, long soft shadows, amber and teal grade",
    "neon-night": "night scene, neon signs and wet reflections, magenta and cyan rim light, deep shadows",
    "clean-daylight": "bright clean daylight, airy whites, soft bounce light, crisp colors",
    "moody-blue": "moody blue hour, cool shadows with one warm practical lamp, cinematic contrast",
    "sunrise": "early sunrise glow, pink and orange sky light, hopeful mood, light haze",
    "studio-key": "dramatic studio key light from one side, dark background falloff, glossy highlights",
    "storm-to-sun": "overcast stormy light turning to breaking sunlight, high contrast, rich color",
    "warm-interior": "cozy warm interior light, tungsten practicals, shallow depth of field, film grain",
}
RECENT = 6


# ---------------------------------------------------------------- small helpers
def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(*a):
    print("[studio]", *a, flush=True)


def sh(cmd):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


class Report:
    """One line per agent, plus every gate check. Saved next to the ad as report.json."""

    def __init__(self, ad_id, kind):
        self.d = {"id": ad_id, "kind": kind, "started": now(), "agents": [], "checks": [], "attempts": 0}
        self._t = None

    def agent(self, who, status, **info):
        self.d["agents"].append({"agent": who, "status": status, "at": now(), **info})
        log(f"{who:8s} {status}", json.dumps(info)[:220] if info else "")

    def check(self, name, ok, value=None, need=None, hard=True, weight=1.0):
        self.d["checks"].append({"check": name, "ok": None if ok is None else bool(ok), "value": value, "need": need,
                                 "hard": hard, "weight": weight})
        if ok is False or (ok is not None and not ok):
            log(f"  {'FAIL' if hard else 'warn'} {name}: {value} (need {need})")
        return ok

    def verdict(self, threshold=85):
        cs = [c for c in self.d["checks"] if c["ok"] is not None]
        tot = sum(c["weight"] for c in cs) or 1
        score = round(100 * sum(c["weight"] for c in cs if c["ok"]) / tot)
        hard_fail = [c["check"] for c in cs if c["hard"] and not c["ok"]]
        passed = not hard_fail and score >= threshold
        self.d.update(score=score, passed=passed, hard_fails=hard_fail, finished=now())
        return passed

    def reset_checks(self):
        self.d["checks"] = []


# ---------------------------------------------------------------- image analysis (numpy only, cv2 when present)
def gray(im, width=None):
    g = im.convert("L")
    if width and g.width != width:
        g = g.resize((width, max(1, round(g.height * width / g.width))), Image.BILINEAR)
    return np.asarray(g, np.float32)


def sharpness(im):
    """Variance of the Laplacian on a 540-wide copy. Soft or smeared renders score low."""
    g = gray(im, 540)
    lap = (-4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:])
    return float(lap.var())


def dhash(im, n=12):
    g = np.asarray(im.convert("L").resize((n + 1, n), Image.BILINEAR), np.int16)
    return (g[:, 1:] > g[:, :-1]).flatten()


def still_quality(path, w_need, h_need):
    """Grade one generated still. Returns (ok, metrics)."""
    try:
        im = Image.open(path).convert("RGB")
    except Exception as e:  # noqa: BLE001
        return False, {"error": str(e)[:80]}
    g = gray(im, 270)
    m = {"size": list(im.size), "mean": round(float(g.mean()), 1), "std": round(float(g.std()), 1),
         "sharp": round(sharpness(im), 1)}
    # the free image tier serves 576x1024; anything under half the target size is a broken render
    ok = (im.width >= w_need * 0.5 and im.height >= h_need * 0.5 and 22 <= m["mean"] <= 228 and m["std"] >= 24
          and m["sharp"] >= 35)
    return ok, m


_CLIP = None


def clip_ready():
    """Free open-source CLIP (open_clip, LAION weights) when installed. CI installs it; locally it is skipped."""
    global _CLIP
    if _CLIP is None:
        try:
            import open_clip
            import torch
            m, _, pre = open_clip.create_model_and_transforms("ViT-B-32", pretrained="laion2b_s34b_b79k")
            m.eval()
            _CLIP = (m, pre, open_clip.get_tokenizer("ViT-B-32"), torch)
        except Exception as e:  # noqa: BLE001
            log("scene judge unavailable:", str(e)[:120])
            _CLIP = False
    return _CLIP or None


def _probs(img_feat, texts):
    m, _, tok, torch = _CLIP
    with torch.no_grad():
        t = m.encode_text(tok(texts))
        t = t / t.norm(dim=-1, keepdim=True)
        return (100 * img_feat @ t.T).softmax(dim=-1)[0].tolist()


def judge_scene(path, shot, all_shots):
    """Does the still show what the script asks for? Returns (ok, metrics) or (None, {}) without CLIP.
    match: the still must fit its own shot better than the other scenes' shots.
    people: object-only shots must not show a person.  adults: character shots must not read as kids or teens."""
    if not clip_ready():
        return None, {}
    m, pre, _, torch = _CLIP
    with torch.no_grad():
        f = m.encode_image(pre(Image.open(path).convert("RGB")).unsqueeze(0))
        f = f / f.norm(dim=-1, keepdim=True)
    own = all_shots.index(shot) if shot in all_shots else 0
    p = _probs(f, [s[:300] for s in all_shots])
    out = {"match": round(p[own], 3)}
    ok = p[own] == max(p) and p[own] >= 0.3
    low = shot.lower()
    if "no people" in low or "object shot" in low or "object-only" in low:
        q = _probs(f, ["an object on its own in a room, no people", "a person or a cartoon character"])
        out["no_person"] = round(q[0], 3)
        ok = ok and q[0] >= 0.5
    elif re.search(r"\b(character|man|woman|owner|worker|plumber|contractor|people|person)\b", low):
        q = _probs(f, ["a cartoon grown man or woman, adult aged 30 to 55",
                       "a cartoon child, kid or teenager with a young face"])
        out["adult"] = round(q[0], 3)
        ok = ok and q[0] >= 0.55
    out["scene_ok"] = bool(ok)
    return bool(ok), out


def upscale(src, out, size=(1080, 1920)):
    """Bring a free-tier still up to reel size: Lanczos to the target, then a light detail unsharp."""
    from PIL import ImageFilter
    im = Image.open(src).convert("RGB")
    if im.size != size:
        r = max(size[0] / im.width, size[1] / im.height)
        im = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
        x, y = (im.width - size[0]) // 2, (im.height - size[1]) // 2
        im = im.crop((x, y, x + size[0], y + size[1])).filter(ImageFilter.UnsharpMask(radius=1.6, percent=55, threshold=2))
    im.save(out, "JPEG", quality=95)
    return out


def find_template(hay, tile, heights, region=None, step=3):
    """Best normalized cross-correlation of `tile` (any size) inside `hay`, searched over tile heights.
    Downscaled by `step` for speed. Returns (score, (x, y, h))."""
    from numpy.lib.stride_tricks import sliding_window_view as swv
    if region:
        x0, y0, x1, y1 = region
        hay = hay.crop((x0, y0, x1, y1))
    else:
        x0 = y0 = 0
    H = gray(hay, max(8, hay.width // step))
    best = (-1.0, None)
    for h in heights:
        w = round(tile.width * h / tile.height)
        t = gray(tile.resize((max(4, w // step), max(4, h // step)), Image.LANCZOS))
        if t.shape[0] >= H.shape[0] or t.shape[1] >= H.shape[1]:
            continue
        tz = (t - t.mean()) / (t.std() + 1e-6)
        win = swv(H, t.shape)
        mu = win.mean(axis=(2, 3), keepdims=True)
        sd = win.std(axis=(2, 3), keepdims=True) + 1e-6
        ncc = ((win - mu) / sd * tz).mean(axis=(2, 3))
        i = np.unravel_index(int(ncc.argmax()), ncc.shape)
        if ncc[i] > best[0]:
            best = (float(ncc[i]), (x0 + i[1] * step, y0 + i[0] * step, h))
    return best


_LOGO_TILE = None


def logo_ref():
    """The exact logo tile iRun burns into ads (service_batch.logo_tile); falls back to the raw logo."""
    global _LOGO_TILE
    if _LOGO_TILE is None:
        try:
            import service_batch as sb
            _LOGO_TILE = sb.logo_tile(96).convert("RGB")
        except Exception:  # noqa: BLE001
            _LOGO_TILE = Image.open(LOGO).convert("RGB")
    return _LOGO_TILE


def logo_score(im, region=None, heights=range(70, 150, 8)):
    s, where = find_template(im.convert("RGB"), logo_ref(), heights, region=region)
    return round(s, 3), where


def qr_decode(im):
    """Decode every QR in the image with OpenCV. Returns list of strings, or None if no decoder is installed."""
    try:
        import cv2
    except ImportError:
        return None
    arr = np.asarray(im.convert("RGB"))[:, :, ::-1].copy()
    det = cv2.QRCodeDetector()
    out = []
    for scale in (1.0, 1.6, 0.7):
        a = arr if scale == 1.0 else cv2.resize(arr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        try:
            ok, vals, _, _ = det.detectAndDecodeMulti(a)
            if ok:
                out += [v for v in vals if v]
        except Exception:  # noqa: BLE001
            pass
        v, _, _ = det.detectAndDecode(a)
        if v:
            out.append(v)
        if out:
            break
    return sorted(set(out))


def qr_matches_render(im, url, region):
    """No decoder available: re-render the QR iRun would print for `url` and template-match it."""
    try:
        import service_batch as sb
        ref = sb.qr_img(url, 200).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    s, _ = find_template(im.convert("RGB"), ref, range(120, 230, 10), region=region, step=2)
    return round(s, 3)


def check_qr(rep, im, url, name, region):
    vals = qr_decode(im)
    if vals is not None:
        return rep.check(f"{name}: QR opens the sign-up link", url in vals, vals or "nothing decoded", url)
    s = qr_matches_render(im, url, region)
    if s is None:
        # skipped (not counted) on a machine without a decoder; a fail in CI, where one is always installed
        return rep.check(f"{name}: QR opens the sign-up link", False if REQUIRE_QR else None, "no QR decoder", url)
    return rep.check(f"{name}: QR matches the sign-up link", s >= 0.80, s, ">= 0.80 match to the link's QR")


# ---------------------------------------------------------------- video analysis (ffmpeg)
def probe(path):
    r = sh(["ffprobe", "-v", "error", "-show_entries",
            "format=duration:stream=codec_type,width,height,avg_frame_rate", "-of", "json", path])
    j = json.loads(r.stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    a = any(s.get("codec_type") == "audio" for s in j.get("streams", []))
    fr = v.get("avg_frame_rate", "0/1")
    try:
        n, d = fr.split("/")
        fps = float(n) / float(d)
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    return {"w": v.get("width"), "h": v.get("height"), "fps": round(fps, 2), "audio": a,
            "dur": float(j.get("format", {}).get("duration", 0) or 0)}


def frame_at(path, t, out):
    sh(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", out])
    return Image.open(out).convert("RGB") if os.path.exists(out) else None


def loudness(path):
    r = sh(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"])
    tail = r.stderr[r.stderr.rfind("Summary:"):] if "Summary:" in r.stderr else r.stderr
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", tail)
    p = re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail)
    return (float(i.group(1)) if i else None), (float(p.group(1)) if p else None)


def black_spans(path, min_d=0.4):
    r = sh(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vf", f"blackdetect=d={min_d}:pix_th=0.08",
            "-an", "-f", "null", "-"])
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)]


def freeze_spans(path, min_d=2.5):
    r = sh(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vf", f"freezedetect=n=-55dB:d={min_d}",
            "-an", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", r.stderr)]
    return list(zip(starts, ends + [None] * (len(starts) - len(ends))))


def speech_cover(path):
    """Share of the ad (minus the last 3 s) where the mix is clearly above the music bed: a narration proxy."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True).stdout
    a = np.frombuffer(raw, np.float32)
    if a.size < 16000:
        return 0.0
    a = a[: max(16000, a.size - 3 * 16000)]
    win = 800
    n = a.size // win
    rms = np.sqrt((a[: n * win].reshape(n, win) ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    floor = np.percentile(db, 20)
    return round(float((db > floor + 9).mean()), 3)


# ---------------------------------------------------------------- the gate
def gate_static(rep, path, size, link, name):
    if not os.path.exists(path):
        return rep.check(f"{name}: file exists", False, "missing", path)
    im = Image.open(path).convert("RGB")
    rep.check(f"{name}: size", list(im.size) == list(size), list(im.size), list(size))
    sp = sharpness(im)
    rep.check(f"{name}: crisp", sp >= 120, round(sp, 1), ">= 120", hard=False)
    g = gray(im, 270)
    rep.check(f"{name}: contrast", g.std() >= 30, round(float(g.std()), 1), ">= 30", hard=False)
    bottom = (0, int(im.height * 0.62), im.width, im.height)
    s, where = logo_score(im, region=bottom)
    rep.check(f"{name}: HSW365 Media logo", s >= 0.62, s, ">= 0.62 match")
    check_qr(rep, im, link, name, region=bottom)
    return True


def gate_reel(rep, path, link, work, end_secs=5.0):
    if not os.path.exists(path):
        return rep.check("reel: file exists", False, "missing", path)
    p = probe(path)
    rep.d["reel_probe"] = p
    rep.check("reel: vertical 1080x1920", (p["w"], p["h"]) == (1080, 1920), f"{p['w']}x{p['h']}", "1080x1920")
    rep.check("reel: 30 fps", abs(p["fps"] - 30) < 0.6, p["fps"], 30)
    rep.check("reel: length 14-35 s", 14 <= p["dur"] <= 35, round(p["dur"], 1), "14-35 s")
    rep.check("reel: has audio", p["audio"], p["audio"], True)
    if p["audio"]:
        i, pk = loudness(path)
        rep.check("reel: loudness -14 LUFS", i is not None and -15.5 <= i <= -12.5, i, "-15.5 to -12.5 LUFS")
        rep.check("reel: no clipping", pk is not None and pk <= -0.5, pk, "<= -0.5 dBFS peak", hard=False)
        cov = speech_cover(path)
        rep.check("reel: narration covers the ad", cov >= 0.45, cov, ">= 0.45 of the runtime")
    blacks = [b for b in black_spans(path) if b[0] > 0.3]
    rep.check("reel: no black gaps", not blacks, blacks[:3], "none after the first 0.3 s")
    body_end = max(0.0, p["dur"] - end_secs)
    frozen = [f for f in freeze_spans(path) if f[0] < body_end - 0.5]
    rep.check("reel: never frozen before the end card", not frozen, frozen[:3], "no still stretch > 2.5 s")
    # sample frames: scene body, logo bug, sharpness, end card QR
    shots, logos, sharp = [], [], []
    for k, t in enumerate(np.linspace(1.0, max(1.2, body_end - 0.4), 6)):
        fr = frame_at(path, float(t), os.path.join(work, f"gate{k}.png"))
        if fr is None:
            continue
        shots.append(dhash(fr))
        sharp.append(sharpness(fr))
        logos.append(logo_score(fr, region=(0, 80, 420, 420), heights=range(70, 130, 6))[0])
    rep.check("reel: logo on every sampled frame", logos and min(logos) >= 0.55, [round(x, 2) for x in logos],
              ">= 0.55 each")
    rep.check("reel: frames crisp", sharp and float(np.median(sharp)) >= 60, round(float(np.median(sharp or [0])), 1),
              ">= 60 median", hard=False)
    if len(shots) >= 3:
        dists = [int((shots[a] != shots[b]).sum()) for a in range(len(shots)) for b in range(a + 1, len(shots))]
        rep.check("reel: shots look different", min(dists) >= 8, min(dists), ">= 8 bits apart", hard=False)
    end = frame_at(path, max(0.0, p["dur"] - 0.6), os.path.join(work, "gate_end.png"))
    if end is not None:
        check_qr(rep, end, link, "reel end card", region=(0, int(end.height * 0.55), end.width, end.height))


# ---------------------------------------------------------------- casting ledger
def ledger_load():
    try:
        return json.load(open(LEDGER))
    except (OSError, ValueError):
        return {"_about": "iRun Studio casting history: the look and voice every ad used, newest last. "
                          "Casting skips anything in the last few entries so no two ads share a template.",
                "recent": []}


def ledger_save(led):
    led["recent"] = led["recent"][-60:]
    with open(LEDGER, "w") as f:
        json.dump(led, f, indent=1)


def cast(ad_id, voice, led, seed):
    recent = led["recent"][-RECENT:]
    used_looks = {r.get("look") for r in recent}
    mine = [r.get("look") for r in led["recent"] if r.get("id") == ad_id]
    order = sorted(LOOKS, key=lambda k: hashlib.md5(f"{ad_id}{seed}{k}".encode()).hexdigest())
    look = next((k for k in order if k not in used_looks and k not in mine[-2:]), order[0])
    voices = {r.get("voice") for r in recent if r.get("id") != ad_id}
    return look, voice, (voice in voices)


# ---------------------------------------------------------------- script lint
def lint_script(svc):
    notes, fixed = [], False
    scenes = svc.get("scenes") or []
    if not 3 <= len(scenes) <= 5:
        notes.append(f"{len(scenes)} scenes (want 3-5)")
    said = " ".join(s.get("vo", "") for s in scenes).lower()
    brand = re.sub(r"[^a-z0-9 ]", "", svc["name"].lower())
    brand_variants = {brand, brand.replace(" ", ""), brand.replace("365", " 365"), brand.replace("365", "")}
    if not any(b.strip() and b.strip() in re.sub(r"[^a-z0-9 ]", "", said) for b in brand_variants):
        notes.append("the narrator never says the brand name")
    for i, sc in enumerate(scenes):
        words = len(sc.get("vo", "").split())
        if words > 16:
            notes.append(f"scene {i + 1} line is {words} words (want <= 16)")
        cap = sc.get("cap", "")
        if "*" not in cap:
            ws = cap.split()
            if ws:
                k = max(range(len(ws)), key=lambda j: len(ws[j].strip(".,!?")))
                ws[k] = f"*{ws[k].strip('.,!?')}*" + ("." if ws[k].endswith(".") else "")
                sc["cap"] = " ".join(ws)
                fixed = True
                notes.append(f"scene {i + 1} caption had no hit word, marked one")
        if len(cap.split()) > 7:
            notes.append(f"scene {i + 1} caption is {len(cap.split())} words (want <= 7)")
    if not svc.get("cta"):
        notes.append("no call to action")
    hard = [n for n in notes if "never says" in n or "scenes (want" in n or "no call" in n]
    return notes, hard, fixed


# ---------------------------------------------------------------- service ads (full pipeline)
def run_service(svc, cfg, args, led):
    import service_batch as sb
    sb.OFFLINE = args.offline
    sid = svc["id"]
    rep = Report(sid, "service")
    od = os.path.join(OUT, sid)
    os.makedirs(od, exist_ok=True)

    # 1 Brief
    for k in ("name", "link", "price", "accent", "head", "glow", "chips", "hero", "scenes", "cta", "ui", "status"):
        if not svc.get(k):
            rep.agent("brief", "fail", missing=k)
            return finish(rep, od, None)
    rep.agent("brief", "ok", name=svc["name"], price=svc["price"], link=svc["link"])

    # 2 Script
    svc = json.loads(json.dumps(svc))
    notes, hard, fixed = lint_script(svc)
    rep.agent("script", "fail" if hard else "ok", notes=notes, auto_fixed=fixed)
    if hard:
        return finish(rep, od, None)

    passed = False
    for attempt in range(max(1, args.tries)):
        rep.d["attempts"] = attempt + 1
        rep.reset_checks()
        seed = args.seed + sum(map(ord, sid)) + attempt * 7919
        wd = os.path.join(WORK, sid, f"try{attempt + 1}")
        if os.path.isdir(wd):
            shutil.rmtree(wd)
        os.makedirs(wd)

        # 3 Casting
        look_key, voice, shared = cast(sid, svc.get("voice", "am_onyx:0.8,am_michael:0.2"), led, seed)
        scene_look = f"{cfg['scene_look']}, {LOOKS[look_key]}"
        rep.agent("casting", "ok", look=look_key, voice=voice, voice_shared_recently=shared)

        # 4 Visuals: hero + scene stills, each graded and re-rolled when weak
        hero, hsrc = sb.hero_layer(svc, cfg["look3d"], 900, wd, seed)
        vis = {"hero": hsrc, "scenes": []}
        hashes = []
        for i, sc in enumerate(svc["scenes"]):
            out = os.path.join(wd, f"scene{i + 1}.jpg")
            best, src, fix = None, "none", []
            for roll in range(args.rolls):
                rp = os.path.join(wd, f"scene{i + 1}-roll{roll + 1}.jpg")
                lead = " ".join(dict.fromkeys(fix))   # the judge's notes from earlier rolls steer the next prompt
                prompt = f"{lead + ', ' if lead else ''}{sc['shot']}, {scene_look}"
                p, src = sb.generate(prompt, seed + i * 101 + roll * 1009, 1080, 1920, rp)
                if not p:
                    break
                ok, m = still_quality(p, 1080, 1920)
                fits, jm = judge_scene(p, sc["shot"], [x["shot"] for x in svc["scenes"]])
                m.update(jm)
                if fits is False:
                    ok = False
                h = dhash(Image.open(p))
                dup = any(int((h != o).sum()) < 8 for o in hashes)
                m.update(roll=roll + 1, ok=ok and not dup)
                if jm.get("no_person", 1) < 0.5:
                    fix.append("empty scene, still life product shot, no humans, no characters, no faces,")
                if jm.get("adult", 1) < 0.55:
                    fix.append("middle-aged adult around 45 years old with a mature face and stubble,")
                if jm and jm.get("match", 1) < 0.3:
                    fix.append("the frame clearly shows: " + " ".join(sc["shot"].split()[:14]) + ",")
                if dup:
                    m["rejected"] = "duplicate of an earlier scene"
                elif fits is False:
                    m["rejected"] = "does not show what the script asks for"
                elif not ok:
                    m["rejected"] = "weak still"
                rank = (m["ok"], m.get("match", 0), m.get("sharp", 0))
                if best is None or rank > (best[1]["ok"], best[1].get("match", 0), best[1].get("sharp", 0)):
                    best = (p, m, h)
                if m["ok"]:
                    break
                log(f"visuals  scene {i + 1} roll {roll + 1} rejected: {m}")
            if best:
                upscale(best[0], out)          # keep the best roll, sized for the 1080x1920 reel
                hashes.append(best[2])
                src = "pollinations" if best[1]["ok"] else "weak"
                vis["scenes"].append({"scene": i + 1, "src": src, **best[1]})
            else:
                vis["scenes"].append({"scene": i + 1, "src": src})
        good = sum(1 for s in vis["scenes"] if s["src"] == "pollinations")
        rep.agent("visuals", "ok" if good == len(svc["scenes"]) and hsrc != "drawn" else "weak", **vis)

        # 5 Statics
        for kind in sb.SIZES:
            sb.static_ad(svc, kind, hero, seed=seed).save(os.path.join(wd, f"{kind}.png"), optimize=True)
        rep.agent("statics", "ok", files=["feed.png", "story.png"])

        # 6 Voice + 7 Reel (service_batch.reel runs the narrator, captions, logo bug, bed and end card)
        svc_cast = dict(svc, voice=voice)
        raw = os.path.join(wd, "reel-raw.mp4")
        vo_ok = False
        try:
            _, secs = sb.reel(svc_cast, scene_look, wd, os.path.join(wd, "story.png"), raw, seed)
            vo_dir = os.path.join(wd, "vo")
            vos = sorted(f for f in os.listdir(vo_dir) if f.endswith(".wav")) if os.path.isdir(vo_dir) else []
            vo_ok = len(vos) >= len(svc["scenes"])
            rep.agent("voice", "ok" if vo_ok else "fail", lines=len(vos), voice=voice)
            rep.agent("reel", "ok", seconds=round(secs, 1))
        except subprocess.CalledProcessError as e:
            rep.agent("reel", "fail", error=(e.stderr.decode()[-400:] if e.stderr else str(e)))
        except Exception as e:  # noqa: BLE001
            rep.agent("reel", "fail", error=str(e)[:400])

        # 8 Master
        final = os.path.join(wd, "reel.mp4")
        if os.path.exists(raw):
            try:
                import editor
                editor.master(raw, final, -14.0, polish=True)
                rep.agent("master", "ok", target="-14 LUFS, -1 dBTP")
            except Exception as e:  # noqa: BLE001
                shutil.copy(raw, final)
                rep.agent("master", "fail", error=str(e)[:300])

        # 9 Brand + 10 Gate
        rep.check("voice: narrator recorded every line", vo_ok, vo_ok, True)
        rep.check("visuals: every scene rendered, sharp and on-script", good == len(svc["scenes"]) and hsrc != "drawn",
                  f"{good}/{len(svc['scenes'])} scenes, hero {hsrc}", "all scenes pass")
        if clip_ready():
            rep.check("visuals: scenes match the script", all(x.get("scene_ok") for x in vis["scenes"]),
                      [x.get("match") for x in vis["scenes"]], "each still fits its own shot best")
        else:
            rep.check("visuals: scenes match the script", False if REQUIRE_QR else None, "scene judge not installed",
                      "open_clip in CI")
        gate_static(rep, os.path.join(wd, "feed.png"), sb.SIZES["feed"], svc["link"], "feed")
        gate_static(rep, os.path.join(wd, "story.png"), sb.SIZES["story"], svc["link"], "story")
        gate_reel(rep, final, svc["link"], wd)
        passed = rep.verdict()
        rep.agent("gate", "pass" if passed else "reject", score=rep.d["score"], hard_fails=rep.d["hard_fails"])
        if passed:
            led["recent"].append({"id": sid, "look": look_key, "voice": voice, "at": now()})
            break
    # 11 Package
    files = {"feed.png": "feed.png", "story.png": "story.png", "reel.mp4": "reel.mp4"}
    return finish(rep, od, wd if passed else None, files, wd,
                  caption=svc.get("caption", "") + "\n\n" + " ".join(svc.get("tags", [])),
                  meta={"name": svc["name"], "price": svc["price"], "link": svc["link"]})


# ---------------------------------------------------------------- product ads (statics agent + gate)
def run_product(handle, args):
    import product_batch as pb
    cfg = json.load(open(pb.CONFIG)) if hasattr(pb, "CONFIG") else json.load(
        open(os.path.join(ROOT, "config", "product_batch.json")))
    rep = Report(handle, "product")
    od = os.path.join(OUT, handle)
    os.makedirs(od, exist_ok=True)
    if handle not in cfg.get("products", {}):
        rep.agent("brief", "fail", error="not in config/product_batch.json")
        return finish(rep, od, None)
    store = cfg.get("store", "hsw365.net")
    link = f"https://{store}/products/{handle}"
    rep.agent("brief", "ok", link=link)
    try:
        meta = pb.build(handle, cfg, local=(os.path.join(ROOT, "assets") if args.offline else None))
        rep.agent("statics", "ok", ads=len(meta["ads"]), price=meta["price"])
    except BaseException as e:  # noqa: BLE001  (build raises SystemExit when photos fail)
        rep.agent("statics", "fail", error=str(e)[:300])
        rep.verdict()
        return finish(rep, od, None)
    src = os.path.join(pb.OUT, handle)
    sizes = getattr(pb, "SIZES", {"feed": (1080, 1350), "story": (1080, 1920)})
    for name in sorted(meta["ads"]):
        size = sizes.get(name.rsplit("-", 1)[-1].split(".")[0], None)
        gate_static(rep, os.path.join(src, name), size or Image.open(os.path.join(src, name)).size, link, name)
    passed = rep.verdict()
    rep.agent("gate", "pass" if passed else "reject", score=rep.d["score"], hard_fails=rep.d["hard_fails"])
    files = {n: n for n in meta["ads"]}
    return finish(rep, od, src if passed else None, files, src, caption=next(iter(meta["ads"].values()), ""),
                  meta={"name": meta["product"], "price": meta["price"], "link": link})


# ---------------------------------------------------------------- gate-only (grade renders made by any engine)
def run_gate(folder, link, ad_id=None):
    ad_id = ad_id or os.path.basename(os.path.normpath(folder))
    rep = Report(ad_id, "gate-only")
    wd = os.path.join(WORK, "_gate", ad_id)
    os.makedirs(wd, exist_ok=True)
    for name, size in (("feed.png", (1080, 1350)), ("story.png", (1080, 1920))):
        if os.path.exists(os.path.join(folder, name)):
            gate_static(rep, os.path.join(folder, name), size, link, name.split(".")[0])
    if os.path.exists(os.path.join(folder, "reel.mp4")):
        gate_reel(rep, os.path.join(folder, "reel.mp4"), link, wd)
    rep.verdict()
    rep.agent("gate", "pass" if rep.d["passed"] else "reject", score=rep.d["score"], hard_fails=rep.d["hard_fails"])
    return rep.d


# ---------------------------------------------------------------- packaging
def finish(rep, od, src_dir, files=None, work_dir=None, caption="", meta=None):
    passed = bool(rep.d.get("passed")) and src_dir is not None
    rep.d.setdefault("passed", False)
    rep.d.setdefault("score", 0)
    rep.d["meta"] = meta or {}
    for f in os.listdir(od):
        p = os.path.join(od, f)
        if os.path.isfile(p):
            os.remove(p)
    if passed:
        for dst, srcn in (files or {}).items():
            sp = os.path.join(src_dir, srcn)
            if os.path.exists(sp):
                shutil.copy(sp, os.path.join(od, dst))
        if os.path.exists(os.path.join(od, "reel.mp4")):
            sh(["ffmpeg", "-y", "-v", "error", "-ss", "1.2", "-i", os.path.join(od, "reel.mp4"), "-frames:v", "1",
                "-q:v", "3", os.path.join(od, "poster.jpg")])
        with open(os.path.join(od, "caption.txt"), "w") as f:
            f.write(caption.strip() + "\n")
    elif work_dir and os.path.isdir(work_dir):
        # keep the rejected story frame so the reason is visible on the index
        for n in ("story.png",):
            if os.path.exists(os.path.join(work_dir, n)):
                shutil.copy(os.path.join(work_dir, n), os.path.join(od, "rejected-" + n))
    with open(os.path.join(od, "report.json"), "w") as f:
        json.dump(rep.d, f, indent=1, default=str)
    log(f"{rep.d['id']}: {'PASS' if passed else 'REJECTED'} score {rep.d['score']}"
        + ("" if passed else f" hard fails: {rep.d.get('hard_fails')}"))
    return rep.d


def write_index():
    reps = []
    if not os.path.isdir(OUT):
        return
    for d in sorted(os.listdir(OUT)):
        p = os.path.join(OUT, d, "report.json")
        if os.path.exists(p):
            reps.append(json.load(open(p)))
    ready = [{"id": r["id"], "kind": r["kind"], "score": r["score"], "dir": f"assets/ads/studio/{r['id']}",
              **r.get("meta", {}), "passed_at": r.get("finished")} for r in reps if r.get("passed")]
    with open(os.path.join(OUT, "ready.json"), "w") as f:
        json.dump({"_about": "Ads that passed the iRun Studio gate. Nothing here posts by itself.", "ready": ready},
                  f, indent=1)
    cards = []
    for r in reps:
        i = r["id"]
        ok = r.get("passed")
        media = ""
        if ok and os.path.exists(os.path.join(OUT, i, "reel.mp4")):
            media += f'<video src="{i}/reel.mp4" controls playsinline preload="none" poster="{i}/poster.jpg"></video>'
        for n in (("story.png", "feed.png") if ok else ("rejected-story.png",)):
            if os.path.exists(os.path.join(OUT, i, n)):
                media += f'<img src="{i}/{n}" alt="{html.escape(i)} {n}">'
        fails = "".join(f"<li>{html.escape(c['check'])}: {html.escape(str(c['value']))[:90]}</li>"
                        for c in r.get("checks", []) if c["ok"] is False)
        cards.append(f'<section><h2>{html.escape(r.get("meta", {}).get("name", i))} '
                     f'<b class="{"ok" if ok else "no"}">{"PASSED" if ok else "REJECTED"} {r.get("score", 0)}</b></h2>'
                     f'<div class="row">{media}</div>{"<ul>" + fails + "</ul>" if fails else ""}</section>')
    doc = ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,"
           "initial-scale=1'><meta name=robots content=noindex><title>iRun Studio | quality gate</title><style>"
           "body{background:#07080c;color:#eee;font:15px/1.5 Inter,system-ui,sans-serif;margin:0;padding:24px}"
           "section{margin:0 0 36px}h2{font-size:18px}b{font-size:12px;padding:3px 8px;border-radius:6px;margin-left:8px}"
           ".ok{background:#14532d;color:#86efac}.no{background:#450a0a;color:#fca5a5}.row{display:flex;gap:14px;"
           "overflow-x:auto}.row img,.row video{height:400px;border-radius:14px;background:#000}li{color:#fca5a5}"
           "</style><h1>iRun Studio: every agent, one workflow, gated</h1>" + "".join(cards) + "</html>")
    with open(os.path.join(OUT, "index.html"), "w") as f:
        f.write(doc)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["service", "product", "gate"])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--tries", type=int, default=int(os.environ.get("STUDIO_TRIES", "2")))
    ap.add_argument("--rolls", type=int, default=int(os.environ.get("STUDIO_ROLLS", "3")))
    ap.add_argument("--seed", type=int, default=int(os.environ.get("STUDIO_SEED", str(int(time.time()) % 100000))))
    ap.add_argument("--link", help="gate: the sign-up link the QR must open")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    results = []
    if a.kind == "gate":
        for folder in a.ids:
            link = a.link
            if not link:
                sid = os.path.basename(os.path.normpath(folder))
                cfg = json.load(open(os.path.join(ROOT, "config", "service_ads.json")))
                link = next((s["link"] for s in cfg["services"] if s["id"] == sid), "")
            r = run_gate(folder, link)
            results.append(r)
            print(json.dumps({"id": r["id"], "passed": r["passed"], "score": r["score"],
                              "fails": [c["check"] for c in r["checks"] if c["ok"] is False],
                              "skipped": [c["check"] for c in r["checks"] if c["ok"] is None]}))
        return 0
    if a.kind == "service":
        cfg = json.load(open(os.path.join(ROOT, "config", "service_ads.json")))
        todo = [s for s in cfg["services"] if not a.ids or s["id"] in a.ids]
        led = ledger_load()
        for svc in todo:
            results.append(run_service(svc, cfg, a, led))
            if not a.offline:
                ledger_save(led)
    else:
        cfg = json.load(open(os.path.join(ROOT, "config", "product_batch.json")))
        for h in (a.ids or list(cfg["products"])):
            results.append(run_product(h, a))
    write_index()
    summary = [{"id": r["id"], "passed": r.get("passed"), "score": r.get("score")} for r in results]
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    __import__("budget").preflight("studio")  # iRun credit check: no surprise limits before a big job
    sys.exit(main())
