"""iRun ad: Truth Be Told 30-second cinematic trailer (owner's script), built free in iRun.

  python engine/tbt30_trailer.py content/shots/tbt30 out.mp4

Needs from engine/tbt30_assets.py: vo1..vo3.wav, talk1.mp4, talk3.mp4, phone1..phone5.jpg, portrait.jpg.
Scenes: 0-6.5 Jesus speaks to camera | 6.5-15 people on phones + the four questions (VO) |
15-23 the app's live screen + features | 23-30 Jesus closes, golden title reveal, QR to sign-up.
"""
import json
import math
import os
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS, DUR = 1080, 1920, 30, 30.0
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FONTS = os.path.join(ROOT, "assets", "fonts")
SIGNUP = "https://truth-be-told-tlmr.onrender.com/?join=1"
GOLD = (233, 196, 120)
CLAY = (200, 85, 61)
LINES = [
    "What if you could sit face to face with me... and ask the questions you've been afraid to ask?",
    "Bring your questions. Bring your pain. Bring your doubts. Let us talk.",
    "You have questions. Let's explore the truth together.",
]
QUESTIONS = ["Why am I suffering?", "What is my purpose?", "Why is the world divided?", "What does the Bible really teach?"]
FEATURES = ["AVAILABLE 24/7", "VOICE AND TEXT CONVERSATIONS", "MULTIPLE LANGUAGES", "MEMBERSHIPS FROM $8/MONTH", "START FREE"]
# A new cut can change the script in config/tbt30.json (lines, questions, features) without touching this file.
try:
    _cfg = json.load(open(os.path.join(ROOT, "config", "tbt30.json")))
    LINES = _cfg.get("lines") or LINES
    QUESTIONS = _cfg.get("questions") or QUESTIONS
    FEATURES = _cfg.get("features") or FEATURES
except Exception:
    pass
T1, T2, T3, T4 = 6.5, 15.0, 23.0, 30.0


def F(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)


SERIF = "books/DMSerifDisplay-Regular.ttf"


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(x):
    x = clamp(x); return 1 - (1 - x) ** 3


def wav_read(p):
    with wave.open(p) as w:
        sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        a = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768
    if ch > 1:
        a = a.reshape(-1, ch).mean(1)
    if sr != 44100:
        x = np.linspace(0, len(a) - 1, int(len(a) * 44100 / sr)); a = np.interp(x, np.arange(len(a)), a)
    return a


class Clip:
    """Reads a video's frames as RGB arrays (looping or holding the last frame)."""
    def __init__(self, path, w=W, h=H, hold=True):
        p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                            "-of", "json", path], capture_output=True, text=True, check=True)
        s = json.loads(p.stdout)["streams"][0]
        self.frames = []
        cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf",
               f"fps={FPS},scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        raw = subprocess.run(cmd, capture_output=True, check=True).stdout
        n = len(raw) // (w * h * 3)
        self.arr = np.frombuffer(raw, np.uint8)[:n * w * h * 3].reshape(n, h, w, 3)
        self.n = n

    def at(self, t):
        i = int(t * FPS)
        return Image.fromarray(self.arr[min(i, self.n - 1)])


def kb(img, t, dur, z0=1.0, z1=1.08, dx=0.0, dy=0.0):
    """Ken Burns: scale + drift a still across W x H."""
    p = clamp(t / max(dur, 1e-3))
    z = z0 + (z1 - z0) * p
    iw, ih = img.size
    s = max(W / iw, H / ih) * z
    nw, nh = int(iw * s), int(ih * s)
    im = img.resize((nw, nh), Image.BICUBIC)
    x = (nw - W) / 2 + dx * p * (nw - W) / 2
    y = (nh - H) / 2 + dy * p * (nh - H) / 2
    return im.crop((int(x), int(y), int(x) + W, int(y) + H))


def grade(im, warm=1.0, dark=0.0):
    a = np.asarray(im).astype(np.float32)
    a[..., 0] *= 1 + 0.08 * warm; a[..., 1] *= 1 + 0.02 * warm; a[..., 2] *= 1 - 0.10 * warm
    a = 255 * (a / 255) ** (1.08 + 0.25 * dark)  # deeper shadows
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


_VIG = None


