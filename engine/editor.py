"""iRun Edit Studio engine: a Premiere-style timeline renderer built on ffmpeg (free, open source).

  python engine/editor.py spec.json out_dir        # render every export in the spec, print a JSON report
  python engine/editor.py --master in.mp4 out.mp4  # mastering pass only (loudness + polish), used by the studios

A spec (edit decision list) looks like:
  {"title": "Ep 1", "exports": ["9:16", "16:9"], "fps": 30,
   "look": "blockbuster", "look_strength": 0.8, "grain": 0.35, "vignette": 0.4, "sharpen": 0.3,
   "halation": 0.25, "letterbox": false, "logo": true, "fade_ends": true, "loudness": -14,
   "clips":  [{"src": "...mp4|.jpg", "in": 0, "out": 6, "speed": 1, "stabilize": false, "fit": "cover|contain|blur",
               "motion": "none|push|pull|pan-left|pan-right", "volume": 1, "exposure": 0, "contrast": 0,
               "saturation": 0, "temp": 0, "transition": {"type": "dissolve", "dur": 0.6}}],
   "titles": [{"text": "FIGHT IT BACK", "start": 1.2, "dur": 2, "style": "trailer|lower|caption|end|subtitle",
               "sub": "optional second line", "accent": "#ff4757"}],
   "audio":  [{"src": "...mp3|.wav|.m4a", "kind": "music|vo|sfx", "start": 0, "in": 0, "dur": null,
               "volume": 0.8, "fade_in": 0.5, "fade_out": 2, "duck": true}]}

Motion graphics (engine/motion.py): a clip with "src": "motion:ring|counter|growth|calendar|hub|fromto|statement|
reveal|cta|bars" plus "graphic": {...values} is an animated full-frame graphic; a normal clip with a "graphic" block gets
that graphic floated over a dimmed copy of the footage (a reveal over a photo puts the photo on the floating screen).
The title style "kinetic" pops the text word by word and slams "sub" in as the punch line.

Everything runs offline once the sources are downloaded. Public CI logs: never print titles, text or URLs.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import motion  # noqa: E402  iRun Motion Graphics (stat cards, charts, kinetic captions)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
FONTS = os.path.join(ROOT, "assets", "fonts")
LOGO = os.path.join(ROOT, "assets", "brand", "hsw365media-logo.jpg")

FRAMES = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350),
          "2.39:1": (1920, 1080)}
LOOKS = ["none", "natural", "blockbuster", "noir", "bleach", "golden", "thriller", "vintage", "neon", "street"]
TRANSITIONS = {  # friendly name -> ffmpeg xfade transition (None = straight cut)
    "cut": None, "dissolve": "fade", "fadeblack": "fadeblack", "fadewhite": "fadewhite", "flash": "fadewhite",
    "wipeleft": "wipeleft", "wiperight": "wiperight", "wipeup": "wipeup", "wipedown": "wipedown",
    "slideleft": "slideleft", "slideright": "slideright", "slideup": "slideup", "slidedown": "slidedown",
    "whip": "smoothleft", "whipright": "smoothright", "push": "smoothup", "circleopen": "circleopen",
    "circleclose": "circleclose", "zoom": "zoomin", "blur": "hblur", "pixelize": "pixelize", "radial": "radial",
    "dreamy": "distance",
}
TITLE_STYLES = ["trailer", "lower", "caption", "end", "subtitle", "kinetic"]
MOTIONS = ["none", "push", "pull", "pan-left", "pan-right"]
FITS = ["cover", "contain", "blur"]
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
QUIET = os.environ.get("IRUN_QUIET", "1") == "1"
FPS_OK = (24, 25, 30, 60)


# ---------------------------------------------------------------- helpers

def log(*a):
    print("[editor]", *a, flush=True)


def sh(cmd, quiet=True):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        tail = (r.stderr or "")[-1500:]
        raise RuntimeError("ffmpeg failed: " + (tail if not QUIET else tail.splitlines()[-1] if tail else "?"))
    return r


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                        "-of", "json", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        j = json.loads(r.stdout or "{}")
    except ValueError:
        j = {}
    streams = j.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = any(s.get("codec_type") == "audio" for s in streams)
    try:
        d = float((j.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        d = 0.0
    return {"dur": d, "audio": a, "video": v is not None,
            "w": (v or {}).get("width") or 0, "h": (v or {}).get("height") or 0}


def num(v, lo, hi, default):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if math.isnan(x) or math.isinf(x):
        return default
    return max(lo, min(hi, x))


def pick(v, allowed, default):
    return v if v in allowed else default


def hexcolor(v, default="#ff4757"):
    s = str(v or "")
    return s if len(s) == 7 and s[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in s[1:]) else default


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def text(v, n):
    return " ".join(str(v or "").replace("\x00", " ").split())[:n]


# ---------------------------------------------------------------- spec

def sanitize(spec):
    """Clamp every value to a safe range. Unknown keys are dropped. Raises ValueError for an empty timeline."""
    s = spec if isinstance(spec, dict) else {}
    ex = [e for e in (s.get("exports") or ["9:16"]) if e in FRAMES]
    out = {
        "title": text(s.get("title"), 80) or "iRun edit",
        "exports": list(dict.fromkeys(ex))[:5] or ["9:16"],
        "fps": int(s.get("fps")) if s.get("fps") in FPS_OK else 30,
        "look": pick(s.get("look"), LOOKS, "blockbuster"),
        "look_strength": num(s.get("look_strength"), 0, 1, 0.8),
        "grain": num(s.get("grain"), 0, 1, 0.3),
        "vignette": num(s.get("vignette"), 0, 1, 0.35),
        "sharpen": num(s.get("sharpen"), 0, 1, 0.3),
        "halation": num(s.get("halation"), 0, 1, 0.2),
        "letterbox": bool(s.get("letterbox")),
        "logo": s.get("logo") is not False,
        "fade_ends": s.get("fade_ends") is not False,
        "loudness": num(s.get("loudness"), -24, -9, -14),
        "clips": [], "titles": [], "audio": [],
    }
    for c in (s.get("clips") or [])[:60]:
        if not isinstance(c, dict) or not c.get("src"):
            continue
        src = str(c["src"])[:600]
        gtp = src[7:] if src.startswith("motion:") else (c.get("graphic") or {}).get("template") \
            if isinstance(c.get("graphic"), dict) else None
        graphic = motion.sanitize_graphic(c.get("graphic"), gtp) if gtp else None
        if src.startswith("motion:") and not graphic:
            continue
        tr = c.get("transition") if isinstance(c.get("transition"), dict) else {}
        cin = num(c.get("in"), 0, 36000, 0)
        cout = c.get("out")
        cout = None if cout in (None, "") else num(cout, cin + 0.2, 36000, None)
        out["clips"].append({
            "src": src, "in": cin, "out": cout, "dur": num(c.get("dur"), 0.5, 60, 4),
            "speed": num(c.get("speed"), 0.25, 4, 1), "stabilize": bool(c.get("stabilize")),
            "fit": pick(c.get("fit"), FITS, "cover"), "motion": pick(c.get("motion"), MOTIONS, "none"),
            "volume": num(c.get("volume"), 0, 2, 1), "exposure": num(c.get("exposure"), -1, 1, 0),
            "contrast": num(c.get("contrast"), -1, 1, 0), "saturation": num(c.get("saturation"), -1, 1, 0),
            "temp": num(c.get("temp"), -1, 1, 0), "reverse": bool(c.get("reverse")),
            "transition": {"type": pick(tr.get("type"), list(TRANSITIONS), "cut"),
                           "dur": num(tr.get("dur"), 0.1, 2.0, 0.6)},
            "graphic": graphic, "dim": num(c.get("dim"), 0, 1, 0.55),
        })
    if not out["clips"]:
        raise ValueError("Add at least one clip to the timeline.")
    for t in (s.get("titles") or [])[:30]:
        if not isinstance(t, dict) or not text(t.get("text"), 140):
            continue
        out["titles"].append({"text": text(t.get("text"), 140), "sub": text(t.get("sub"), 140),
                              "start": num(t.get("start"), 0, 36000, 0), "dur": num(t.get("dur"), 0.3, 30, 2.5),
                              "style": pick(t.get("style"), TITLE_STYLES, "trailer"),
                              "accent": hexcolor(t.get("accent"))})
    for a in (s.get("audio") or [])[:8]:
        if not isinstance(a, dict) or not a.get("src"):
            continue
        d = a.get("dur")
        out["audio"].append({"src": str(a["src"])[:600], "kind": pick(a.get("kind"), ["music", "vo", "sfx"], "music"),
                             "start": num(a.get("start"), 0, 36000, 0), "in": num(a.get("in"), 0, 36000, 0),
                             "dur": None if d in (None, "") else num(d, 0.2, 36000, None),
                             "volume": num(a.get("volume"), 0, 2, 0.8 if a.get("kind") == "music" else 1),
                             "fade_in": num(a.get("fade_in"), 0, 10, 0.4), "fade_out": num(a.get("fade_out"), 0, 15, 1.5),
                             "duck": a.get("duck") is not False})
    return out


# ---------------------------------------------------------------- looks (real 3D LUTs, generated)

def _look_fn(name):
    import numpy as np

    def luma(c):
        return c[..., 0] * 0.2126 + c[..., 1] * 0.7152 + c[..., 2] * 0.0722

    def sat(c, k):
        y = luma(c)[..., None]
        return y + (c - y) * k

    def scurve(c, k, pivot=0.45):
        # smooth filmic contrast around a pivot, with soft toe and shoulder
        x = np.clip(c, 0, 1)
        lo = pivot * (x / pivot) ** k
        hi = 1 - (1 - pivot) * ((1 - x) / (1 - pivot)) ** k
        return np.where(x < pivot, lo, hi)

    def shoulder(c, amt=0.15):  # highlight roll-off so whites never clip harshly
        return c - amt * np.clip(c - 0.75, 0, None) ** 2 / 0.25

    def split(c, shadow, high, amt_s, amt_h):
        y = luma(c)[..., None]
        ws = np.clip(1 - y * 1.8, 0, 1) * amt_s
        wh = np.clip((y - 0.45) * 1.8, 0, 1) * amt_h
        return c + ws * (np.array(shadow) - 0.5) + wh * (np.array(high) - 0.5)

    def fade(c, lift, crush=1.0):
        return lift + c * (crush - lift)

    def bw(c, tint=(0, 0, 0)):
        y = luma(c)[..., None]
        return np.repeat(y, 3, axis=-1) + np.array(tint)

    looks = {
        "none": lambda c: c,
        "natural": lambda c: shoulder(sat(scurve(c, 1.08), 1.06)),
        "blockbuster": lambda c: shoulder(fade(sat(split(scurve(c, 1.18), (0.30, 0.58, 0.66), (0.78, 0.55, 0.36),
                                                         0.42, 0.34), 1.08), 0.018)),
        "noir": lambda c: fade(scurve(bw(c, (-0.006, 0, 0.012)), 1.42), 0.03, 0.97),
        "bleach": lambda c: shoulder(sat(scurve(c, 1.36), 0.48), 0.1),
        "golden": lambda c: shoulder(fade(sat(split(scurve(c, 1.06), (0.47, 0.42, 0.52), (0.82, 0.62, 0.34),
                                                    0.2, 0.42), 1.1), 0.025)),
        "thriller": lambda c: fade(sat(split(scurve(c, 1.25), (0.34, 0.56, 0.58), (0.52, 0.6, 0.55), 0.5, 0.25),
                                       0.72), 0.0, 0.96),
        "vintage": lambda c: fade(sat(split(scurve(c, 0.94), (0.42, 0.5, 0.56), (0.74, 0.6, 0.42), 0.25, 0.3),
                                      0.78), 0.07, 0.94),
        "neon": lambda c: shoulder(sat(split(scurve(c, 1.22), (0.38, 0.36, 0.78), (0.86, 0.4, 0.7), 0.5, 0.3), 1.22)),
        "street": lambda c: shoulder(fade(sat(split(scurve(c, 1.2), (0.42, 0.5, 0.62), (0.68, 0.58, 0.46),
                                                    0.3, 0.2), 0.86), 0.02)),
    }
    return looks.get(name, looks["none"])


def write_lut(name, strength, path, size=33):
    import numpy as np
    r = np.linspace(0, 1, size)
    # .cube order: red fastest, then green, then blue
    b, g, rr = np.meshgrid(r, r, r, indexing="ij")
    ident = np.stack([rr, g, b], axis=-1)
    graded = np.clip(_look_fn(name)(ident.copy()), 0, 1)
    out = ident + (graded - ident) * float(strength)
    with open(path, "w") as f:
        f.write(f'TITLE "iRun {name}"\nLUT_3D_SIZE {size}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n')
        for row in out.reshape(-1, 3):
            f.write(f"{row[0]:.6f} {row[1]:.6f} {row[2]:.6f}\n")
    return path


# ---------------------------------------------------------------- titles (rendered as RGBA plates)

def _font(name, size):
    from PIL import ImageFont
    return ImageFont.truetype(os.path.join(FONTS, name), size)


def _wrap(draw, words, font, maxw):
    lines, cur = [], ""
    for w in words.split():
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _fit_font(draw, txt, name, size, maxw, max_lines, min_size=40):
    while size > min_size:
        f = _font(name, size)
        lines = _wrap(draw, txt, f, maxw)
        if len(lines) <= max_lines and all(draw.textlength(ln, font=f) <= maxw for ln in lines):
            return f, lines
        size = int(size * 0.92)
    f = _font(name, min_size)
    return f, _wrap(draw, txt, f, maxw)


def title_plate(t, W, H, path):
    from PIL import Image, ImageDraw, ImageFilter
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    acc = rgb(t["accent"])
    s = W / 1080.0 if W < H else H / 1080.0
    style = t["style"]
    if style == "trailer":  # giant condensed caps, outlined with an accent glow: the movie-trailer slam
        txt = t["text"].upper()
        f, lines = _fit_font(d, txt, "BarlowCondensed-ExtraBold.ttf", int(260 * s), int(W * 0.86), 3)
        lh = int(f.size * 0.92)
        total = lh * len(lines)
        y0 = (H - total) // 2 - (int(40 * s) if t["sub"] else 0)
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        for i, ln in enumerate(lines):
            x = (W - d.textlength(ln, font=f)) / 2
            gd.text((x, y0 + i * lh), ln, font=f, fill=acc + (255,))
        glow = glow.filter(ImageFilter.GaussianBlur(int(28 * s)))
        img = Image.alpha_composite(img, glow)
        d = ImageDraw.Draw(img)
        for i, ln in enumerate(lines):
            x = (W - d.textlength(ln, font=f)) / 2
            d.text((x, y0 + i * lh), ln, font=f, fill=(250, 250, 252, 255),
                   stroke_width=max(2, int(5 * s)), stroke_fill=acc + (255,))
        if t["sub"]:
            sf = _font("SpaceMono-Bold.ttf", int(34 * s))
            sub = t["sub"].upper()
            x = (W - d.textlength(sub, font=sf)) / 2
            d.text((x, y0 + total + int(30 * s)), sub, font=sf, fill=(235, 235, 240, 235))
    elif style == "lower":  # broadcast lower third: accent bar, name, role
        pad = int(60 * s)
        nf = _font("BarlowCondensed-ExtraBold.ttf", int(74 * s))
        rf = _font("Inter-SemiBold.otf", int(32 * s))
        name, role = t["text"].upper(), t["sub"]
        w = max(d.textlength(name, font=nf), d.textlength(role, font=rf) if role else 0) + pad
        y = int(H * (0.72 if H > W else 0.70))
        bh = int((150 if role else 104) * s)
        d.rectangle([pad, y, pad + int(10 * s), y + bh], fill=acc + (255,))
        panel = Image.new("RGBA", (int(w + 40 * s), bh), (8, 8, 12, 200))
        img.alpha_composite(panel, (pad + int(10 * s), y))
        d = ImageDraw.Draw(img)
        d.text((pad + int(36 * s), y + int(14 * s)), name, font=nf, fill=(255, 255, 255, 255))
        if role:
            d.text((pad + int(38 * s), y + int(96 * s)), role, font=rf, fill=acc + (255,))
    elif style == "caption":  # bold white-box hook caption (social style)
        f, lines = _fit_font(d, t["text"], "Inter-ExtraBold.otf", int(64 * s), int(W * 0.8), 3)
        lh = int(f.size * 1.32)
        y = int(H * 0.16) if H > W else int(H * 0.12)
        for i, ln in enumerate(lines):
            tw = d.textlength(ln, font=f)
            x = (W - tw) / 2
            px, py = int(22 * s), int(10 * s)
            d.rounded_rectangle([x - px, y + i * lh - py, x + tw + px, y + i * lh + f.size + py * 2],
                                radius=int(14 * s), fill=(255, 255, 255, 250))
            d.text((x, y + i * lh), ln, font=f, fill=(10, 10, 14, 255))
    elif style == "subtitle":  # film subtitles, lower centre
        f, lines = _fit_font(d, t["text"], "Inter-Bold.otf", int(46 * s), int(W * 0.86), 2, 28)
        lh = int(f.size * 1.25)
        y = int(H * (0.80 if H > W else 0.84)) - lh * (len(lines) - 1)
        for i, ln in enumerate(lines):
            x = (W - d.textlength(ln, font=f)) / 2
            d.text((x, y + i * lh), ln, font=f, fill=(255, 255, 255, 255), stroke_width=max(2, int(4 * s)),
                   stroke_fill=(0, 0, 0, 220))
    else:  # end card: dark plate, big title, CTA line
        img = Image.new("RGBA", (W, H), (6, 6, 10, 235))
        d = ImageDraw.Draw(img)
        f, lines = _fit_font(d, t["text"].upper(), "BarlowCondensed-ExtraBold.ttf", int(190 * s), int(W * 0.84), 3)
        lh = int(f.size * 0.95)
        y0 = int(H * 0.38) - lh * len(lines) // 2
        for i, ln in enumerate(lines):
            d.text(((W - d.textlength(ln, font=f)) / 2, y0 + i * lh), ln, font=f, fill=(255, 255, 255, 255))
        d.rectangle([W // 2 - int(70 * s), y0 + lh * len(lines) + int(44 * s), W // 2 + int(70 * s),
                     y0 + lh * len(lines) + int(52 * s)], fill=acc + (255,))
        if t["sub"]:
            sf = _font("Inter-Bold.otf", int(40 * s))
            for i, ln in enumerate(_wrap(d, t["sub"], sf, int(W * 0.8))[:3]):
                d.text(((W - d.textlength(ln, font=sf)) / 2, y0 + lh * len(lines) + int(84 * s) + i * int(54 * s)),
                       ln, font=sf, fill=(225, 225, 232, 255))
    img.save(path)
    return path


def logo_plate(W, H, path):
    """HSW365 Media logo: cream shield on black, keyed to its shape and set small in the corner."""
    from PIL import Image, ImageOps
    src = Image.open(LOGO).convert("RGB")
    g = ImageOps.grayscale(src)
    alpha = g.point(lambda v: 0 if v < 40 else min(255, (v - 40) * 3))
    lg = Image.new("RGBA", src.size, (246, 238, 220, 255))
    lg.putalpha(alpha)
    bbox = alpha.getbbox()
    if bbox:
        lg = lg.crop(bbox)
    size = int(min(W, H) * 0.11)
    lg.thumbnail((size, size))
    a = lg.split()[3].point(lambda v: int(v * 0.82))
    lg.putalpha(a)
    lg.save(path)
    return path


# ---------------------------------------------------------------- stage A: conform every clip

def _atempo(speed):
    parts, s = [], speed
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    parts.append(f"atempo={s:.4f}")
    return ",".join(parts)


def is_motion(src):
    return str(src).startswith("motion:")


def conform(c, src, out, W, H, fps, work, i):
    g = c.get("graphic")
    tag = f"{W}x{H}"
    if g and (src is None or (g["template"] == "reveal" and str(src).lower().endswith(IMAGE_EXT))):
        # full-frame animated graphic (a reveal over a photo puts the photo on its floating screen)
        gen = os.path.join(work, f"mg{i}-{tag}.mp4")
        motion.render_graphic(g, W, H, fps, c["dur"], gen, screen_path=src)
        c = dict(c, **{"in": 0, "out": None, "speed": 1, "reverse": False, "stabilize": False, "fit": "cover",
                       "graphic": None})
        src = gen
        g = None
    info = probe(src)
    is_img = src.lower().endswith(IMAGE_EXT) or (not info["video"])
    if is_img:
        length = c["dur"]
        cin, span = 0.0, length
    else:
        cin = min(c["in"], max(0.0, info["dur"] - 0.2))
        cout = c["out"] if c["out"] is not None else info["dur"]
        cout = min(cout, info["dur"]) if info["dur"] else cout
        span = max(0.2, cout - cin)
        length = span / c["speed"]
    vf = []
    # stabilization first, on the source pixels
    if c["stabilize"] and not is_img:
        trf = os.path.join(work, f"stab{i}.trf")
        try:
            if not os.path.exists(trf):  # motion analysis is per source clip, shared by every export
                sh(["ffmpeg", "-y", "-v", "error", "-ss", f"{cin:.3f}", "-t", f"{span:.3f}", "-i", src,
                    "-vf", f"vidstabdetect=shakiness=6:accuracy=15:result={trf}", "-f", "null", "-"])
            vf.append(f"vidstabtransform=input={trf}:smoothing=18:zoom=3:optzoom=0:interpol=bicubic,unsharp=5:5:0.6")
        except RuntimeError:
            vf.append("deshake=rx=32:ry=32")
    if c["reverse"] and not is_img:
        vf.append("reverse")
    if c["speed"] != 1 and not is_img:
        vf.append(f"setpts=PTS/{c['speed']:.4f}")
    # framing
    over = 1.0 if c["motion"] == "none" else 1.12
    cw, ch = int(W * over) // 2 * 2, int(H * over) // 2 * 2
    if c["fit"] == "cover" or c["fit"] not in FITS:
        frame = f"scale={cw}:{ch}:force_original_aspect_ratio=increase:flags=lanczos,crop={cw}:{ch}"
    elif c["fit"] == "contain":
        frame = (f"scale={cw}:{ch}:force_original_aspect_ratio=decrease:flags=lanczos,"
                 f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:black")
    else:  # blur fill: the clip floats over a soft, darkened copy of itself (no black bars)
        frame = (f"split[bg][fg];[bg]scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch},"
                 f"gblur=sigma=38,eq=brightness=-0.12:saturation=0.8[bgb];"
                 f"[fg]scale={cw}:{ch}:force_original_aspect_ratio=decrease:flags=lanczos[fgs];"
                 f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2")
    vf.append(frame)
    vf.append(f"fps={fps}")
    if c["motion"] != "none":
        n = max(1, int(round(length * fps)))
        p = f"(on/{n})"
        z = {"push": f"1.0+0.10*{p}", "pull": f"1.10-0.10*{p}"}.get(c["motion"], "1.08")
        x = {"pan-left": f"(iw-iw/zoom)*(1-{p})", "pan-right": f"(iw-iw/zoom)*{p}"}.get(c["motion"],
                                                                                         "(iw-iw/zoom)/2")
        vf.append(f"zoompan=z='{z}':x='{x}':y='(ih-ih/zoom)/2':d=1:s={W}x{H}:fps={fps}")
    # per-clip colour correction (primary), before the global look
    if any(c[k] for k in ("exposure", "contrast", "saturation")):
        vf.append(f"eq=brightness={c['exposure'] * 0.25:.3f}:contrast={1 + c['contrast'] * 0.5:.3f}:"
                  f"saturation={1 + c['saturation']:.3f}")
    if c["temp"]:
        vf.append(f"colortemperature=temperature={int(6500 - c['temp'] * 2500)}:mix=0.6")
    over_in = None
    if g:  # graphic floated over the dimmed footage (the founder-ad cutaway)
        mov = os.path.join(work, f"mgo{i}-{tag}.mov")
        motion.render_graphic(g, W, H, fps, length, mov, alpha=True)
        k = c["dim"]
        vf.append(f"eq=brightness={-0.38 * k:.3f}:contrast={1 - 0.25 * k:.3f}:saturation={1 - 0.5 * k:.3f},gblur=sigma={1 + 9 * k:.2f},"
                  f"drawbox=x=0:y=0:w=iw:h=ih:color=black@{0.45 * k:.2f}:t=fill")
        over_in = mov
    vf.append("setsar=1,format=yuv420p")
    vchain = ",".join(vf)
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if is_img:
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{length:.3f}", "-i", src]
    else:
        cmd += ["-ss", f"{cin:.3f}", "-t", f"{span:.3f}", "-i", src]
    has_a = info["audio"] and not is_img
    if not has_a:
        cmd += ["-f", "lavfi", "-t", f"{length:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    af = []
    if has_a:
        if c["reverse"]:
            af.append("areverse")
        if c["speed"] != 1:
            af.append(_atempo(c["speed"]))
        af.append(f"volume={c['volume']:.3f}")
        af.append("aresample=48000,aformat=channel_layouts=stereo")
        af.append(f"afade=t=in:d=0.02,afade=t=out:st={max(0, length - 0.03):.3f}:d=0.03")
    vout = "[v]"
    if over_in:
        gi = 1 if has_a else 2
        cmd += ["-i", over_in]
        vchain += f"[vb];[vb][{gi}:v]overlay=0:0:eof_action=pass:format=auto,format=yuv420p"
    fc = f"[0:v]{vchain}{vout};" + (f"[0:a]{','.join(af)},apad[a]" if has_a else "[1:a]anull[a]")
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{length:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", out]
    sh(cmd)
    return probe(out)["dur"] or length


# ---------------------------------------------------------------- stage B: the cut (transitions)

def assemble(parts, clips, out, fps):
    """parts: [(path, seconds)]. Joins with each clip's incoming transition. Returns final length."""
    if len(parts) == 1:
        shutil.copy(parts[0][0], out)
        return parts[0][1]
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for p, _ in parts:
        cmd += ["-i", p]
    fc, L = [], parts[0][1]
    v, a = "[0:v]", "[0:a]"
    for i in range(1, len(parts)):
        tr = clips[i]["transition"]
        kind = TRANSITIONS.get(tr["type"])
        d = min(tr["dur"], parts[i][1] * 0.45, L * 0.45)
        if tr["type"] in ("flash", "whip", "whipright"):
            d = min(d, 0.35)
        nv, na = f"[v{i}]", f"[a{i}]"
        if not kind or d < 0.1:
            # concat hands back a 1/1000000 timebase; put it back on 1/1000 so a later xfade can join it
            fc.append(f"{v}{a}[{i}:v][{i}:a]concat=n=2:v=1:a=1[cv{i}]{na};[cv{i}]settb=1/1000{nv}")
            L += parts[i][1]
        else:
            off = max(0.0, L - d)
            fc.append(f"{v}[{i}:v]xfade=transition={kind}:duration={d:.3f}:offset={off:.3f}{nv}")
            fc.append(f"{a}[{i}:a]acrossfade=d={d:.3f}:c1=tri:c2=tri{na}")
            L = L + parts[i][1] - d
        v, a = nv, na
    cmd += ["-filter_complex", ";".join(fc), "-map", v, "-map", a, "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "12", "-pix_fmt", "yuv420p", "-r", str(fps), "-c:a", "pcm_s16le", out]
    sh(cmd)
    return probe(out)["dur"] or L


# ---------------------------------------------------------------- stage C: finish (look, titles, sound)

def finish(spec, cut, length, audio_srcs, aspect, out, work):
    W, H = FRAMES[aspect]
    fps = spec["fps"]
    lut = write_lut(spec["look"], spec["look_strength"], os.path.join(work, f"look-{aspect.replace(':', 'x')}.cube"))
    inputs = ["-i", cut]
    idx = 1
    v = []
    v.append(f"[0:v]lut3d=file='{lut}':interp=tetrahedral")
    vchain = ",".join(v)
    fc = [vchain + "[g0]"]
    cur = "[g0]"
    if spec["halation"] > 0.01:  # film halation: warm bloom around the highlights
        k = spec["halation"]
        fc.append(f"{cur}split[hb][hs];[hs]curves=all='0/0 0.62/0 1/1',gblur=sigma={int(10 + 30 * k)},"
                  f"colorchannelmixer=rr=1:gg=0.55:bb=0.35[hl];[hb][hl]blend=all_mode=screen:all_opacity={0.35 * k:.3f}[g1]")
        cur = "[g1]"
    post = []
    if spec["sharpen"] > 0.01:
        post.append(f"unsharp=5:5:{0.25 + 0.9 * spec['sharpen']:.2f}:5:5:0")
    if spec["grain"] > 0.01:
        post.append(f"noise=c0s={int(3 + 14 * spec['grain'])}:c0f=t+u")
    if spec["vignette"] > 0.01:
        post.append(f"vignette=angle={0.25 + 0.45 * spec['vignette']:.3f}:mode=forward")
    if spec["letterbox"] or aspect == "2.39:1":
        bar = int((H - W / 2.39) / 2) if W > H else int(H * 0.07)
        post.append(f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill")
    if post:
        fc.append(f"{cur}{','.join(post)}[g2]")
        cur = "[g2]"
    # titles
    for n, t in enumerate(spec["titles"]):
        if t["start"] >= length:
            continue
        dur = min(t["dur"], length - t["start"])
        if t["style"] == "kinetic":
            mov = motion.render_kinetic(t["text"], t["sub"], t["accent"], W, H, fps, dur,
                                        os.path.join(work, f"k{n}-{aspect.replace(':', 'x')}.mov"))
            inputs += ["-i", mov]
            lab, nxt = f"[tt{n}]", f"[o{n}]"
            fc.append(f"[{idx}:v]format=rgba,setpts=PTS+{t['start']:.3f}/TB{lab}")
            fc.append(f"{cur}{lab}overlay=x=0:y=0:eof_action=pass:"
                      f"enable='between(t,{t['start']:.3f},{t['start'] + dur:.3f})'{nxt}")
            cur = nxt
            idx += 1
            continue
        png = title_plate(t, W, H, os.path.join(work, f"t{n}-{aspect.replace(':', 'x')}.png"))
        inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", png]
        fi = min(0.35, dur / 3)
        lab = f"[tt{n}]"
        fc.append(f"[{idx}:v]format=rgba,fade=t=in:st=0:d={fi:.2f}:alpha=1,"
                  f"fade=t=out:st={max(0, dur - fi):.2f}:d={fi:.2f}:alpha=1,setpts=PTS+{t['start']:.3f}/TB{lab}")
        rise = "0" if t["style"] in ("end", "subtitle") else f"'max(0,(1-(t-{t['start']:.3f})/0.5))*{int(H * 0.012)}'"
        nxt = f"[o{n}]"
        fc.append(f"{cur}{lab}overlay=x=0:y={rise}:eof_action=pass:"
                  f"enable='between(t,{t['start']:.3f},{t['start'] + dur:.3f})'{nxt}")
        cur = nxt
        idx += 1
    if spec["logo"] and os.path.exists(LOGO):
        lp = logo_plate(W, H, os.path.join(work, f"logo-{aspect.replace(':', 'x')}.png"))
        inputs += ["-i", lp]
        m = int(min(W, H) * 0.035)
        bar = int((H - W / 2.39) / 2) if (spec["letterbox"] or aspect == "2.39:1") and W > H else 0
        fc.append(f"{cur}[{idx}:v]overlay=x=W-w-{m}:y=H-h-{m + bar}[lg]")
        cur = "[lg]"
        idx += 1
    if spec["fade_ends"]:
        fc.append(f"{cur}fade=t=in:st=0:d=0.4,fade=t=out:st={max(0, length - 0.7):.3f}:d=0.7[fv]")
        cur = "[fv]"
    fc.append(f"{cur}format=yuv420p[vout]")
    # sound: clip audio (dialogue bus) + VO + music (ducked under voices) + sfx
    voice, music, sfx = ["[0:a]"], [], []
    for n, (a, path) in enumerate(audio_srcs):
        if a["start"] >= length:
            continue
        inputs += ["-i", path]
        avail = probe(path)["dur"] or 0
        dur = a["dur"] if a["dur"] else max(0.2, avail - a["in"])
        dur = min(dur, length - a["start"], max(0.2, avail - a["in"]) if avail else dur)
        ch = (f"[{idx}:a]atrim=start={a['in']:.3f}:duration={dur:.3f},asetpts=PTS-STARTPTS,"
              f"aresample=48000,aformat=channel_layouts=stereo,volume={a['volume']:.3f}")
        if a["fade_in"] > 0:
            ch += f",afade=t=in:st=0:d={min(a['fade_in'], dur / 2):.2f}"
        if a["fade_out"] > 0:
            fo = min(a["fade_out"], dur / 2)
            ch += f",afade=t=out:st={max(0, dur - fo):.2f}:d={fo:.2f}"
        ms = int(a["start"] * 1000)
        ch += f",adelay={ms}|{ms},apad=whole_dur={length:.3f}"
        lab = f"[au{n}]"
        fc.append(ch + lab)
        (voice if a["kind"] == "vo" else music if a["kind"] == "music" else sfx).append((lab, a))
        idx += 1
    vlabs = [voice[0]] + [x[0] for x in voice[1:]]
    if len(vlabs) > 1:
        fc.append(f"{''.join(vlabs)}amix=inputs={len(vlabs)}:normalize=0:duration=first[vbus]")
    else:
        fc.append("[0:a]anull[vbus]")
    mix = ["[vbus]"]
    if music:
        mlabs = "".join(x[0] for x in music)
        if len(music) > 1:
            fc.append(f"{mlabs}amix=inputs={len(music)}:normalize=0:duration=first[mbus]")
        else:
            fc.append(f"{mlabs}anull[mbus]")
        if any(x[1]["duck"] for x in music):
            fc.append("[vbus]asplit=2[vb1][vkey]")
            mix = ["[vb1]"]
            fc.append("[mbus][vkey]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400:makeup=1[mduck]")
            mix.append("[mduck]")
        else:
            mix.append("[mbus]")
    mix += [x[0] for x in sfx]
    if len(mix) > 1:
        fc.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first,alimiter=limit=0.95[aout]")
    else:
        fc.append(f"{mix[0]}alimiter=limit=0.95[aout]")
    cmd = ["ffmpeg", "-y", "-v", "error"] + inputs + [
        "-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]", "-t", f"{length:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "11", "-pix_fmt", "yuv420p",
        "-r", str(fps), "-c:a", "pcm_s16le", "-ar", "48000", out]
    sh(cmd)
    return out


# ---------------------------------------------------------------- mastering (also used by the studios)

def master(src, out, loudness=-14.0, polish=True, crf=18, maxrate=None):
    """Two-pass EBU R128 loudness to the streaming target (-14 LUFS, -1 dBTP), H.264 high, faststart.
    polish=True also adds a gentle detail sharpen. Colour is left alone (the studios grade their own)."""
    info = probe(src)
    rate = ["-maxrate", maxrate, "-bufsize", str(int(maxrate.rstrip("M")) * 2) + "M"] if maxrate else []
    vf = "unsharp=5:5:0.35:5:5:0,format=yuv420p" if polish else "format=yuv420p"
    if not info["audio"]:
        sh(["ffmpeg", "-y", "-v", "error", "-i", src, "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-profile:v", "high", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out])
        return out
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", src, "-vn", "-af",
                        f"loudnorm=I={loudness}:TP=-1:LRA=11:print_format=json", "-f", "null", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    m = None
    try:
        blob = r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1]
        m = json.loads(blob)
    except (ValueError, json.JSONDecodeError):
        m = None
    if m and m.get("input_i") not in (None, "-inf") and float(m.get("input_i", -99)) > -70:
        af = (f"loudnorm=I={loudness}:TP=-1:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
              f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:"
              f"linear=true,aresample=48000")
    else:
        af = "aresample=48000"
    sh(["ffmpeg", "-y", "-v", "error", "-i", src, "-vf", vf, "-af", af, "-c:v", "libx264", "-preset", "medium",
        "-crf", str(crf), *rate, "-profile:v", "high", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
        "-movflags", "+faststart", out])
    return out


def safe_master(src, loudness=-14.0):
    """Studio hook: master in place when it works; on any failure keep the original file untouched."""
    tmp = src.rsplit(".", 1)[0] + "-mastered.mp4"
    try:
        master(src, tmp, loudness)
        if os.path.getsize(tmp) > 1024 and probe(tmp)["dur"] > 0.2:
            os.replace(tmp, src)
            return True
    except Exception as e:  # noqa: BLE001
        log("master skipped:", str(e)[:160])
    if os.path.exists(tmp):
        os.remove(tmp)
    return False


def poster(src, out, at=None):
    d = probe(src)["dur"] or 1
    t = at if at is not None else min(d * 0.3, 3)
    sh(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", src, "-frames:v", "1", "-q:v", "3", out])
    return out


# ---------------------------------------------------------------- render

def render(spec, fetch, out_dir, work, progress=lambda pct, msg: None):
    """spec: sanitized spec. fetch(src, dest_without_ext) -> local path. Returns [{aspect, path, poster, seconds}]."""
    os.makedirs(out_dir, exist_ok=True)
    progress(3, "Loading your media")
    cache, srcs = {}, []
    for i, c in enumerate(spec["clips"]):
        if is_motion(c["src"]):
            srcs.append(None)
            continue
        if c["src"] not in cache:
            cache[c["src"]] = fetch(c["src"], os.path.join(work, f"src{len(cache)}"))
        srcs.append(cache[c["src"]])
    audio = []
    for a in spec["audio"]:
        if a["src"] not in cache:
            cache[a["src"]] = fetch(a["src"], os.path.join(work, f"src{len(cache)}"))
        audio.append((a, cache[a["src"]]))
    results = []
    n_ex = len(spec["exports"])
    for e, aspect in enumerate(spec["exports"]):
        W, H = FRAMES[aspect]
        base = 8 + 88 * e / n_ex
        span = 88 / n_ex
        tag = aspect.replace(":", "x")
        parts = []
        for i, c in enumerate(spec["clips"]):
            progress(int(base + span * 0.6 * i / len(spec["clips"])),
                     f"Conforming clip {i + 1} of {len(spec['clips'])} ({aspect})")
            p = os.path.join(work, f"c{i}-{tag}.mkv")
            parts.append((p, conform(c, srcs[i], p, W, H, spec["fps"], work, i)))
        progress(int(base + span * 0.62), f"Cutting the timeline ({aspect})")
        cut = os.path.join(work, f"cut-{tag}.mkv")
        length = assemble(parts, spec["clips"], cut, spec["fps"])
        progress(int(base + span * 0.75), f"Grading, titles and sound mix ({aspect})")
        fin = os.path.join(work, f"fin-{tag}.mkv")
        finish(spec, cut, length, audio, aspect, fin, work)
        progress(int(base + span * 0.92), f"Mastering ({aspect})")
        out = os.path.join(out_dir, f"edit-{tag}.mp4")
        master(fin, out, spec["loudness"], polish=False, crf=17, maxrate="14M")
        pp = poster(out, os.path.join(out_dir, f"edit-{tag}.jpg"))
        results.append({"aspect": aspect, "path": out, "poster": pp, "seconds": round(probe(out)["dur"], 2)})
        for p, _ in parts:
            os.remove(p)
    progress(100, "Done")
    return results


def local_fetch(src, dest):
    """CLI fetch: local paths, or http(s) downloads."""
    if os.path.exists(src):
        return src
    import requests
    ext = os.path.splitext(urllib.parse.urlparse(src).path)[1].lower()[:6] or ".bin"
    r = requests.get(src, timeout=600, stream=True)
    r.raise_for_status()
    path = dest + ext
    with open(path, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    return path


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "--master":
        master(sys.argv[2], sys.argv[3])
        print(json.dumps({"ok": True, "seconds": probe(sys.argv[3])["dur"]}))
        return
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    spec = sanitize(json.load(open(sys.argv[1])))
    work = tempfile.mkdtemp(prefix="irun-edit-")
    try:
        res = render(spec, local_fetch, sys.argv[2], work, lambda p, m: log(f"{p:3d}%", m))
        print(json.dumps(res, indent=2))
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
