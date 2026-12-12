"""iRun Ad Maker video renderer: turns one ad-kit video script + the product's real photos into a finished
vertical ad (1080x1920, 30fps) with a narrator, captions, a music bed, an end card with the scan-to-sign-up QR
and the HSW365 Media logo. Three looks, so ads made for the same product never look like one template:

  ugc   real-phone feel: handheld drift on full-bleed photos, white caption boxes that pop in, warm grade, grain
  bold  agency kinetic type: hard punch-in cuts on the beat, giant condensed type with an accent highlight,
        accent wipes between shots, product shown as a floating card on a blurred plate
  luxe  premium: slow push-ins, letterbox, cross-dissolves, small spaced type over a thin accent rule

Every ad gets its own narrator voice (spec["voice"]: a Kokoro voice, free) unless ELEVENLABS_API_KEY is set, in
which case an ElevenLabs voice is picked per ad. Used by engine/admaker_jobs.py; can be run by hand:

  python engine/admaker_video.py spec.json out.mp4
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, HERE)
FONTS = os.path.join(ROOT, "assets", "fonts")
LOGO = os.path.join(ROOT, "assets", "brand", "hsw365media-logo.jpg")
W, H, FPS, SR = 1080, 1920, 30, 44100
UA = {"user-agent": "Mozilla/5.0 (iRun Ad Maker)"}


def log(*a):
    print("[admaker]", *a, flush=True)


def font(name, px):
    try:
        return ImageFont.truetype(os.path.join(FONTS, name), px)
    except OSError:
        return ImageFont.load_default()


def rgb(h):
    h = (h or "#22d3ee").lstrip("#")
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (34, 211, 238)


def ease(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def ease_io(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


# ---------- media ----------

def fetch_images(urls, work):
    out = []
    for i, u in enumerate(urls or []):
        try:
            r = requests.get(u, headers=UA, timeout=30)
            if not r.ok or not r.headers.get("content-type", "").startswith("image/"):
                continue
            p = os.path.join(work, f"img{i}")
            with open(p, "wb") as f:
                f.write(r.content)
            im = Image.open(p)
            im = ImageOps.exif_transpose(im).convert("RGB")
            if min(im.size) < 240:
                continue
            im.info["shot"] = "/admaker/shots/" in u  # a phone screenshot of the page, not a product photo
            out.append(im)
        except Exception as e:  # noqa: BLE001
            log("image skipped", u[:80], str(e)[:80])
    return out


def cover(im, w, h):
    return ImageOps.fit(im, (w, h), Image.LANCZOS, centering=(0.5, 0.45))


def plate(im, accent, style):
    """A vertical frame for any photo. Tall photos fill the frame; wide or square ones float as a card on a
    blurred, darkened copy of themselves so nothing gets cropped off. Page screenshots sit in a phone frame."""
    ar = im.height / im.width
    shot = bool(im.info.get("shot"))
    if ar >= 1.45 and not shot:
        return cover(im, W + 160, H + 280)
    bg = cover(im, (W + 160) // 4, (H + 280) // 4).filter(ImageFilter.GaussianBlur(14)).resize((W + 160, H + 280))
    bg = Image.blend(bg, Image.new("RGB", bg.size, (8, 8, 12)), 0.62 if shot else 0.55 if style != "luxe" else 0.4)
    maxh = H * (0.60 if shot else 0.52)
    cw = W - 120
    ch = int(cw * ar)
    if ch > maxh:
        ch = int(maxh)
        cw = int(ch / ar)
    card = im.resize((cw, ch), Image.LANCZOS)
    rad = 46 if shot else 34
    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, cw - 1, ch - 1), radius=rad, fill=255)
    x, y = (bg.width - cw) // 2, int(bg.height * (0.40 if shot else 0.38) - ch / 2)
    sh = Image.new("RGBA", bg.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x - 6, y + 26, x + cw + 6, y + ch + 46), radius=rad + 6, fill=(0, 0, 0, 170))
    sh = sh.filter(ImageFilter.GaussianBlur(28))
    out = bg.convert("RGBA")
    out.alpha_composite(sh)
    if shot or style == "bold":
        glow = Image.new("RGBA", bg.size, (0, 0, 0, 0))
        b = 16 if shot else 14
        ImageDraw.Draw(glow).rounded_rectangle((x - b - 10, y - b - 10, x + cw + b + 10, y + ch + b + 10), radius=rad + b + 8, outline=accent + (200,), width=8)
        out.alpha_composite(glow.filter(ImageFilter.GaussianBlur(10)))
        if shot:  # phone bezel
            ImageDraw.Draw(out).rounded_rectangle((x - b, y - b, x + cw + b, y + ch + b), radius=rad + b, fill=(14, 14, 18, 255))
    out.paste(card, (x, y), mask)
    return out.convert("RGB")


def fallback_plate(spec, accent, i):
    """No usable photo: a clean brand plate (gradient + big product name) instead of an AI guess."""
    g = np.linspace(0, 1, H + 280)[:, None]
    a = np.array(accent, dtype=float)
    base = np.array([10, 10, 16], dtype=float)
    col = base + (a * 0.55 - base) * (g ** 1.6) * (0.6 + 0.2 * (i % 3))
    arr = np.repeat(col[:, None, :], W + 160, axis=1).astype(np.uint8)
    im = Image.fromarray(arr, "RGB")
    d = ImageDraw.Draw(im)
    name = (spec.get("product") or spec.get("brand") or "").upper()
    px = 170
    while px > 60:
        f = font("BarlowCondensed-ExtraBold.ttf", px)
        ls = wrap(d, name, f, W - 200)
        if len(ls) <= 3:
            break
        px -= 10
    y = im.height * 0.42 - len(ls) * px * 0.48
    for l_ in ls:
        d.text(((im.width - d.textlength(l_, font=f)) / 2, y), l_, font=f, fill=(255, 255, 255))
        y += px * 0.96
    return im


def logo_badge(px=110):
    try:
        lg = Image.open(LOGO).convert("RGB")
    except OSError:
        return None
    lg = ImageOps.contain(lg, (int(px * 1.18), px), Image.LANCZOS)
    m = Image.new("L", lg.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, lg.width - 1, lg.height - 1), radius=18, fill=255)
    out = Image.new("RGBA", lg.size, (0, 0, 0, 0))
    out.paste(lg, (0, 0), m)
    return out


# ---------- voice ----------

def wav_len(p):
    with wave.open(p) as w:
        return w.getnframes() / w.getframerate()


def to_wav(src, out):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-ac", "1", "-ar", str(SR), out], check=True)


def voice_lines(spec, work):
    say = list(spec["say"]) + [spec["cta"]]
    out = os.path.join(work, "vo")
    os.makedirs(out, exist_ok=True)
    if os.environ.get("ELEVENLABS_API_KEY"):
        try:
            import elevenlabs
            vs = [v for v in elevenlabs.voices() if v.get("category") in ("premade", "professional", "generated", "cloned")]
            if vs:
                pick = vs[int(hashlib.sha1((spec.get("id", "") + spec["style"]).encode()).hexdigest(), 16) % len(vs)]
                files = []
                for i, t in enumerate(say, 1):
                    mp3 = os.path.join(out, f"vo{i}.mp3")
                    elevenlabs.tts(t, mp3, voice=pick["id"])
                    to_wav(mp3, os.path.join(out, f"vo{i}.wav"))
                    files.append(os.path.join(out, f"vo{i}.wav"))
                log("voice: ElevenLabs", pick["name"])
                return files, "elevenlabs:" + pick["name"]
        except Exception as e:  # noqa: BLE001
            log("ElevenLabs voice failed, using Kokoro:", str(e)[:160])
    import narrator
    os.environ["IRUN_NARRATOR_BLEND"] = spec.get("voice") or "am_michael"
    os.environ["IRUN_NARRATOR_SPEED"] = {"ugc": "1.02", "bold": "1.0", "luxe": "0.9"}[spec["style"]]
    narrator._kokoro_lines(out, say)
    log("voice: Kokoro", spec.get("voice"))
    return [os.path.join(out, f"vo{i}.wav") for i in range(1, len(say) + 1)], "kokoro:" + spec.get("voice", "")


# ---------- music bed (synthesized, so no licensing) ----------

def bed(style, total, bpm, seed):
    rng = np.random.default_rng(seed)
    n = int(total * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    beat = 60.0 / bpm
    roots = [55.0, 43.65, 49.0, 41.2] if style != "luxe" else [65.41, 55.0, 58.27, 49.0]
    bar = beat * 4
    for k in range(int(total / bar) + 1):  # pad chords, one per bar
        s, e = int(k * bar * SR), min(n, int((k + 1) * bar * SR))
        if s >= n:
            break
        f0 = roots[k % 4] * (2 if style == "luxe" else 1)
        seg = t[s:e] - t[s]
        env = np.minimum(1, seg / 0.35) * np.minimum(1, (bar - seg) / 0.5)
        tone = sum(np.sin(2 * np.pi * f0 * r * seg + rng.random()) * a for r, a in ((1, .5), (1.5, .3), (2, .25), (2.52, .12)))
        out[s:e] += tone * env * (0.09 if style == "luxe" else 0.06)
    if style == "bold":
        for k in range(int(total / beat)):
            s = int(k * beat * SR)
            m = min(n - s, int(0.32 * SR))
            if m <= 0:
                break
            seg = np.arange(m) / SR
            out[s:s + m] += np.sin(2 * np.pi * (48 + 90 * np.exp(-seg * 30)) * seg) * np.exp(-seg * 11) * 0.55
            if k % 2:
                h = min(n - s, int(0.05 * SR))
                out[s:s + h] += rng.standard_normal(h) * np.exp(-np.arange(h) / SR * 70) * 0.10
    elif style == "ugc":
        out *= 0.55
        for k in range(int(total / beat)):
            s = int(k * beat * SR)
            m = min(n - s, int(0.2 * SR))
            if m <= 0 or k % 2:
                continue
            seg = np.arange(m) / SR
            out[s:s + m] += np.sin(2 * np.pi * 70 * seg) * np.exp(-seg * 18) * 0.22
    fade = int(1.2 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)
    return out


def mix(vos, starts, total, style, seed, path):
    n = int(total * SR) + SR
    voice = np.zeros(n)
    for f, t0 in zip(vos, starts):
        with wave.open(f) as w:
            a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(float) / 32768
            if w.getnchannels() > 1:
                a = a.reshape(-1, w.getnchannels()).mean(axis=1)
        s = int(t0 * SR)
        voice[s:s + len(a)] += a[:max(0, n - s)]
    bpm = {"ugc": 92, "bold": 118, "luxe": 76}[style]
    music = np.zeros(n)
    b = bed(style, total, bpm, seed)
    music[:len(b)] = b
    env = np.convolve(np.abs(voice), np.ones(2205) / 2205, mode="same")  # duck the bed under the narrator
    music *= 1 - np.clip(env * 9, 0, 0.62)
    mixed = voice * 0.95 + music
    mixed = mixed[:int(total * SR)]
    peak = np.max(np.abs(mixed)) or 1
    mixed = mixed / peak * 0.89
    raw = path + ".raw.wav"
    with wave.open(raw, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((mixed * 32767).astype(np.int16).tobytes())
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-af", "loudnorm=I=-14:TP=-1.5:LRA=8", "-ac", "2",
                    "-ar", str(SR), path], check=True)
    os.remove(raw)


# ---------- text ----------

def wrap(d, text, f, maxw):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        t = (cur + " " + w_).strip()
        if d.textlength(t, font=f) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


def ugc_box(text):
    f = font("Inter-Bold.otf", 64)
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = wrap(d, text, f, W - 220)
    lh = 80
    bw = int(max(d.textlength(l_, font=f) for l_ in lines)) + 72
    bh = lh * len(lines) + 44
    im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    dd = ImageDraw.Draw(im)
    dd.rounded_rectangle((0, 0, bw - 1, bh - 1), radius=22, fill=(255, 255, 255, 248))
    for i, l_ in enumerate(lines):
        tw = dd.textlength(l_, font=f)
        dd.text(((bw - tw) / 2, 18 + i * lh), l_, font=f, fill=(12, 12, 14))
    return im


def bold_text(text, accent):
    f = font("BarlowCondensed-ExtraBold.ttf", 168)
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    words = text.upper().split()
    lines = wrap(d, " ".join(words), f, W - 130)
    hi = max(range(len(words)), key=lambda i: len(words[i])) if words else 0  # the longest word gets the accent
    lh = 158
    im = Image.new("RGBA", (W, lh * len(lines) + 60), (0, 0, 0, 0))
    dd = ImageDraw.Draw(im)
    k = 0
    for i, line in enumerate(lines):
        lw = dd.textlength(line, font=f)
        x = (W - lw) / 2
        for w_ in line.split():
            ww = dd.textlength(w_, font=f)
            fill = accent + (255,) if k == hi else (255, 255, 255, 255)
            if k == hi:
                dd.rectangle((x - 12, 30 + i * lh + 22, x + ww + 12, 30 + i * lh + lh - 6), fill=(10, 10, 14, 235))
            dd.text((x, 30 + i * lh), w_, font=f, fill=fill, stroke_width=0 if k == hi else 7,
                    stroke_fill=(0, 0, 0, 255))
            x += ww + dd.textlength(" ", font=f)
            k += 1
    return im


def luxe_text(text, accent):
    f = font("Inter-SemiBold.otf", 52)
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines = wrap(d, text.upper(), f, W - 260)
    lh = 76
    im = Image.new("RGBA", (W, lh * len(lines) + 70), (0, 0, 0, 0))
    dd = ImageDraw.Draw(im)
    dd.line(((W - 90) / 2, 8, (W + 90) / 2, 8), fill=accent + (255,), width=4)
    for i, line in enumerate(lines):
        spaced = " ".join(line)  # letter-spacing
        sw = dd.textlength(spaced, font=font("Inter-SemiBold.otf", 46))
        dd.text(((W - sw) / 2, 40 + i * lh), spaced, font=font("Inter-SemiBold.otf", 46), fill=(255, 255, 255, 250))
    return im


# ---------- end card ----------

def end_card(spec, accent, style, bgimg):
    import qr
    base = bgimg.copy() if bgimg is not None else Image.new("RGB", (W, H), (8, 8, 12))
    base = cover(base, W, H).filter(ImageFilter.GaussianBlur(24))
    base = Image.blend(base, Image.new("RGB", (W, H), (6, 6, 10)), 0.72).convert("RGBA")
    d = ImageDraw.Draw(base)
    y = 300
    brand = (spec.get("brand") or spec.get("product") or "").strip()
    prod = (spec.get("product") or "").strip()
    if style == "luxe":
        f1 = font("Inter-SemiBold.otf", 54)
        t = " ".join(brand.upper()[:24])
        d.text(((W - d.textlength(t, font=f1)) / 2, y), t, font=f1, fill=(255, 255, 255))
        y += 96
        d.line(((W - 120) / 2, y, (W + 120) / 2, y), fill=accent, width=4)
        y += 40
    else:
        f1 = font("BarlowCondensed-ExtraBold.ttf", 150 if style == "bold" else 120)
        for line in wrap(d, (prod or brand).upper(), f1, W - 140)[:2]:
            d.text(((W - d.textlength(line, font=f1)) / 2, y), line, font=f1, fill=(255, 255, 255))
            y += 140 if style == "bold" else 118
        y += 10
    offer = re.split(r"[;.]\s|\s[-|]\s", spec.get("offer") or "")[0].strip()
    if len(offer) > 46:
        offer = offer[:46].rsplit(" ", 1)[0].rstrip(",;:")
    if offer:
        f2 = font("Inter-Bold.otf", 54)
        for line in wrap(d, offer, f2, W - 180)[:2]:
            d.text(((W - d.textlength(line, font=f2)) / 2, y), line, font=f2, fill=accent)
            y += 70
    y += 30
    cta = (spec.get("cta") or "Scan to start").upper()
    f3 = font("Inter-ExtraBold.otf", 50)
    cw = int(d.textlength(cta, font=f3)) + 110
    d.rounded_rectangle(((W - cw) / 2, y, (W + cw) / 2, y + 112), radius=56, fill=accent if style != "luxe" else (255, 255, 255))
    ink = (8, 8, 12)
    d.text(((W - d.textlength(cta, font=f3)) / 2, y + 28), cta, font=f3, fill=ink)
    y += 170
    if spec.get("link"):
        card = qr.card(spec["link"], size=420, label="SCAN TO SIGN UP")
        qy = min(y, H - card.height - 300)
        base.alpha_composite(card, ((W - card.width) // 2, qy))
        y = qy + card.height + 70
    lg = logo_badge(150)
    if lg:
        base.alpha_composite(lg, ((W - lg.width) // 2, min(y, H - lg.height - 110)))
    return base.convert("RGB")


# ---------- build ----------

def timeline(vos, style):
    first = {"ugc": 0.35, "bold": 0.2, "luxe": 0.6}[style]
    gap = {"ugc": 0.22, "bold": 0.12, "luxe": 0.45}[style]
    t, starts, ends = first, [], []
    for f in vos[:-1]:
        starts.append(t)
        t += wav_len(f) + gap
        ends.append(t)
    end_at = t + 0.15
    total = end_at + max(3.4, wav_len(vos[-1]) + 1.4)
    return starts, ends, end_at, total


def grain_layer(seed, amt):
    rng = np.random.default_rng(seed)
    g = rng.normal(0, amt, (H // 2, W // 2)).astype(np.int16)
    return np.repeat(np.repeat(g, 2, axis=0), 2, axis=1)[:, :, None]


def build(spec, out, work=None):
    style = spec["style"]
    accent = rgb(spec.get("accent"))
    work = work or tempfile.mkdtemp(prefix="irun-admaker-")
    seed = int(hashlib.sha1(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:8], 16)
    photos = fetch_images(spec.get("images"), work)
    log(f"{style}: {len(photos)} photos, {len(spec['lines'])} lines")
    vos, voice = voice_lines(spec, work)
    starts, ends, end_at, total = timeline(vos, style)
    nlines = len(spec["lines"])
    plates = [plate(p, accent, style) for p in photos] or [fallback_plate(spec, accent, i) for i in range(2)]
    shot_of = [plates[i % len(plates)] for i in range(nlines)]
    texts = [ugc_box(l_) if style == "ugc" else bold_text(l_, accent) if style == "bold" else luxe_text(l_, accent)
             for l_ in spec["lines"]]
    card = end_card(spec, accent, style, photos[0] if photos else plates[0])
    badge = logo_badge(100)
    wav = os.path.join(work, "mix.wav")
    mix(vos, starts + [end_at + 0.2], total, style, seed, wav)
    grains = [grain_layer(seed + k, 6 if style == "ugc" else 4) for k in range(4)]
    warm = np.array([1.04, 1.0, 0.93]) if style == "ugc" else np.array([1.0, 1.0, 1.0])
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                            "-r", str(FPS), "-i", "-", "-i", wav, "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-maxrate", "10M", "-bufsize", "20M",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                            out], stdin=subprocess.PIPE)
    n = int(total * FPS)
    poster = None
    for fi in range(n):
        t = fi / FPS
        if t < end_at:
            k = max(0, sum(1 for s in starts if s <= t) - 1)
            s0 = starts[k] if k < len(starts) else 0
            seg_end = ends[k] if k < len(ends) else end_at
            u = (t - (0 if k == 0 else s0)) / max(0.1, seg_end - (0 if k == 0 else s0))
            src = shot_of[k]
            frame = camera(src, u, t, style, k)
            if style == "luxe" and k > 0 and t - s0 < 0.5:  # cross-dissolve from the previous shot
                prev = camera(shot_of[k - 1], 1.0, t, style, k - 1)
                frame = Image.blend(prev, frame, ease_io((t - s0) / 0.5))
            frame = frame.convert("RGBA")
            if style == "luxe":
                bar = Image.new("RGBA", (W, 150), (0, 0, 0, 255))
                frame.alpha_composite(bar, (0, 0))
                frame.alpha_composite(bar, (0, H - 150))
            if t >= starts[0]:
                txt = texts[k]
                frame = place_text(frame, txt, t - starts[k], style, accent)
            if style == "bold" and k > 0 and 0 <= t - starts[k] < 0.16:  # accent wipe on each cut
                p = (t - starts[k]) / 0.16
                wipe = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                ImageDraw.Draw(wipe).rectangle((int(W * p) - 260, 0, int(W * p), H), fill=accent + (235,))
                frame.alpha_composite(wipe)
            if badge:
                frame.alpha_composite(badge, (44, 70 if style != "luxe" else 180))
            img = frame.convert("RGB")
        else:
            a = ease((t - end_at) / 0.45)
            last = camera(shot_of[-1], 1.0, t, style, nlines - 1)
            img = Image.blend(last, card, a) if a < 1 else card
            if style != "luxe" and a >= 1:  # gentle pulse on the end card
                z = 1 + 0.012 * math.sin((t - end_at) * 3)
                img = zoom(card, z)
        arr = np.asarray(img).astype(np.int16)
        arr = arr + grains[fi % 4]
        if style == "ugc":
            arr = arr * warm
        frame_b = np.clip(arr, 0, 255).astype(np.uint8)
        enc.stdin.write(frame_b.tobytes())
        if poster is None and t >= (starts[0] + 0.6):
            poster = Image.fromarray(frame_b)
    enc.stdin.close()
    if enc.wait():
        raise RuntimeError("ffmpeg encode failed")
    poster_path = os.path.splitext(out)[0] + ".jpg"
    (poster or card).save(poster_path, quality=90)
    return {"seconds": round(total, 2), "voice": voice, "poster": poster_path, "photos": len(photos)}


def zoom(im, z, cx=0.5, cy=0.5):
    w, h = im.size
    cw, ch = int(w / z), int(h / z)
    x = int((w - cw) * cx)
    y = int((h - ch) * cy)
    return im.crop((x, y, x + cw, y + ch)).resize((W, H), Image.BILINEAR)


def camera(src, u, t, style, k):
    """Crop a W x H window out of the (oversized) plate with this style's camera move."""
    sw, sh = src.size
    if style == "ugc":
        z = 1.0 + 0.05 * u
        dx = 16 * math.sin(t * 2.3 + k) + 7 * math.sin(t * 5.1)
        dy = 12 * math.sin(t * 1.7 + k * 2) + 5 * math.sin(t * 4.3)
    elif style == "bold":
        z = 1.12 - 0.10 * ease(u * 2.2)  # punch in then settle
        dx = (40 if k % 2 else -40) * (1 - ease(u))
        dy = 0
    else:
        z = 1.0 + 0.07 * ease_io(u)
        dx = (25 if k % 2 else -25) * (u - 0.5)
        dy = -18 * u
    cw, ch = int(W / z * (sw / (W + 160))), int(H / z * (sh / (H + 280)))
    cw, ch = min(cw, sw), min(ch, sh)
    x = int((sw - cw) / 2 + dx)
    y = int((sh - ch) / 2 + dy)
    x = max(0, min(sw - cw, x))
    y = max(0, min(sh - ch, y))
    return src.crop((x, y, x + cw, y + ch)).resize((W, H), Image.BILINEAR)


