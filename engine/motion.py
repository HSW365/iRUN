"""iRun Motion Graphics: animated stat cards, charts and kinetic captions, rendered frame by frame (Pillow + ffmpeg, free).

Used by the Edit Studio engine (engine/editor.py):
  * a timeline clip with src "motion:<template>" becomes a full-frame animated graphic on the iRun dark stage;
  * a normal clip (talking head, b-roll, photo) with a "graphic" block gets the graphic floated over a dimmed copy
    of the footage, the way founder ads cut a card over the speaker;
  * the title style "kinetic" renders word-by-word pop captions with a slammed punch line.

  python engine/motion.py <template> out.mp4 [9:16]     # quick preview of one template with its sample values

Templates (all values optional, sanitized in sanitize_graphic):
  ring       big number counting up inside a glowing progress ring       value, start, unit, caption
  counter    money / valuation counter on a dark card                    value, start, prefix, suffix, label, pill
  growth     line chart drawing itself on a light card                   title, start_label, end_label, footer
  calendar   monthly calendar filling up with booked dots                title, subtitle, fill
  hub        center brand node wired to up to 4 app tiles going Active   center, tiles, status
  fromto     before -> after card ("100 Users" -> "640 Users")           title, before, after
  statement  one clean line that fades and settles                       text
  reveal     a word over a floating screenshot with a blue light streak  word (+ the clip's own photo as the screen)
  cta        punch line + pill button with a cursor click (+ QR to a link)  headline, button, url, qr_label
  bars       3-5 bars rising with values (results, comparisons)          title, bars [{label, value}]
"""
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(os.path.abspath(os.path.join(HERE, "..")), "assets", "fonts")
TEMPLATES = ["ring", "counter", "growth", "calendar", "hub", "fromto", "statement", "reveal", "cta", "bars"]

BG_TOP, BG_BOT = (2, 6, 15), (6, 17, 40)
INK = (240, 244, 252)
DIM = (128, 140, 165)


# ---------------------------------------------------------------- sanitizing

def _t(v, n):
    return " ".join(str(v if v is not None else "").replace("\x00", " ").split())[:n]


def _n(v, lo, hi, d):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return d
    if math.isnan(x) or math.isinf(x):
        return d
    return max(lo, min(hi, x))


def _hex(v, d):
    s = str(v or "")
    return s if re.fullmatch(r"#[0-9a-fA-F]{6}", s) else d


def sanitize_graphic(g, template=None):
    """Returns a clean graphic dict, or None when the template is unknown."""
    g = g if isinstance(g, dict) else {}
    tp = template or g.get("template")
    if tp not in TEMPLATES:
        return None
    tiles = [_t(x, 22) for x in (g.get("tiles") or []) if _t(x, 22)][:4]
    bars = []
    for b in (g.get("bars") or [])[:5]:
        if isinstance(b, dict) and _t(b.get("label"), 18):
            bars.append({"label": _t(b.get("label"), 18), "value": _n(b.get("value"), 0, 1e12, 0)})
    return {
        "template": tp,
        "accent": _hex(g.get("accent"), "#2f7bff"),
        "value": _n(g.get("value"), -1e12, 1e12, 999),
        "start": _n(g.get("start"), -1e12, 1e12, 0),
        "decimals": int(_n(g.get("decimals"), 0, 2, 0)),
        "unit": _t(g.get("unit"), 24), "caption": _t(g.get("caption"), 60),
        "prefix": _t(g.get("prefix"), 3), "suffix": _t(g.get("suffix"), 6),
        "label": _t(g.get("label"), 30), "pill": _t(g.get("pill"), 24),
        "title": _t(g.get("title"), 40), "subtitle": _t(g.get("subtitle"), 40),
        "start_label": _t(g.get("start_label"), 14), "end_label": _t(g.get("end_label"), 18),
        "footer": _t(g.get("footer"), 30), "fill": _n(g.get("fill"), 0, 1, 0.85),
        "center": _t(g.get("center"), 18), "tiles": tiles, "status": _t(g.get("status"), 14) or "Active",
        "before": _t(g.get("before"), 24), "after": _t(g.get("after"), 24),
        "text": _t(g.get("text"), 80), "word": _t(g.get("word"), 18),
        "headline": _t(g.get("headline"), 40), "button": _t(g.get("button"), 24), "bars": bars,
        "url": _url(g.get("url")), "qr_label": _t(g.get("qr_label"), 24) or "SCAN TO START",
    }


def _url(v):
    u = str(v or "").strip()[:300]
    return u if re.fullmatch(r"https://[A-Za-z0-9.-]+(/[^\s<>\"']*)?", u) else ""


def qr_image(url, label, size):
    """Scan-to-start QR card (engine/qr.py). Returns None when the QR library is missing."""
    try:
        import qr
        return qr.card(url, size=size, label=label)
    except Exception:  # noqa: BLE001  a missing QR never stops a render
        return None


SAMPLES = {
    "ring": {"value": 999, "start": 0, "unit": "Users", "caption": "The Hardest Part"},
    "counter": {"start": 16324725, "value": 20000000, "prefix": "$", "label": "Valuation", "pill": "HSW365 Media"},
    "growth": {"title": "iRun", "start_label": "10k", "end_label": "120k MRR", "footer": "120 Days"},
    "calendar": {"title": "CallTwin Bookings", "subtitle": "Monthly View", "fill": 0.9},
    "hub": {"center": "HSW365", "tiles": ["iRun", "CallTwin", "QUEENEE", "SECURED365"], "status": "Active"},
    "fromto": {"title": "Repeatable System", "before": "100 Users", "after": "640 Users"},
    "statement": {"text": "Step-by-Step System"},
    "reveal": {"word": "BUILD"},
    "cta": {"headline": "Hit the button below", "button": "Start free"},
    "bars": {"title": "Calls answered", "bars": [{"label": "Mon", "value": 18}, {"label": "Tue", "value": 31},
                                                 {"label": "Wed", "value": 44}, {"label": "Thu", "value": 62}]},
}


