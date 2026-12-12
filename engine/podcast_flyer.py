"""iRun podcast flyers: Respect Da Game, one Instagram story (1080x1920) and one feed post (1080x1350).

Documentary photo of people listening, the show's real cover art as a card, HSW365 Media logo, Apple + Spotify,
and a QR that opens the podcast page where the newest episodes play.

    python engine/podcast_flyer.py   -> assets/flyers/podcast/respect-da-game-{story,feed}.png
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from book_flyer import F, fit, shade, wrap, logo_tile, qr_tile, pill, photo_card  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SHOTS = os.path.join(ROOT, "content", "shots", "podcast-respect-da-game")
COVER = os.path.join(ROOT, "assets", "podcast", "respect-da-game-cover.jpg")
OUT = os.path.join(ROOT, "assets", "flyers", "podcast")
LINK = "https://hsw365.github.io/links/podcast/"
RED = (239, 35, 60)
CYAN = (34, 211, 238)
INK = (9, 9, 13)
WHITE = (255, 255, 255)
SOFT = (226, 226, 232)


def shot(name):
    return Image.open(os.path.join(SHOTS, f"{name}.jpg")).convert("RGB")


def grade(img, lift=0.0):
    """Moody street grade: crush blacks a touch, cool shadows, keep skin warm."""
    import numpy as np
    a = np.asarray(img).astype("float32")
    lum = a @ np.array([0.299, 0.587, 0.114], "float32")
    sh = np.clip(1 - lum / 150, 0, 1)[..., None]
    a = (a - 128) * 1.1 + 128 + sh * np.array([-8, 2, 10], "float32") + lift
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"))


def listen_badges(d, x, y, f):
    """'APPLE PODCASTS' and 'SPOTIFY' as outlined pills."""
    for t in ("APPLE PODCASTS", "SPOTIFY"):
        w = d.textlength(t, font=f) + 44
        d.rounded_rectangle((x, y, x + w, y + f.size + 26), radius=(f.size + 26) // 2, outline=WHITE, width=3)
        d.text((x + 22, y + 10), t, font=f, fill=WHITE)
        x += w + 14
    return x


def eq_bars(d, x, y, h, n=9, color=RED):
    hs = [0.35, 0.7, 1.0, 0.55, 0.85, 0.4, 0.95, 0.6, 0.3]
    for i in range(n):
        bh = int(h * hs[i % len(hs)])
        d.rounded_rectangle((x + i * 16, y + h - bh, x + i * 16 + 8, y + h), radius=4, fill=color)


def wordmark(img, x, y, size, align="left"):
    """RESPECT / DA GAME stacked, DA GAME in red."""
    d = ImageDraw.Draw(img)
    f = F("Anton-Regular.ttf", size)
    lines = [("RESPECT", WHITE), ("DA GAME", RED)]
    for t, c in lines:
        w = d.textlength(t, font=f)
        tx = x if align == "left" else (img.width - w) // 2
        d.text((tx, y), t, font=f, fill=c)
        bottom = d.textbbox((tx, y), t, font=f)[3]
        y += int(size * 1.02)
    return bottom


def story():
    W, H = 1080, 1920
    bg = grade(fit(shot("rdg_barber"), W, H, cy=0.45))
    img = shade(bg, INK, top=40, bottom=255, start=0.18).convert("RGBA")
    fade = Image.new("L", (1, 460))
    for yy in range(460):
        fade.putpixel((0, yy), int(210 * (1 - yy / 460) ** 1.6))
    cap = Image.new("RGBA", (W, 460), INK + (255,)); cap.putalpha(fade.resize((W, 460)))
    img.alpha_composite(cap, (0, 0))
    d = ImageDraw.Draw(img)
    pill(d, 70, 92, "THE PODCAST", F("SpaceMono-Bold.ttf", 28), RED, WHITE, spacing=4)
    logo_tile(img, W - 70, 70, 118)
    # hook
    fh = F("Oswald.ttf", 46, "Medium")
    d.text((70, 660), "THE REALEST CONVERSATION", font=fh, fill=SOFT)
    d.text((70, 716), "IN YOUR FEED.", font=fh, fill=SOFT)
    y = wordmark(img, 64, 790, 210)
    d = ImageDraw.Draw(img)
    d.rectangle((72, y + 26, 232, y + 36), fill=CYAN)
    ft = F("Inter-SemiBold.otf", 40)
    d.text((72, y + 64), "Hosted by Hoodstar365", font=ft, fill=WHITE)
    fs = F("Inter-SemiBold.otf", 32)
    for k, line in enumerate(wrap(d, "Real talk on hustle, faith, money and life, straight from New Jersey.", fs, 900)):
        d.text((72, y + 126 + k * 44), line, font=fs, fill=SOFT)
    # cover card + QR row
    cy = 1500
    if os.path.exists(COVER):
        photo_card(img, Image.open(COVER).convert("RGB"), (W - 70 - 300, cy - 20, W - 70, cy + 280), radius=18, border=5, rot=-4)
    qr_tile(img, 70, cy, 280, LINK)
    d = ImageDraw.Draw(img)
    fc = F("Anton-Regular.ttf", 64)
    d.text((380, cy + 20), "SCAN TO", font=fc, fill=WHITE)
    d.text((380, cy + 92), "PRESS PLAY", font=fc, fill=RED)
    eq_bars(d, 384, cy + 196, 60)
    fb = F("SpaceMono-Bold.ttf", 22)
    listen_badges(d, 70, 1838 - 22 - 26, fb)
    return img


def feed():
    W, H = 1080, 1350
    img = Image.new("RGBA", (W, H), INK + (255,))
    ph = grade(fit(shot("rdg_stoop"), W, 760, cy=0.5))
    ph = shade(ph, INK, top=0, bottom=255, start=0.45).convert("RGBA")
    img.alpha_composite(ph, (0, 0))
    d = ImageDraw.Draw(img)
    pill(d, 60, 60, "THE PODCAST", F("SpaceMono-Bold.ttf", 24), RED, WHITE, spacing=4)
    logo_tile(img, W - 60, 46, 100)
    if os.path.exists(COVER):
        photo_card(img, Image.open(COVER).convert("RGB"), (W - 60 - 300, 420, W - 60, 720), radius=16, border=5, rot=3)
    y = wordmark(img, 56, 560, 150)
    d = ImageDraw.Draw(img)
    d.rectangle((60, y + 24, 200, y + 33), fill=CYAN)
    d.text((60, y + 56), "Hosted by Hoodstar365", font=F("Inter-SemiBold.otf", 36), fill=WHITE)
    fs = F("Inter-SemiBold.otf", 28)
    for k, line in enumerate(wrap(d, "Real talk on hustle, faith, money and life.", fs, 560)):
        d.text((60, y + 108 + k * 38), line, font=fs, fill=SOFT)
    qy = H - 60 - 250
    qr_tile(img, W - 60 - 250, qy, 250, LINK)
    fc = F("Anton-Regular.ttf", 50)
    d = ImageDraw.Draw(img)
    d.text((W - 60 - 250 - 300, qy + 20), "SCAN TO", font=fc, fill=WHITE)
    d.text((W - 60 - 250 - 300, qy + 80), "PRESS PLAY", font=fc, fill=RED)
    eq_bars(d, W - 60 - 250 - 296, qy + 168, 50)
    listen_badges(d, 60, H - 60 - 22 - 26, F("SpaceMono-Bold.ttf", 22))
    return img


def build():
    os.makedirs(OUT, exist_ok=True)
    out = []
    for name, fn in (("story", story), ("feed", feed)):
        p = os.path.join(OUT, f"respect-da-game-{name}.png")
        fn().convert("RGB").save(p, optimize=True)
        out.append(p)
    return out


if __name__ == "__main__":
    for p in build():
        print(p)
