"""iRun plans flyer: warm editorial look that matches the iRun talking-head ad (cream, ink, iRun red),
a real frame of the iRun host, the three Content Engine plans and a QR straight to the iRun sign-up.

    python engine/plans_flyer.py   -> assets/flyers/irun-plans-{story,feed}.png
"""
import json
import os

import segno
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HF = os.path.join(ROOT, "assets", "hsw", "fonts")
IF = os.path.join(ROOT, "assets", "fonts")
OUT = os.path.join(ROOT, "assets", "flyers")
HOST = os.path.join(OUT, "src", "irun-host.jpg")
LOGO = os.path.join(OUT, "src", "hsw365media-logo.png")  # HSW365 Media shield, goes on every flyer
LINK = "https://hsw365.github.io/iRUN/#apply"

CREAM = (246, 239, 233)
CREAM2 = (238, 228, 219)
INK = (20, 11, 11)
RED = (239, 68, 68)
WHITE = (255, 255, 255)
GREY = (110, 98, 96)
LINE = (222, 209, 199)


def F(kind, size):
    path = {"x": os.path.join(HF, "barlow-condensed-latin-900-normal.woff2"),
            "b": os.path.join(HF, "barlow-condensed-latin-800-normal.woff2"),
            "ib": os.path.join(IF, "Inter-Bold.otf"),
            "ie": os.path.join(IF, "Inter-ExtraBold.otf"),
            "is": os.path.join(IF, "Inter-SemiBold.otf")}[kind]
    return ImageFont.truetype(path, size)


def plans():
    with open(os.path.join(ROOT, "config", "plans.json")) as f:
        ce = json.load(f)["content_engine"]
    return ce


def tw(d, text, fnt):
    b = d.textbbox((0, 0), text, font=fnt)
    return b[2] - b[0]


def shadow(img, box, radius, blur=28, off=(0, 18), alpha=70):
    x0, y0, x1, y1 = box
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0 + off[0], y0 + off[1], x1 + off[0], y1 + off[1]), radius,
                                         fill=(60, 20, 20, alpha))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)))


def rounded_photo(img, src, box, radius, cy=0.36):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    ph = ImageOps.fit(Image.open(src).convert("RGB"), (w, h), centering=(0.5, cy))
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=255)
    shadow(img, box, radius)
    img.paste(ph, (x0, y0), m)


