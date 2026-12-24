"""iRun Product Batch: paste a store link, get a batch of real ads for every product (the Creosy-style flow, built in).

  python engine/product_batch.py                         every product in config/product_batch.json
  python engine/product_batch.py neck-massager           one product
  python engine/product_batch.py --local content/shots   test without the network (uses <dir>/shop-<handle>/product.jpg)

For each product it reads the live store page (/products/<handle>.js: title, price, compare-at price, photos), then
renders 6 different looks in 2 sizes (4:5 feed + 9:16 story) = 12 ads:
  launch  dark stage, giant two-line headline with a gradient second line, product in a glowing frame, light streaks,
          feature chips, price pill
  clean   white marketplace card, product on a soft shadow, three check rows, price
  split   full-bleed product photo with a hard fade into a bold condensed headline
  grid    four product views (photos, or detail crops when the store has one photo) around a headline band
  spec    "what you get" / "how it works" rows next to the product
  gift    gifting angle, soft gradient ribbon, product, price
Every ad carries the HSW365 Media logo, the live store price (never changed here), and a QR that opens the product's
own page. Copy comes from config/product_batch.json and only says what the product page says (no invented reviews,
no stock or sales claims). Output: assets/ads/batch/<handle>/<look>-<feed|story>.png + captions.json + index.html.
"""
import argparse
import html
import io
import json
import math
import os
import random
import re
import sys

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
FONTS = os.path.join(ROOT, "assets", "fonts")
LOGO = os.path.join(ROOT, "assets", "brand", "hsw365media-logo.jpg")
CONFIG = os.path.join(ROOT, "config", "product_batch.json")
OUT = os.path.join(ROOT, "assets", "ads", "batch")
SIZES = {"feed": (1080, 1350), "story": (1080, 1920)}
LOOKS = ["launch", "clean", "split", "grid", "spec", "gift"]


# ---------- basics ----------
def font(name, size):
    files = {"cond": "BarlowCondensed-ExtraBold.ttf", "condsemi": "BarlowCondensed-SemiBold.ttf",
             "black": "Inter-ExtraBold.otf", "bold": "Inter-Bold.otf", "semi": "Inter-SemiBold.otf"}
    return ImageFont.truetype(os.path.join(FONTS, files[name]), size)


def rgb(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def money(x):
    return f"${x:,.0f}" if float(x).is_integer() else f"${x:,.2f}"


def lin_grad(w, h, c1, c2, horizontal=True):
    g = Image.new("RGBA", (w, h))
    px = g.load()
    a, b = rgb(c1), rgb(c2)
    n = w if horizontal else h
    for i in range(n):
        t = i / max(1, n - 1)
        col = tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(4))
        if horizontal:
            for y in range(h):
                px[i, y] = col
        else:
            for x in range(w):
                px[x, i] = col
    return g


def radial(w, h, color, cx, cy, r, alpha=200):
    lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(lay).ellipse((cx - r, cy - r, cx + r, cy + r), fill=rgb(color, alpha))
    return lay.filter(ImageFilter.GaussianBlur(r * 0.55))


def wrap(d, text, f, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def balance(d, lines, f):
    """Two uneven lines -> split where the longer line is shortest (no one-word orphans)."""
    if len(lines) != 2:
        return lines
    words = (lines[0] + " " + lines[1]).split()
    best = min(range(1, len(words)), key=lambda i: max(d.textlength(" ".join(words[:i]), font=f),
                                                      d.textlength(" ".join(words[i:]), font=f)))
    return [" ".join(words[:best]), " ".join(words[best:])]


def fit(d, text, kind, width, max_size, max_lines, min_size=28, one_line_min=None):
    if one_line_min:  # prefer one line if it still reads big
        size = max_size
        while size >= one_line_min:
            f = font(kind, size)
            if d.textlength(text, font=f) <= width:
                return f, [text]
            size -= 4
    size = max_size
    while size > min_size:
        f = font(kind, size)
        lines = wrap(d, text, f, width)
        if len(lines) <= max_lines and all(d.textlength(l, font=f) <= width for l in lines):
            return f, balance(d, lines, f)
        size -= 4
    f = font(kind, min_size)
    return f, wrap(d, text, f, width)[:max_lines]


def draw_lines(cv, xy, lines, f, fill, lh=1.0, grad=None, anchor="la", shadow=None):
    x, y = xy
    d = ImageDraw.Draw(cv)
    step = int(f.size * lh)
    bottom = y
    for ln in lines:
        lx = x
        if anchor == "ma":
            lx = x - d.textlength(ln, font=f) / 2
        if shadow:
            sh = Image.new("RGBA", cv.size, (0, 0, 0, 0))
            ImageDraw.Draw(sh).text((lx, y + 6), ln, font=f, fill=shadow)
            cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
        if grad:
            tw = int(d.textlength(ln, font=f)) + 8
            th = f.size + int(f.size * 0.4)
            mask = Image.new("L", (tw, th), 0)
            ImageDraw.Draw(mask).text((0, 0), ln, font=f, fill=255)
            g = lin_grad(tw, th, grad[0], grad[1])
            cv.paste(g, (int(lx), int(y)), mask)
        else:
            d.text((lx, y), ln, font=f, fill=fill)
        bottom = max(bottom, d.textbbox((lx, y), ln, font=f)[3])
        y += step
    return max(y, bottom + int(f.size * 0.12))  # never let the next block touch the glyphs


def rounded(im, r):
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height - 1), r, fill=255)
    out = im.convert("RGBA")
    out.putalpha(ImageChops.multiply(out.getchannel("A"), m))
    return out