# ---------------------------------------------------------------- drawing helpers

def ease_out(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def ease_io(x):
    x = max(0.0, min(1.0, x))
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def ease_back(x, k=1.70158):
    x = max(0.0, min(1.0, x))
    return 1 + (k + 1) * (x - 1) ** 3 + k * (x - 1) ** 2


def seg(t, a, b):
    return 0.0 if t <= a else 1.0 if t >= b else (t - a) / (b - a)


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


_FC = {}


def font(name, size):
    from PIL import ImageFont
    k = (name, int(size))
    if k not in _FC:
        _FC[k] = ImageFont.truetype(os.path.join(FONTS, name), max(8, int(size)))
    return _FC[k]


def fit(draw, txt, name, size, maxw, min_size=18):
    while size > min_size and draw.textlength(txt, font=font(name, size)) > maxw:
        size = int(size * 0.93)
    return font(name, size)


def fmt_num(v, decimals=0):
    s = f"{abs(v):,.{decimals}f}"
    return ("-" if v < 0 else "") + s


def short_num(v):
    a = abs(v)
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if a >= div:
            x = v / div
            return (f"{x:.1f}".rstrip("0").rstrip(".")) + suf
    return fmt_num(v)


class Stage:
    """Shared look: navy gradient, faint blueprint grid, soft accent glow and a slow light streak."""

    def __init__(self, W, H, accent, alpha=False):
        from PIL import Image, ImageDraw, ImageFilter
        self.W, self.H, self.alpha = W, H, alpha
        self.s = min(W, H) / 1080.0
        self.acc = rgb(accent)
        self.cx, self.cy = W // 2, H // 2
        if alpha:
            self.bg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            return
        bg = Image.new("RGBA", (W, H))
        d = ImageDraw.Draw(bg)
        for y in range(H):
            k = y / max(1, H - 1)
            d.line([(0, y), (W, y)], fill=tuple(int(BG_TOP[i] + (BG_BOT[i] - BG_TOP[i]) * k) for i in range(3)) + (255,))
        grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grid)
        step = int(54 * self.s)
        for x in range(0, W, step):
            gd.line([(x, 0), (x, H)], fill=(60, 110, 200, 14))
        for y in range(0, H, step):
            gd.line([(0, y), (W, y)], fill=(60, 110, 200, 14))
        bg = Image.alpha_composite(bg, grid)
        # accent bloom behind the subject
        glow = Image.new("RGBA", (W // 4, H // 4), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([W // 8 - W // 7, H // 8 - W // 7, W // 8 + W // 7, H // 8 + W // 7],
                                     fill=self.acc + (70,))
        glow = glow.filter(ImageFilter.GaussianBlur(W // 18)).resize((W, H))
        self.bg = Image.alpha_composite(bg, glow)
        # light streak (thin bright curve + wide soft halo), drawn once at 2x width so it can drift
        st = Image.new("RGBA", (W // 2, H // 2), (0, 0, 0, 0))
        sd = ImageDraw.Draw(st)
        pts = [(int(W * 0.30 + W * 0.20 * math.sin(i / 40 * math.pi)) // 2, int(H * i / 40) // 2) for i in range(41)]
        sd.line(pts, fill=self.acc + (200,), width=max(2, int(26 * self.s)))
        halo = st.filter(ImageFilter.GaussianBlur(int(60 * self.s)))
        core = st.filter(ImageFilter.GaussianBlur(int(6 * self.s)))
        self.streak = Image.alpha_composite(halo, core).resize((W, H))

    def frame(self, t, streak=0.0):
        from PIL import Image
        img = self.bg.copy()
        if streak > 0 and not self.alpha:
            key = round(streak, 2)
            if getattr(self, "_sk", None) != key:  # scale the streak once per strength, not per frame
                lay = self.streak.copy()
                lay.putalpha(lay.split()[3].point(lambda v: int(v * streak)))
                self._sk, self._sl = key, lay
            sx = int(self.W * 0.04 * math.sin(t * 0.9))
            img.alpha_composite(self._sl, (sx, 0) if sx >= 0 else (0, 0), (0, 0) if sx >= 0 else (-sx, 0))
        return img


def fade_layer(layer, a):
    if a >= 0.999:
        return layer
    al = layer.split()[3].point(lambda v: int(v * max(0.0, a)))
    layer.putalpha(al)
    return layer


def card(W, H, box, radius, fill, border=None, shadow=True, s=1.0):
    """Returns an RGBA layer with a rounded card (plus soft drop shadow)."""
    from PIL import Image, ImageDraw, ImageFilter
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", (W // 2, H // 2), (0, 0, 0, 0))
        x0, y0, x1, y1 = [int(v / 2) for v in box]
        ImageDraw.Draw(sh).rounded_rectangle([x0, y0 + int(14 * s), x1, y1 + int(14 * s)], radius // 2, fill=(0, 0, 0, 150))
        lay = Image.alpha_composite(lay, sh.filter(ImageFilter.GaussianBlur(int(22 * s))).resize((W, H)))
    d = ImageDraw.Draw(lay)
    d.rounded_rectangle(box, radius, fill=fill, outline=border, width=max(1, int(2 * s)) if border else 0)
    return lay


def glow_text(img, xy, txt, f, fill, glow, radius, anchor="mm"):
    from PIL import Image, ImageDraw, ImageFilter
    W, H = img.size
    g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(g).text(xy, txt, font=f, fill=glow, anchor=anchor)
    img = Image.alpha_composite(img, g.filter(ImageFilter.GaussianBlur(radius)))
    ImageDraw.Draw(img).text(xy, txt, font=f, fill=fill, anchor=anchor)
    return img


def pop(img, layer, scale, alpha, center):
    """Composite layer scaled about center (scale/alpha animation)."""
    from PIL import Image
    if alpha <= 0.002:
        return img
    if abs(scale - 1) > 0.003:
        W, H = layer.size
        nw, nh = max(1, int(W * scale)), max(1, int(H * scale))
        big = layer.resize((nw, nh))
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        cx, cy = center
        lay.paste(big, (int(cx - cx * scale), int(cy - cy * scale)), big)
        layer = lay
    return Image.alpha_composite(img, fade_layer(layer.copy(), alpha))


# ---------------------------------------------------------------- templates (each returns a frame function)

def t_ring(st, g, dur):
    from PIL import Image, ImageDraw, ImageFilter
    W, H, s, acc = st.W, st.H, st.s, st.acc
    R = int(250 * s)
    cx, cy = st.cx, st.cy - int(40 * s)
    big = font("Inter-ExtraBold.otf", int(150 * s))
    unit = font("Inter-SemiBold.otf", int(34 * s))
    lw = int(26 * s)

    def f(t):
        img = st.frame(t, 0.25)
        a_in = ease_out(seg(t, 0, 0.45))
        k = ease_io(seg(t, 0.15, min(dur - 0.6, 2.4)))
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        d.ellipse([cx - R, cy - R, cx + R, cy + R], outline=(30, 40, 62, 255), width=lw)
        if k > 0.002:
            arc = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(arc).arc([cx - R, cy - R, cx + R, cy + R], -90, -90 + 360 * k, fill=acc + (255,), width=lw)
            halo = arc.resize((W // 3, H // 3)).filter(ImageFilter.GaussianBlur(int(10 * s))).resize((W, H))
            lay = Image.alpha_composite(lay, halo)
            lay = Image.alpha_composite(lay, arc)
        d = ImageDraw.Draw(lay)
        v = g["start"] + (g["value"] - g["start"]) * k
        d.text((cx, cy - int(10 * s)), fmt_num(v, g["decimals"]), font=big, fill=INK + (255,), anchor="mm")
        if g["unit"]:
            d.text((cx, cy + int(92 * s)), g["unit"], font=unit, fill=DIM + (255,), anchor="mm")
        img = pop(img, lay, 0.9 + 0.1 * a_in, a_in, (cx, cy))
        if g["caption"]:
            ca = ease_out(seg(t, 1.2, 1.7))
            cl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(cl).text((cx, cy + R + int(120 * s) - int(20 * s * (1 - ca))), g["caption"],
                                    font=fit(ImageDraw.Draw(cl), g["caption"], "Inter-Bold.otf", 62 * s, W * 0.86),
                                    fill=INK + (255,), anchor="mm")
            img = Image.alpha_composite(img, fade_layer(cl, ca))
        return img
    return f


def t_counter(st, g, dur):
    from PIL import Image, ImageDraw
    W, H, s, acc = st.W, st.H, st.s, st.acc
    cw, ch = int(min(W * 0.84, 860 * s)), int(330 * s)
    box = [st.cx - cw // 2, st.cy - ch // 2, st.cx + cw // 2, st.cy + ch // 2]
    base = card(W, H, box, int(28 * s), (14, 18, 32, 245), (40, 52, 80, 255), s=s)
    end_txt = g["prefix"] + fmt_num(g["value"], g["decimals"]) + g["suffix"]
    dd = ImageDraw.Draw(base)
    nf = fit(dd, end_txt, "Inter-Bold.otf", 118 * s, cw * 0.88)
    pf = font("Inter-SemiBold.otf", int(26 * s))
    lf = font("Inter-SemiBold.otf", int(30 * s))

    def f(t):
        img = st.frame(t, 0.0)
        a = ease_out(seg(t, 0, 0.5))
        lay = base.copy()
        d = ImageDraw.Draw(lay)
        if g["pill"]:
            pw = d.textlength(g["pill"], font=pf) + 44 * s
            py = box[1] + int(58 * s)
            d.rounded_rectangle([st.cx - pw / 2, py - 24 * s, st.cx + pw / 2, py + 24 * s], int(24 * s),
                                fill=acc + (40,), outline=acc + (150,), width=max(1, int(2 * s)))
            d.text((st.cx, py), g["pill"], font=pf, fill=(170, 200, 255, 255), anchor="mm")
        k = ease_io(seg(t, 0.25, min(dur - 0.5, 2.6)))
        v = g["start"] + (g["value"] - g["start"]) * k
        txt = g["prefix"] + fmt_num(v, g["decimals"]) + g["suffix"]
        # leading digits in accent, the rest in white (reads like a live ticker)
        cut = txt.rfind(",") + 1 if "," in txt else len(txt) // 2
        x0 = st.cx - d.textlength(txt, font=nf) / 2
        ny = box[1] + int(175 * s)
        d.text((x0, ny), txt[:cut], font=nf, fill=acc + (255,), anchor="lm")
        d.text((x0 + d.textlength(txt[:cut], font=nf), ny), txt[cut:], font=nf, fill=INK + (255,), anchor="lm")
        if g["label"]:
            lab = " ".join(g["label"].upper())
            d.text((st.cx, box[3] - int(52 * s)), lab, font=lf, fill=DIM + (255,), anchor="mm")
        return pop(img, lay, 0.94 + 0.06 * a, a, (st.cx, st.cy))
    return f


def t_growth(st, g, dur):
    from PIL import Image, ImageDraw
    W, H, s, acc = st.W, st.H, st.s, st.acc
    cw, ch = int(min(W * 0.8, 820 * s)), int(min(H * 0.62, 1000 * s))
    box = [st.cx - cw // 2, st.cy - ch // 2, st.cx + cw // 2, st.cy + ch // 2]
    base = card(W, H, box, int(26 * s), (226, 228, 234, 255), None, s=s)
    d0 = ImageDraw.Draw(base)
    d0.text((box[0] + int(50 * s), box[1] + int(70 * s)), g["title"] or "Growth",
            font=font("Inter-ExtraBold.otf", int(64 * s)), fill=(18, 24, 40, 255), anchor="lm")
    px0, py0 = box[0] + int(70 * s), box[3] - int(200 * s)
    px1, py1 = box[2] - int(90 * s), box[1] + int(250 * s)
    N = 90
    pts = []
    for i in range(N + 1):
        x = i / N
        y = 1 / (1 + math.exp(-9 * (x - 0.55)))
        y = (y - 1 / (1 + math.exp(4.95))) / (1 / (1 + math.exp(-4.05)) - 1 / (1 + math.exp(4.95)))
        pts.append((px0 + (px1 - px0) * x, py0 - (py0 - py1) * y))
    small = font("Inter-SemiBold.otf", int(24 * s))
    foot = font("Inter-Bold.otf", int(34 * s))
    lw = max(3, int(7 * s))

    def f(t):
        img = st.frame(t, 0.3)
        a = ease_out(seg(t, 0, 0.45))
        k = ease_io(seg(t, 0.35, min(dur - 0.5, 2.3)))
        lay = base.copy()
        d = ImageDraw.Draw(lay)
        n = max(2, int(N * k) + 1)
        d.line(pts[:n], fill=acc + (255,), width=lw, joint="curve")
        r = int(9 * s)
        x, y = pts[0]
        d.ellipse([x - r, y - r, x + r, y + r], fill=(18, 24, 40, 255))
        if g["start_label"]:
            d.text((x, y + int(34 * s)), g["start_label"], font=small, fill=(60, 66, 84, 255), anchor="mm")
        x, y = pts[n - 1]
        d.ellipse([x - r, y - r, x + r, y + r], fill=acc + (255,))
        if k > 0.97 and g["end_label"]:
            tag = g["end_label"]
            tw = d.textlength(tag, font=small) + 30 * s
            d.rounded_rectangle([x - tw / 2 - 20 * s, y - 64 * s, x + tw / 2 - 20 * s, y - 26 * s], int(19 * s),
                                fill=(14, 18, 30, 255))
            d.text((x - 20 * s, y - 45 * s), tag, font=small, fill=(255, 255, 255, 255), anchor="mm")
        if g["footer"]:
            d.text((st.cx, box[3] - int(60 * s)), g["footer"], font=foot, fill=acc + (255,), anchor="mm")
        return pop(img, lay, 0.94 + 0.06 * a, a, (st.cx, st.cy))
    return f


def t_calendar(st, g, dur):
    from PIL import Image, ImageDraw
    W, H, s, acc = st.W, st.H, st.s, st.acc
    cw = int(min(W * 0.86, 900 * s))
    cols, rows = 7, 5
    cell = (cw - int(80 * s)) // cols
    ch = int(210 * s) + rows * cell
    box = [st.cx - cw // 2, st.cy - ch // 2, st.cx + cw // 2, st.cy + ch // 2]
    base = card(W, H, box, int(24 * s), (246, 247, 250, 255), None, s=s)
    d0 = ImageDraw.Draw(base)
    d0.text((st.cx, box[1] + int(58 * s)), g["title"] or "Bookings", font=fit(d0, g["title"] or "Bookings",
            "Inter-ExtraBold.otf", 50 * s, cw * 0.9), fill=(18, 22, 36, 255), anchor="mm")
    d0.text((st.cx, box[1] + int(102 * s)), g["subtitle"] or "Monthly View", font=font("Inter-SemiBold.otf", int(26 * s)),
            fill=(110, 116, 132, 255), anchor="mm")
    gx0, gy0 = box[0] + int(40 * s), box[1] + int(170 * s)
    for i, day in enumerate("SMTWTFS"):
        d0.text((gx0 + cell * i + cell // 2, gy0 - int(22 * s)), day, font=font("Inter-Bold.otf", int(22 * s)),
                fill=(40, 46, 62, 255), anchor="mm")
    cells = [(c, r) for r in range(rows) for c in range(cols)]
    import random
    rnd = random.Random(7)
    order = sorted(range(len(cells)), key=lambda i: (cells[i][1] * 0.6 + cells[i][0] * 0.15 + rnd.random()))
    dots = {i: rnd.randint(3, 10) for i in range(len(cells))}
    nfill = int(len(cells) * g["fill"])
    dot = max(2, int(cell * 0.075))

    def f(t):
        img = st.frame(t, 0.0)
        a = ease_out(seg(t, 0, 0.45))
        k = ease_io(seg(t, 0.4, min(dur - 0.4, 2.6)))
        lay = base.copy()
        d = ImageDraw.Draw(lay)
        shown = int(nfill * k)
        filled = set(order[:shown])
        for i, (c, r) in enumerate(cells):
            x, y = gx0 + c * cell, gy0 + r * cell
            pad = int(cell * 0.08)
            d.rounded_rectangle([x + pad, y + pad, x + cell - pad, y + cell - pad], int(8 * s),
                                fill=(212, 216, 226, 255) if i not in filled else (226, 232, 248, 255))
            if i in filled:
                n = dots[i]
                for j in range(n):
                    dx = x + pad + int(cell * 0.14) + (j % 4) * int(dot * 2.4)
                    dy = y + pad + int(cell * 0.16) + (j // 4) * int(dot * 2.4)
                    d.ellipse([dx, dy, dx + dot * 2, dy + dot * 2], fill=acc + (255,))
        return pop(img, lay, 0.94 + 0.06 * a, a, (st.cx, st.cy))
    return f


def t_hub(st, g, dur):
    from PIL import Image, ImageDraw, ImageFilter
    W, H, s, acc = st.W, st.H, st.s, st.acc
    tiles = g["tiles"] or ["iRun", "CallTwin", "QUEENEE", "SECURED365"]
    tw, th = int(260 * s), int(240 * s)
    dx = int(min(W * 0.30, 330 * s))
    dy = int(min(H * 0.22, (430 if H > W else 330) * s))
    spots = [(-dx, -dy), (dx, -dy), (-dx, dy), (dx, dy)][:len(tiles)]
    R = int(110 * s)
    cf = font("Inter-ExtraBold.otf", int(38 * s))
    sf = font("Inter-SemiBold.otf", int(22 * s))

    def f(t):
        img = st.frame(t, 0.15)
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        cx, cy = st.cx, st.cy
        # wires grow out from the center
        for i, (ox, oy) in enumerate(spots):
            k = ease_io(seg(t, 0.35 + 0.18 * i, 0.95 + 0.18 * i))
            if k > 0:
                ex, ey = cx + ox * k, cy + oy * k
                d.line([(cx, cy), (ex, ey)],
                       fill=acc + (150,), width=max(2, int(3 * s)))
                pulse = (t * 0.9 + i * 0.25) % 1.0
                if k >= 1:
                    px, py = cx + ox * pulse, cy + oy * pulse
                    d.ellipse([px - 6 * s, py - 6 * s, px + 6 * s, py + 6 * s], fill=(190, 220, 255, 230))
        glow = lay.resize((W // 3, H // 3)).filter(ImageFilter.GaussianBlur(int(6 * s))).resize((W, H))
        lay = Image.alpha_composite(glow, lay)
        d = ImageDraw.Draw(lay)
        # center node
        ca = ease_back(seg(t, 0, 0.55))
        r = R * max(0.01, ca)
        halo = Image.new("RGBA", (W // 4, H // 4), (0, 0, 0, 0))
        ImageDraw.Draw(halo).ellipse([(cx - r * 1.5) / 4, (cy - r * 1.5) / 4, (cx + r * 1.5) / 4, (cy + r * 1.5) / 4],
                                     fill=acc + (160,))
        lay = Image.alpha_composite(lay, halo.filter(ImageFilter.GaussianBlur(int(10 * s))).resize((W, H)))
        d = ImageDraw.Draw(lay)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(12, 22, 44, 255), outline=acc + (255,), width=max(2, int(4 * s)))
        if ca > 0.6:
            d.text((cx, cy), g["center"] or "HSW365", font=fit(d, g["center"] or "HSW365", "Inter-ExtraBold.otf",
                   38 * s, r * 1.6), fill=INK + (255,), anchor="mm")
        # tiles land, then go Active
        for i, (ox, oy) in enumerate(spots):
            k = ease_back(seg(t, 0.75 + 0.18 * i, 1.2 + 0.18 * i))
            if k <= 0:
                continue
            on = seg(t, 1.5 + 0.2 * i, 1.7 + 0.2 * i) > 0
            lay = pop(lay, tile_layers[i][on], 0.6 + 0.4 * k, min(1, k), (cx + ox, cy + oy))
        return Image.alpha_composite(img, lay)

    def tile(i, on):
        x, y = st.cx + spots[i][0], st.cy + spots[i][1]
        tl = card(W, H, [x - tw / 2, y - th / 2, x + tw / 2, y + th / 2], int(22 * s), (16, 24, 42, 245),
                  (52, 70, 110, 255), shadow=False, s=s)
        td = ImageDraw.Draw(tl)
        ic = int(46 * s)
        td.rounded_rectangle([x - ic, y - th / 2 + 34 * s, x + ic, y - th / 2 + 34 * s + 2 * ic], int(18 * s),
                             fill=acc + (60,), outline=acc + (200,), width=max(1, int(2 * s)))
        td.text((x, y - th / 2 + 34 * s + ic), tiles[i][:1].upper(), font=cf, fill=INK + (255,), anchor="mm")
        td.text((x, y + th / 2 - 74 * s), tiles[i], font=fit(td, tiles[i], "Inter-Bold.otf", 30 * s, tw * 0.86),
                fill=INK + (255,), anchor="mm")
        col = (52, 211, 120, 255) if on else (120, 128, 150, 255)
        label = g["status"] if on else "Connecting"
        lw_ = td.textlength(label, font=sf)
        sx = x - (lw_ + 22 * s) / 2
        td.ellipse([sx, y + th / 2 - 45 * s, sx + 14 * s, y + th / 2 - 31 * s], fill=col)
        td.text((sx + 22 * s, y + th / 2 - 38 * s), label, font=sf, fill=col, anchor="lm")
        return tl

    tile_layers = [(tile(i, False), tile(i, True)) for i in range(len(spots))]
    return f


def t_fromto(st, g, dur):
    from PIL import Image, ImageDraw
    W, H, s, acc = st.W, st.H, st.s, st.acc
    small = font("Inter-SemiBold.otf", int(20 * s))
    bw, bh = int(min(W * 0.62, 600 * s)), int(170 * s)
    y1, y2 = st.cy - int(130 * s), st.cy + int(230 * s)

    def box(y, k, hot):
        lay = card(W, H, [st.cx - bw / 2, y - bh / 2, st.cx + bw / 2, y + bh / 2], int(18 * s),
                   (14, 24, 46, 245) if hot else (16, 20, 34, 245), acc + (180,) if hot else (40, 50, 76, 255),
                   shadow=False, s=s)
        return lay

    def f(t):
        img = st.frame(t, 0.15)
        d = ImageDraw.Draw(img)
        ta = ease_out(seg(t, 0, 0.45))
        tl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        title = g["title"] or "Repeatable System"
        ImageDraw.Draw(tl).text((st.cx, y1 - int(260 * s)), title, font=fit(d, title, "Inter-ExtraBold.otf", 60 * s,
                                W * 0.86), fill=INK + (255,), anchor="mm")
        img = Image.alpha_composite(img, fade_layer(tl, ta))
        a1 = ease_out(seg(t, 0.25, 0.7))
        b1 = box(y1, a1, False)
        bd = ImageDraw.Draw(b1)
        bd.text((st.cx, y1 - int(44 * s)), "FROM", font=small, fill=DIM + (255,), anchor="mm")
        bd.text((st.cx, y1 + int(22 * s)), g["before"] or "Before", font=fit(bd, g["before"] or "Before",
                "Inter-SemiBold.otf", 52 * s, bw * 0.86), fill=INK + (255,), anchor="mm")
        img = pop(img, b1, 0.92 + 0.08 * a1, a1, (st.cx, y1))
        ak = ease_io(seg(t, 0.75, 1.25))
        if ak > 0:
            al = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ad = ImageDraw.Draw(al)
            top, bot = y1 + bh / 2 + 30 * s, y2 - bh / 2 - 30 * s
            yy = top + (bot - top) * ak
            ad.line([(st.cx, top), (st.cx, yy)], fill=acc + (255,), width=max(2, int(5 * s)))
            if ak > 0.9:
                ad.polygon([(st.cx - 18 * s, bot - 22 * s), (st.cx + 18 * s, bot - 22 * s), (st.cx, bot + 4 * s)],
                           fill=acc + (255,))
            img = Image.alpha_composite(img, al)
        a2 = ease_back(seg(t, 1.2, 1.7))
        if a2 > 0:
            b2 = box(y2, a2, True)
            bd = ImageDraw.Draw(b2)
            bd.text((st.cx, y2 - int(44 * s)), "TO", font=small, fill=(150, 185, 255, 255), anchor="mm")
            bd.text((st.cx, y2 + int(22 * s)), g["after"] or "After", font=fit(bd, g["after"] or "After",
                    "Inter-SemiBold.otf", 52 * s, bw * 0.86), fill=INK + (255,), anchor="mm")
            img = pop(img, b2, 0.85 + 0.15 * a2, min(1, a2), (st.cx, y2))
        return img
    return f


def t_statement(st, g, dur):
    from PIL import Image, ImageDraw
    W, H, s = st.W, st.H, st.s
    txt = g["text"] or "Step-by-Step System"
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    f_ = fit(probe, txt, "Inter-SemiBold.otf", 66 * s, W * 0.86)

    lay0 = glow_text(Image.new("RGBA", (W, H), (0, 0, 0, 0)), (st.cx, st.cy), txt, f_, INK + (255,),
                     st.acc + (90,), int(18 * s))

    def f(t):
        img = st.frame(t, 0.0)
        a = ease_out(seg(t, 0.1, 0.9)) * (1 - ease_out(seg(t, dur - 0.35, dur)))
        lay = lay0
        sp = 1.04 - 0.04 * ease_out(seg(t, 0, 1.2))
        return pop(img, lay, sp, a, (st.cx, st.cy))
    return f


def t_reveal(st, g, dur, screen=None):
    from PIL import Image, ImageDraw, ImageOps
    W, H, s, acc = st.W, st.H, st.s, st.acc
    pw = int(W * 0.84)
    ph = int(pw * 0.62)
    if screen is not None:
        shot = ImageOps.fit(screen.convert("RGBA"), (pw, ph))
    else:
        shot = Image.new("RGBA", (pw, ph), (14, 20, 36, 255))
        sd = ImageDraw.Draw(shot)
        sd.rectangle([0, 0, int(pw * 0.16), ph], fill=(10, 14, 26, 255))
        colw = (pw - int(pw * 0.2)) // 3
        for c, col in enumerate([(120, 90, 220), (40, 190, 130), (220, 150, 50)]):
            x = int(pw * 0.19) + c * colw
            sd.rounded_rectangle([x, int(ph * 0.06), x + colw - 14, int(ph * 0.14)], 8, fill=col + (120,))
            for r in range(4):
                y = int(ph * 0.18) + r * int(ph * 0.09)
                sd.rounded_rectangle([x, y, x + colw - 14, y + int(ph * 0.07)], 6, fill=col + (60,))
    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], int(16 * s), fill=255)
    shot.putalpha(mask)
    wf = font("Inter-ExtraBold.otf", int(58 * s))
    py = st.cy - ph // 2 + int(60 * s)
    wl0 = glow_text(Image.new("RGBA", (W, H), (0, 0, 0, 0)), (st.cx, py - int(46 * s)), (g["word"] or " ").upper(), wf,
                    INK + (255,), acc + (120,), int(14 * s))
    panel = card(W, H, [st.cx - pw / 2, py, st.cx + pw / 2, py + ph], int(16 * s), (0, 0, 0, 0), acc + (110,), s=s)
    panel.alpha_composite(shot, (st.cx - pw // 2, py))

    def f(t):
        img = st.frame(t, 1.0)
        a = ease_out(seg(t, 0.1, 0.7))
        lay = panel
        rise = int(60 * s * (1 - a))
        moved = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        moved.paste(lay, (0, rise), lay)
        img = Image.alpha_composite(img, fade_layer(moved, a))
        wa = ease_back(seg(t, 0.35, 0.8))
        if wa > 0 and g["word"]:
            wl = wl0
            img = pop(img, wl, 0.8 + 0.2 * wa, min(1, wa), (st.cx, py - int(46 * s)))
        return img
    return f


def t_cta(st, g, dur):
    from PIL import Image, ImageDraw
    W, H, s, acc = st.W, st.H, st.s, st.acc
    head = (g["headline"] or "Hit the button below").upper()
    btn = (g["button"] or "Watch it now").upper()
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    hf = fit(probe, head, "Inter-ExtraBold.otf", 66 * s, W * 0.88)
    bf = font("Inter-Bold.otf", int(34 * s))
    bw = probe.textlength(btn, font=bf) + 90 * s
    bh = int(88 * s)
    qimg = qr_image(g["url"], g["qr_label"], int((300 if H > W else 230) * s)) if g["url"] else None
    lift = int(200 * s) if qimg is not None and H > W else 0
    by = st.cy + int(110 * s) - lift
    if qimg is not None:
        qx = st.cx - qimg.width // 2 if H > W else int(60 * s)
        qy = by + bh // 2 + int(70 * s) if H > W else H - qimg.height - int(60 * s)
        qlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        qlay.alpha_composite(qimg, (max(0, qx), max(0, min(H - qimg.height, qy))))
    st.cy -= lift
    hl0 = glow_text(Image.new("RGBA", (W, H), (0, 0, 0, 0)), (st.cx, st.cy - int(10 * s)), head, hf, INK + (255,),
                    (0, 0, 0, 160), int(10 * s))

    def f(t):
        img = st.frame(t, 0.35)
        ha = ease_back(seg(t, 0, 0.45))
        hl = hl0
        img = pop(img, hl, 1.25 - 0.25 * ha, min(1, ha * 1.4), (st.cx, st.cy))
        ba = ease_out(seg(t, 0.45, 0.85))
        click = seg(t, 1.6, 1.75) > 0 and seg(t, 1.6, 2.05) < 1
        bl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bl)
        fill = acc + (255,) if click or t > 2.05 else (10, 16, 30, 200)
        bd.rounded_rectangle([st.cx - bw / 2, by - bh / 2, st.cx + bw / 2, by + bh / 2], bh // 2, fill=fill,
                             outline=(235, 240, 255, 255), width=max(2, int(3 * s)))
        bd.text((st.cx, by), btn, font=bf, fill=INK + (255,), anchor="mm")
        img = pop(img, bl, (0.96 if click else 1.0) * (0.9 + 0.1 * ba), ba, (st.cx, by))
        # cursor glides in and clicks
        ck = ease_io(seg(t, 0.9, 1.55))
        if ck > 0:
            x = st.cx + bw * 0.62 + (W * 0.95 - st.cx - bw * 0.62) * (1 - ck)
            y = by + bh * 0.3 + (H * 0.9 - by) * (1 - ck)
            sc = 1.6 * s
            pts = [(0, 0), (0, 26), (7, 20), (12, 31), (16, 29), (11, 18), (20, 18)]
            cl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            cd = ImageDraw.Draw(cl)
            cd.polygon([(x + px * sc, y + py * sc) for px, py in pts], fill=(255, 255, 255, 255), outline=(0, 0, 0, 255))
            if click:
                rr = (seg(t, 1.6, 2.05)) * 60 * s
                cd.ellipse([x - rr, y - rr, x + rr, y + rr], outline=(255, 255, 255, int(200 * (1 - seg(t, 1.6, 2.05)))),
                           width=max(2, int(3 * s)))
            img = Image.alpha_composite(img, cl)
        if qimg is not None:
            qa = ease_out(seg(t, 1.1, 1.6))
            if qa > 0:
                img = pop(img, qlay, 0.92 + 0.08 * qa, qa, (st.cx, st.cy))
        return img
    return f


def t_bars(st, g, dur):
    from PIL import Image, ImageDraw
    W, H, s, acc = st.W, st.H, st.s, st.acc
    bars = g["bars"] or SAMPLES["bars"]["bars"]
    cw, ch = int(min(W * 0.86, 900 * s)), int(min(H * 0.56, 820 * s))
    box = [st.cx - cw // 2, st.cy - ch // 2, st.cx + cw // 2, st.cy + ch // 2]
    base = card(W, H, box, int(26 * s), (14, 18, 32, 245), (40, 52, 80, 255), s=s)
    d0 = ImageDraw.Draw(base)
    title = g["title"] or "Results"
    d0.text((box[0] + int(50 * s), box[1] + int(70 * s)), title, font=fit(d0, title, "Inter-ExtraBold.otf", 52 * s,
            cw * 0.85), fill=INK + (255,), anchor="lm")
    top = max(b["value"] for b in bars) or 1
    n = len(bars)
    gap = int(30 * s)
    bw = (cw - int(100 * s) - gap * (n - 1)) // n
    base_y = box[3] - int(90 * s)
    max_h = ch - int(260 * s)
    vf = font("Inter-Bold.otf", int(34 * s))
    lf = font("Inter-SemiBold.otf", int(26 * s))

    def f(t):
        img = st.frame(t, 0.2)
        a = ease_out(seg(t, 0, 0.45))
        lay = base.copy()
        d = ImageDraw.Draw(lay)
        for i, b in enumerate(bars):
            k = ease_back(seg(t, 0.4 + 0.15 * i, 1.2 + 0.15 * i), 1.2)
            x = box[0] + int(50 * s) + i * (bw + gap)
            h = max(0, max_h * b["value"] / top * k)
            last = i == n - 1
            col = acc + (255,) if last else (60, 80, 130, 255)
            if h > 2:
                d.rounded_rectangle([x, base_y - h, x + bw, base_y], int(12 * s), fill=col)
            d.text((x + bw / 2, base_y + int(40 * s)), b["label"], font=lf, fill=DIM + (255,), anchor="mm")
            if k > 0.05:
                d.text((x + bw / 2, base_y - h - int(30 * s)), short_num(b["value"] * min(1, k)), font=vf,
                       fill=INK + (255,), anchor="mm")
        return pop(img, lay, 0.94 + 0.06 * a, a, (st.cx, st.cy))
    return f


BUILDERS = {"ring": t_ring, "counter": t_counter, "growth": t_growth, "calendar": t_calendar, "hub": t_hub,
            "fromto": t_fromto, "statement": t_statement, "reveal": t_reveal, "cta": t_cta, "bars": t_bars}


# ---------------------------------------------------------------- output

def _writer(out, W, H, fps, alpha):
    if alpha:
        enc = ["-c:v", "png", "-pix_fmt", "rgba"]
    else:
        enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(fps),
           "-i", "-", *enc, out]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)


def _drive(fn, out, W, H, fps, dur, alpha, out_fade=True):
    p = _writer(out, W, H, fps, alpha)
    n = max(1, int(round(dur * fps)))
    try:
        for i in range(n):
            t = i / fps
            fr = fn(t)
            if alpha and out_fade:
                fa = 1 - ease_out(seg(t, dur - 0.25, dur))
                if fa < 1:
                    fr = fade_layer(fr, fa)
            p.stdin.write(fr.convert("RGBA").tobytes())
        p.stdin.close()
    except BrokenPipeError:
        pass
    err = p.stderr.read().decode(errors="ignore")
    if p.wait() != 0:
        raise RuntimeError("motion render failed: " + (err.strip().splitlines() or ["?"])[-1])
    return out


def render_graphic(g, W, H, fps, dur, out, alpha=False, screen_path=None):
    """Render one template. alpha=True -> transparent .mov (png) for floating over footage; else opaque .mp4."""
    from PIL import Image
    g = sanitize_graphic(g) if not (isinstance(g, dict) and g.get("_clean")) else g
    if not g:
        raise ValueError("Unknown motion graphic.")
    st = Stage(W, H, g["accent"], alpha=alpha)
    dur = max(0.5, min(60.0, float(dur)))
    if g["template"] == "reveal":
        screen = Image.open(screen_path) if screen_path else None
        fn = t_reveal(st, g, dur, screen)
    else:
        fn = BUILDERS[g["template"]](st, g, dur)
    return _drive(fn, out, W, H, fps, dur, alpha)


# ---------------------------------------------------------------- kinetic captions (alpha overlay)

def render_kinetic(lead, punch, accent, W, H, fps, dur, out):
    """Word-by-word pop for the lead line, then the punch line slams in (scale 1.3 -> 1) with a soft shadow.
    Sits in the lower-middle like founder-ad captions. Transparent .mov."""
    from PIL import Image, ImageDraw, ImageFilter
    s = min(W, H) / 1080.0
    acc = rgb(accent)
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    lead = (lead or "").upper()
    punch = (punch or "").upper()
    lf = fit(probe, lead, "Inter-SemiBold.otf", 40 * s, W * 0.86) if lead else None
    pf = fit(probe, punch, "Inter-ExtraBold.otf", 84 * s, W * 0.9) if punch else None
    y_lead = int(H * (0.60 if H > W else 0.70))
    y_punch = y_lead + int(70 * s) if lead else y_lead
    words = lead.split()
    gap = probe.textlength(" ", font=lf) if lf else 0
    widths = [probe.textlength(w, font=lf) for w in words] if lf else []
    x = W / 2 - (sum(widths) + gap * (len(words) - 1)) / 2 if words else 0
    starts = []
    for w_ in widths:
        starts.append(x)
        x += w_ + gap
    per = min(0.14, 0.6 / max(1, len(words)))
    t_punch = 0.12 + per * len(words) + 0.05 if words else 0.05

    def shadowed(layer):
        sh = layer.split()[3].filter(ImageFilter.GaussianBlur(int(10 * s))).point(lambda v: int(v * 0.75))
        black = Image.new("RGBA", layer.size, (0, 0, 0, 255))
        black.putalpha(sh)
        return Image.alpha_composite(black, layer)

    def fn(t):
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for i, w_ in enumerate(words):
            k = ease_back(seg(t, 0.05 + per * i, 0.05 + per * i + 0.22))
            if k <= 0:
                continue
            wl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(wl).text((starts[i], y_lead), w_, font=lf, fill=(255, 255, 255, 255), anchor="lm")
            img = pop(img, shadowed(wl), 0.7 + 0.3 * k, min(1, k * 1.5), (starts[i] + widths[i] / 2, y_lead))
        if punch:
            k = ease_out(seg(t, t_punch, t_punch + 0.22))
            if k > 0:
                pl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                ImageDraw.Draw(pl).text((W / 2, y_punch), punch, font=pf, fill=(255, 255, 255, 255), anchor="mm",
                                        stroke_width=max(1, int(2 * s)), stroke_fill=acc + (255,))
                img = pop(img, shadowed(pl), 1.3 - 0.3 * k, min(1, k * 1.6), (W / 2, y_punch))
        return img
    return _drive(fn, out, W, H, fps, dur, True)


def main():
    if len(sys.argv) < 3 or sys.argv[1] not in TEMPLATES + ["kinetic"]:
        raise SystemExit(__doc__)
    W, H = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}.get(
        sys.argv[3] if len(sys.argv) > 3 else "9:16", (1080, 1920))
    if sys.argv[1] == "kinetic":
        render_kinetic("Most founders", "do it completely wrong", "#2f7bff", W, H, 30, 2.5, sys.argv[2])
    else:
        g = dict(SAMPLES[sys.argv[1]], template=sys.argv[1])
        render_graphic(g, W, H, 30, 3.5, sys.argv[2])
    print(sys.argv[2])


if __name__ == "__main__":
    main()
