"""iRun Slideshows: the viral slideshow formats, built as Instagram carousels for every product and service.

  python engine/slideshow.py                      every item in config/slideshow.json
  python engine/slideshow.py sculpt calltwin      some items
  python engine/slideshow.py --offline            no network: drawn stand-in photos (layout tests; the gate rejects them)

The formats (the slideshow styles that keep winning on short-form feeds, rebuilt for Instagram carousels, 4:5):
  list         hook slide -> 3-4 numbered points, one photo each -> product reveal -> end card
  hottake      "Unpopular opinion:" hook -> 3 slides on what most people get wrong -> reveal -> end card
  beforeafter  2-slide before/after (the top performer) -> end card
  howto        "How to ..." hook -> numbered steps -> reveal -> end card
  story        "POV:" hook -> the scene, slide by slide -> reveal -> end card
Every slide is a real-looking phone photo (free Pollinations render, cached in the repo, watermark cropped) with
native slideshow text: white caption boxes on the hook, outlined white text on the body slides. Every slide carries
the HSW365 Media logo. The end card has the live price and a QR straight to the product page or sign-up page.
Products read their live price from the store; services copy theirs from config/service_ads.json (the live pages).
Nothing here posts. Each carousel is graded (size, sharpness, logo on every slide, QR decodes to the exact link);
passing ones are listed in assets/ads/slideshows/ready.json with their caption.
Output: assets/ads/slideshows/<item>/<format>/01.jpg ... + caption.txt + report.json, and an index.html gallery.
"""
import argparse
import html
import json
import os
import random
import re
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import service_batch as sb  # noqa: E402  (logo tile, QR, free image generator)

CONFIG = os.path.join(ROOT, "config", "slideshow.json")
PRODUCTS = os.path.join(ROOT, "config", "product_batch.json")
SERVICES = os.path.join(ROOT, "config", "service_ads.json")
FONTS = os.path.join(ROOT, "assets", "fonts")
OUT = os.path.join(ROOT, "assets", "ads", "slideshows")
W, H = 1080, 1350
OFFLINE = False
CTA = {"product": "SCAN TO SHOP", "service": "SCAN TO SIGN UP"}


# ---------------------------------------------------------------- basics
def font(kind, size):
    files = {"black": "Inter-ExtraBold.otf", "bold": "Inter-Bold.otf", "semi": "Inter-SemiBold.otf",
             "cond": "BarlowCondensed-ExtraBold.ttf"}
    return ImageFont.truetype(os.path.join(FONTS, files[kind]), int(size))


def rgb(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def money(x):
    return f"${x:,.0f}" if float(x).is_integer() else f"${x:,.2f}"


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
    # no one-word last line when it can be helped
    if len(lines) >= 2 and len(lines[-1].split()) == 1 and len(lines[-2].split()) > 2:
        a = lines[-2].split()
        lines[-2], lines[-1] = " ".join(a[:-1]), a[-1] + " " + lines[-1]
    return lines


def fit(d, text, kind, width, size, max_lines, min_size=40):
    while size > min_size:
        f = font(kind, size)
        lines = wrap(d, text, f, width)
        if len(lines) <= max_lines and all(d.textlength(l, font=f) <= width for l in lines):
            return f, lines
        size -= 4
    f = font(kind, min_size)
    return f, wrap(d, text, f, width)


def cover(im, w, h, focus=(0.5, 0.42), zoom=1.0):
    s = max(w / im.width, h / im.height) * zoom
    im = im.resize((max(w, int(im.width * s + .5)), max(h, int(im.height * s + .5))), Image.LANCZOS)
    x = int((im.width - w) * focus[0])
    y = int((im.height - h) * focus[1])
    return im.crop((x, y, x + w, y + h))


def rounded_mask(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255)
    return m


def shadow(cv, box, r, blur=26, alpha=120):
    sh = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(box, r, fill=(0, 0, 0, alpha))
    cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)))


# ---------------------------------------------------------------- photos
def stand_in(seed, accent):
    """Offline layout stand-in only: a soft colour field. The gate rejects carousels made from these."""
    rnd = random.Random(seed)
    a = np.array(rgb(accent[0])[:3], float)
    b = np.array([rnd.randint(20, 70)] * 3, float)
    yy = np.linspace(0, 1, H)[:, None, None]
    arr = (b + (a - b) * 0.35 * yy).repeat(W, 1)
    arr += np.random.default_rng(seed).normal(0, 6, arr.shape)
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB")


