"""iRun Service Ads: every HSW365 service gets its own ad set, built inside iRun.

  python engine/service_batch.py                 every service in config/service_ads.json (statics + Reels)
  python engine/service_batch.py calltwin        one service
  python engine/service_batch.py --statics-only  skip the Reels
  python engine/service_batch.py --offline       no network: drawn hero objects and plain scene backdrops (layout tests)

Per service (config/service_ads.json):
  feed.png  1080x1350  and  story.png 1080x1920
      The sales-call reference look: small phone-style status strip, giant white two-line promise with a glowing
      gradient third line, a three-point benefit line, a glossy 3D glass hero object tied to the service (free
      Pollinations render, drawn glass fallback), a phone-native UI hook (call screen, alert, toggle, chat, slider...),
      and a bottom bar with the HSW365 Media logo, the live price and a QR straight to the service's sign-up page.
  reel.mp4   ~20s vertical micro-drama in 3D animated-film style: four scenes (problem, twist, service, payoff), viral
      word-by-word captions (white with yellow hit words, heavy outline), the service's own narrator voice (Kokoro
      blend per service, free), a soft beat bed, logo on every frame, then the story ad as the end card with the QR.
Prices and links are copied from the live pages; nothing here changes a price or posts anything.
Output: assets/ads/services/<id>/ + assets/ads/services/index.html
"""
import argparse
import html
import io
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import time
import urllib.parse
import wave

import numpy as np
import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
FONTS = os.path.join(ROOT, "assets", "fonts")
LOGO = os.path.join(ROOT, "assets", "brand", "hsw365media-logo.jpg")
CONFIG = os.path.join(ROOT, "config", "service_ads.json")
OUT = os.path.join(ROOT, "assets", "ads", "services")
W = 1080
SIZES = {"feed": (1080, 1350), "story": (1080, 1920)}
FPS, SR = 30, 44100
YELLOW = (255, 214, 10, 255)
OFFLINE = False


# ---------------------------------------------------------------- basics
def font(kind, size):
    files = {"black": "Inter-ExtraBold.otf", "bold": "Inter-Bold.otf", "semi": "Inter-SemiBold.otf",
             "cond": "BarlowCondensed-ExtraBold.ttf"}
    return ImageFont.truetype(os.path.join(FONTS, files[kind]), int(size))


def rgb(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def mix(c1, c2, t):
    a, b = rgb(c1) if isinstance(c1, str) else c1, rgb(c2) if isinstance(c2, str) else c2
    return tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(4))


def blur_glow(layer, r):
    return layer.filter(ImageFilter.GaussianBlur(r))


def radial(w, h, color, cx, cy, r, alpha=200):
    lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(lay).ellipse((cx - r, cy - r, cx + r, cy + r), fill=rgb(color, alpha))
    return lay.filter(ImageFilter.GaussianBlur(r * 0.55))


def hgrad(w, h, c1, c2):
    x = np.linspace(0, 1, max(1, w))[None, :, None]
    a, b = np.array(rgb(c1), float), np.array(rgb(c2), float)
    arr = (a + (b - a) * x) * np.ones((h, 1, 1))
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def grain(w, h, amount=9, seed=3):
    r = np.random.default_rng(seed).normal(0, amount, (h, w)).clip(-40, 40)
    g = np.clip(128 + r, 0, 255).astype(np.uint8)
    lay = Image.fromarray(g, "L").convert("RGBA")
    lay.putalpha(14)
    return lay


def fit_font(d, text, kind, width, max_size, min_size=30):
    s = max_size
    while s > min_size and d.textlength(text, font=font(kind, s)) > width:
        s -= 2
    return font(kind, s)


def text_center(cv, y, text, f, fill=(255, 255, 255, 255), shadow=True, cx=None):
    d = ImageDraw.Draw(cv)
    cx = cv.width / 2 if cx is None else cx
    if shadow:
        sh = Image.new("RGBA", cv.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((cx, y + 6), text, font=f, fill=(0, 0, 0, 150), anchor="mt")
        cv.alpha_composite(blur_glow(sh, 10))
    d.text((cx, y), text, font=f, fill=fill, anchor="mt")


def grad_text(cv, y, text, f, c1, c2, glow=True):
    """Centered text filled with a horizontal accent gradient and a soft outer glow."""
    d = ImageDraw.Draw(cv)
    l, t, r, b = d.textbbox((cv.width / 2, y), text, font=f, anchor="mt")
    mask = Image.new("L", cv.size, 0)
    ImageDraw.Draw(mask).text((cv.width / 2, y), text, font=f, fill=255, anchor="mt")
    fill = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    fill.paste(hgrad(int(r - l) + 2, int(b - t) + 2, c1, c2), (int(l), int(t)))
    if glow:
        g = Image.new("RGBA", cv.size, rgb(c1, 0))
        g.paste(Image.new("RGBA", cv.size, rgb(c1, 200)), (0, 0), mask)
        cv.alpha_composite(blur_glow(g, 26))
    lay = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    lay.paste(fill, (0, 0), mask)
    cv.alpha_composite(lay)
    return b


def rounded_mask(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255)
    return m


def glass_panel(cv, box, r=34, tint=(255, 255, 255), alpha=26, line=60):
    x0, y0, x1, y1 = [int(v) for v in box]
    sh = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 14, x1, y1 + 14), r, fill=(0, 0, 0, 120))
    cv.alpha_composite(blur_glow(sh, 22))
    lay = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(lay)
    ld.rounded_rectangle((x0, y0, x1, y1), r, fill=tint + (alpha,), outline=(255, 255, 255, line), width=2)
    cv.alpha_composite(lay)


def pill(cv, box, c1, c2=None, r=None, outline=None):
    x0, y0, x1, y1 = [int(v) for v in box]
    r = r or (y1 - y0) // 2
    fill = hgrad(x1 - x0, y1 - y0, c1, c2 or c1)
    m = rounded_mask(x1 - x0, y1 - y0, r)
    cv.paste(fill, (x0, y0), m)
    if outline:
        ImageDraw.Draw(cv).rounded_rectangle((x0, y0, x1, y1), r, outline=outline, width=2)


