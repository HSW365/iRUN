"""iRun book flyers: one Instagram story (1080x1920) and one feed post (1080x1350) per book.

Every book gets its own look (palette, typeface, layout) so no two flyers share a template. Each carries the
HSW365 Media logo, the author line and a QR that opens the book on Amazon.

    python engine/book_flyer.py                 -> assets/flyers/books/<slug>-{story,feed}.png
    python engine/book_flyer.py hoodlum-soldier -> one book
"""
import io
import os
import sys

import segno
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BF = os.path.join(ROOT, "assets", "fonts", "books")
IF = os.path.join(ROOT, "assets", "fonts")
OUT = os.path.join(ROOT, "assets", "flyers", "books")
LOGO = os.path.join(ROOT, "assets", "flyers", "src", "hsw365media-logo.png")
AUTHOR_STORE = "https://www.amazon.com/stores/author/B0C62M5556"
WHITE = (255, 255, 255)


def F(name, size, var=None):
    f = ImageFont.truetype(os.path.join(BF if not name.startswith("Inter") and not name.startswith("Barlow") and not name.startswith("Space") else IF, name), size)
    if var:
        try:
            f.set_variation_by_name(var)
        except Exception:
            pass
    return f


def shot(slug, name):
    return Image.open(os.path.join(ROOT, "content", "shots", f"book-{slug}", f"{name}.jpg")).convert("RGB")


def fit(img, w, h, cy=0.45):
    return ImageOps.fit(img, (w, h), Image.LANCZOS, centering=(0.5, cy))


def grad(w, h, top, bottom, start=0.0):
    """Vertical alpha gradient overlay of a colour: transparent above `start`, `bottom` alpha at the base."""
    g = Image.new("L", (1, h))
    for y in range(h):
        t = max(0.0, (y / h - start) / max(1e-6, 1 - start))
        g.putpixel((0, y), int(top + (bottom - top) * min(1, t) ** 1.25))
    return g.resize((w, h))


def shade(img, color, top=0, bottom=245, start=0.35):
    lay = Image.new("RGB", img.size, color)
    return Image.composite(lay, img, grad(img.width, img.height, top, bottom, start))


def tw(d, t, f, spacing=0):
    return d.textlength(t, font=f) + spacing * max(0, len(t) - 1)


def spaced(d, xy, t, f, fill, spacing):
    x, y = xy
    for ch in t:
        d.text((x, y), ch, font=f, fill=fill)
        x += d.textlength(ch, font=f) + spacing


def wrap(d, text, f, maxw):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        t = (cur + " " + w_).strip()
        if d.textlength(t, font=f) <= maxw:
            cur = t
        else:
            lines.append(cur); cur = w_
    if cur:
        lines.append(cur)
    return lines


def logo_tile(img, right, top, h, bg=(8, 8, 10)):
    lg = Image.open(LOGO).convert("RGBA")
    lg = lg.resize((int(lg.width * h / lg.height), h), Image.LANCZOS)
    pad = int(h * 0.16)
    tile = Image.new("RGBA", (lg.width + pad * 2, h + pad * 2), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle((0, 0, tile.width - 1, tile.height - 1), radius=int(h * 0.18), fill=bg + (245,))
    tile.alpha_composite(lg, (pad, pad))
    img.paste(tile, (right - tile.width, top), tile)


def qr_tile(img, x, y, size, link, dark="#0a0a0f", radius=26):
    buf = io.BytesIO()
    segno.make(link, error="h").save(buf, kind="png", scale=20, border=0, dark=dark, light="#ffffff")
    pad = int(size * 0.075)
    code = Image.open(buf).convert("RGBA").resize((size - 2 * pad, size - 2 * pad), Image.NEAREST)
    q = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(q).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=(255, 255, 255, 255))
    q.alpha_composite(code, (pad, pad))
    sh = Image.new("RGBA", (size + 80, size + 80), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((40, 52, 40 + size, 52 + size), radius=radius, fill=(0, 0, 0, 120))
    sh = sh.filter(ImageFilter.GaussianBlur(18))
    img.paste(sh, (x - 40, y - 40), sh)
    img.paste(q, (x, y), q)


def pill(d, x, y, text, f, bg, fg, padx=26, pady=12, spacing=3):
    w = tw(d, text, f, spacing) + padx * 2
    h = f.size + pady * 2
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg)
    spaced(d, (x + padx, y + pady - int(f.size * 0.12)), text, f, fg, spacing)
    return w, h