def photo_path(item_id, key):
    d = os.path.join(OUT, item_id, "photos")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{key}.jpg")


def make_photo(cfg, item_id, key, prompt, seed, all_shots=None):
    """A real-looking phone photo for one slide. Cached under assets/ads/slideshows/<item>/photos/."""
    out = photo_path(item_id, key)
    if os.path.exists(out) and os.path.getsize(out) > 30000:
        return out, "cache"
    if OFFLINE:
        return None, "offline"
    people = any(w in prompt for w in (" adult", "man ", "woman", "owner", "contractor", "crew", "team", "stylist",
                                       "customers", "clients", "homeowner"))
    full = f"{prompt}, {cfg['people'] + ', ' if people else ''}{cfg['look']}"
    import studio
    best, best_sharp = None, -1
    for k in range(3):  # up to 3 different renders; keep the first that passes (quality + shows its shot)
        tmp = out + f".try{k}.jpg"
        p, src = sb.generate(full, seed + 101 * k, 1080, 1350, tmp)
        print(f"[slideshow]   photo {item_id}/{key}: {src}", flush=True)
        if not p:
            continue
        im = Image.open(p).convert("RGB")
        if src == "pollinations" and not os.environ.get("POLLINATIONS_TOKEN"):
            im = im.crop((0, 0, im.width, int(im.height * 0.945)))  # free tier watermark sits on the bottom edge
        im.save(tmp, "JPEG", quality=93)
        ok, m = studio.still_quality(tmp, 432, 540)
        if ok and all_shots:  # free CLIP: the photo must fit its own line better than the item's other shots
            seen, jm = studio.judge_scene(tmp, prompt, list(all_shots))
            print(f"[slideshow]     judge {item_id}/{key}: {jm}", flush=True)
            if seen is False:
                ok = False
                m["sharp"] = m.get("sharp", 0) * 0.5  # a sharp photo of the wrong thing ranks below a match
        if m.get("sharp", 0) > best_sharp:
            best, best_sharp = tmp, m.get("sharp", 0)
        if ok:
            best = tmp
            break
    if not best:
        return None, "failed"
    Image.open(best).convert("RGB").save(out, "JPEG", quality=92)
    for k in range(3):
        t = out + f".try{k}.jpg"
        if os.path.exists(t):
            os.remove(t)
    return out, "pollinations"


def grade(im):
    """A light, phone-camera grade: a touch of contrast and warmth, soft vignette."""
    im = ImageEnhance.Contrast(im).enhance(1.06)
    im = ImageEnhance.Color(im).enhance(1.04)
    arr = np.asarray(im).astype(np.float32)
    arr[..., 0] *= 1.02
    arr[..., 2] *= 0.98
    yy, xx = np.mgrid[0:im.height, 0:im.width]
    r = np.sqrt(((xx - im.width / 2) / (im.width * .75)) ** 2 + ((yy - im.height / 2) / (im.height * .75)) ** 2)
    arr *= (1 - 0.22 * np.clip(r - 0.35, 0, 1))[..., None]
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB")


def scrim(cv, top=0.0, bottom=0.0):
    """Darken the top and/or bottom so text reads on any photo."""
    arr = np.zeros((H, 1, 4), np.uint8)
    for y in range(H):
        t = y / H
        a = 0
        if top:
            a = max(a, top * max(0, 1 - t / 0.55))
        if bottom:
            a = max(a, bottom * max(0, (t - 0.45) / 0.55))
        arr[y, 0, 3] = int(255 * a)
    cv.alpha_composite(Image.fromarray(arr.repeat(W, 1), "RGBA"))


# ---------------------------------------------------------------- text styles
def box_lines(cv, text, y, size=62, max_lines=4, fill=(255, 255, 255, 255), ink=(10, 10, 12, 255), width=900,
              first=None):
    """The native slideshow caption: each line in its own rounded white box, centered. Returns the bottom y."""
    d = ImageDraw.Draw(cv)
    f, lines = fit(d, text, "bold", width - 60, size, max_lines)
    pad_x, pad_y, gap = int(f.size * .42), int(f.size * .2), int(f.size * .02)
    lh = int(f.size * 1.18)
    for i, ln in enumerate(lines):
        tw = d.textlength(ln, font=f)
        bw, bh = int(tw + 2 * pad_x), lh + 2 * pad_y - int(f.size * .18)
        x0 = (W - bw) // 2
        bg, fg = (first if (first and i == 0) else (fill, ink))
        d.rounded_rectangle((x0, y, x0 + bw, y + bh), int(f.size * .32), fill=bg)
        d.text((W / 2, y + bh / 2), ln, font=f, fill=fg, anchor="mm")
        y += bh - gap
    return y