def lum(c):
    c = rgb(c) if isinstance(c, str) else c
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def ink_on(c):
    return (10, 12, 20, 255) if lum(c) > 150 else (255, 255, 255, 255)


# ---------------------------------------------------------------- icons (drawn)
def icon(kind, size, color=(255, 255, 255, 255)):
    """Simple bold icons drawn with shapes (no emoji fonts on the runner)."""
    S = size * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = int(S * 0.11)
    if kind == "check":
        d.line([(S * .2, S * .52), (S * .42, S * .74), (S * .82, S * .28)], fill=color, width=int(S * .13), joint="curve")
        for p in [(S * .2, S * .52), (S * .42, S * .74), (S * .82, S * .28)]:
            d.ellipse((p[0] - S * .065, p[1] - S * .065, p[0] + S * .065, p[1] + S * .065), fill=color)
    elif kind in ("phone", "hangup"):
        # classic handset: a thick top arc with two drooping ear/mouth pieces
        d.arc((S * .1, S * .26, S * .9, S * 1.0), 198, 342, fill=color, width=int(S * .15))
        d.rounded_rectangle((S * .06, S * .42, S * .32, S * .62), int(S * .08), fill=color)
        d.rounded_rectangle((S * .68, S * .42, S * .94, S * .62), int(S * .08), fill=color)
        if kind == "phone":
            im = im.rotate(135, resample=Image.BICUBIC)
    elif kind == "shield":
        d.polygon([(S * .5, S * .08), (S * .86, S * .22), (S * .8, S * .62), (S * .5, S * .92), (S * .2, S * .62),
                   (S * .14, S * .22)], fill=color)
        d.rounded_rectangle((S * .37, S * .46, S * .63, S * .68), int(S * .03), fill=(0, 0, 0, 0))
        d.arc((S * .4, S * .32, S * .6, S * .56), 180, 360, fill=(0, 0, 0, 0), width=int(S * .05))
    elif kind == "play":
        d.polygon([(S * .3, S * .18), (S * .84, S * .5), (S * .3, S * .82)], fill=color)
    elif kind == "lock":
        d.rounded_rectangle((S * .22, S * .44, S * .78, S * .88), int(S * .08), fill=color)
        d.arc((S * .32, S * .14, S * .68, S * .64), 180, 360, fill=color, width=w)
    elif kind == "arrow":
        d.line([(S * .18, S * .5), (S * .78, S * .5)], fill=color, width=int(S * .13))
        d.polygon([(S * .56, S * .22), (S * .9, S * .5), (S * .56, S * .78)], fill=color)
    elif kind == "x":
        d.line([(S * .25, S * .25), (S * .75, S * .75)], fill=color, width=int(S * .13))
        d.line([(S * .75, S * .25), (S * .25, S * .75)], fill=color, width=int(S * .13))
    elif kind == "bell":
        d.pieslice((S * .2, S * .12, S * .8, S * .8), 180, 360, fill=color)
        d.rectangle((S * .2, S * .45, S * .8, S * .7), fill=color)
        d.ellipse((S * .42, S * .72, S * .58, S * .88), fill=color)
    else:  # dot
        d.ellipse((S * .25, S * .25, S * .75, S * .75), fill=color)
    return im.resize((size, size), Image.LANCZOS)


def waveform(w, h, color, seed=1, bars=26, dense=True):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rnd = random.Random(seed)
    step = w / bars
    for i in range(bars):
        t = i / max(1, bars - 1)
        env = math.sin(math.pi * t) ** 0.8 if dense else 1
        bh = h * (0.18 + 0.82 * env * (0.45 + 0.55 * rnd.random()))
        x = i * step + step * 0.3
        a = int(110 + 145 * env)
        d.rounded_rectangle((x, (h - bh) / 2, x + step * 0.38, (h + bh) / 2), int(step * 0.19), fill=color[:3] + (a,))
    return im


# ---------------------------------------------------------------- hero object
def _pollinations(prompt, seed, w, h):
    q = urllib.parse.quote(prompt, safe="")
    token = os.environ.get("POLLINATIONS_TOKEN")
    if token:
        params = {"width": w, "height": h, "seed": seed}
        if os.environ.get("IRUN_IMAGE_MODEL"):
            params["model"] = os.environ["IRUN_IMAGE_MODEL"]
        r = requests.get(f"https://gen.pollinations.ai/image/{q}", params=params,
                         headers={"Authorization": "Bearer " + token}, timeout=180)
    else:
        params = {"width": w, "height": h, "seed": seed, "nologo": "true", "private": "true",
                  "model": os.environ.get("IRUN_IMAGE_MODEL", "flux")}
        r = requests.get(f"https://image.pollinations.ai/prompt/{q}", params=params, timeout=150)
    r.raise_for_status()
    im = Image.open(io.BytesIO(r.content))
    im.load()
    if min(im.size) < 256:
        raise RuntimeError(f"image too small {im.size}")
    return im.convert("RGB")


def generate(prompt, seed, w, h, out, tries=None):
    if os.path.exists(out) and os.path.getsize(out) > 20000:
        return out, "cache"
    if OFFLINE:
        return None, "offline"
    tries = tries or int(os.environ.get("IRUN_IMAGE_TRIES", "6"))
    err = None
    for k in range(tries):
        try:
            _pollinations(prompt, seed + k, w, h).save(out, "JPEG", quality=93)
            return out, "pollinations"
        except Exception as e:  # free tier bursts, then refuses for a bit
            err = e
            time.sleep([10, 20, 35, 45][min(k, 3)])
    print(f"[service] image failed after {tries} tries: {err}")
    return None, "failed"