def photo_card(img, src, box, radius=28, border=0, border_col=WHITE, rot=0):
    x0, y0, x1, y1 = box
    ph = fit(src, x1 - x0, y1 - y0).convert("RGBA")
    m = Image.new("L", ph.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, ph.width - 1, ph.height - 1), radius=radius, fill=255)
    card = Image.new("RGBA", (ph.width + border * 2, ph.height + border * 2), (0, 0, 0, 0))
    if border:
        ImageDraw.Draw(card).rounded_rectangle((0, 0, card.width - 1, card.height - 1), radius=radius + border, fill=border_col + (255,))
    card.paste(ph, (border, border), m)
    if rot:
        card = card.rotate(rot, resample=Image.BICUBIC, expand=True)
    sh = Image.new("RGBA", (card.width + 100, card.height + 100), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle((50, 70, 50 + card.width, 70 + card.height), fill=(0, 0, 0, 150))
    sh = sh.filter(ImageFilter.GaussianBlur(26))
    img.paste(sh, (x0 - border - 50, y0 - border - 50), sh)
    img.paste(card, (x0 - border, y0 - border), card)


def cover_card(img, slug, x, y, h, rot=0, anchor="right"):
    """The author's real cover as a tilted card with a soft shadow. x is the right edge (anchor right) or left edge."""
    cv = Image.open(os.path.join(ROOT, "assets", "books", f"{slug}-cover.jpg")).convert("RGB")
    w = int(cv.width * h / cv.height)
    photo_card(img, cv, ((x - w) if anchor == "right" else x, y, x if anchor == "right" else x + w, y + h), radius=10, border=6, rot=rot)


# ---------------------------------------------------------------- books
def christmas(fmt):
    """Snow-white and candy-red holiday editorial: hero block party, the coloring page pinned like a gift tag."""
    slug, W, H = "christmas-on-the-block", 1080, (1920 if fmt == "story" else 1350)
    RED, GREEN, SNOW = (232, 68, 58), (14, 52, 40), (250, 247, 242)
    img = Image.new("RGB", (W, H), GREEN)
    hero_h = int(H * (0.60 if fmt == "story" else 0.56))
    hero = shade(fit(shot(slug, "cb_tree"), W, hero_h, 0.4), GREEN, 0, 255, 0.45)
    img.paste(hero, (0, 0))
    d = ImageDraw.Draw(img)
    logo_tile(img, W - 50, 50, 96 if fmt == "story" else 84)
    pill(d, 56, 60, "NEW HOLIDAY COLORING BOOK", F("Inter-ExtraBold.otf", 26), RED, WHITE, spacing=2)
    # title
    ty = hero_h - (250 if fmt == "story" else 230)
    f1 = F("DMSerifDisplay-Italic.ttf", 92 if fmt == "story" else 80)
    f2 = F("DMSerifDisplay-Regular.ttf", 176 if fmt == "story" else 150)
    d.text((56, ty), "Christmas on the", font=f1, fill=SNOW)
    d.text((50, ty + f1.size - 4), "Block", font=f2, fill=RED, stroke_width=2, stroke_fill=(120, 20, 16))
    # coloring page card (the product itself)
    cw = 300 if fmt == "story" else 260
    ch = int(cw * 1.3)
    cx, cy = W - cw - 60, (hero_h - ch // 2 + 20) if fmt == "story" else hero_h + 20
    photo_card(img, shot(slug, "cb_hands"), (cx, cy, cx + cw, cy + ch), radius=10, border=14, border_col=SNOW, rot=-4)
    d = ImageDraw.Draw(img)
    y = hero_h + (70 if fmt == "story" else 30)
    fb = F("Inter-SemiBold.otf", 40 if fmt == "story" else 34)
    for line in wrap(d, "24 holiday scenes from the neighborhood, one per page. For kids, teens and grown folks.", fb, W - 112 - cw - 50):
        d.text((56, y), line, font=fb, fill=SNOW); y += fb.size + 14
    qs = 300 if fmt == "story" else 230
    qy = H - qs - (90 if fmt == "story" else 50)
    qr_tile(img, 56, qy, qs, AUTHOR_STORE, dark="#0e3428")
    d = ImageDraw.Draw(img)
    fc = F("DMSerifDisplay-Regular.ttf", 70 if fmt == "story" else 58)
    d.text((56 + qs + 44, qy + 18), "Scan to shop", font=fc, fill=SNOW)
    d.text((56 + qs + 44, qy + 18 + fc.size + 2), "on Amazon", font=fc, fill=RED)
    fa = F("Inter-Bold.otf", 28)
    spaced(d, (56 + qs + 46, qy + 30 + fc.size * 2 + 26), "BY ELVIN TORRES SR.", fa, (210, 225, 215), 3)
    return img


def hoodlum(fmt):
    """Split frame like the book's own idea: the Newark street on the left, the war on the right. Olive and rust."""
    slug, W, H = "hoodlum-soldier", 1080, (1920 if fmt == "story" else 1350)
    OLIVE, RUST, BONE = (32, 38, 26), (228, 87, 46), (238, 232, 218)
    img = Image.new("RGB", (W, H), OLIVE)
    ph = int(H * (0.66 if fmt == "story" else 0.62))
    left = fit(shot(slug, "hs_street"), W // 2, ph, 0.35)
    right = fit(shot(slug, "hs_desert"), W - W // 2, ph, 0.4)
    img.paste(left, (0, 0)); img.paste(right, (W // 2, 0))
    top = shade(img.crop((0, 0, W, ph)), OLIVE, 0, 255, 0.5)
    img.paste(top, (0, 0))
    d = ImageDraw.Draw(img)
    d.line((W // 2, 0, W // 2, int(ph * 0.7)), fill=RUST, width=6)
    cover_card(img, slug, W - 60, 200 if fmt == "story" else 160, 560 if fmt == "story" else 360, rot=-4)
    d = ImageDraw.Draw(img)
    logo_tile(img, W - 48, 48, 96 if fmt == "story" else 84)
    fm = F("SpaceMono-Bold.ttf", 26)
    spaced(d, (56, 70), "THE STREETS", fm, BONE, 4)
    spaced(d, (W // 2 + 30, 70), "THE WAR", fm, BONE, 4)
    ft = F("Anton-Regular.ttf", 230 if fmt == "story" else 190)
    ty = ph - (500 if fmt == "story" else 420)
    d.text((48, ty), "HOODLUM", font=ft, fill=BONE)
    d.text((48, ty + ft.size - 20), "SOLDIER", font=ft, fill=RUST)
    y = ty + ft.size - 20 + int(ft.size * 1.2)
    fs = F("Inter-SemiBold.otf", 40 if fmt == "story" else 32)
    for line in wrap(d, "He survived the streets. He endured the war. Now he's facing himself.", fs, W - 112):
        d.text((56, y), line, font=fs, fill=BONE); y += fs.size + 12
    y += 18
    fl = F("Inter-ExtraBold.otf", 27)
    w1, _ = pill(d, 56, y, "A TRUE STORY", fl, RUST, (20, 12, 8), spacing=2)
    pill(d, 56 + w1 + 16, y, "NEWARK TO THE U.S. ARMY", fl, (58, 68, 46), BONE, spacing=2)
    qs = 290 if fmt == "story" else 220
    qy = H - qs - (90 if fmt == "story" else 46)
    qr_tile(img, W - 56 - qs, qy, qs, "https://www.amazon.com/dp/B0BW2SXK5H", dark="#20261a")
    d = ImageDraw.Draw(img)
    fc = F("Anton-Regular.ttf", 92 if fmt == "story" else 74)
    d.text((56, qy + 6), "SCAN TO", font=fc, fill=BONE)
    d.text((56, qy + 6 + fc.size), "READ IT", font=fc, fill=RUST)
    fa = F("SpaceMono-Bold.ttf", 26)
    spaced(d, (58, qy + 6 + fc.size * 2 + 30), "ELVIN TORRES SR. · U.S. ARMY VETERAN", fa, (200, 196, 180), 1)
    spaced(d, (58, qy + 6 + fc.size * 2 + 70), "NOW ON AMAZON", fa, RUST, 3)
    return img


def god(fmt):
    """Midnight and cyan, a quiet devotional page: full-bleed dawn, serif italic title, the book's own promise."""
    slug, W, H = "god-who-am-i", 1080, (1920 if fmt == "story" else 1350)
    NIGHT, CYAN, CRIMSON, MIST = (9, 16, 34), (34, 211, 238), (220, 38, 70), (226, 236, 244)
    base = fit(shot(slug, "gw_dawn"), W, H, 0.3)
    img = shade(base, NIGHT, 30, 252, 0.28)
    topband = Image.new("RGB", (W, 260), NIGHT)
    img.paste(topband, (0, 0), grad(W, 260, 210, 0, 0).transpose(Image.FLIP_TOP_BOTTOM).transpose(Image.FLIP_TOP_BOTTOM))
    d = ImageDraw.Draw(img)
    logo_tile(img, W - 48, 48, 96 if fmt == "story" else 84, bg=(6, 10, 22))
    fm = F("Inter-Bold.otf", 26)
    spaced(d, (60, 72), "A SPIRITUAL MEMOIR", fm, CYAN, 6)
    ty = int(H * (0.42 if fmt == "story" else 0.39))
    f1 = F("PlayfairDisplay-Italic.ttf", 150 if fmt == "story" else 104, "Bold")
    f2 = F("PlayfairDisplay.ttf", 170 if fmt == "story" else 122, "Black")
    d.text((56, ty), "God,", font=f1, fill=MIST)
    d.text((56, ty + int(f1.size * 1.02)), "Who Am I?", font=f2, fill=CYAN)
    y = ty + int(f1.size * 1.02) + f2.size + 40
    d.rectangle((60, y, 220, y + 6), fill=CRIMSON); y += 40 if fmt == "story" else 26
    fq = F("PlayfairDisplay-Italic.ttf", 58 if fmt == "story" else 46, "Medium")
    d.text((58, y), "“You are Mine.”", font=fq, fill=MIST); y += fq.size + 30
    fs = F("Inter-Medium.otf", 36 if fmt == "story" else 30)
    for line in wrap(d, "Cancer, loss and silence, and the hardest question a man can ask. Twelve honest chapters and a guided reflection journal.", fs, W - 120):
        d.text((60, y), line, font=fs, fill=(200, 214, 226)); y += fs.size + 12
    qs = 270 if fmt == "story" else 200
    qy = H - qs - (90 if fmt == "story" else 46)
    qr_tile(img, 60, qy, qs, AUTHOR_STORE, dark="#091022", radius=22)
    d = ImageDraw.Draw(img)
    fc = F("PlayfairDisplay.ttf", 62 if fmt == "story" else 50, "Bold")
    d.text((60 + qs + 40, qy + 20), "Scan to read it", font=fc, fill=MIST)
    d.text((60 + qs + 40, qy + 20 + fc.size + 8), "on Amazon", font=fc, fill=CYAN)
    fa = F("Inter-Bold.otf", 26)
    spaced(d, (62 + qs + 40, qy + 40 + fc.size * 2 + 26), "BY ELVIN TORRES SR.", fa, (170, 186, 200), 4)
    return img


def ride(fmt):
    """Night road, tail-light rose, a speed streak through the title. Condensed, fast, cinematic."""
    slug, W, H = "ride-out", 1080, (1920 if fmt == "story" else 1350)
    INK, ROSE, CHROME = (8, 8, 14), (244, 63, 94), (230, 232, 240)
    img = shade(fit(shot(slug, "ro_bike_city"), W, H, 0.45), INK, 20, 250, 0.42)
    d = ImageDraw.Draw(img)
    # tail-light streaks
    st = Image.new("RGBA", (W, H), (0, 0, 0, 0)); sd = ImageDraw.Draw(st)
    base_y = int(H * (0.55 if fmt == "story" else 0.47))
    for k, (yy, a) in enumerate([(0, 200), (26, 120), (58, 70)]):
        sd.rectangle((0, base_y + yy, W, base_y + yy + 8 - k * 2), fill=ROSE + (a,))
    st = st.filter(ImageFilter.GaussianBlur(5)); img.paste(st, (0, 0), st)
    cover_card(img, slug, W - 60, 190 if fmt == "story" else 150, 540 if fmt == "story" else 330, rot=-4)
    d = ImageDraw.Draw(img)
    logo_tile(img, W - 48, 48, 96 if fmt == "story" else 84)
    fm = F("Oswald.ttf", 32, "Medium")
    spaced(d, (58, 66), "FROM THE AUTHOR OF HOODLUM SOLDIER", fm, CHROME, 3)
    ft = F("Oswald.ttf", 300 if fmt == "story" else 240, "Bold")
    ty = base_y - int(ft.size * 1.05)
    d.text((44, ty), "RIDE", font=ft, fill=CHROME)
    d.text((44, base_y + 30), "OUT", font=ft, fill=ROSE)
    y = base_y + 30 + int(ft.size * 1.2)
    fs = F("Inter-SemiBold.otf", 40 if fmt == "story" else 32)
    for line in wrap(d, "Cops in the mirror. Nowhere to go but forward.", fs, W - 120):
        d.text((60, y), line, font=fs, fill=CHROME); y += fs.size + 12
    qs = 270 if fmt == "story" else 190
    qy = H - qs - (90 if fmt == "story" else 40)
    qr_tile(img, W - 60 - qs, qy, qs, "https://www.amazon.com/dp/B0C9YTYTCB", dark="#0a0a12", radius=20)
    d = ImageDraw.Draw(img)
    fc = F("Oswald.ttf", 84 if fmt == "story" else 62, "Bold")
    d.text((60, qy + 4), "SCAN TO READ IT", font=fc, fill=ROSE)
    fa = F("Oswald.ttf", 36 if fmt == "story" else 30, "Medium")
    spaced(d, (62, qy + 20 + int(fc.size * 1.3)), "BY ELVIN TORRES SR. · ON AMAZON", fa, CHROME, 2)
    return img


def better(fmt):
    """Daylight version: warm cream page, sunrise photo in an arched window, coral headline. Hope, not grit."""
    slug, W, H = "better-days", 1080, (1920 if fmt == "story" else 1350)
    CREAM, CORAL, INK, TEAL = (255, 246, 236), (240, 120, 52), (34, 24, 20), (16, 118, 110)
    img = Image.new("RGB", (W, H), CREAM)
    d = ImageDraw.Draw(img)
    aw = W - 120
    ah = int(H * (0.42 if fmt == "story" else 0.36))
    ph = fit(shot(slug, "bd_window"), aw, ah, 0.35).convert("RGBA")
    m = Image.new("L", (aw, ah), 0); md = ImageDraw.Draw(m)
    md.rectangle((0, aw // 2, aw, ah), fill=255); md.ellipse((0, 0, aw, aw), fill=255)
    ay = 170 if fmt == "story" else 120
    img.paste(ph, (60, ay), m)
    logo_tile(img, W - 48, 40, 88 if fmt == "story" else 72)
    fm = F("Inter-ExtraBold.otf", 26)
    spaced(d, (62, 62 if fmt == "story" else 50), "ELVIN TORRES SR.", fm, TEAL, 6)
    ft = F("BebasNeue-Regular.ttf", 250 if fmt == "story" else 200)
    ty = ay + ah + 10
    d.text((54, ty), "BETTER", font=ft, fill=INK)
    d.text((54, ty + int(ft.size * 0.82)), "DAYS", font=ft, fill=CORAL)
    y = ty + int(ft.size * 0.82) + ft.size + 6
    fs = F("Inter-SemiBold.otf", 40 if fmt == "story" else 32)
    for line in wrap(d, "Some seasons it just keeps raining. You get up anyway. Turn negative into positive.", fs, W - 120):
        d.text((60, y), line, font=fs, fill=INK); y += fs.size + 12
    qs = 260 if fmt == "story" else 180
    qy = H - qs - (90 if fmt == "story" else 40)
    qr_tile(img, 60, qy, qs, AUTHOR_STORE, dark="#221814", radius=22)
    d = ImageDraw.Draw(img)
    fc = F("BebasNeue-Regular.ttf", 100 if fmt == "story" else 74)
    d.text((60 + qs + 40, qy + 10), "SCAN TO READ IT", font=fc, fill=INK)
    fa = F("Inter-ExtraBold.otf", 28 if fmt == "story" else 24)
    spaced(d, (62 + qs + 40, qy + 24 + fc.size), "ON AMAZON · FROM THE AUTHOR", fa, TEAL, 2)
    spaced(d, (62 + qs + 40, qy + 64 + fc.size), "OF HOODLUM SOLDIER", fa, TEAL, 2)
    return img


def soldier2(fmt):
    """Steel and safety orange: the cell photo behind thin bars, a giant orange 2 splitting SOLDIER from CONVICT."""
    slug, W, H = "soldier-2-convict", 1080, (1920 if fmt == "story" else 1350)
    STEEL, ORANGE, BONE = (14, 20, 28), (255, 106, 19), (232, 236, 240)
    ph = int(H * (0.62 if fmt == "story" else 0.58))
    img = Image.new("RGB", (W, H), STEEL)
    top = shade(fit(shot(slug, "s2_cell"), W, ph, 0.4), STEEL, 0, 255, 0.45)
    img.paste(top, (0, 0))
    bars = Image.new("RGBA", (W, ph), (0, 0, 0, 0)); bd = ImageDraw.Draw(bars)
    for x in range(70, W, 120):
        bd.rectangle((x, 0, x + 9, ph), fill=(10, 14, 20, 150))
    bars = Image.composite(bars, Image.new("RGBA", (W, ph), (0, 0, 0, 0)), grad(W, ph, 255, 0, 0.35))
    img.paste(bars, (0, 0), bars)
    cover_card(img, slug, 60, 150 if fmt == "story" else 130, 440 if fmt == "story" else 300, rot=3, anchor="left")
    d = ImageDraw.Draw(img)
    logo_tile(img, W - 48, 48, 96 if fmt == "story" else 84)
    fm = F("SpaceMono-Bold.ttf", 26)
    spaced(d, (56, 70), "THE SEQUEL TO HOODLUM SOLDIER", fm, BONE, 3)
    ft = F("BebasNeue-Regular.ttf", 250 if fmt == "story" else 200)
    f2 = F("BebasNeue-Regular.ttf", 560 if fmt == "story" else 440)
    ty = ph - (330 if fmt == "story" else 270)
    two_w = d.textlength("2", font=f2)
    d.text((W - 56 - two_w, ty - int(f2.size * 0.42)), "2", font=f2, fill=ORANGE)
    d.text((52, ty), "SOLDIER", font=ft, fill=BONE)
    d.text((52, ty + int(ft.size * 0.84)), "CONVICT", font=ft, fill=BONE)
    y = ty + int(ft.size * 0.84) + ft.size + 4
    fs = F("Inter-SemiBold.otf", 40 if fmt == "story" else 32)
    for line in wrap(d, "He served his country. Then he served time.", fs, W - 112):
        d.text((56, y), line, font=fs, fill=BONE); y += fs.size + 12
    y += 16
    fl = F("Inter-ExtraBold.otf", 27)
    pill(d, 56, y, "BOOK 2", fl, ORANGE, (20, 10, 4), spacing=3)
    qs = 280 if fmt == "story" else 200
    qy = H - qs - (90 if fmt == "story" else 40)
    qr_tile(img, W - 56 - qs, qy, qs, "https://www.amazon.com/dp/B0C7J9CXQK", dark="#0e141c", radius=18)
    d = ImageDraw.Draw(img)
    fc = F("BebasNeue-Regular.ttf", 110 if fmt == "story" else 80)
    d.text((56, qy + 4), "SCAN TO", font=fc, fill=BONE)
    d.text((56, qy + 4 + int(fc.size * 0.9)), "READ IT", font=fc, fill=ORANGE)
    fa = F("SpaceMono-Bold.ttf", 26 if fmt == "story" else 22)
    spaced(d, (58, qy + 20 + int(fc.size * 1.9)), "BY ELVIN TORRES SR. · ON AMAZON", fa, (180, 190, 200), 1)
    return img


def maxjourney(fmt):
    """Open road at golden hour, deep teal sky, a warm serif title. Calm and wide, built for a journey book."""
    slug, W, H = "max-journey", 1080, (1920 if fmt == "story" else 1350)
    TEAL, AMBER, SAND = (10, 44, 52), (255, 166, 77), (250, 240, 226)
    img = fit(shot(slug, "mx_block"), W, H, 0.5)
    img = shade(img, TEAL, 0, 250, 0.5)
    tm = Image.new("L", (1, H))
    for yy in range(H):
        tm.putpixel((0, yy), int(190 * max(0.0, 1 - yy / (H * 0.22)) ** 1.4))
    img = Image.composite(Image.new("RGB", (W, H), TEAL), img, tm.resize((W, H)))
    cover_card(img, slug, W - 60, 190 if fmt == "story" else 150, 560 if fmt == "story" else 340, rot=-4)
    d = ImageDraw.Draw(img)
    logo_tile(img, W - 48, 48, 96 if fmt == "story" else 84)
    fm = F("Inter-ExtraBold.otf", 26)
    spaced(d, (58, 66), "ELVIN TORRES SR.", fm, AMBER, 6)
    ft = F("DMSerifDisplay-Regular.ttf", 300 if fmt == "story" else 230)
    fj = F("Oswald.ttf", 120 if fmt == "story" else 92, "Medium")
    ty = int(H * (0.46 if fmt == "story" else 0.40))
    d.text((50, ty), "Max\u2019s", font=ft, fill=SAND)
    spaced(d, (60, ty + int(ft.size * 1.1)), "JOURNEY", fj, AMBER, 18)
    y = ty + int(ft.size * 1.1) + int(fj.size * 1.5)
    fs = F("Inter-SemiBold.otf", 40 if fmt == "story" else 32)
    for line in wrap(d, "Every kid on the block has a story. This is Max\u2019s. A new book from the author of Hoodlum Soldier.", fs, W - 120):
        d.text((60, y), line, font=fs, fill=SAND); y += fs.size + 12
    qs = 260 if fmt == "story" else 180
    qy = H - qs - (90 if fmt == "story" else 40)
    qr_tile(img, 60, qy, qs, MAX_JOURNEY_LINK, dark="#0a2c34", radius=22)
    d = ImageDraw.Draw(img)
    fc = F("DMSerifDisplay-Regular.ttf", 84 if fmt == "story" else 62)
    d.text((60 + qs + 40, qy + 6), "Scan to read it", font=fc, fill=SAND)
    fa = F("Inter-ExtraBold.otf", 28 if fmt == "story" else 24)
    spaced(d, (62 + qs + 40, qy + 30 + fc.size), "ON AMAZON", fa, AMBER, 4)
    return img


# Max Journey's own Amazon page wasn't found in search; the QR opens his author store until he gives the link.
MAX_JOURNEY_LINK = AUTHOR_STORE


BOOKS = {"hoodlum-soldier": hoodlum, "soldier-2-convict": soldier2, "ride-out": ride, "max-journey": maxjourney}
# Not his books (set aside Dec 11 on his word): christmas, god, better are kept only as layouts.


def build(only=None):
    os.makedirs(OUT, exist_ok=True)
    out = []
    for slug, fn in BOOKS.items():
        if only and slug not in only:
            continue
        for fmt in ("story", "feed"):
            p = os.path.join(OUT, f"{slug}-{fmt}.png")
            fn(fmt).convert("RGB").save(p, optimize=True)
            out.append(p)
    return out


if __name__ == "__main__":
    for p in build(sys.argv[1:] or None):
        print(p)