def outline_lines(cv, text, y, size=70, max_lines=4, width=920, fill=(255, 255, 255, 255)):
    """White text with a heavy black outline, centered (the body-slide style)."""
    d = ImageDraw.Draw(cv)
    f, lines = fit(d, text, "black", width, size, max_lines)
    lh = int(f.size * 1.14)
    sh = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    for i, ln in enumerate(lines):
        sd.text((W / 2, y + i * lh + 6), ln, font=f, fill=(0, 0, 0, 150), anchor="ma")
    cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
    for i, ln in enumerate(lines):
        d.text((W / 2, y + i * lh), ln, font=f, fill=fill, anchor="ma",
               stroke_width=max(4, f.size // 11), stroke_fill=(0, 0, 0, 255))
    return y + len(lines) * lh


def tag(cv, text, xy, accent, size=34, anchor="mm", dark_ink=False):
    d = ImageDraw.Draw(cv)
    f = font("black", size)
    tw = d.textlength(text, font=f)
    w, h = int(tw + size * 1.2), int(size * 1.7)
    x, y = xy
    if anchor == "mm":
        x, y = x - w // 2, y - h // 2
    shadow(cv, (x, y + 4, x + w, y + h + 4), h // 2, blur=12, alpha=90)
    g = Image.new("RGBA", (w, h))
    a, b = np.array(rgb(accent[0]), float), np.array(rgb(accent[1]), float)
    t = np.linspace(0, 1, w)[None, :, None]
    g = Image.fromarray((a + (b - a) * t).repeat(h, 0).astype(np.uint8), "RGBA")
    cv.paste(g, (x, y), rounded_mask(w, h, h // 2))
    ink = (12, 12, 16, 255) if dark_ink else (255, 255, 255, 255)
    d.text((x + w / 2, y + h / 2 + 1), text, font=f, fill=ink, anchor="mm")
    return (x, y, x + w, y + h)


def luminance(hexc):
    r, g, b = rgb(hexc)[:3]
    return 0.299 * r + 0.587 * g + 0.114 * b


def logo_bug(cv, h=62, corner="tr"):
    lg = sb.logo_tile(h)
    x = W - lg.width - 34 if corner == "tr" else 34
    shadow(cv, (x, 34, x + lg.width, 34 + lg.height), 18, blur=14, alpha=110)
    cv.alpha_composite(lg, (x, 34))


def swipe_hint(cv):
    d = ImageDraw.Draw(cv)
    f = font("semi", 30)
    t = "swipe  \u2192"
    tw = d.textlength(t, font=f)
    x, y = (W - tw - 56) // 2, H - 110
    d.rounded_rectangle((x, y, x + tw + 56, y + 58), 29, fill=(0, 0, 0, 120))
    d.text((W / 2, y + 30), t, font=f, fill=(255, 255, 255, 235), anchor="mm")


# ---------------------------------------------------------------- slides
def base(photo, zoom=1.0, focus=(0.5, 0.42)):
    return grade(cover(photo, W, H, focus, zoom)).convert("RGBA")


def slide_hook(photo, I, text, fmt):
    cv = base(photo, 1.02)
    scrim(cv, top=0.55)
    a1, a2 = I["accent"]
    if fmt == "hottake" and text.lower().startswith("unpopular opinion:"):
        y = 210
        tag(cv, "UNPOPULAR OPINION", (W // 2, y), I["accent"], size=36, dark_ink=luminance(a1) > 150)
        rest = text.split(":", 1)[1].strip()
        box_lines(cv, rest[:1].upper() + rest[1:], y + 70, size=64)
    elif fmt == "story" and text.startswith("POV:"):
        box_lines(cv, text, 200, size=64, first=(rgb(a1), (12, 12, 16, 255) if luminance(a1) > 150 else (255, 255, 255, 255)))
    else:
        box_lines(cv, text, 200, size=66)
    swipe_hint(cv)
    logo_bug(cv)
    return cv


def slide_point(photo, I, text, label=None, k=0):
    cv = base(photo, 1.0 + 0.04 * (k % 3), (0.5, 0.35 + 0.08 * (k % 3)))
    scrim(cv, top=0.5)
    y = 230
    if label:
        tag(cv, label, (W // 2, y), I["accent"], size=38, dark_ink=luminance(I["accent"][0]) > 150)
        y += 70
    outline_lines(cv, text, y, size=72)
    logo_bug(cv)
    return cv


def slide_beforeafter(photo, I, text, label):
    cv = base(photo, 1.02)
    scrim(cv, top=0.5)
    accent = ["#ffffff", "#e5e7eb"] if label == "BEFORE" else I["accent"]
    dark = label == "BEFORE" or luminance(I["accent"][0]) > 150
    tag(cv, label, (W // 2, 210), accent, size=40, dark_ink=dark)
    box_lines(cv, text, 290, size=62)
    if label == "BEFORE":
        swipe_hint(cv)
    logo_bug(cv)
    return cv


def product_card(cv, I, P, prod_img, box):
    """White card: product photo (or the service's chips), name, live price."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    shadow(cv, (x0, y0 + 14, x1, y1 + 14), 44, blur=34, alpha=140)
    card = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    cd = ImageDraw.Draw(card)
    a1, a2 = I["accent"]
    if prod_img is not None:
        ph = int(h * 0.70)
        pim = prod_img.convert("RGB")
        s = min((w - 40) / pim.width, (ph - 30) / pim.height)
        pim = pim.resize((int(pim.width * s), int(pim.height * s)), Image.LANCZOS)
        card.paste(pim, ((w - pim.width) // 2, 24 + (ph - 30 - pim.height) // 2))
        ty = ph + 6
    else:
        ty = 46
        f = font("semi", 34)
        for c in I["chips"][:3]:
            tw = cd.textlength(c, font=f)
            bx = (w - tw - 80) // 2
            cd.rounded_rectangle((bx, ty, bx + tw + 80, ty + 64), 32, fill=rgb(a1, 40), outline=rgb(a1), width=3)
            cd.ellipse((bx + 22, ty + 25, bx + 36, ty + 39), fill=rgb(a1))
            cd.text((bx + 48 + tw / 2, ty + 33), c, font=f, fill=(15, 18, 30), anchor="mm")
            ty += 84
        ty += 10
    f, lines = fit(cd, I["name"], "black", w - 60, 50, 2, 30)
    for ln in lines:
        cd.text((w / 2, ty), ln, font=f, fill=(12, 14, 22), anchor="ma")
        ty += int(f.size * 1.12)
    pf = font("black", 36)
    pt = P["price_label"]
    pw = cd.textlength(pt, font=pf) + 50
    g = Image.new("RGBA", (int(pw), 58))
    a, b = np.array(rgb(a1), float), np.array(rgb(a2), float)
    t = np.linspace(0, 1, int(pw))[None, :, None]
    g = Image.fromarray((a + (b - a) * t).repeat(58, 0).astype(np.uint8), "RGBA")
    card.paste(g, (int((w - pw) // 2), ty + 8), rounded_mask(int(pw), 58, 29))
    cd.text((w / 2, ty + 38), pt, font=pf, fill=(12, 12, 16) if luminance(a1) > 150 else (255, 255, 255), anchor="mm")
    cv.paste(card, (x0, y0), rounded_mask(w, h, 44))


def slide_reveal(photo, I, P, text, prod_img):
    cv = base(photo, 1.08)
    cv = cv.filter(ImageFilter.GaussianBlur(3))
    scrim(cv, top=0.55, bottom=0.25)
    yb = box_lines(cv, text, 150, size=54, max_lines=4, width=980)
    ch = 680 if prod_img is not None else 500
    top = max(yb + 50, (H - ch) // 2 + 120)
    top = min(top, H - ch - 70)
    product_card(cv, I, P, prod_img, (150, top, W - 150, top + ch))
    logo_bug(cv)
    return cv


def slide_end(photo, I, P):
    cv = base(photo, 1.12).filter(ImageFilter.GaussianBlur(14)).convert("RGBA")
    cv.alpha_composite(Image.new("RGBA", cv.size, (6, 8, 14, 120)))
    a1, a2 = I["accent"]
    x0, y0, x1, y1 = 120, 120, W - 120, H - 120
    shadow(cv, (x0, y0 + 16, x1, y1 + 16), 50, blur=36, alpha=150)
    w, h = x1 - x0, y1 - y0
    card = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    cd = ImageDraw.Draw(card)
    # accent strip
    g = np.array(rgb(a1), float), np.array(rgb(a2), float)
    t = np.linspace(0, 1, w)[None, :, None]
    card.paste(Image.fromarray((g[0] + (g[1] - g[0]) * t).repeat(14, 0).astype(np.uint8), "RGBA"), (0, 0))
    f, lines = fit(cd, I["name"], "black", w - 100, 64, 2, 36)
    ty = 70
    for ln in lines:
        cd.text((w / 2, ty), ln, font=f, fill=(12, 14, 22), anchor="ma")
        ty += int(f.size * 1.1)
    pf = font("bold", 40)
    cd.text((w / 2, ty + 12), P["price_label"], font=pf, fill=rgb(a1) if luminance(a1) < 170 else (20, 24, 36), anchor="ma")
    qs = 420
    q = sb.qr_img(P["link"], qs)
    qy = ty + 90
    cd.rounded_rectangle(((w - qs) // 2 - 14, qy - 14, (w + qs) // 2 + 14, qy + qs + 14), 40, outline=rgb(a1), width=6)
    card.alpha_composite(q, ((w - qs) // 2, qy))
    cf = font("black", 40)
    cd.text((w / 2, qy + qs + 46), CTA[I["kind"]], font=cf, fill=(12, 14, 22), anchor="ma")
    cd.text((w / 2, qy + qs + 102), "or tap the link in bio", font=font("semi", 32), fill=(90, 96, 110), anchor="ma")
    lg = sb.logo_tile(92)
    card.alpha_composite(lg, ((w - lg.width) // 2, h - lg.height - 40))
    cv.paste(card, (x0, y0), rounded_mask(w, h, 50))
    return cv


# ---------------------------------------------------------------- items
def load_item(item_id, it, products, services):
    """Brief: name, accent, live price, link, chips, product photos, hashtags."""
    if it["kind"] == "product":
        C = products["products"][it["ref"]]
        store = products.get("store", "hsw365.net")
        link = f"https://{store}/products/{it['ref']}"
        price, imgs = None, []
        if not OFFLINE:
            import product_batch as pb
            try:
                live = pb.fetch(store, it["ref"])
                price = live["price"]
                imgs = pb.load_images(live["images"], n=4)
            except Exception as e:  # noqa: BLE001
                raise SystemExit(f"{item_id}: could not read the live product page ({e})")
        if not imgs:
            local = os.path.join(ROOT, "content", "shots", "shop-" + it["ref"][:44], "product.jpg")
            if os.path.exists(local):
                imgs = [Image.open(local).convert("RGB")]
        label = money(price) if price is not None else "$-"
        tags = it.get("hashtags") or C.get("hashtags", [])
        tags = ["#" + t.lstrip("#") for t in tags] + ["#hsw365net", "#hsw365media"]
        return {"kind": "product", "name": it.get("name") or C["short"], "accent": it.get("accent") or [C["palette"]["a1"], C["palette"]["a2"]],
                "link": link, "price": price, "price_label": label, "imgs": imgs, "fine": C.get("fine", ""),
                "chips": C.get("features", []), "tags": tags}
    sv = services["services"]
    S = sv[it["ref"]] if isinstance(sv, dict) else next(x for x in sv if x["id"] == it["ref"])
    return {"kind": "service", "name": S["name"], "accent": S["accent"], "link": S["link"], "price": None,
            "price_label": S["price"], "imgs": [], "fine": "", "chips": S["chips"], "tags": S["tags"]}


def caption(I, c):
    hook = c.get("hook") or c["before"][0]
    if c["fmt"] == "beforeafter":
        body = f"{c['before'][0]}\n{c['after'][0]}"
    else:
        body = c["reveal"].replace("{price}", I["price_label"])
    act = "shop" if I["kind"] == "product" else "sign up"
    fine = f"\n\n{I['fine']}" if I["fine"] else ""
    tags = " ".join(dict.fromkeys(I["tags"]))
    return (f"{hook}\n\n{body}\n\n{I['name']}, {I['price_label']}. Scan the QR on the last slide or tap the link in bio "
            f"to {act}.{fine}\n\n{tags}")


def resolve(cfg, item_id, it, I, key, seed, log):
    """A slide photo: 'product:N' is the live store photo N; anything else is a generated phone photo."""
    if key.startswith("product:"):
        n = int(key.split(":")[1])
        if I["imgs"]:
            im = I["imgs"][min(n, len(I["imgs"]) - 1)]
            # a store photo full-bleed: put it on a soft blurred bed of itself so it reads as a photo, not a sticker
            bed = cover(im, W, H).filter(ImageFilter.GaussianBlur(30))
            bed = ImageEnhance.Brightness(bed).enhance(0.75)
            fg = im.copy()
            s = min((W - 200) / fg.width, (H - 560) / fg.height)
            fg = fg.resize((int(fg.width * s), int(fg.height * s)), Image.LANCZOS)
            bed = bed.convert("RGBA")
            x, y = (W - fg.width) // 2, H - fg.height - 100
            shadow(bed, (x, y + 10, x + fg.width, y + fg.height + 10), 30, blur=28, alpha=130)
            bed.paste(fg, (x, y), rounded_mask(fg.width, fg.height, 30))
            return bed.convert("RGB"), True
        key = next(iter(it["photos"]))
    p, src = make_photo(cfg, item_id, key, it["photos"][key], seed + sum(map(ord, key)), it["photos"].values())
    log.setdefault("photos", {})[key] = src
    if not p:
        return stand_in(seed + len(key), I["accent"]), False
    return Image.open(p).convert("RGB"), src != "offline"


def build_carousel(cfg, item_id, it, I, c, idx):
    fmt = c["fmt"]
    seed = 7000 + idx * 37 + sum(map(ord, item_id))
    log = {"item": item_id, "fmt": fmt}
    real = []

    def ph(key):
        im, ok = resolve(cfg, item_id, it, I, key, seed, log)
        real.append(ok)
        return im

    slides = []
    if fmt == "beforeafter":
        slides.append(slide_beforeafter(ph(c["before"][1]), I, c["before"][0], "BEFORE"))
        slides.append(slide_beforeafter(ph(c["after"][1]), I, c["after"][0], "AFTER"))
    else:
        slides.append(slide_hook(ph(c["photo"]), I, c["hook"], fmt))
        for k, (text, key) in enumerate(c["slides"]):
            label = {"list": f"#{k + 1}", "howto": f"STEP {k + 1}"}.get(fmt)
            slides.append(slide_point(ph(key), I, text.replace("{price}", I["price_label"]), label, k))
        last_photo = c["slides"][-1][1]
        prod = I["imgs"][0] if I["imgs"] else None
        reveal_key = c["photo"] if last_photo.startswith("product:") else last_photo
        slides.append(slide_reveal(ph(reveal_key), I, I, c["reveal"].replace("{price}", I["price_label"]), prod))
    slides.append(slide_end(ph(c.get("photo") or c["after"][1]), I, I))
    od = os.path.join(OUT, item_id, fmt)
    os.makedirs(od, exist_ok=True)
    for f in os.listdir(od):
        os.remove(os.path.join(od, f))
    names = []
    for n, s in enumerate(slides, 1):
        name = f"{n:02d}.jpg"
        s.convert("RGB").save(os.path.join(od, name), "JPEG", quality=92, optimize=True)
        names.append(name)
    cap = caption(I, c)
    open(os.path.join(od, "caption.txt"), "w").write(cap + "\n")
    rep = gate(od, names, I["link"], all(real))
    rep.update(log=log, link=I["link"], price=I["price_label"], name=I["name"])
    json.dump(rep, open(os.path.join(od, "report.json"), "w"), indent=1)
    return {"item": item_id, "fmt": fmt, "dir": os.path.relpath(od, ROOT), "slides": names, "caption": cap,
            "passed": rep["passed"], "score": rep["score"], "link": I["link"], "price": I["price_label"],
            "name": I["name"]}


# ---------------------------------------------------------------- gate
def gate(od, names, link, real_photos):
    import studio
    rep = studio.Report(os.path.basename(od), "slideshow")
    rep.check("real photos on every slide", real_photos, real_photos, True)
    rep.check("slide count", 3 <= len(names) <= 10, len(names), "3-10 (Instagram carousel)")
    for n in names:
        im = Image.open(os.path.join(od, n)).convert("RGB")
        rep.check(f"{n}: size", im.size == (W, H), list(im.size), [W, H])
        sp = studio.sharpness(im)
        rep.check(f"{n}: crisp", sp >= 60, round(sp, 1), ">= 60", hard=False)
        region = (0, int(H * 0.6), W, H) if n == names[-1] else (W - 260, 0, W, 200)
        s, _ = studio.logo_score(im, region=region, heights=range(56, 124, 6))
        rep.check(f"{n}: HSW365 Media logo", s >= 0.62, s, ">= 0.62 match")
    end = Image.open(os.path.join(od, names[-1])).convert("RGB")
    studio.check_qr(rep, end, link, names[-1], region=(0, int(H * 0.3), W, H))
    rep.verdict()
    return rep.d


def index_page(done):
    rows = []
    for r in done:
        imgs = "".join(f'<img src="{html.escape(os.path.relpath(os.path.join(ROOT, r["dir"], s), OUT))}" loading="lazy">'
                       for s in r["slides"])
        badge = "pass" if r["passed"] else "reject"
        rows.append(f'<section><h2>{html.escape(r["name"])} &middot; {r["fmt"]} <span class="{badge}">{badge} '
                    f'{r["score"]}</span></h2><div class="row">{imgs}</div><pre>{html.escape(r["caption"])}</pre></section>')
    page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>iRun Slideshows</title><style>body{font:15px system-ui;background:#0b0d12;color:#e5e7eb;margin:24px}"
            ".row{display:flex;gap:10px;overflow-x:auto}.row img{height:360px;border-radius:10px}"
            "pre{white-space:pre-wrap;color:#9ca3af}.pass{color:#22c55e}.reject{color:#ef4444}"
            "section{margin-bottom:36px}</style><h1>iRun Slideshows</h1>" + "".join(rows))
    open(os.path.join(OUT, "index.html"), "w").write(page)


def main():
    global OFFLINE
    ap = argparse.ArgumentParser()
    ap.add_argument("items", nargs="*")
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    OFFLINE = a.offline
    sb.OFFLINE = a.offline
    cfg = json.load(open(CONFIG))
    products, services = json.load(open(PRODUCTS)), json.load(open(SERVICES))
    ids = a.items or list(cfg["items"])
    os.makedirs(OUT, exist_ok=True)
    ready_p = os.path.join(OUT, "ready.json")
    ready = json.load(open(ready_p)) if os.path.exists(ready_p) else []
    done = []
    if not OFFLINE:  # make every missing photo first, a few at a time (each one is a slow free render)
        from concurrent.futures import ThreadPoolExecutor
        jobs = []
        for item_id in ids:
            it = cfg["items"][item_id]
            for n, (key, prompt) in enumerate(it["photos"].items()):
                if not os.path.exists(photo_path(item_id, key)):
                    jobs.append((item_id, key, prompt, 7000 + 37 * n + sum(map(ord, item_id)) + sum(map(ord, key)),
                                 list(it["photos"].values())))
        print(f"[slideshow] {len(jobs)} photos to make", flush=True)
        import studio
        studio.clip_ready()  # load the judge once, before the threads share it
        with ThreadPoolExecutor(max_workers=int(os.environ.get("IRUN_SLIDESHOW_WORKERS", "3"))) as ex:
            for f in [ex.submit(make_photo, cfg, *j) for j in jobs]:
                try:
                    f.result()
                except Exception as e:  # noqa: BLE001
                    print(f"[slideshow] photo failed: {e}", flush=True)
    for item_id in ids:
        it = cfg["items"][item_id]
        try:
            I = load_item(item_id, it, products, services)
        except SystemExit as e:
            print(f"[slideshow] {e}")
            continue
        for idx, c in enumerate(it["carousels"]):
            try:
                r = build_carousel(cfg, item_id, it, I, c, idx)
            except Exception as e:  # noqa: BLE001
                print(f"[slideshow] {item_id}/{c['fmt']} failed: {e}")
                continue
            done.append(r)
            print(f"[slideshow] {item_id}/{c['fmt']}: {'pass' if r['passed'] else 'reject'} {r['score']} "
                  f"({len(r['slides'])} slides)")
    keep = {(r["item"], r["fmt"]) for r in done}
    ready = [r for r in ready if (r["item"], r["fmt"]) not in keep] + [r for r in done if r["passed"]]
    json.dump(ready, open(ready_p, "w"), indent=1)
    allr = ready + [r for r in done if not r["passed"]]
    index_page(sorted(allr, key=lambda r: (r["item"], r["fmt"])))
    print(f"[slideshow] {sum(r['passed'] for r in done)}/{len(done)} carousels passed")


if __name__ == "__main__":
    __import__("budget").preflight("slideshow")  # iRun credit check: no surprise limits before a big job
    main()