def drawn_hero(svc, size):
    """Glass tile fallback: tinted glass slab, specular edge, glowing glyph."""
    a1, a2 = svc["accent"]
    S = size
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    box = (S * .16, S * .16, S * .84, S * .84)
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(box, int(S * .14), fill=rgb(a1, 150))
    im.alpha_composite(blur_glow(sh, S * .08))
    body = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bw = int(box[2] - box[0])
    g = Image.new("RGBA", (bw, bw))
    arr = np.zeros((bw, bw, 4), np.uint8)
    yy, xx = np.mgrid[0:bw, 0:bw] / bw
    t = (xx * .4 + yy * .6)[..., None]
    c1, c2 = np.array(mix(a1, "#0a1440", .35), float), np.array(mix(a2, "#02040c", .55), float)
    arr[...] = (c1 + (c2 - c1) * t).astype(np.uint8)
    arr[..., 3] = 225
    g = Image.fromarray(arr, "RGBA")
    body.paste(g, (int(box[0]), int(box[1])), rounded_mask(bw, bw, int(S * .14)))
    im.alpha_composite(body)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(box, int(S * .14), outline=(255, 255, 255, 120), width=max(2, S // 140))
    hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(hl).rounded_rectangle((box[0] + S * .04, box[1] + S * .03, box[2] - S * .04, box[1] + S * .22),
                                         int(S * .1), fill=(255, 255, 255, 46))
    im.alpha_composite(blur_glow(hl, S * .01))
    glyph = {"phone": "phone", "play": "play", "doc": "check", "shield": "shield", "browser": "arrow",
             "diamond": "check", "blocks": "check", "hardhat": "phone", "chat": "check", "pin": "dot",
             "megaphone": "bell"}.get(svc.get("glyph"), "check")
    gi = icon(glyph, int(S * .34), rgb(a1))
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    glow.alpha_composite(gi, (int(S * .33), int(S * .33)))
    im.alpha_composite(blur_glow(glow, S * .03))
    im.alpha_composite(gi, (int(S * .33), int(S * .33)))
    return im


def hero_layer(svc, look, size, workdir, seed):
    path, src = generate(f"{svc['hero']}, {look}", seed, 1024, 1024, os.path.join(workdir, "hero.jpg"))
    if not path:
        return drawn_hero(svc, size), "drawn"
    im = Image.open(path).convert("RGB")
    # free renders carry a small mark along the bottom edge: take the square from above it
    s = int(min(im.width, im.height * 0.9))
    im = im.crop(((im.width - s) // 2, int(im.height * 0.9) - s, (im.width + s) // 2, int(im.height * 0.9)))
    im = im.resize((size, size), Image.LANCZOS)
    # Feather into the background: soft round mask, plus luminance so the dark studio backdrop falls away.
    yy, xx = np.mgrid[0:size, 0:size]
    rr = np.hypot(xx - size / 2, yy - size / 2) / (size / 2)
    edge = np.clip((1.0 - rr) / 0.32, 0, 1)
    core = np.clip((0.62 - rr) / 0.2, 0, 1)
    L = np.asarray(im.convert("L"), float)
    bgl = np.median(np.concatenate([L[:12].ravel(), L[-12:].ravel(), L[:, :12].ravel(), L[:, -12:].ravel()]))
    lumf = np.clip((L - bgl - 6) / 38, 0, 1)
    alpha = edge * np.maximum(lumf, core * 0.85)
    a = Image.fromarray((alpha * 255).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(2))
    out = im.convert("RGBA")
    out.putalpha(a)
    return out, src


# ---------------------------------------------------------------- UI hooks
def ui_height(kind, story):
    base = {"call": 250, "buttons": 210, "toggle": 170, "alert": 250, "browser": 150, "slider": 130,
            "checklist": 290, "booking": 190, "chat": 230}.get(kind, 180)
    return int(base * (1.12 if story else 1.0))


def draw_ui(cv, svc, top, story):
    ui = svc["ui"]
    kind = ui["type"]
    a1, a2 = svc["accent"]
    d = ImageDraw.Draw(cv)
    cx = W / 2
    k = 1.12 if story else 1.0
    if kind == "call":
        r = int(78 * k)
        for side, (label, col, ic) in enumerate([(ui["left"], ("#ff4b3e", "#c81e1e"), "hangup"),
                                                 (ui["right"], ("#4be37a", "#1fa64a"), "phone")]):
            x = 210 if side == 0 else W - 210
            y = top + r + 4
            g = Image.new("RGBA", cv.size, (0, 0, 0, 0))
            ImageDraw.Draw(g).ellipse((x - r, y - r + 12, x + r, y + r + 12), fill=(0, 0, 0, 140))
            cv.alpha_composite(blur_glow(g, 16))
            ball = Image.new("RGBA", (2 * r, 2 * r), (0, 0, 0, 0))
            bd = ImageDraw.Draw(ball)
            for i in range(r, 0, -1):
                t = 1 - i / r
                bd.ellipse((r - i, r - i - t * r * 0.25, r + i, r + i - t * r * 0.25), fill=mix(col[1], col[0], t ** 0.6))
            ball.alpha_composite(icon(ic, int(r * 1.05)), (int(r - r * 0.525), int(r - r * 0.525)))
            cv.alpha_composite(ball, (x - r, y - r))
            f = fit_font(d, label, "bold", 280, int(44 * k))
            d.text((x, y + r + 18), label, font=f, fill=(255, 255, 255, 255), anchor="mt")
        words = ui["mid"].split()
        half = (len(words) + 1) // 2
        two = [" ".join(words[:half]), " ".join(words[half:])]
        f = font("bold", 38 * k)
        for ln in two:
            f = font("bold", min(f.size, fit_font(d, ln, "bold", 300, int(38 * k), 22).size))
        for i, line in enumerate(two):
            d.text((cx, top + r - f.size + i * f.size * 1.25), line, font=f, fill=(255, 255, 255, 235), anchor="mt")
    elif kind == "buttons":
        f = fit_font(d, ui["mid"], "semi", 900, int(40 * k))
        d.text((cx, top + 6), ui["mid"], font=f, fill=(255, 255, 255, 220), anchor="mt")
        y0, bh = top + int(70 * k), int(108 * k)
        glass_panel(cv, (70, y0, 430, y0 + bh), r=bh // 2, alpha=30)
        d.text((250, y0 + bh / 2), ui["left"], font=font("bold", 44 * k), fill=(255, 255, 255, 230), anchor="mm")
        g = Image.new("RGBA", cv.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).rounded_rectangle((470, y0, W - 70, y0 + bh), bh // 2, fill=rgb(a1, 170))
        cv.alpha_composite(blur_glow(g, 24))
        pill(cv, (470, y0, W - 70, y0 + bh), a1, a2)
        f = fit_font(d, ui["right"], "black", 500, int(46 * k))
        d.text(((470 + W - 70) / 2, y0 + bh / 2), ui["right"], font=f, fill=ink_on(a1), anchor="mm")
    elif kind == "toggle":
        h = int(150 * k)
        glass_panel(cv, (90, top, W - 90, top + h), r=40)
        d.text((140, top + h * 0.3), ui["label"], font=font("black", 50 * k), fill=(255, 255, 255, 255), anchor="lm")
        d.text((140, top + h * 0.7), ui["sub"], font=font("semi", 32 * k), fill=(255, 255, 255, 170), anchor="lm")
        tw, th = int(170 * k), int(92 * k)
        x0, y0 = W - 140 - tw, top + (h - th) // 2
        g = Image.new("RGBA", cv.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).rounded_rectangle((x0, y0, x0 + tw, y0 + th), th // 2, fill=rgb(a1, 200))
        cv.alpha_composite(blur_glow(g, 18))
        pill(cv, (x0, y0, x0 + tw, y0 + th), a1, a2)
        kr = th // 2 - 8
        d.ellipse((x0 + tw - 8 - 2 * kr, y0 + 8, x0 + tw - 8, y0 + th - 8), fill=(255, 255, 255, 255))
        d.text((x0 + 22, y0 + th / 2), ui["state"], font=font("black", 30 * k), fill=ink_on(a1), anchor="lm")
    elif kind in ("alert", "booking"):
        h = int((230 if kind == "alert" else 175) * k)
        glass_panel(cv, (70, top, W - 70, top + h), r=42, alpha=34)
        ic = int(96 * k)
        pill(cv, (110, top + 34, 110 + ic, top + 34 + ic), a1, a2, r=int(26 * k))
        cv.alpha_composite(icon("shield" if kind == "alert" else "bell", int(ic * .62), ink_on(a1)),
                           (110 + int(ic * .19), top + 34 + int(ic * .19)))
        tx = 110 + ic + 30
        f = fit_font(d, ui["title"], "black", W - 70 - tx - (250 if kind == "booking" else 40), int(42 * k))
        d.text((tx, top + 40), ui["title"], font=f, fill=(255, 255, 255, 255))
        d.text((tx, top + 40 + 56 * k), ui["sub"], font=font("semi", 32 * k), fill=(255, 255, 255, 170))
        if kind == "alert":
            y0, bh = top + h - int(86 * k), int(64 * k)
            glass_panel(cv, (110, y0, 430, y0 + bh), r=bh // 2, alpha=26)
            d.text((270, y0 + bh / 2), ui["left"], font=font("bold", 34 * k), fill=(255, 255, 255, 220), anchor="mm")
            pill(cv, (460, y0, W - 110, y0 + bh), a1, a2)
            d.text(((460 + W - 110) / 2, y0 + bh / 2), ui["right"], font=font("black", 36 * k), fill=ink_on(a1),
                   anchor="mm")
        else:
            bw, bh = int(210 * k), int(78 * k)
            x0, y0 = W - 110 - bw, top + (h - bh) // 2
            pill(cv, (x0, y0, x0 + bw, y0 + bh), a1, a2)
            d.text((x0 + bw / 2, y0 + bh / 2), ui["button"], font=font("black", 38 * k), fill=ink_on(a1), anchor="mm")
    elif kind == "browser":
        h = int(120 * k)
        glass_panel(cv, (70, top, W - 70, top + h), r=h // 2, alpha=30)
        cv.alpha_composite(icon("lock", int(44 * k), rgb(a1)), (120, top + (h - int(44 * k)) // 2))
        d.text((190, top + h / 2), ui["url"], font=font("semi", 44 * k), fill=(255, 255, 255, 235), anchor="lm")
        bw, bh = int(230 * k), int(84 * k)
        x0, y0 = W - 90 - bw, top + (h - bh) // 2
        g = Image.new("RGBA", cv.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).rounded_rectangle((x0, y0, x0 + bw, y0 + bh), bh // 2, fill=rgb(a1, 170))
        cv.alpha_composite(blur_glow(g, 18))
        pill(cv, (x0, y0, x0 + bw, y0 + bh), a1, a2)
        d.text((x0 + bw / 2, y0 + bh / 2), ui["button"], font=font("black", 40 * k), fill=ink_on(a1), anchor="mm")
    elif kind == "slider":
        h = int(116 * k)
        glass_panel(cv, (90, top, W - 90, top + h), r=h // 2, alpha=26)
        kr = h // 2 - 10
        g = Image.new("RGBA", cv.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((100, top + 10, 100 + 2 * kr, top + 10 + 2 * kr), fill=rgb(a1, 220))
        cv.alpha_composite(blur_glow(g, 18))
        pill(cv, (100, top + 10, 100 + 2 * kr, top + 10 + 2 * kr), a1, a2)
        cv.alpha_composite(icon("arrow", int(kr * 1.1), ink_on(a1)), (100 + int(kr * .45), top + 10 + int(kr * .45)))
        lab = Image.new("RGBA", cv.size, (0, 0, 0, 0))
        ImageDraw.Draw(lab).text((W / 2 + kr, top + h / 2), ui["label"], font=font("bold", 44 * k),
                                 fill=(255, 255, 255, 255), anchor="mm")
        shimmer = hgrad(W, cv.height, "#ffffff", "#ffffff")
        sm = np.asarray(lab.split()[3], float) * np.clip(np.linspace(0.45, 1.0, W), 0, 1)[None, :]
        shimmer.putalpha(Image.fromarray(sm.astype(np.uint8), "L"))
        cv.alpha_composite(shimmer)
    elif kind == "checklist":
        items = ui["items"]
        rh = int(64 * k)
        h = rh * len(items) + 40
        glass_panel(cv, (120, top, W - 120, top + h), r=38, alpha=26)
        for i, it in enumerate(items):
            y = top + 20 + i * rh + rh / 2
            cr = int(22 * k)
            pill(cv, (170, y - cr, 170 + 2 * cr, y + cr), a1, a2)
            cv.alpha_composite(icon("check", int(cr * 1.4), ink_on(a1)), (170 + int(cr * .3), int(y - cr * .7)))
            d.text((170 + 2 * cr + 26, y), it, font=font("bold", 40 * k), fill=(255, 255, 255, 240), anchor="lm")
    elif kind == "chat":
        f = font("semi", 38 * k)
        qw = d.textlength(ui["q"], font=f) + 70
        qh = int(84 * k)
        pill(cv, (W - 80 - qw, top, W - 80, top + qh), a1, a2, r=int(38 * k))
        d.text((W - 80 - qw / 2, top + qh / 2), ui["q"], font=f, fill=ink_on(a1), anchor="mm")
        y = top + qh + 24
        aw = d.textlength(ui["a"], font=f) + 150
        glass_panel(cv, (80, y, 80 + aw, y + qh), r=int(38 * k), alpha=34)
        for j in range(3):
            d.ellipse((112 + j * 26, y + qh / 2 - 8, 128 + j * 26, y + qh / 2 + 8), fill=rgb(a1, 255 - j * 60))
        d.text((200, y + qh / 2), ui["a"], font=f, fill=(255, 255, 255, 225), anchor="lm")


# ---------------------------------------------------------------- brand bits
def logo_tile(h=96):
    lg = Image.open(LOGO).convert("RGB")
    s = min(lg.width / int(h * 1.18), lg.height / h)
    lg = lg.resize((max(1, int(lg.width / s)), max(1, int(lg.height / s))), Image.LANCZOS)
    lg = lg.crop(((lg.width - int(h * 1.18)) // 2, (lg.height - h) // 2,
                  (lg.width - int(h * 1.18)) // 2 + int(h * 1.18), (lg.height - h) // 2 + h))
    pad = int(h * 0.14)
    tile = Image.new("RGBA", (lg.width + pad * 2, lg.height + pad * 2), (8, 8, 10, 255))
    tile.paste(lg, (pad, pad))
    m = rounded_mask(tile.width, tile.height, int(h * 0.22))
    out = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    out.paste(tile, (0, 0), m)
    ImageDraw.Draw(out).rounded_rectangle((0, 0, out.width - 1, out.height - 1), int(h * 0.22),
                                          outline=(255, 255, 255, 50), width=2)
    return out


def qr_img(url, size):
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="png", scale=14, border=0, dark="#05070d", light="#ffffff")
    pad = int(size * 0.08)
    code = Image.open(buf).convert("RGBA").resize((size - 2 * pad, size - 2 * pad), Image.NEAREST)
    card = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    card.paste(Image.new("RGBA", (size, size), (255, 255, 255, 255)), (0, 0), rounded_mask(size, size, int(size * .14)))
    card.alpha_composite(code, (pad, pad))
    return card


def bottom_bar(cv, svc, y0, y1):
    a1, a2 = svc["accent"]
    glass_panel(cv, (40, y0, W - 40, y1), r=40, alpha=22, line=50)
    h = y1 - y0
    lt = logo_tile(int(h * 0.5))
    cv.alpha_composite(lt, (76, y0 + (h - lt.height) // 2))
    q = qr_img(svc["link"], int(h * 0.78))
    qx = W - 76 - q.width
    cv.alpha_composite(q, (qx, y0 + (h - q.height) // 2))
    d = ImageDraw.Draw(cv)
    x = 76 + lt.width + 32
    room = qx - 26 - x
    f1 = fit_font(d, svc["price"], "black", room, int(h * 0.25), 24)
    d.text((x, y0 + h * 0.31), svc["price"], font=f1, fill=(255, 255, 255, 255), anchor="lm")
    cta = svc["cta"]
    f2 = fit_font(d, cta, "cond", room, int(h * 0.27), 24)
    lay = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    ImageDraw.Draw(lay).text((x, y0 + h * 0.66), cta, font=f2, fill=rgb(a1), anchor="lm")
    cv.alpha_composite(lay)
    cv.alpha_composite(icon("arrow", int(h * 0.16), rgb(a1)),
                       (int(x + d.textlength(cta, font=f2) + 12), int(y0 + h * 0.66 - h * 0.08)))


# ---------------------------------------------------------------- static ad
def static_ad(svc, kind, hero, seed=7):
    Wd, H = SIZES[kind]
    story = kind == "story"
    a1, a2 = svc["accent"]
    base = svc.get("base", "#050b1f")
    cv = Image.new("RGBA", (Wd, H), rgb(base))
    yy = np.linspace(0, 1, H)[:, None, None]
    top_c, mid_c = np.array(mix(base, "#000000", 0.35), float), np.array(mix(base, a1, 0.10), float)
    arr = (top_c + (mid_c - top_c) * np.sin(np.pi * np.clip(yy * 1.1, 0, 1)) ** 2) * np.ones((1, Wd, 1))
    cv = Image.fromarray(arr.astype(np.uint8), "RGBA")
    cv.alpha_composite(radial(Wd, H, a2, Wd * 0.85, H * 0.06, 300, 60))
    d = ImageDraw.Draw(cv)

    y = 150 if story else 46
    # status strip
    st = svc["status"]
    fs = fit_font(d, st, "semi", 820, 40 if story else 36)
    tw = d.textlength(st, font=fs)
    wf = waveform(70, 44, rgb(a1), seed=seed, bars=7, dense=False)
    sx = (Wd - (tw + 86)) / 2
    cv.alpha_composite(wf, (int(sx), int(y - 2)))
    d.text((sx + 86, y + 20), st, font=fs, fill=(255, 255, 255, 235), anchor="lm")
    y += 74 if story else 64
    # headline
    hs = 150 if story else 128
    for line in svc["head"]:
        f = fit_font(d, line, "black", 1000, hs, 60)
        hs = min(hs, f.size)
    hf = font("black", hs)
    for line in svc["head"]:
        text_center(cv, y, line, hf)
        y += int(hs * 0.98)
    gs = min(hs, fit_font(d, svc["glow"], "black", 1010, hs, 50).size)
    b = grad_text(cv, y, svc["glow"], font("black", gs), a1, a2)
    y = int(b) + (34 if story else 22)
    # benefit line
    chips = svc["chips"]
    sep = "  \u2022  "
    full = sep.join(chips)
    fc = fit_font(d, full, "bold", 1000, 46 if story else 40, 24)
    x = (Wd - d.textlength(full, font=fc)) / 2
    for i, c in enumerate(chips):
        d.text((x, y), c, font=fc, fill=(255, 255, 255, 240))
        x += d.textlength(c, font=fc)
        if i < len(chips) - 1:
            d.text((x, y), sep, font=fc, fill=rgb(a1))
            x += d.textlength(sep, font=fc)
    y += int(fc.size * 1.3)

    # layout bottom-up
    bar_h = 220 if story else 196
    bar_y1 = H - (250 if story else 34)
    bar_y0 = bar_y1 - bar_h
    uh = ui_height(svc["ui"]["type"], story)
    ui_top = bar_y0 - uh - (40 if story else 22)
    zone_top, zone_bot = y + 4, ui_top + (40 if svc["ui"]["type"] == "call" else 6)
    hs_ = int(min(zone_bot - zone_top + 60, 900 if story else 600))
    hcx, hcy = Wd / 2, zone_top + (zone_bot - zone_top) / 2
    # glow, waveform wings, floor
    cv.alpha_composite(radial(Wd, H, a1, hcx, hcy, int(hs_ * 0.48), 120))
    wing = waveform(int(Wd * 0.42), int(hs_ * 0.42), rgb(a2), seed=seed + 2, bars=30)
    for side in (0, 1):
        wi = wing if side == 0 else wing.transpose(Image.FLIP_LEFT_RIGHT)
        gx = 0 if side == 0 else Wd - wi.width
        g = Image.new("RGBA", cv.size, (0, 0, 0, 0))
        g.alpha_composite(wi, (gx, int(hcy - wi.height / 2)))
        cv.alpha_composite(blur_glow(g, 10))
        cv.alpha_composite(g)
    line = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    ImageDraw.Draw(line).line((60, hcy, Wd - 60, hcy), fill=rgb(a2, 160), width=3)
    cv.alpha_composite(blur_glow(line, 3))
    fl = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    ImageDraw.Draw(fl).ellipse((hcx - hs_ * 0.42, hcy + hs_ * 0.36, hcx + hs_ * 0.42, hcy + hs_ * 0.5),
                               fill=rgb(a1, 120))
    cv.alpha_composite(blur_glow(fl, 30))
    h = hero.resize((hs_, hs_), Image.LANCZOS)
    cv.alpha_composite(h, (int(hcx - hs_ / 2), int(hcy - hs_ / 2)))
    sp = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    spx, spy = hcx + hs_ * 0.26, hcy - hs_ * 0.3
    ImageDraw.Draw(sp).polygon([(spx, spy - 34), (spx + 6, spy - 6), (spx + 34, spy), (spx + 6, spy + 6), (spx, spy + 34),
                                (spx - 6, spy + 6), (spx - 34, spy), (spx - 6, spy - 6)], fill=(255, 255, 255, 220))
    cv.alpha_composite(blur_glow(sp, 2))
    cv.alpha_composite(sp)

    draw_ui(cv, svc, ui_top, story)
    bottom_bar(cv, svc, bar_y0, bar_y1)
    cv.alpha_composite(grain(Wd, H, seed=seed))
    return cv.convert("RGB")


# ---------------------------------------------------------------- reel
def pcm(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def write_wav(path, a):
    a = np.clip(a, -1, 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((a * 32767).astype(np.int16).tobytes())


def bed(secs, seed=1, bpm=92):
    n = int(secs * SR)
    a = np.zeros(n, np.float32)
    t = np.arange(n) / SR
    roots = [55.0, 46.25, 61.74, 41.2]
    bar = 4 * 60 / bpm
    for i, f0 in enumerate(roots * 8):
        s, e = int(i * bar * SR), int((i + 1) * bar * SR)
        if s >= n:
            break
        e = min(e, n)
        tt = t[s:e] - t[s]
        env = np.minimum(1, tt / 0.6) * np.minimum(1, (bar - tt) / 0.6)
        for m, g in ((1, .5), (1.5, .22), (2, .18), (3, .06)):
            a[s:e] += (g * np.sin(2 * np.pi * f0 * 2 * m * tt) * env).astype(np.float32)
    step = 60 / bpm
    k = np.arange(int(.3 * SR)) / SR
    kick = (np.sin(2 * np.pi * (48 * k + 7 * (1 - np.exp(-k * 30)))) * np.exp(-k * 11)).astype(np.float32)
    rr = np.random.default_rng(seed)
    hh = np.arange(int(.05 * SR)) / SR
    hat = (rr.normal(0, 1, len(hh)) * np.exp(-hh * 90) * .12).astype(np.float32)
    for b in range(int(secs / step) + 1):
        i = int(b * step * SR)
        if b % 2 == 0 and i + len(kick) < n:
            a[i:i + len(kick)] += kick * .9
        j = int((b + .5) * step * SR)
        if j + len(hat) < n:
            a[j:j + len(hat)] += hat
    return a / (np.abs(a).max() + 1e-6) * 0.5


def caption_frames(text, story_w=W):
    """Word-by-word reveal states for a viral caption: '*word*' = yellow hit word. Returns list of RGBA images."""
    words = []
    for wd in text.split():
        hit = wd.startswith("*") or wd.endswith("*") or (words and words[-1][1] and not words[-1][0].endswith("*"))
        words.append((wd, hit))
    toks, on = [], False
    for wd in text.split():
        st = wd.startswith("*")
        en = wd.endswith("*") or wd.rstrip(".,!?").endswith("*")
        if st:
            on = True
        toks.append((wd.replace("*", ""), on))
        if en:
            on = False
    f = font("black", 86)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    space = probe.textlength(" ", font=f)
    lines, cur, cw = [], [], 0
    for wd, hit in toks:
        ww = probe.textlength(wd, font=f)
        if cur and cw + space + ww > story_w - 150:
            lines.append(cur)
            cur, cw = [], 0
        cur.append((wd, hit, ww))
        cw += (space if len(cur) > 1 else 0) + ww
    if cur:
        lines.append(cur)
    lh = 100
    Hc = lh * len(lines) + 60
    frames = []
    total = len(toks)
    for shown in range(1, total + 1):
        im = Image.new("RGBA", (story_w, Hc), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        idx = 0
        for li, ln in enumerate(lines):
            lw = sum(w for _, _, w in ln) + space * (len(ln) - 1)
            x = (story_w - lw) / 2
            for wd, hit, ww in ln:
                if idx < shown:
                    d.text((x, 30 + li * lh), wd, font=f, fill=YELLOW if hit else (255, 255, 255, 255),
                           stroke_width=9, stroke_fill=(0, 0, 0, 255))
                idx += 1
                x += ww + space
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sh.paste((0, 0, 0, 150), (0, 0), im.split()[3])
        out = Image.new("RGBA", im.size, (0, 0, 0, 0))
        out.alpha_composite(blur_glow(sh, 12), (0, 0))
        out.alpha_composite(im)
        frames.append(out)
    return frames


def run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def scene_backdrop(svc, out):
    a1, a2 = svc["accent"]
    im = Image.new("RGBA", (W, 1920), rgb(svc.get("base", "#050b1f")))
    im.alpha_composite(radial(W, 1920, a1, W * .3, 700, 520, 120))
    im.alpha_composite(radial(W, 1920, a2, W * .8, 1300, 460, 90))
    im.convert("RGB").save(out, "JPEG", quality=92)
    return out


def reel(svc, look, workdir, endcard_path, out_path, seed):
    import narrator
    os.makedirs(workdir, exist_ok=True)
    scenes = svc["scenes"]
    # 1) stills
    stills = []
    for i, sc in enumerate(scenes):
        p, src = generate(f"{sc['shot']}, {look}", seed + i * 101, 1080, 1920, os.path.join(workdir, f"scene{i + 1}.jpg"))
        stills.append(p or scene_backdrop(svc, os.path.join(workdir, f"scene{i + 1}.jpg")))
        print(f"[service] {svc['id']} scene {i + 1}: {src}")
    # 2) narrator (own voice per service)
    lines = [sc["vo"] for sc in scenes] + ["Scan the code to sign up."]
    vodir = os.path.join(workdir, "vo")
    os.environ["IRUN_NARRATOR_BLEND"] = svc.get("voice", "am_onyx:0.8,am_michael:0.2")
    os.environ["IRUN_NARRATOR"] = "kokoro"
    have_vo = True
    try:
        narrator.main(vodir, lines)
    except Exception as e:
        print(f"[service] narrator failed ({e}); reel goes out with music only")
        have_vo = False
    vos = [pcm(os.path.join(vodir, f"vo{i + 1}.wav")) if have_vo else np.zeros(int(2.4 * SR), np.float32)
           for i in range(len(lines))]
    durs = [max(2.9, len(v) / SR + 0.55) for v in vos[:-1]] + [max(4.2, len(vos[-1]) / SR + 1.6)]
    # 3) video segments
    lt = logo_tile(88)
    lt_path = os.path.join(workdir, "logo.png")
    lt.save(lt_path)
    segs = []
    for i, (still, sc) in enumerate(zip(stills, scenes)):
        dur = durs[i]
        nf = int(dur * FPS)
        frames = caption_frames(sc["cap"])
        caps = []
        for j, fr in enumerate(frames):
            cp = os.path.join(workdir, f"cap{i}_{j}.png")
            fr.save(cp)
            caps.append(cp)
        reveal = min(1.1, dur * 0.45)
        zin = i % 2 == 0
        z = "min(1+0.0011*on,1.14)" if zin else "max(1.14-0.0011*on,1)"
        px = "iw/2-(iw/zoom/2)" if i % 3 else "(iw-iw/zoom)*on/%d" % nf
        flt = [f"[0:v]crop=iw*0.9:ih*0.9:iw*0.05:0,scale=1296:2304,zoompan=z='{z}':x='{px}':y='ih/2-(ih/zoom/2)':d={nf}:s=1080x1920:fps={FPS},"
               f"eq=contrast=1.05:saturation=1.08,vignette=PI/5[bg]"]
        last = "bg"
        for j, cp in enumerate(caps):
            t0 = 0.15 + reveal * j / max(1, len(caps))
            t1 = 0.15 + reveal * (j + 1) / max(1, len(caps)) if j < len(caps) - 1 else dur + 1
            flt.append(f"[{last}][{j + 2}:v]overlay=(W-w)/2:H*0.60:enable='between(t,{t0:.3f},{t1:.3f})'[c{j}]")
            last = f"c{j}"
        flt.append(f"[{last}][1:v]overlay=46:150[v]")
        seg = os.path.join(workdir, f"seg{i}.mp4")
        cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.3f}", "-i", still, "-i", lt_path]
        for cp in caps:
            cmd += ["-i", cp]
        cmd += ["-filter_complex", ";".join(flt), "-map", "[v]", "-t", f"{dur:.3f}", "-r", str(FPS),
                "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", seg]
        run(cmd)
        segs.append(seg)
    # end card: the story ad, slow push-in with a quick accent flash
    dur = durs[-1]
    nf = int(dur * FPS)
    seg = os.path.join(workdir, "seg_end.mp4")
    flash = svc["accent"][0].lstrip("#")
    run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.3f}", "-i", endcard_path,
         "-f", "lavfi", "-t", f"{dur:.3f}", "-i", f"color=c=0x{flash}:s=1080x1920:r={FPS}",
         "-filter_complex", f"[0:v]scale=1188:2112,zoompan=z='min(1+0.0006*on,1.05)':x='iw/2-(iw/zoom/2)':"
                            f"y='ih/2-(ih/zoom/2)':d={nf}:s=1080x1920:fps={FPS}[e];"
                            f"[1:v]format=rgba,fade=t=out:st=0:d=0.25:alpha=1[f];[e][f]overlay[v]",
         "-map", "[v]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", seg])
    segs.append(seg)
    lst = os.path.join(workdir, "list.txt")
    with open(lst, "w") as f:
        f.write("".join(f"file '{s}'\n" for s in segs))
    silent = os.path.join(workdir, "silent.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent])
    # 4) audio: narrator on each scene + ducked beat bed
    total = sum(durs)
    voice = np.zeros(int((total + 1) * SR), np.float32)
    t = 0.0
    for v, dd in zip(vos, durs):
        s = int((t + 0.22) * SR)
        voice[s:s + len(v)] += v[: max(0, len(voice) - s)]
        t += dd
    music = bed(total + 1, seed=seed)
    env = np.convolve(np.abs(voice), np.ones(int(.25 * SR)) / int(.25 * SR), mode="same")
    duck = 1 - 0.7 * np.clip(env / (env.max() + 1e-6) * 4, 0, 1)
    fade = np.minimum(1, np.minimum(np.arange(len(music)) / (0.4 * SR), (len(music) - np.arange(len(music))) / (1.2 * SR)))
    mixa = voice * 0.95 + music * duck * 0.22 * fade
    wav = os.path.join(workdir, "mix.wav")
    write_wav(wav, mixa / max(1.0, np.abs(mixa).max() / 0.95))
    run(["ffmpeg", "-y", "-v", "error", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=9", "-shortest", "-movflags", "+faststart",
         out_path])
    return out_path, total


# ---------------------------------------------------------------- driver
def build(svc, cfg, statics_only=False, seed=4200):
    sid = svc["id"]
    od = os.path.join(OUT, sid)
    wd = os.path.join(ROOT, "out", "services", sid)
    os.makedirs(od, exist_ok=True)
    os.makedirs(wd, exist_ok=True)
    s = seed + sum(map(ord, sid))
    hero, src = hero_layer(svc, cfg["look3d"], 900, wd, s)
    hero.save(os.path.join(od, "hero.png"))
    for kind in SIZES:
        static_ad(svc, kind, hero, seed=s).save(os.path.join(od, f"{kind}.png"), optimize=True)
    print(f"[service] {sid}: statics done (hero: {src})")
    info = {"id": sid, "name": svc["name"], "price": svc["price"], "link": svc["link"], "hero": src,
            "caption": svc["caption"] + "\n\n" + " ".join(svc["tags"])}
    if not statics_only:
        try:
            p, secs = reel(svc, cfg["scene_look"], wd, os.path.join(od, "story.png"), os.path.join(od, "reel.mp4"), s)
            info["reel_seconds"] = round(secs, 1)
            print(f"[service] {sid}: reel {secs:.1f}s")
        except subprocess.CalledProcessError as e:
            print(f"[service] {sid}: reel failed: {e.stderr.decode()[-600:] if e.stderr else e}")
        except Exception as e:
            print(f"[service] {sid}: reel failed: {e}")
    with open(os.path.join(od, "info.json"), "w") as f:
        json.dump(info, f, indent=1)
    return info


def index(infos):
    cards = []
    for i in infos:
        vid = f'<video src="{i["id"]}/reel.mp4" controls playsinline preload="none" poster="{i["id"]}/story.png"></video>' \
            if os.path.exists(os.path.join(OUT, i["id"], "reel.mp4")) else ""
        cards.append(f'<section><h2>{html.escape(i["name"])} <small>{html.escape(i["price"])}</small></h2>'
                     f'<div class="row"><img src="{i["id"]}/feed.png" alt="{html.escape(i["name"])} ad, feed">'
                     f'<img src="{i["id"]}/story.png" alt="{html.escape(i["name"])} ad, story">{vid}</div>'
                     f'<pre>{html.escape(i["caption"])}</pre></section>')
    doc = ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
           "<meta name=robots content=noindex><title>HSW365 service ads | iRun</title><style>body{background:#07080c;color:#eee;"
           "font:15px/1.5 Inter,system-ui,sans-serif;margin:0;padding:24px}h1{font-size:22px}section{margin:0 0 40px}"
           "h2{font-size:18px}small{color:#9aa;font-weight:500}.row{display:flex;gap:14px;overflow-x:auto}"
           ".row img,.row video{height:420px;border-radius:14px;background:#000}pre{white-space:pre-wrap;color:#bbb;"
           "max-width:720px}</style><h1>HSW365 service ads, built in iRun</h1>" + "".join(cards) + "</html>")
    with open(os.path.join(OUT, "index.html"), "w") as f:
        f.write(doc)


def main():
    global OFFLINE
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--statics-only", action="store_true")
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    OFFLINE = a.offline
    cfg = json.load(open(CONFIG))
    todo = [s for s in cfg["services"] if not a.ids or s["id"] in a.ids]
    infos = []
    for svc in todo:
        infos.append(build(svc, cfg, a.statics_only))
    if not a.ids:
        index(infos)
    else:  # keep the index complete when one service is rebuilt
        allinfo = []
        for s in cfg["services"]:
            p = os.path.join(OUT, s["id"], "info.json")
            if os.path.exists(p):
                allinfo.append(json.load(open(p)))
        index(allinfo)


if __name__ == "__main__":
    __import__("budget").preflight("service_batch")  # iRun credit check: no surprise limits before a big job
    main()