def vignette(im, k=0.55):
    global _VIG
    if _VIG is None:
        yy, xx = np.mgrid[0:H, 0:W]
        r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
        _VIG = np.clip(1 - k * np.clip(r - 0.55, 0, None) ** 1.4, 0, 1)[..., None]
    a = np.asarray(im).astype(np.float32) * _VIG
    return Image.fromarray(a.astype(np.uint8))


_GRAIN = None


def grain(im, t):
    global _GRAIN
    if _GRAIN is None:
        rng = np.random.default_rng(5)
        _GRAIN = [rng.normal(0, 7, (H // 2, W // 2, 1)).astype(np.float32) for _ in range(6)]
    g = _GRAIN[int(t * FPS) % 6].repeat(2, 0).repeat(2, 1)
    a = np.asarray(im).astype(np.float32) + g
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def fade(im, a, col=(0, 0, 0)):
    if a <= 0:
        return im
    return Image.blend(im, Image.new("RGB", im.size, col), clamp(a))


def light_rays(im, t, strength):
    """Golden light from the top-left: soft beams + glow."""
    if strength <= 0:
        return im
    L = Image.new("RGB", (W // 4, H // 4), (0, 0, 0))
    d = ImageDraw.Draw(L)
    for k in range(5):
        ang = -0.35 + k * 0.18 + 0.03 * math.sin(t * 0.7 + k)
        x0 = -40 + k * 25
        pts = [(x0, -20), (x0 + 30, -20), (x0 + 30 + 500 * math.cos(ang), 600 * math.sin(ang + 1.2)), (x0 + 500 * math.cos(ang) - 40, 600 * math.sin(ang + 1.2))]
        d.polygon(pts, fill=(120, 90, 40))
    L = L.filter(ImageFilter.GaussianBlur(14)).resize((W, H), Image.BICUBIC)
    a = np.asarray(im).astype(np.float32) + np.asarray(L).astype(np.float32) * strength
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def text_center(d, y, s, f, fill, shadow=True, track=0):
    if track:
        widths = [d.textlength(c, font=f) + track for c in s]
        x = (W - sum(widths) + track) / 2
        for c, wdt in zip(s, widths):
            if shadow:
                d.text((x + 3, y + 3), c, font=f, fill=(0, 0, 0, 170))
            d.text((x, y), c, font=f, fill=fill); x += wdt
        return
    tw = d.textlength(s, font=f)
    if shadow:
        d.text(((W - tw) / 2 + 3, y + 3), s, font=f, fill=(0, 0, 0, 170))
    d.text(((W - tw) / 2, y), s, font=f, fill=fill)


def wrap(d, s, f, maxw):
    out, cur = [], ""
    for w_ in s.split():
        tr = (cur + " " + w_).strip()
        if d.textlength(tr, font=f) > maxw and cur:
            out.append(cur); cur = w_
        else:
            cur = tr
    out.append(cur); return out


def subtitle(im, words, t, at, dur, y=1440):
    """Word-timed subtitle: shows the current phrase (~6 words), the spoken word in gold."""
    if t < at or t > at + dur + 0.4 or not words:
        return im
    per = dur / len(words)
    k = min(len(words) - 1, int((t - at) / per))
    phrase0 = (k // 6) * 6
    phrase = words[phrase0:phrase0 + 6]
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    f = F("Inter-ExtraBold.otf", 66)
    lines = wrap(d, " ".join(phrase), f, W - 160)
    yy = y
    idx = phrase0
    for line in lines:
        tw = d.textlength(line, font=f); x = (W - tw) / 2
        for w_ in line.split():
            col = GOLD if idx == k else (255, 255, 255)
            d.text((x + 4, yy + 4), w_, font=f, fill=(0, 0, 0, 190))
            d.text((x, yy), w_, font=f, fill=col)
            x += d.textlength(w_ + " ", font=f); idx += 1
        yy += 84
    return Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")


def slam(im, txt, t, t0, size=92, y=560):
    """Dramatic question card: scales down onto the frame with a gold rule."""
    if t < t0:
        return im
    p = ease((t - t0) / 0.35)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    f = F(SERIF, int(size * (1.25 - 0.25 * p)))
    lines = wrap(d, txt, f, W - 140)
    a = int(255 * p)
    yy = y
    for line in lines:
        tw = d.textlength(line, font=f)
        d.text(((W - tw) / 2 + 4, yy + 4), line, font=f, fill=(0, 0, 0, int(a * .7)))
        d.text(((W - tw) / 2, yy), line, font=f, fill=(255, 255, 255, a))
        yy += int(f.size * 1.12)
    d.rectangle([W / 2 - 70 * p, yy + 18, W / 2 + 70 * p, yy + 24], fill=GOLD + (a,))
    return Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")


def logo_bug(im, logo, a=0.9):
    lg = logo.resize((150, int(logo.height * 150 / logo.width)))
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    lay.paste(lg, (W - 190, 70))
    arr = np.asarray(lay).copy(); arr[..., 3] = (arr[..., 3] * a).astype(np.uint8)
    lay = Image.fromarray(arr)
    d = ImageDraw.Draw(lay)
    d.text((44, 80), "AI PORTRAYAL", font=F("Inter-Bold.otf", 26), fill=(255, 255, 255, 150))
    return Image.alpha_composite(im.convert("RGBA"), lay).convert("RGB")


def phone_ui(face, t, comments, caption):
    """The Truth Be Told live screen (as built in the app) inside a phone frame."""
    pw, ph = 600, 1240
    scr = face.resize((pw, ph), Image.BICUBIC) if face.size != (pw, ph) else face
    scr = scr.convert("RGBA"); d = ImageDraw.Draw(scr)
    for yy in range(140):
        d.line([(0, yy), (pw, yy)], fill=(0, 0, 0, int(130 * (1 - yy / 140))))
    for yy in range(ph - 460, ph):
        d.line([(0, yy), (pw, yy)], fill=(0, 0, 0, int(190 * (yy - (ph - 460)) / 460)))
    fb, fs = F("Inter-ExtraBold.otf", 24), F("Inter-SemiBold.otf", 19)
    d.ellipse([22, 36, 82, 96], fill=(225, 48, 108)); d.ellipse([26, 40, 78, 92], fill=(60, 40, 30))
    d.text((96, 40), "truthbetold", font=fb, fill=(255, 255, 255))
    d.text((96, 70), "Live · answering you", font=fs, fill=(235, 235, 235))
    d.rounded_rectangle([pw - 206, 46, pw - 134, 80], 8, fill=(255, 0, 105))
    d.text((pw - 192, 50), "LIVE", font=F("Inter-ExtraBold.otf", 22), fill=(255, 255, 255))
    d.rounded_rectangle([pw - 124, 46, pw - 54, 80], 8, fill=(0, 0, 0, 120))
    d.text((pw - 112, 51), f"0:{12 + int(t):02d}", font=fs, fill=(255, 255, 255))
    # live caption
    if caption:
        fcap = F("Inter-Bold.otf", 26)
        yy = 150
        for line in wrap(d, caption, fcap, pw - 70):
            tw = d.textlength(line, font=fcap)
            d.text(((pw - tw) / 2 + 2, yy + 2), line, font=fcap, fill=(0, 0, 0, 200))
            d.text(((pw - tw) / 2, yy), line, font=fcap, fill=(255, 255, 255)); yy += 34
    # comments
    fc, fcb = F("Inter-SemiBold.otf", 23), F("Inter-ExtraBold.otf", 23)
    rows = []
    for who, txt in comments:
        ls = wrap(d, txt, fc, pw - 70 - d.textlength(who + " ", font=fcb))
        rows.append((who, ls))
    yy = ph - 170 - sum(len(ls) * 30 + 10 for _, ls in rows)
    for who, ls in rows:
        x = 24
        col = (255, 214, 201) if who == "truthbetold" else (255, 255, 255)
        d.text((x, yy), who, font=fcb, fill=col)
        x2 = x + d.textlength(who + " ", font=fcb)
        for j, l in enumerate(ls):
            d.text((x2 if j == 0 else x, yy), l, font=fc, fill=(255, 255, 255)); yy += 30
        yy += 10
    d.rounded_rectangle([20, ph - 118, pw - 150, ph - 58], 30, outline=(255, 255, 255, 200), width=3, fill=(0, 0, 0, 80))
    d.text((48, ph - 102), "Ask Jesus anything…", font=fs, fill=(240, 240, 240))
    d.ellipse([pw - 136, ph - 118, pw - 76, ph - 58], fill=(255, 255, 255))
    d.rounded_rectangle([pw - 112, ph - 108, pw - 100, ph - 84], 6, fill=(21, 16, 12))
    d.arc([pw - 118, ph - 98, pw - 94, ph - 76], 0, 180, fill=(21, 16, 12), width=3)
    d.ellipse([pw - 66, ph - 118, pw - 10, ph - 62], fill=(0, 0, 0, 120))
    d.text((pw - 52, ph - 108), "♥", font=F("Inter-Bold.otf", 30), fill=(255, 59, 92))
    # phone body
    body = Image.new("RGBA", (pw + 36, ph + 36), (0, 0, 0, 0)); bd = ImageDraw.Draw(body)
    bd.rounded_rectangle([0, 0, pw + 35, ph + 35], 70, fill=(18, 18, 20, 255), outline=(90, 80, 70, 255), width=3)
    m = Image.new("L", (pw, ph), 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, pw - 1, ph - 1], 56, fill=255)
    body.paste(scr, (18, 18), m)
    bd.rounded_rectangle([pw / 2 - 60, 30, pw / 2 + 96, 62], 16, fill=(0, 0, 0, 255))
    return body


def score(path, vo_parts):
    """Orchestral-style trailer score (synthesized): strings, choir pad, timpani, riser, final hit. VO ducks it."""
    SR = 44100; n = int(SR * DUR); tt = np.arange(n) / SR; a = np.zeros(n); r = np.random.default_rng(3)

    def tone(t0, t1, freqs, amp, att=0.8, rel=1.0, vib=0.0, harm=6):
        i0, i1 = int(t0 * SR), min(n, int(t1 * SR)); x = np.arange(i1 - i0) / SR; d = t1 - t0
        env = np.clip(x / att, 0, 1) * np.clip((d - x) / rel, 0, 1)
        s = np.zeros_like(x)
        for f in freqs:
            for det in (-0.25, 0.0, 0.3):
                ph = 2 * np.pi * (f + det) * x + vib * np.sin(2 * np.pi * 5.1 * x)
                s += sum(np.sin(k * ph) / (k ** 1.6) for k in range(1, harm))
        a[i0:i1] += amp * env * s / (len(freqs) * 3)

    def timp(t0, amp=0.9):
        i0 = int(t0 * SR); m = min(n - i0, int(2.0 * SR)); x = np.arange(m) / SR
        f = 55 + 40 * np.exp(-x * 12)
        nz = np.convolve(r.normal(0, 1, m), np.ones(30) / 30, "same") * np.exp(-x * 18)
        a[i0:i0 + m] += amp * (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-x * 2.2) + 0.5 * nz)

    def riser(t0, t1, amp=0.25):
        i0, i1 = int(t0 * SR), int(t1 * SR); x = np.arange(i1 - i0) / SR; p = x / (t1 - t0)
        nz = r.normal(0, 1, i1 - i0); nz = nz - np.convolve(nz, np.ones(6) / 6, "same")
        a[i0:i1] += amp * p ** 2.5 * (0.5 * nz + 0.5 * np.sin(2 * np.pi * np.cumsum(220 + 880 * p ** 2) / SR))

    def bell(t0, f, amp=0.12):
        i0 = int(t0 * SR); m = min(n - i0, int(3 * SR)); x = np.arange(m) / SR
        a[i0:i0 + m] += amp * sum(np.sin(2 * np.pi * f * k * x) / k for k in (1, 2.76, 5.4)) * np.exp(-x * 1.6)

    # D minor -> Bb -> F -> C -> (lift) D major glow at the reveal
    Dm, Bb, Fm, C, Dmaj = (73.4, 146.8, 174.6, 220), (58.3, 116.5, 146.8, 174.6), (87.3, 130.8, 174.6, 220), (65.4, 130.8, 164.8, 196), (73.4, 146.8, 185, 220, 293.7)
    tone(0.0, T1 + 0.6, Dm, 0.32, att=2.0, vib=0.004)
    tone(T1 - 0.2, 10.9, Bb, 0.34, att=0.6, vib=0.004)
    tone(10.7, T2 + 0.4, Fm, 0.36, att=0.6, vib=0.004)
    tone(T2 - 0.2, T3 + 0.4, C, 0.34, att=0.8, vib=0.004)
    tone(T3 - 0.2, 26.6, Dm, 0.36, att=0.6, vib=0.004)
    tone(26.4, DUR, Dmaj, 0.46, att=0.3, rel=2.0, vib=0.005)
    # choir-like "ah" on top (high, soft)
    tone(6.4, T2, (293.7, 349.2, 440), 0.09, att=1.5, harm=3, vib=0.01)
    tone(26.4, DUR, (440, 554.4, 659.3), 0.12, att=0.4, harm=3, vib=0.01)
    # pulse under the phones and the app
    for tb in np.arange(T1, T3, 0.6):
        timp(tb, 0.22)
    for tb in (0.35, T1, 8.4, 10.3, 12.2, 14.1, T2, T3):
        timp(tb, 0.85)
    riser(T2 - 1.4, T2, 0.22); riser(25.0, 26.5, 0.3)
    timp(26.5, 1.2); bell(26.5, 587.3, 0.14); bell(27.2, 880, 0.08)
    # reverb-ish tail
    ir_n = int(SR * 2.2); ir = r.normal(0, 1, ir_n) * np.exp(-np.arange(ir_n) / SR * 2.4); ir[0] = 0
    a = a + np.fft.irfft(np.fft.rfft(a, 2 * n) * np.fft.rfft(ir, 2 * n))[:n] * 0.02
    a = np.tanh(a * 1.1); a = a / max(1e-6, np.abs(a).max()) * 0.85
    a *= np.clip(tt / 0.25, 0, 1) * np.clip((DUR - tt) / 0.8, 0, 1)
    voice = np.zeros(n)
    for at, pcm in vo_parts:
        i0 = int(at * SR); m = min(n - i0, len(pcm)); voice[i0:i0 + m] += pcm[:m]
    act = np.convolve((np.abs(voice) > 0.02).astype(float), np.ones(int(SR * 0.3)) / int(SR * 0.3), "same")
    mix = a * (1 - 0.55 * np.clip(act * 3, 0, 1)) * 0.8 + voice / max(1e-6, np.abs(voice).max()) * 0.95
    mix = np.tanh(mix * 1.02); mix = mix / max(1e-6, np.abs(mix).max()) * 0.93
    R = np.concatenate([np.zeros(int(SR * 0.012)), mix[:-int(SR * 0.012)]]) * 0.4 + mix * 0.6
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.stack([mix, R], 1) * 32767).astype(np.int16).tobytes())


def endcard(t, portrait, logo, qr):
    """Golden light reveal: TRUTH BE TOLD + tagline + QR + HSW365.NET + logo + disclaimer."""
    p = ease((t) / 1.2)
    bg = kb(portrait, t, 3.5, 1.10, 1.16)
    bg = bg.filter(ImageFilter.GaussianBlur(10))
    bg = fade(bg, 0.55)
    bg = light_rays(grade(bg, 1.2), t, 0.9 * p)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    a = int(255 * p)
    lg = logo.resize((200, int(logo.height * 200 / logo.width)))
    lay.paste(lg, ((W - 200) // 2, 150))
    f1 = F(SERIF, 170)
    for i, word in enumerate(["TRUTH", "BE TOLD"]):
        tw = d.textlength(word, font=f1)
        y = 420 + i * 175 + int(30 * (1 - p))
        d.text(((W - tw) / 2 + 4, y + 4), word, font=f1, fill=(0, 0, 0, int(a * .6)))
        d.text(((W - tw) / 2, y), word, font=f1, fill=GOLD + (a,))
    fs = F("Inter-SemiBold.otf", 38)
    yy = 820
    for line in ["A revolutionary AI-powered spiritual", "conversation experience."]:
        tw = d.textlength(line, font=fs); d.text(((W - tw) / 2, yy), line, font=fs, fill=(255, 255, 255, a)); yy += 50
    q = ease((t - 0.6) / 0.6)
    if q > 0:
        qs = 380
        qi = qr.resize((qs, qs), Image.NEAREST)
        x0, y0 = (W - qs - 40) // 2, 990
        d.rounded_rectangle([x0, y0, x0 + qs + 40, y0 + qs + 110], 30, fill=(255, 255, 255, int(255 * q)))
        lay.paste(qi, (x0 + 20, y0 + 20))
        d.rounded_rectangle([x0, y0 + qs + 30, x0 + qs + 40, y0 + qs + 110], 30, fill=CLAY + (int(255 * q),))
        fb = F("Inter-ExtraBold.otf", 40)
        s = "SCAN · START FREE"; tw = d.textlength(s, font=fb)
        d.text(((W - tw) / 2, y0 + qs + 48), s, font=fb, fill=(255, 255, 255, int(255 * q)))
    fb = F("Inter-ExtraBold.otf", 50)
    text_center(d, 1530, "EXPERIENCE IT TODAY", fb, (255, 255, 255, a), track=4)
    text_center(d, 1600, "HSW365.NET", F("Inter-ExtraBold.otf", 46), GOLD + (a,), track=3)
    text_center(d, 1672, "Powered by HSW365 Media", F("Inter-SemiBold.otf", 32), (230, 230, 230, a))
    text_center(d, 1830, "AI portrayal of Jesus, designed for spiritual exploration.", F("Inter-SemiBold.otf", 24), (210, 210, 210, a), shadow=False)
    return Image.alpha_composite(bg.convert("RGBA"), lay).convert("RGB")


def build(d, out):
    import segno
    vo = [wav_read(os.path.join(d, f"vo{i}.wav")) for i in (1, 2, 3)]
    L = [len(v) / 44100 for v in vo]
    at1, at2 = 0.5, 8.2
    at3 = T3 + 0.25
    print(f"[tbt30] vo lengths {L[0]:.2f}s {L[1]:.2f}s {L[2]:.2f}s")
    talk1, talk3 = Clip(os.path.join(d, "talk1.mp4")), Clip(os.path.join(d, "talk3.mp4"))
    def _clean(im):  # drop the generator's corner mark along the bottom edge
        w, h = im.size
        return im.crop((0, 0, w, int(h * 0.955)))
    phones = [_clean(Image.open(os.path.join(d, f"phone{i}.jpg")).convert("RGB")) for i in range(1, 6)]
    portrait = Image.open(os.path.join(d, "portrait.jpg")).convert("RGB")
    logo = Image.open(os.path.join(ROOT, "assets", "brand", "hsw365media-logo.jpg")).convert("RGB") if os.path.exists(os.path.join(ROOT, "assets", "brand", "hsw365media-logo.jpg")) else Image.open(os.path.join(d, "logo.jpg")).convert("RGB")
    qp = os.path.join(d, ".qr.png"); segno.make(SIGNUP, error="m").save(qp, scale=12, border=1)
    qr = Image.open(qp).convert("RGB")
    face = Image.open(os.path.join(d, "portrait.jpg")).convert("RGB")
    w1, w3 = LINES[0].replace("...", "…").split(), LINES[2].split()
    w2 = LINES[1].split()
    cuts = [T1, 8.4, 10.3, 12.2, 14.1, T2]
    proc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                             "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", out + ".v.mp4"],
                            stdin=subprocess.PIPE)
    comments = [("grace", "Why am I suffering?"),
                ("truthbetold", "I'm here with you. You don't carry this alone."),
                ("marcus", "What is my purpose?")]
    for fi in range(int(DUR * FPS)):
        t = fi / FPS
        if t < T1:  # 1) Jesus to camera
            im = talk1.at(max(0, t - at1)) if t >= at1 else talk1.at(0)
            z = 1.0 + 0.05 * (t / T1)
            if z > 1.0:
                cw, ch = int(W / z), int(H / z)
                im = im.crop(((W - cw) // 2, (H - ch) // 3, (W - cw) // 2 + cw, (H - ch) // 3 + ch)).resize((W, H), Image.BICUBIC)
            im = light_rays(grade(im, 1.1, 0.2), t, 0.35)
            im = vignette(im)
            im = subtitle(im, w1, t, at1, L[0])
            im = fade(im, 1 - clamp(t / 0.8))
            im = fade(im, clamp((t - (T1 - 0.25)) / 0.25) * 0.85)
        elif t < T2:  # 2) people on phones + questions
            k = next(i for i in range(5) if t < cuts[i + 1])
            lt = t - cuts[k]; dur = cuts[k + 1] - cuts[k]
            dirs = [(0.6, -0.3), (-0.6, 0.2), (0.4, 0.4), (-0.4, -0.4), (0.0, 0.3)]
            im = kb(phones[k], lt, dur, 1.04, 1.13, *dirs[k])
            im = vignette(grade(im, 0.8, 0.3))
            if k < 4:
                im = slam(im, QUESTIONS[k], t, cuts[k] + 0.12)
            im = subtitle(im, w2, t, at2, L[1], y=1500)
            im = fade(im, 1 - clamp(lt / 0.12) if k > 0 else 1 - clamp(lt / 0.3), (255, 240, 210))
        elif t < T3:  # 3) the app
            lt = t - T2
            bg = kb(portrait, lt, 8, 1.15, 1.25).filter(ImageFilter.GaussianBlur(26))
            bg = vignette(light_rays(grade(fade(bg, 0.45), 1.2), t, 0.5))
            tk = talk1 if lt < 4 else talk3
            fr = tk.at((lt % 4) + 0.6)
            ncom = min(3, int(lt / 1.1) + 1)
            cap = "I'm here with you. You don't carry this alone." if lt > 1.6 else ""
            cw = int(H * 600 / 1240); ph = phone_ui(fr.crop(((W - cw) // 2, 0, (W - cw) // 2 + cw, H)).resize((600, 1240), Image.BICUBIC), lt, comments[:ncom], cap)
            s = 0.92 + 0.04 * ease(lt / 8)
            phs = ph.resize((int(ph.width * s), int(ph.height * s)), Image.BICUBIC)
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            px = (W - phs.width) // 2; py = 150 + int(40 * (1 - ease(lt / 0.8)))
            shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0)); ImageDraw.Draw(shadow).rounded_rectangle([px + 20, py + 40, px + phs.width + 20, py + phs.height + 40], 70, fill=(0, 0, 0, 150))
            lay = Image.alpha_composite(lay, shadow.filter(ImageFilter.GaussianBlur(30)))
            lay.alpha_composite(phs, (px, py))
            im = Image.alpha_composite(bg.convert("RGBA"), lay)
            d2 = ImageDraw.Draw(im)
            fx = F("Inter-ExtraBold.otf", 50)
            i_show = min(len(FEATURES), int(lt / 1.4) + 1)
            name = FEATURES[i_show - 1]
            pe = ease(((lt - (i_show - 1) * 1.4)) / 0.3)
            tw = d2.textlength(name, font=fx)
            bx0 = (W - tw) / 2 - 34
            d2.rounded_rectangle([bx0, 1640, bx0 + tw + 68, 1730], 20, fill=(12, 9, 7, int(225 * pe)), outline=GOLD + (int(255 * pe),), width=3)
            d2.text(((W - tw) / 2, 1660), name, font=fx, fill=(255, 255, 255, int(255 * pe)))
            im = im.convert("RGB")
            im = fade(im, 1 - clamp(lt / 0.3))
        elif t < 26.5:  # 4a) Jesus closes
            lt = t - T3
            im = talk3.at(max(0, t - at3)) if t >= at3 else talk3.at(0)
            z = 1.08 - 0.05 * (lt / 3.5)
            cw, ch = int(W / z), int(H / z)
            im = im.crop(((W - cw) // 2, (H - ch) // 3, (W - cw) // 2 + cw, (H - ch) // 3 + ch)).resize((W, H), Image.BICUBIC)
            im = vignette(light_rays(grade(im, 1.15, 0.15), t, 0.45 + 0.6 * clamp((lt - 2.5) / 1)))
            im = subtitle(im, w3, t, at3, L[2])
            im = fade(im, 1 - clamp(lt / 0.3))
            im = fade(im, clamp((t - 26.1) / 0.4) * 0.9, (255, 236, 190))
        else:  # 4b) golden reveal + end card
            im = endcard(t - 26.5, portrait, logo, qr)
            im = fade(im, 1 - clamp((t - 26.5) / 0.35), (255, 236, 190))
        if t < 26.5:
            im = logo_bug(im, logo, 0.85)
        im = grain(im, t)
        proc.stdin.write(im.tobytes())
    proc.stdin.close(); proc.wait()
    wav = out + ".a.wav"
    score(wav, [(at1, vo[0]), (at2, vo[1]), (at3, vo[2])])
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", out + ".v.mp4", "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-af", "loudnorm=I=-14:TP=-1.5:LRA=9", "-shortest", "-movflags", "+faststart", out], check=True)
    os.remove(out + ".v.mp4"); os.remove(wav)
    print(f"[tbt30] built {out}")


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2])