def place_text(frame, txt, dt, style, accent):
    if dt < 0:
        return frame
    if style == "ugc":
        k = ease(dt / 0.18)
        s = 0.85 + 0.15 * k + 0.05 * math.sin(min(1, dt / 0.25) * math.pi)
        im = txt.resize((max(1, int(txt.width * s)), max(1, int(txt.height * s))), Image.BILINEAR)
        frame.alpha_composite(im, ((W - im.width) // 2, int(H * 0.72) - im.height // 2))
    elif style == "bold":
        k = ease(dt / 0.14)
        s = 1.35 - 0.35 * k
        im = txt.resize((max(1, int(txt.width * s)), max(1, int(txt.height * s))), Image.BILINEAR)
        if k < 1:
            a = np.asarray(im).copy()
            a[:, :, 3] = (a[:, :, 3] * k).astype(np.uint8)
            im = Image.fromarray(a, "RGBA")
        shade = Image.new("RGBA", (W, txt.height + 220), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shade)
        for i in range(shade.height):
            sd.line([(0, i), (W, i)], fill=(0, 0, 0, int(150 * math.sin(math.pi * i / shade.height))))
        y = int(H * 0.73) - txt.height // 2
        frame.alpha_composite(shade, (0, y - 110))
        frame.alpha_composite(im, ((W - im.width) // 2, y + (txt.height - im.height) // 2))
    else:
        a = ease_io(dt / 0.6)
        arr = np.asarray(txt).copy()
        arr[:, :, 3] = (arr[:, :, 3] * a).astype(np.uint8)
        frame.alpha_composite(Image.fromarray(arr, "RGBA"), (0, int(H - 150 - 90 - txt.height + 20 * (1 - a))))
    return frame


if __name__ == "__main__":
    with open(sys.argv[1]) as fh:
        s = json.load(fh)
    print(json.dumps(build(s, sys.argv[2])))