def cover(im, w, h, focus=(0.5, 0.5), zoom=1.0):
    s = max(w / im.width, h / im.height) * zoom
    r = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    x = int((r.width - w) * focus[0])
    y = int((r.height - h) * focus[1])
    return r.crop((x, y, x + w, y + h))


def contain(im, w, h):
    s = min(w / im.width, h / im.height)
    return im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)


def white_bg(im):
    """True when the photo sits on a white studio background (most supplier shots)."""
    s = im.convert("RGB").resize((40, 40))
    edge = [s.getpixel((x, y)) for x in range(40) for y in (0, 39)] + [s.getpixel((x, y)) for y in range(40) for x in (0, 39)]
    return sum(1 for p in edge if min(p) > 225) / len(edge) > 0.6


def edge_color(im):
    """The photo's backdrop colour when its edges are one flat colour (studio or poster shots), else None."""
    s = im.convert("RGB").resize((40, 40))
    edge = [s.getpixel((x, y)) for x in range(40) for y in (0, 39)] + [s.getpixel((x, y)) for y in range(40) for x in (0, 39)]
    avg = tuple(sum(p[k] for p in edge) // len(edge) for k in range(3))
    close = sum(1 for p in edge if max(abs(p[k] - avg[k]) for k in range(3)) < 26) / len(edge)
    return avg if close > 0.7 else None


def shadowed(cv, im, xy, radius=0, blur=40, color=(0, 0, 0, 110), spread=0):
    x, y = xy
    sh = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x - spread, y + 24 - spread, x + im.width + spread, y + im.height + 24 + spread),
                                         radius, fill=color)
    cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)))
    cv.alpha_composite(im if im.mode == "RGBA" else im.convert("RGBA"), (x, y))


def logo_tile(h=96, dark=True):
    lg = Image.open(LOGO).convert("RGB")
    lg = contain(lg, int(h * 1.18), h)
    pad = int(h * 0.16)
    tile = Image.new("RGBA", (lg.width + pad * 2, lg.height + pad * 2), (8, 8, 10, 255))
    tile.paste(lg, (pad, pad))
    tile = rounded(tile, int(h * 0.22))
    if not dark:  # thin outline so the black tile sits cleanly on light looks
        ImageDraw.Draw(tile).rounded_rectangle((0, 0, tile.width - 1, tile.height - 1), int(h * 0.22),
                                               outline=(0, 0, 0, 40), width=2)
    return tile


def qr_card(url, size=230, accent="#22d3ee", label="SCAN TO SHOP"):
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="png", scale=12, border=0, dark="#0b0b10", light="#ffffff")
    pad = int(size * 0.09)
    code = Image.open(buf).convert("RGBA").resize((size - pad * 2, size - pad * 2), Image.NEAREST)
    f = font("cond", int(size * 0.15))
    card = Image.new("RGBA", (size, size + int(size * 0.24)), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, size - 1, card.height - 1), int(size * 0.11), fill=(255, 255, 255, 255))
    card.alpha_composite(code, (pad, pad))
    tw = d.textlength(label, font=f)
    d.text(((size - tw) / 2, size - pad * 0.2), label, font=f, fill=rgb(accent))
    return card