def pill(img, xy, text, fnt, bg, fg, dot=None, pad=(26, 14)):
    d = ImageDraw.Draw(img)
    w = tw(d, text, fnt) + pad[0] * 2 + (30 if dot else 0)
    h = fnt.size + pad[1] * 2
    x, y = xy
    shadow(img, (x, y, x + w, y + h), h // 2, blur=14, off=(0, 8), alpha=55)
    d.rounded_rectangle((x, y, x + w, y + h), h // 2, fill=bg)
    tx = x + pad[0]
    if dot:
        r = 8
        cy = y + h // 2
        d.ellipse((tx, cy - r, tx + 2 * r, cy + r), fill=dot)
        tx += 30
    d.text((tx, y + h // 2), text, font=fnt, fill=fg, anchor="lm")
    return w, h


def brand(img, x, y, s=1.0):
    d = ImageDraw.Draw(img)
    m = int(64 * s)
    d.rounded_rectangle((x, y, x + m, y + m), int(16 * s), fill=RED)
    d.text((x + m / 2, y + m / 2 + 2), "i", font=F("ie", int(44 * s)), fill=WHITE, anchor="mm")
    d.text((x + m + int(18 * s), y + m / 2), "iRun", font=F("ie", int(46 * s)), fill=INK, anchor="lm")


def logo_tile(img, right, top, h):
    """HSW365 Media logo as its own black tile, top-right corner lockup."""
    lg = Image.open(LOGO).convert("RGB")
    pad = int(h * 0.09)
    ih = h - 2 * pad
    iw = int(lg.width * ih / lg.height)
    lg = lg.resize((iw, ih), Image.LANCZOS)
    w = iw + 2 * pad
    box = (right - w, top, right, top + h)
    shadow(img, box, int(h * 0.16), blur=16, off=(0, 10), alpha=60)
    ImageDraw.Draw(img).rounded_rectangle(box, int(h * 0.16), fill=(0, 0, 0))
    img.paste(lg, (right - w + pad, top + pad))


def plan_card(img, box, p, featured, s=1.0):
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = box
    r = int(26 * s)
    bg, fg, sub = (INK, WHITE, (205, 190, 186)) if featured else (WHITE, INK, GREY)
    shadow(img, box, r, blur=22, off=(0, 14), alpha=60 if featured else 35)
    d.rounded_rectangle(box, r, fill=bg, outline=None if featured else LINE, width=2)
    cx = (x0 + x1) // 2
    pad = int(30 * s)
    d.text((x0 + pad, y0 + pad), p["name"].upper(), font=F("b", int(40 * s)), fill=RED if featured else INK)
    price = p["price_label"]
    pf = F("x", int(108 * s))
    while tw(d, price, pf) > (x1 - x0) - 2 * pad and pf.size > 40:
        pf = F("x", pf.size - 4)
    py = y0 + pad + int(56 * s)
    d.text((x0 + pad, py), price, font=pf, fill=fg)
    d.text((x0 + pad, py + pf.size + int(4 * s)), p["unit"], font=F("is", int(26 * s)), fill=sub)
    ly = y1 - pad - int(84 * s)
    d.line((x0 + pad, ly, x1 - pad, ly), fill=(60, 44, 44) if featured else LINE, width=2)
    d.text((x0 + pad, ly + int(18 * s)), f"{p['posts']} posts", font=F("ie", int(36 * s)), fill=fg)
    d.text((x0 + pad, ly + int(60 * s)), "a month", font=F("is", int(24 * s)), fill=sub)
    if featured:
        tag = p["pace"]
        tf = F("ib", int(22 * s))
        w = tw(d, tag, tf) + int(32 * s)
        h = int(44 * s)
        tx, ty = x1 - pad - w, y0 + pad - int(2 * s)
        d.rounded_rectangle((tx, ty, tx + w, ty + h), h // 2, fill=RED)
        d.text((tx + w / 2, ty + h / 2), tag, font=tf, fill=WHITE, anchor="mm")
    else:
        d.text((x1 - pad, y0 + pad + int(6 * s)), p["pace"], font=F("ib", int(22 * s)), fill=GREY, anchor="ra")


def qr_tile(img, x, y, size):
    q = segno.make(LINK, error="m")
    tmp = os.path.join(OUT, "src", "_qr.png")
    q.save(tmp, scale=20, border=0, dark="#140b0b", light="#ffffff")
    qi = Image.open(tmp).convert("RGB").resize((size - 40, size - 40), Image.NEAREST)
    d = ImageDraw.Draw(img)
    shadow(img, (x, y, x + size, y + size), 24, blur=18, off=(0, 10), alpha=45)
    d.rounded_rectangle((x, y, x + size, y + size), 24, fill=WHITE)
    img.paste(qi, (x + 20, y + 20))
    os.remove(tmp)


PLANS = [
    {"key": "starter", "name": "Starter", "price_label": "$99", "unit": "per month", "posts": 30, "pace": "1 a day"},
    {"key": "growth", "name": "Growth", "price_label": "$200", "unit": "per month", "posts": 90, "pace": "3 a day"},
    {"key": "year", "name": "Full Year", "price_label": "$2,000", "unit": "one time, 12 months", "posts": 180, "pace": "6 a day"},
]


def check_plans():
    ce = plans()
    for p in PLANS:
        c = ce["plans"][p["key"]]
        assert c["posts_per_month"] == p["posts"], (p, c)
        assert c["cents"] == int(p["price_label"].strip("$").replace(",", "")) * 100, (p, c)


def bg(w, h):
    img = Image.new("RGBA", (w, h), CREAM + (255,))
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((w * 0.45, -h * 0.15, w * 1.35, h * 0.45), fill=(239, 68, 68, 40))
    gd.ellipse((-w * 0.4, h * 0.55, w * 0.55, h * 1.2), fill=(239, 150, 120, 34))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(160)))
    return img


def story():
    W, H = 1080, 1920
    img = bg(W, H)
    d = ImageDraw.Draw(img)
    M = 64
    brand(img, M, 70)
    logo_tile(img, W - M, 44, 128)
    d = ImageDraw.Draw(img)
    hf = F("x", 150)
    d.text((M - 4, 170), "YOUR SOCIALS.", font=hf, fill=INK)
    d.text((M - 4, 170 + 140), "POSTED FOR YOU.", font=hf, fill=RED)
    sf = F("is", 34)
    d.text((M, 510), "Almost 30 AI agents write, voice, caption and", font=sf, fill=INK)
    d.text((M, 556), "post your videos. We set up every account.", font=sf, fill=INK)
    pb = (M, 640, W - M, 1170)
    rounded_photo(img, HOST, pb, 34)
    pill(img, (pb[0] + 28, pb[3] - 92), "Posted to Instagram  ·  9:00 AM", F("ib", 26), WHITE, INK, dot=(52, 199, 89))
    w = tw(d, "Script · Voice · Captions", F("ib", 24)) + 52
    pill(img, (pb[2] - 28 - w, pb[1] + 28), "Script · Voice · Captions", F("ib", 24), INK, WHITE)
    d = ImageDraw.Draw(img)
    d.text((M, 1218), "PICK YOUR PLAN", font=F("b", 34), fill=GREY)
    gap = 24
    cw = (W - 2 * M - 2 * gap) // 3
    for i, p in enumerate(PLANS):
        x = M + i * (cw + gap)
        plan_card(img, (x, 1272, x + cw, 1620), p, p["key"] == "growth", s=0.86)
    qs = 220
    qy = 1668
    qr_tile(img, M, qy, qs)
    d = ImageDraw.Draw(img)
    d.text((M + qs + 40, qy + 18), "Scan to apply for a spot.", font=F("ie", 44), fill=INK)
    d.text((M + qs + 40, qy + 82), "Every plan: script, voiceover, captions,", font=F("is", 28), fill=GREY)
    d.text((M + qs + 40, qy + 120), "hashtags, posting and account setup.", font=F("is", 28), fill=GREY)
    d.text((M + qs + 40, qy + 176), "hsw365.github.io/iRUN", font=F("ib", 28), fill=RED)
    return img


def feed():
    W, H = 1080, 1350
    img = bg(W, H)
    d = ImageDraw.Draw(img)
    M = 56
    brand(img, M, 52, s=0.85)
    logo_tile(img, W - M, 30, 104)
    d = ImageDraw.Draw(img)
    hf = F("x", 118)
    d.text((M - 3, 128), "YOUR SOCIALS.", font=hf, fill=INK)
    d.text((M - 3, 128 + 110), "POSTED FOR YOU.", font=hf, fill=RED)
    pb = (M, 384, W - M, 800)
    rounded_photo(img, HOST, pb, 30, cy=0.30)
    pill(img, (pb[0] + 24, pb[3] - 80), "Posted to Instagram  ·  9:00 AM", F("ib", 23), WHITE, INK, dot=(52, 199, 89))
    d = ImageDraw.Draw(img)
    gap = 20
    cw = (W - 2 * M - 2 * gap) // 3
    for i, p in enumerate(PLANS):
        x = M + i * (cw + gap)
        plan_card(img, (x, 830, x + cw, 1124), p, p["key"] == "growth", s=0.78)
    qs = 160
    qy = 1158
    qr_tile(img, M, qy, qs)
    d = ImageDraw.Draw(img)
    d.text((M + qs + 34, qy + 12), "Scan to apply for a spot.", font=F("ie", 38), fill=INK)
    d.text((M + qs + 34, qy + 64), "Almost 30 AI agents. We set it all up.", font=F("is", 26), fill=GREY)
    d.text((M + qs + 34, qy + 108), "hsw365.github.io/iRUN", font=F("ib", 26), fill=RED)
    return img


def build():
    check_plans()
    os.makedirs(OUT, exist_ok=True)
    paths = []
    for name, fn in (("story", story), ("feed", feed)):
        p = os.path.join(OUT, f"irun-plans-{name}.png")
        fn().convert("RGB").save(p, optimize=True)
        paths.append(p)
    return paths


if __name__ == "__main__":
    for p in build():
        print(p)