def overlay_rect(cv, box, r, fill=None, outline=None, width=1):
    """Translucent shape composited over the canvas (ImageDraw alone would punch the alpha through)."""
    lay = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    ImageDraw.Draw(lay).rounded_rectangle(box, r, fill=fill, outline=outline, width=width)
    cv.alpha_composite(lay)


def pill(cv, xy, text, f, bg, fg, padx=30, pady=16):
    d = ImageDraw.Draw(cv)
    tw = d.textlength(text, font=f)
    x, y = xy
    h = f.size + pady * 2
    overlay_rect(cv, (x, y, x + tw + padx * 2, y + h), h // 2, fill=bg)
    d = ImageDraw.Draw(cv)
    d.text((x + padx, y + pady - f.size * 0.08), text, font=f, fill=fg)
    return x + tw + padx * 2, y + h


def price_block(cv, xy, P, pal, dark=True, scale=1.0):
    f = font("black", int(46 * scale))
    x2, y2 = pill(cv, xy, f"{P['cta']}  {money(P['price'])}", f, rgb(pal["a1"]), rgb(pal.get("on_a1", "#0b0b10")))
    if P.get("compare") and P["compare"] > P["price"]:
        d = ImageDraw.Draw(cv)
        cf = font("semi", int(34 * scale))
        t = money(P["compare"])
        cx, cy = x2 + 22, xy[1] + (y2 - xy[1]) / 2 - cf.size * 0.62
        col = (255, 255, 255, 150) if dark else (11, 11, 16, 140)
        d.text((cx, cy), t, font=cf, fill=col)
        tw = d.textlength(t, font=cf)
        d.line((cx, cy + cf.size * 0.62, cx + tw, cy + cf.size * 0.62), fill=col, width=3)
    return y2


def particles(cv, pal, seed, n=70):
    rnd = random.Random(seed)
    W, H = cv.size
    lay = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for _ in range(n):
        x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.choice([2, 2, 3, 4, 6])
        c = rgb(rnd.choice([pal["a1"], pal["a2"], "#ffffff"]), rnd.randint(60, 200))
        d.ellipse((x - r, y - r, x + r, y + r), fill=c)
    for _ in range(4):  # light streaks
        x = rnd.randint(-200, W)
        y = rnd.randint(0, H)
        L = rnd.randint(300, 700)
        d.line((x, y, x + L, y - L * 0.35), fill=rgb(rnd.choice([pal["a1"], pal["a2"]]), 120), width=rnd.choice([2, 3, 4]))
    cv.alpha_composite(lay.filter(ImageFilter.GaussianBlur(1.6)))


def footer(cv, P, pal, dark=True, y=None):
    W, H = cv.size
    d = ImageDraw.Draw(cv)
    f = font("semi", 22)
    col = (255, 255, 255, 120) if dark else (11, 11, 16, 120)
    txt = P.get("fine") or ""
    if txt:
        d.text((52, (y or H - 46)), txt, font=f, fill=col)


def corner_logo(cv, dark=True, pos="tl", h=92):
    t = logo_tile(h, dark)
    W, H = cv.size
    xy = {"tl": (48, 48), "tr": (W - t.width - 48, 48), "bl": (48, H - t.height - 48)}[pos]
    cv.alpha_composite(t, xy)
    return t


def photo_card(im, w, h, radius=36, bg=(255, 255, 255, 255)):
    """Product in a rounded card: white studio shots keep their white, lifestyle shots fill the card."""
    card = Image.new("RGBA", (w, h), bg)
    if white_bg(im):
        p = contain(im.convert("RGB"), int(w * 0.9), int(h * 0.9))
        card.paste(p, ((w - p.width) // 2, (h - p.height) // 2))
    elif abs((im.width / im.height) / (w / h) - 1) < 0.18:
        card.paste(cover(im.convert("RGB"), w, h), (0, 0))
    elif edge_color(im):  # flat backdrop: extend it so the photo reads as one piece
        card = Image.new("RGBA", (w, h), edge_color(im) + (255,))
        p = contain(im.convert("RGB"), w, h)
        card.paste(p, ((w - p.width) // 2, (h - p.height) // 2))
    else:  # keep the whole photo (its own text included): fit it over a blurred, dimmed copy of itself
        fill = cover(im.convert("RGB"), w, h).filter(ImageFilter.GaussianBlur(30)).point(lambda v: int(v * 0.55))
        card.paste(fill, (0, 0))
        p = contain(im.convert("RGB"), w, h)
        card.paste(p, ((w - p.width) // 2, (h - p.height) // 2))
    return rounded(card, radius)


# ---------- the six looks ----------
def look_launch(W, H, P, C, pal, imgs, seed):
    cv = Image.new("RGBA", (W, H), rgb(pal["bg"]))
    cv.alpha_composite(radial(W, H, pal["a1"], int(W * 0.15), int(H * 0.2), int(W * 0.55), 150))
    cv.alpha_composite(radial(W, H, pal["a2"], int(W * 0.95), int(H * 0.75), int(W * 0.6), 140))
    particles(cv, pal, seed)
    d = ImageDraw.Draw(cv)
    story = H > W * 1.4
    top = 190 if story else 160
    corner_logo(cv, True, "tl", 84)
    k = font("condsemi", 34)
    d.text((W - 48 - d.textlength(C["kicker"], font=k), 74), C["kicker"], font=k, fill=rgb(pal["a1"]))
    l1, l2 = C["launch"]
    f1, ln1 = fit(d, l1, "cond", W - 120, 150 if story else 118, 2, one_line_min=92)
    y = draw_lines(cv, (W // 2, top), ln1, f1, (255, 255, 255, 255), 0.92, anchor="ma")
    f2, ln2 = fit(d, l2, "cond", W - 120, f1.size, 2, one_line_min=min(f1.size, 96))
    y = draw_lines(cv, (W // 2, y), ln2, f2, None, 0.92, grad=(pal["a1"], pal["a2"]), anchor="ma")
    # product in a glowing frame
    q = qr_card(P["url"], 196 if not story else 220, pal["a1"])
    qy = H - q.height - (70 if story else 48)
    chip_h = 62
    fy = y + (60 if story else 24)
    room = qy - 104 - chip_h - (54 if story else 34) - fy  # leave the name + price clear of the chips
    fh = max(300, min(int(H * (0.44 if story else 0.37)), room))
    fw = min(int(W * 0.8), int(fh * 1.7)) if not story else int(W * 0.74)
    fx = (W - fw) // 2
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle((fx - 10, fy - 10, fx + fw + 10, fy + fh + 10), 48, fill=rgb(pal["a1"], 230))
    cv.alpha_composite(glow.filter(ImageFilter.GaussianBlur(46)))
    frame = photo_card(imgs[0], fw, fh, 40)
    bar = Image.new("RGBA", (fw, 46), (20, 20, 28, 235))  # browser-style top bar
    bd = ImageDraw.Draw(bar)
    for i, c in enumerate(["#ff5f57", "#febc2e", "#28c840"]):
        bd.ellipse((22 + i * 26, 15, 38 + i * 26, 31), fill=rgb(c))
        bf = font("semi", 20)
    url = "hsw365.net/products/" + P["handle"]
    url = url if len(url) < 46 else url[:44] + "…"
    bd.text((110, 11), url, font=bf, fill=(255, 255, 255, 170))
    frame.alpha_composite(rounded(bar, 0), (0, 0))
    frame = rounded(frame, 40)
    cv.alpha_composite(frame, (fx, fy))
    # feature chips
    y = fy + fh + (54 if story else 26)
    cf = font("semi", 27 if not story else 30)
    chips = C["features"][:3]
    widths = [d.textlength(c, font=cf) + 56 for c in chips]
    gap = 14
    total = sum(widths) + gap * (len(chips) - 1)
    if total > W - 80:
        cf = font("semi", 23)
        widths = [d.textlength(c, font=cf) + 44 for c in chips]
        total = sum(widths) + gap * (len(chips) - 1)
    x = (W - total) / 2
    for c, w in zip(chips, widths):
        h = cf.size + 30
        overlay_rect(cv, (x, y, x + w, y + h), h // 2, fill=(255, 255, 255, 22), outline=rgb(pal["a1"], 170), width=2)
        d = ImageDraw.Draw(cv)
        d.text((x + (w - d.textlength(c, font=cf)) / 2, y + 13), c, font=cf, fill=(255, 255, 255, 235))
        x += w + gap
    # price + qr
    cv.alpha_composite(q, (W - q.width - 48, qy))
    pb_y = qy + q.height - 96
    pf = font("cond", 40)
    d.text((52, pb_y - 74), P["short"].upper(), font=pf, fill=(255, 255, 255, 200))
    price_block(cv, (52, pb_y), P, pal, True)
    footer(cv, P, pal, True, H - 40 if story else H - 36)
    return cv


def look_clean(W, H, P, C, pal, imgs, seed):
    cv = Image.new("RGBA", (W, H), (250, 250, 252, 255))
    cv.alpha_composite(radial(W, H, pal["a1"], int(W * 0.85), int(H * 0.12), int(W * 0.35), 60))
    d = ImageDraw.Draw(cv)
    story = H > W * 1.4
    corner_logo(cv, False, "tl", 80)
    tag = font("bold", 26)
    pill(cv, (W - 48 - d.textlength(C["kicker"], font=tag) - 56, 66), C["kicker"], tag, rgb(pal["a1"], 40),
         rgb(pal["ink"]), 28, 12)
    # product card
    cw = W - 120
    ch = int(H * (0.48 if story else 0.4))
    card = photo_card(imgs[0], cw, ch, 44)
    cy = 200 if story else 170
    shadowed(cv, card, (60, cy), 44, 46, (20, 20, 40, 60))
    y = cy + ch + (60 if story else 40)
    f, lines = fit(d, C["clean"], "cond", W - 120, 104 if story else 92, 2)
    y = draw_lines(cv, (60, y), lines, f, rgb("#0b0b10"), 0.95)
    y += 4
    rf = font("semi", 31 if story else 29)
    for b in C["bullets"][:3]:
        d.ellipse((60, y + 4, 60 + 34, y + 38), fill=rgb(pal["a1"]))
        d.line((70, y + 21, 77, y + 29), fill=(255, 255, 255, 255), width=4)
        d.line((77, y + 29, 89, y + 13), fill=(255, 255, 255, 255), width=4)
        ln = wrap(d, b, rf, W - 400)[0]
        d.text((112, y + 2), ln, font=rf, fill=rgb("#22222b"))
        y += rf.size + (26 if story else 20)
    q = qr_card(P["url"], 200 if story else 186, pal["a1"])
    qx, qy = W - q.width - 52, H - q.height - (80 if story else 52)
    shadowed(cv, q, (qx, qy), 20, 24, (0, 0, 0, 50))
    price_block(cv, (60, qy + q.height - 100), P, pal, False)
    d.text((60, qy + q.height - 150), "hsw365.net", font=font("bold", 30), fill=rgb("#5b5b6b"))
    footer(cv, P, pal, False, H - 44)
    return cv


def look_split(W, H, P, C, pal, imgs, seed):
    cv = Image.new("RGBA", (W, H), rgb(pal["bg"]))
    story = H > W * 1.4
    ph = int(H * 0.6)
    im = imgs[1] if len(imgs) > 1 else imgs[0]
    if white_bg(im):
        top = Image.new("RGBA", (W, ph), (245, 245, 248, 255))
        top.alpha_composite(radial(W, ph, pal["a1"], W // 2, ph // 2, int(W * 0.45), 90))
        p = contain(im.convert("RGB"), int(W * 0.86), int(ph * 0.86)).convert("RGBA")
        top.alpha_composite(p, ((W - p.width) // 2, (ph - p.height) // 2 + 30))
    else:
        top = photo_card(im, W, ph, 0)
    cv.alpha_composite(top, (0, 0))
    fade = Image.new("RGBA", (W, 420), (0, 0, 0, 0))
    for i in range(420):
        ImageDraw.Draw(fade).line((0, i, W, i), fill=rgb(pal["bg"], int(255 * (i / 420) ** 1.6)))
    cv.alpha_composite(fade, (0, ph - 420))
    corner_logo(cv, True, "tr", 82)
    d = ImageDraw.Draw(cv)
    y = ph - 60
    k = font("cond", 40)
    d.text((56, y), C["kicker"].upper(), font=k, fill=rgb(pal["a1"]))
    y += 56
    f, lines = fit(d, C["split"], "cond", W - 112, 150 if story else 124, 2, 84)
    if len(wrap(d, C["split"], f, W - 112)) > 2:
        f, lines = fit(d, C["split"], "cond", W - 112, 124, 3)
    y = draw_lines(cv, (56, y), lines, f, (255, 255, 255, 255), 0.9) + 6
    sf = font("semi", 32 if story else 29)
    for ln in wrap(d, C["sub"], sf, W - 380)[:3]:
        d.text((56, y + 12), ln, font=sf, fill=(255, 255, 255, 190))
        y += sf.size + 10
    q = qr_card(P["url"], 200 if story else 180, pal["a1"])
    qy = H - q.height - (70 if story else 46)
    cv.alpha_composite(q, (W - q.width - 48, qy))
    price_block(cv, (56, qy + q.height - 96), P, pal, True)
    footer(cv, P, pal, True, H - 36)
    return cv


def look_grid(W, H, P, C, pal, imgs, seed):
    cv = Image.new("RGBA", (W, H), rgb(pal["bg2"]))
    story = H > W * 1.4
    g = 14
    band = int(H * (0.3 if story else 0.26))
    tile_h = (H - band - g * 3) // 2
    tile_w = (W - g * 3) // 2
    views = []
    if len(imgs) >= 4:
        views = [cover(i.convert("RGB"), tile_w, tile_h) if not white_bg(i) else None for i in imgs[:4]]
        views = [v if v is not None else photo_card(imgs[k], tile_w, tile_h, 0) for k, v in enumerate(views)]
    else:  # one or two photos: two wide panels, the whole product up top and a close detail below
        wide = W - g * 2
        a = imgs[0]
        b = imgs[1] if len(imgs) > 1 else imgs[0]
        views = [photo_card(a, wide, tile_h, 0)]
        views.append(photo_card(b, wide, tile_h, 0) if b is not a else
                     cover(a.convert("RGB"), wide, tile_h, (0.5, 0.5), 1.6))
    pos = [(g, g), (g * 2 + tile_w, g), (g, g * 2 + tile_h + band), (g * 2 + tile_w, g * 2 + tile_h + band)]
    if len(views) == 2:
        pos = [(g, g), (g, g * 2 + tile_h + band)]
    for v, (x, y) in zip(views, pos):
        cv.alpha_composite(rounded(v.convert("RGBA"), 26), (x, y))
    by = g * 2 + tile_h
    bandim = lin_grad(W, band - g, pal["a1"], pal["a2"])
    cv.alpha_composite(bandim, (0, by))
    d = ImageDraw.Draw(cv)
    l1, l2 = C["grid"]
    f, lines = fit(d, l1, "cond", W - 380, 110 if story else 96, 1)
    draw_lines(cv, (56, by + int(band * 0.14)), lines, f, rgb(pal.get("on_a1", "#0b0b10")), 0.95)
    f2, lines2 = fit(d, l2, "cond", W - 380, f.size, 1)
    draw_lines(cv, (56, by + int(band * 0.14) + int(f.size * 0.95)), lines2, f2, (255, 255, 255, 255), 0.95)
    pf = font("black", 40)
    d.text((56, by + band - g - pf.size - int(band * 0.14)), f"{P['short']}  ·  {money(P['price'])}", font=pf,
           fill=rgb(pal.get("on_a1", "#0b0b10")))
    q = qr_card(P["url"], int(band * 0.62), pal["a2"])
    cv.alpha_composite(q, (W - q.width - 40, by + (band - g - q.height) // 2))
    t = logo_tile(70, True)
    cv.alpha_composite(t, (W - t.width - 30, H - t.height - 30))
    return cv


def look_spec(W, H, P, C, pal, imgs, seed):
    cv = Image.new("RGBA", (W, H), rgb(pal["bg"]))
    cv.alpha_composite(radial(W, H, pal["a2"], int(W * 0.1), int(H * 0.95), int(W * 0.5), 130))
    story = H > W * 1.4
    d = ImageDraw.Draw(cv)
    corner_logo(cv, True, "tl", 80)
    y = 190 if story else 165
    f, lines = fit(d, C["spec_title"], "cond", W - 112, 120 if story else 104, 2)
    y = draw_lines(cv, (56, y), lines, f, (255, 255, 255, 255), 0.92)
    im = imgs[2] if len(imgs) > 2 else imgs[0]
    pw = int(W * 0.86)
    phh = int(H * (0.38 if story else 0.3))
    card = photo_card(im, pw, phh, 34)
    cv.alpha_composite(card, ((W - pw) // 2, y + 40))
    y += phh + (84 if story else 60)
    nf = font("cond", 52 if story else 46)
    rf = font("semi", 31 if story else 28)
    for i, row in enumerate(C["spec"][:4]):
        d.rounded_rectangle((56, y, 56 + 70, y + 70), 18, fill=rgb(pal["a1"]))
        n = str(i + 1)
        d.text((56 + 35 - d.textlength(n, font=nf) / 2, y + 6), n, font=nf, fill=rgb(pal.get("on_a1", "#0b0b10")))
        lines = wrap(d, row, rf, W - 56 - 100 - (300 if i >= 2 else 60))[:2]
        ty = y + (35 - (len(lines) * (rf.size + 6)) / 2)
        for ln in lines:
            d.text((150, ty), ln, font=rf, fill=(255, 255, 255, 230))
            ty += rf.size + 6
        y += 70 + (34 if story else 18)
    q = qr_card(P["url"], 196 if story else 176, pal["a1"])
    qy = H - q.height - (70 if story else 44)
    cv.alpha_composite(q, (W - q.width - 48, qy))
    price_block(cv, (56, qy + q.height - 96), P, pal, True)
    footer(cv, P, pal, True, H - 36)
    return cv


def look_gift(W, H, P, C, pal, imgs, seed):
    cv = lin_grad(W, H, pal["soft1"], pal["soft2"], horizontal=False)
    story = H > W * 1.4
    d = ImageDraw.Draw(cv)
    # ribbon
    rb = rgb(pal["a1"])
    rx = int(W * 0.8)
    d.rectangle((rx, 0, rx + 46, H), fill=rb)
    corner_logo(cv, False, "tl", 80)
    y = 190 if story else 160
    k = font("bold", 30)
    d.text((56, y), C["kicker"].upper(), font=k, fill=rgb(pal["ink"]))
    y += 52
    f, lines = fit(d, C["gift"], "cond", W - 240, 132 if story else 112, 3)
    y = draw_lines(cv, (56, y + 30), lines, f, rgb(pal["ink"]), 0.92)
    cw = int(W * 0.8)
    chh = int(H * (0.42 if story else 0.33))
    card = photo_card(imgs[0], cw, chh, 40)
    ry = y + 48 + chh // 2 - 23
    d.rectangle((0, ry, W, ry + 46), fill=rb)
    shadowed(cv, card, ((W - cw) // 2, y + 48), 40, 44, (40, 0, 30, 80))
    y += chh + 82
    sf = font("semi", 31)
    for ln in wrap(d, C["gift_sub"], sf, W - 380)[:2]:
        d.text((56, y + 10), ln, font=sf, fill=rgb(pal["ink"], 220))
        y += sf.size + 8
    q = qr_card(P["url"], 190 if story else 172, pal["a1"])
    qy = H - q.height - (70 if story else 44)
    shadowed(cv, q, (W - q.width - 48, qy), 20, 24, (0, 0, 0, 60))
    price_block(cv, (56, qy + q.height - 96), P, pal, False)
    footer(cv, P, pal, False, H - 40)
    return cv


LOOK_FN = {"launch": look_launch, "clean": look_clean, "split": look_split, "grid": look_grid, "spec": look_spec,
           "gift": look_gift}


# ---------- product + captions ----------
def fetch(store, handle):
    r = requests.get(f"https://{store}/products/{handle}.js", timeout=30, headers={"User-Agent": "iRun/1.0"})
    r.raise_for_status()
    j = r.json()
    v = next((x for x in j["variants"] if x.get("available")), j["variants"][0])
    imgs = ["https:" + u if u.startswith("//") else u for u in j.get("images", [])]
    return {"title": j["title"], "price": v["price"] / 100,
            "compare": (v.get("compare_at_price") or 0) / 100, "images": imgs}


def load_images(urls, n=4):
    out = []
    for u in urls[:n]:
        try:
            big = re.sub(r"(\.\w+)(\?|$)", r"_1600x\1\2", u, count=1) if "cdn.shopify" in u else u
            r = requests.get(big, timeout=60)
            if not r.ok:
                r = requests.get(u, timeout=60)
            out.append(Image.open(io.BytesIO(r.content)).convert("RGB"))
        except Exception as e:  # noqa: BLE001
            print(f"  image skipped: {e}", file=sys.stderr)
    return out


def caption(P, C, look):
    hook = {"launch": " ".join(C["launch"]), "clean": C["clean"], "split": C["split"], "grid": " ".join(C["grid"]),
            "spec": C["spec_title"], "gift": C["gift"]}[look]
    hook = hook[0] + hook[1:].lower() if hook.isupper() else hook
    price = money(P["price"])
    tags = " ".join("#" + t for t in C["hashtags"])
    fine = f"\n{P['fine']}" if P.get("fine") else ""
    return (f"{hook}\n\n{C['sub']}\n\n{P['short']}, {price}. Scan the QR in the post or shop "
            f"hsw365.net/products/{P['handle']} (link in bio).{fine}\n\n{tags}")


def build(handle, cfg, local=None, seed=7):
    C = cfg["products"][handle]
    pal = C["palette"]
    store = cfg.get("store", "hsw365.net")
    if local:
        src = os.path.join(local, f"shop-{handle}", "product.jpg")
        imgs = [Image.open(src).convert("RGB")] if os.path.exists(src) else [Image.new("RGB", (900, 900), "white")]
        live = {"title": C["short"], "price": C.get("test_price", 21.99), "compare": 0}
    else:
        live = fetch(store, handle)
        urls = live["images"]
        if C.get("use_images"):  # skip supplier photos that print claims the product page doesn't make
            urls = [urls[i] for i in C["use_images"] if i < len(urls)] or urls[:1]
        imgs = load_images(urls, 4)
        if not imgs:
            raise SystemExit(f"{handle}: no product photos could be loaded")
    P = {"handle": handle, "short": C["short"], "title": live["title"], "price": live["price"],
         "compare": live.get("compare") or 0, "url": f"https://{store}/products/{handle}",
         "cta": C.get("cta", "Shop now"), "fine": C.get("fine", "")}
    out = os.path.join(OUT, handle)
    os.makedirs(out, exist_ok=True)
    caps = {}
    for li, look in enumerate(LOOKS):
        for size, (W, H) in SIZES.items():
            cv = LOOK_FN[look](W, H, P, C, pal, imgs, seed + li * 13)
            name = f"{look}-{size}.png"
            cv.convert("RGB").save(os.path.join(out, name), "PNG", optimize=True)
            caps[name] = caption(P, C, look)
    meta = {"product": P["title"], "price": P["price"], "compare_at": P["compare"] or None, "url": P["url"],
            "ads": caps}
    json.dump(meta, open(os.path.join(out, "captions.json"), "w"), indent=2, ensure_ascii=False)
    print(json.dumps({"product": P["title"], "price": money(P["price"]), "ads": len(caps), "dir": out}))
    return meta


def index_page(done):
    rows = []
    for h, m in done.items():
        cards = "".join(
            f'<figure><img loading="lazy" src="{h}/{n}" alt="{html.escape(m["product"])} {n}"><figcaption>'
            f'{html.escape(n)}</figcaption></figure>' for n in m["ads"])
        rows.append(f'<section><h2>{html.escape(m["product"])} <span>{money(m["price"])}</span></h2>'
                    f'<a href="{m["url"]}">{m["url"]}</a><div class="g">{cards}</div></section>')
    page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>iRun Product Batch | HSW365 Media</title><meta name=robots content=noindex>"
            "<style>body{margin:0;background:#0b0b10;color:#f4f4f8;font:15px Inter,system-ui,sans-serif}"
            "main{max-width:1200px;margin:0 auto;padding:28px 18px}h1{font-size:34px}h2{margin:34px 0 4px}h2 span{color:#22d3ee}"
            "a{color:#8b8ba2}.g{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:12px;margin-top:12px}"
            "figure{margin:0}img{width:100%;border-radius:10px;display:block}figcaption{color:#8b8ba2;font-size:12px;margin-top:4px}"
            "</style><main><h1>iRun Product Batch</h1><p>Every ad: live store price, HSW365 Media logo, QR to the product page."
            "</p>" + "".join(rows) + "</main>")
    open(os.path.join(OUT, "index.html"), "w").write(page)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("handles", nargs="*")
    ap.add_argument("--local", help="test with local product photos, no network")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    cfg = json.load(open(CONFIG))
    handles = a.handles or list(cfg["products"])
    done = {}
    for h in handles:
        try:
            done[h] = build(h, cfg, a.local, a.seed)
        except Exception as e:  # noqa: BLE001  one bad product never stops the batch
            print(f"{h}: failed: {e}", file=sys.stderr)
    if not a.local:
        for h in cfg["products"]:  # keep earlier products on the index page
            p = os.path.join(OUT, h, "captions.json")
            if h not in done and os.path.exists(p):
                done[h] = json.load(open(p))
        index_page(done)
    if not done:
        sys.exit(1)


if __name__ == "__main__":
    __import__("budget").preflight("product_batch")  # iRun credit check: no surprise limits before a big job
    main()
