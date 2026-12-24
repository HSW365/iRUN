"""iRun Cinematic Commercial: the finish of a TV spot, vertical, ~15 seconds.

  python engine/commercial.py calltwin --clips <dir> --out out.mp4

Real moving footage only (never a zoomed photo): graded live-action shots, whip-pan cuts on the narrator's lines, a
phone hero shot with a readable product screen, a 3D metal title through light streaks, then an end card with a
travelling light border, the live offer, the HSW365 Media logo and a QR to the sign-up. Own narrator voice per spec
(Kokoro, free), original score and hits, mastered to -14 LUFS. Spec: content/commercials/<id>.json. Never posts.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
W, H, FPS, SR = 1080, 1920, 30, 44100
FT = os.path.join(ROOT, "assets", "fonts")
CY, VI, OR = (34, 211, 238), (124, 58, 237), (251, 146, 60)  # RGB


def F(n, s):
    return ImageFont.truetype(os.path.join(FT, n), s)


def ease(x):
    x = min(1, max(0, x))
    return 1 - (1 - x) ** 3


def over(bg, rgba, x=0, y=0, a=1.0):
    """alpha-composite an RGBA uint8 patch onto an RGB uint8 frame in place"""
    h, w = rgba.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(bg.shape[1], x + w), min(bg.shape[0], y + h)
    if x1 <= x0 or y1 <= y0:
        return bg
    p = rgba[y0 - y:y1 - y, x0 - x:x1 - x]
    m = cv2.merge([p[..., 3]] * 3).astype(np.float32) * (a / 255)
    d = bg[y0:y1, x0:x1]
    bg[y0:y1, x0:x1] = (d * (1 - m) + p[..., :3] * m).astype(np.uint8)
    return bg


def add(a, b, k=1.0):
    return cv2.addWeighted(a, 1, b, k, 0)


def glow(layer, r, k=1.0):
    s = cv2.resize(layer, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    return cv2.resize(cv2.GaussianBlur(s, (0, 0), r / 4), (W, H)) if k == 1 else \
        cv2.convertScaleAbs(cv2.resize(cv2.GaussianBlur(s, (0, 0), r / 4), (W, H)), alpha=k)


# ------------------------------------------------------------------ grade
def _lut():
    x = np.arange(256) / 255
    s = np.clip(x + 0.10 * np.sin((x - 0.5) * 2 * math.pi) * 0.75 - 0.012, 0, 1)
    r = np.clip(s + 0.035 * s - 0.022 * (1 - s), 0, 1)
    g = np.clip(s, 0, 1)
    b = np.clip(s - 0.045 * s + 0.026 * (1 - s), 0, 1)
    return (np.dstack([r, g, b]) * 255).astype(np.uint8).reshape(1, 256, 3)


LUT = _lut()
_yy, _xx = np.mgrid[0:H, 0:W].astype(np.float32)
_v = 1 - 0.34 * np.clip(np.hypot((_xx - W / 2) / W, (_yy - H / 2) / H) * 1.35 - 0.25, 0, 1) ** 1.4
VIG = cv2.merge([_v.astype(np.float32)] * 3)
_g = np.random.default_rng(3).normal(0, 5, (H + 64, W + 64)).astype(np.float32)


def grade(im):
    im = cv2.LUT(cv2.convertScaleAbs(im, alpha=1.12, beta=9), LUT)
    return cv2.multiply(im, VIG, dtype=cv2.CV_8U)


def grain(im, i):
    o = (i * 37) % 64, (i * 23) % 64
    g = _g[o[0]:o[0] + H, o[1]:o[1] + W]
    return cv2.add(im, cv2.merge([g] * 3), dtype=cv2.CV_8U)


class Clip:
    def __init__(self, path, start, cx=0.5, move="in"):
        self.c = cv2.VideoCapture(path)
        self.fps, self.n = self.c.get(5) or 30, int(self.c.get(7))
        self.t0, self.cx, self.move, self.idx, self.im = start, cx, move, -1, None

    def frame(self, t, p):
        k = min(self.n - 2, int((self.t0 + t) * self.fps))
        if self.idx < 0:
            self.c.set(1, k)
            self.idx = k - 1
        while self.idx < k:
            ok, im = self.c.read()
            self.idx += 1
            if ok:
                self.im = im
        im = cv2.cvtColor(self.im, cv2.COLOR_BGR2RGB)
        h, w = im.shape[:2]
        z = 1.03 + 0.07 * p
        s = max(W / w, H / h) * z
        cx = self.cx * w * s + ((p - .5) * 60 if self.move == "right" else 0)
        cx = min(max(cx, W / 2), w * s - W / 2)
        M = np.float32([[s, 0, W / 2 - cx], [0, s, H / 2 - h * s / 2]])
        out = cv2.warpAffine(im, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        if s > 1.3:
            out = cv2.addWeighted(out, 1.55, cv2.GaussianBlur(out, (0, 0), 2.2), -0.55, 0)
        return out


def whip(im, off):
    """slide with mirrored edges and directional blur, like a real whip pan"""
    if abs(off) < 2:
        return im
    im = cv2.warpAffine(im, np.float32([[1, 0, off], [0, 1, 0]]), (W, H), borderMode=cv2.BORDER_REFLECT)
    k = int(min(260, abs(off) * .55)) | 1
    return cv2.blur(im, (k, 1)) if k > 2 else im


# ------------------------------------------------------------------ 3D helpers
def project(w, h, rx, ry, rz, scale, cx, cy, z=0.0, f=2100.0):
    """homography that places a w*h plate, rotated in 3D and pushed back z, onto the frame"""
    a, b, c = (math.radians(v) for v in (rx, ry, rz))
    R = (np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
         @ np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
         @ np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]))
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = []
    for x, y in src:
        q = R @ np.array([(x - w / 2) * scale, (y - h / 2) * scale, z])
        k = f / (f + q[2])
        dst.append([cx + q[0] * k, cy + q[1] * k])
    return cv2.getPerspectiveTransform(src, np.float32(dst))


def plate(im, M):
    return cv2.warpPerspective(im, M, (W, H), flags=cv2.INTER_LINEAR)


def text_plate(lines, fonts, gap=18, pad=60):
    d = ImageDraw.Draw(Image.new("L", (8, 8)))
    bx = [d.textbbox((0, 0), t, font=f) for t, f in zip(lines, fonts)]
    w = max(b[2] - b[0] for b in bx) + pad * 2
    h = sum(b[3] - b[1] for b in bx) + gap * (len(lines) - 1) + pad * 2
    im = Image.new("L", (w, h), 0)
    d, y = ImageDraw.Draw(im), pad
    for t, f, b in zip(lines, fonts, bx):
        d.text(((w - (b[2] - b[0])) / 2 - b[0], y - b[1]), t, font=f, fill=255)
        y += b[3] - b[1] + gap
    return np.array(im)


# ------------------------------------------------------------------ title
class Title:
    def __init__(self, spec):
        name = spec["name"]
        size = 330
        while text_plate([name], [F("Inter-ExtraBold.otf", size)], pad=0).shape[1] > 960:
            size -= 6
        self.m = text_plate([name], [F("Inter-ExtraBold.otf", size)])
        self.sub = text_plate(spec["title_lines"], [F("Inter-ExtraBold.otf", 46)] +
                              [F("Inter-SemiBold.otf", 40)] * (len(spec["title_lines"]) - 1), gap=34, pad=20)
        h, w = self.m.shape
        g = np.linspace(0, 1, h)[:, None]
        self.face = np.clip(150 + 105 * np.abs(np.cos(g * math.pi * 1.15)) ** .8, 0, 255) * np.ones((h, w))
        r = np.random.default_rng(8)
        n = 190
        self.ang, self.sp = r.uniform(0, 2 * math.pi, n), r.uniform(.5, 1.5, n)
        self.ph, self.col = r.uniform(0, 1, n), r.choice(3, n, p=[.45, .25, .30])
        self.len, self.wd = r.uniform(.05, .22, n), r.uniform(2, 9, n)
        self.dust = r.uniform(0, 1, (110, 3))

    def bg(self, t):
        im = np.zeros((H, W, 3), np.uint8)
        c = cv2.circle(np.zeros((H // 4, W // 4, 3), np.uint8), (W // 8, H // 8), 150, (6, 30, 46), -1)
        im = add(im, cv2.resize(cv2.GaussianBlur(c, (0, 0), 60), (W, H)))
        L = np.zeros_like(im)
        cx, cy = W / 2, H * .47
        burst = 1.6 * math.exp(-t * 3)
        for a, s, ph, c, ln, wd in zip(self.ang, self.sp, self.ph, self.col, self.len, self.wd):
            u = (ph + (t * .33 + (1 - math.exp(-t * 3)) * .45) * s) % 1
            r0, r1 = 60 + 1350 * u ** 1.9, 60 + 1350 * min(1.25, u + ln * (1 + burst)) ** 1.9
            col = np.array((CY, VI, OR)[c]) * min(1, u * 3.2) * .95
            p0 = (int((cx + math.cos(a) * r0) * 8), int((cy + math.sin(a) * r0) * 8))
            p1 = (int((cx + math.cos(a) * r1) * 8), int((cy + math.sin(a) * r1) * 8))
            tw = max(1, int(wd * (.25 + 1.9 * u)))
            cv2.line(L, p0, p1, tuple(int(v * .62) for v in col), tw, cv2.LINE_AA, 3)
            cv2.circle(L, p1, int((tw * .75 + 1) * 8), tuple(int(min(255, v * 1.15)) for v in col), -1, cv2.LINE_AA, 3)
        for x, y, z in self.dust:
            q = (int(x * W + 40 * math.sin(t + z * 9)), int((y * H - t * 60 * z) % H))
            cv2.circle(L, q, int(1 + 4 * z), tuple(int(v * (.25 + .5 * z)) for v in CY), -1, cv2.LINE_AA)
        return add(add(im, L), glow(L, 26), .95)

    def frame(self, t, dur):
        im = self.bg(t)
        e = ease(t / .55)
        h, w = self.m.shape
        ry, rz, rx = -30 + 16 * e + 5 * t, -11 + 2.2 * t, 12 - 3 * e
        sc, cy = 2.6 - 1.6 * e + .035 * t, H * .43
        im = (im * (1 - .0 * e)).astype(np.uint8)
        dark = plate(cv2.dilate(self.m, np.ones((9, 9), np.uint8)), project(w, h, rx, ry, rz, sc * 1.02, W / 2, cy + 26, 60))
        dark = cv2.GaussianBlur(dark, (0, 0), 20)
        im = (im * (1 - cv2.merge([dark] * 3) / 255 * .8)).astype(np.uint8)
        for k in range(26, 0, -1):  # extruded sides
            m = plate(self.m, project(w, h, rx, ry, rz, sc, W / 2, cy, k * 2.6))
            v = 1 - k / 27
            im[m > 110] = (int(22 + 62 * v), int(30 + 74 * v), int(44 + 88 * v))
        P = project(w, h, rx, ry, rz, sc, W / 2, cy)
        sweep = (t - .25) / .95 * (w + 700) - 350
        xs = np.arange(w)[None, :] + np.arange(h)[:, None] * .55
        lit = np.exp(-((xs - sweep) / 120) ** 2)
        base = .46 + .54 / (1 + np.exp((xs - sweep) / 60))
        edge = cv2.subtract(self.m, cv2.erode(self.m, np.ones((5, 5), np.uint8))).astype(np.float32) / 255
        lum = np.clip(self.face * base + 120 * lit + 70 * edge, 0, 255)
        rgba = np.dstack([lum, np.clip(lum * 1.01, 0, 255), np.clip(lum * 1.05, 0, 255), self.m]).astype(np.uint8)
        prem = rgba.copy()
        over(im, plate(prem, P))
        hl = np.dstack([lit * self.m * .55] * 3).astype(np.uint8)
        im = add(im, glow(plate(hl, P), 34))
        a = ease((t - .45) / .4)
        if a > 0:
            sh, sw = self.sub.shape
            s = np.dstack([np.full((sh, sw, 3), 255, np.uint8), self.sub])
            Q = project(sw, sh, rx, ry, rz, 1.0, W / 2 + 10 + 60 * (1 - a), cy + 330)
            sm = cv2.GaussianBlur(plate(cv2.dilate(self.sub, np.ones((13, 13), np.uint8)), Q), (0, 0), 14)
            im = (im * (1 - cv2.merge([sm] * 3) / 255 * .75 * a)).astype(np.uint8)
            over(im, plate(s, Q), a=a)
        f = math.exp(-t * 11)
        return cv2.convertScaleAbs(im, alpha=1, beta=210 * f) if f > .02 else im


# ------------------------------------------------------------------ end card
class End:
    def __init__(self, spec):
        import service_batch as sb
        e = spec["end"]
        self.box = (110, 400, W - 110, 1500)
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)

        def mid(y, t, f, fill=(255, 255, 255, 255), sp=0):
            wd = d.textlength(t, font=f) + sp * (len(t) - 1)
            x = (W - wd) / 2
            for ch in (t if sp else [t]):
                d.text((x, y), ch, font=f, fill=fill)
                x += d.textlength(ch, font=f) + sp
        size = 150
        while d.textlength(e["head"], font=F("Inter-ExtraBold.otf", size)) > 760:
            size -= 4
        mid(490, e["head"], F("Inter-ExtraBold.otf", size))
        mid(665, e["sub"], F("Inter-SemiBold.otf", 38), (214, 222, 236, 255), 2)
        self.head = np.array(im)
        q = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        q.alpha_composite(sb.qr_img(spec["link"], 480), ((W - 480) // 2, 775))
        d = ImageDraw.Draw(q)
        mid(1310, e["cta"], F("Inter-ExtraBold.otf", 50), sp=1)
        mid(1392, "HSW365.NET", F("Inter-SemiBold.otf", 34), (125, 226, 240, 255), 4)
        self.qr = np.array(q)
        lg = sb.logo_tile(130)
        l = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        l.alpha_composite(lg, ((W - lg.width) // 2, 190))
        self.logo = np.array(l)
        g = np.linspace(10, 30, H)[:, None, None] * np.ones((H, W, 3))
        bg = g.astype(np.uint8)
        pan = np.zeros((H, W, 3), np.uint8)
        cv2.fillPoly(pan, [np.int32([[380, 0], [W, 0], [W, H], [900, H]])], (15, 16, 20), cv2.LINE_AA)
        self.bg0 = add(bg, pan)
        x0, y0, x1, y1 = self.box
        r, pts = 80, []
        for (cx, cy, a0) in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
            pts += [(cx + r * math.cos(math.radians(a0 + k * 5)), cy + r * math.sin(math.radians(a0 + k * 5))) for k in range(19)]
        pts.append(pts[0])
        P = np.array(pts)
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        u = np.linspace(0, s[-1], 900)
        self.path = np.c_[np.interp(u, s, P[:, 0]), np.interp(u, s, P[:, 1])]
        rr = np.random.default_rng(5)
        self.pt = rr.uniform(0, 1, (120, 5))
        self.dust = rr.uniform(0, 1, (70, 3))

    PAL = np.array([(94, 234, 212), (96, 165, 250), (232, 121, 249), (251, 146, 60), (250, 240, 110), (94, 234, 212)], float)

    def hue(self, u):
        k = (u % 1) * 5
        i = int(k)
        return self.PAL[i] * (1 - k + i) + self.PAL[i + 1] * (k - i)

    def frame(self, t, dur):
        im = self.bg0.copy()
        L = np.zeros_like(im)
        for x, y, z in self.dust:
            cv2.circle(L, (int(x * W), int((y * H - 45 * t * z) % H)), int(1 + 7 * z * z), (int(26 + 40 * (1 - z)),) * 3, -1, cv2.LINE_AA)
        n = len(self.path)
        q = np.int32(self.path * 8)
        cv2.polylines(L, [q], False, (52, 54, 62), 3, cv2.LINE_AA, 3)
        a = ease(t / .5)
        for head in (t * .42 + .1, t * .42 + .6):
            for k in range(0, 210, 3):
                i = int(head * n - k) % (n - 4)
                c = self.hue(i / n + t * .1) * (1 - k / 210) * a
                cv2.line(L, tuple(int(v) for v in q[i]), tuple(int(v) for v in q[i + 3]), tuple(int(v) for v in c), 6, cv2.LINE_AA, 3)
        for u, o, sp, z, ph in self.pt:
            uu = (u + t * (.05 + .16 * sp)) % 1
            x, y = self.path[int(uu * (n - 1))]
            j = (o - .5) * 100 * (.4 + a)
            x += j * math.cos(ph * 6 + t * 1.5)
            y += j * math.sin(ph * 6 + t * 1.5)
            tw = (.55 + .45 * math.sin(t * 5 + ph * 20)) * a
            cv2.circle(L, (int(x * 8), int(y * 8)), int((2 + 8 * z) * 8), tuple(int(v * tw) for v in self.hue(uu + ph)), -1, cv2.LINE_AA, 3)
        im = add(add(im, L), glow(L, 22), .9)
        e = ease(t / .45)
        over(im, self.logo, a=ease((t - .1) / .4))
        over(im, self.head, y=int(40 * (1 - e)), a=e)
        e2 = ease((t - .25) / .45)
        return over(im, self.qr, y=int(60 * (1 - e2)), a=e2)


# ------------------------------------------------------------------ phone hero shot
class Phone:
    PW, PH = 620, 1280

    def __init__(self, p):
        w, h = self.PW, self.PH
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), 92, fill=(24, 26, 32, 255), outline=(150, 158, 172, 255), width=5)
        d.rounded_rectangle((18, 18, w - 19, h - 19), 76, fill=(9, 12, 20, 255))
        d.rounded_rectangle((w // 2 - 85, 40, w // 2 + 85, 80), 20, fill=(0, 0, 0, 255))
        d.text((62, 44), "9:41", font=F("Inter-SemiBold.otf", 28), fill=(235, 240, 248, 255))
        d.text((58, 132), p["app"], font=F("Inter-ExtraBold.otf", 56), fill=(255, 255, 255, 255))
        d.text((60, 206), "Sample job alert", font=F("Inter-SemiBold.otf", 27), fill=(140, 152, 172, 255))
        self.base = im
        c = Image.new("RGBA", (w - 84, 800), (0, 0, 0, 0))
        d = ImageDraw.Draw(c)
        d.rounded_rectangle((0, 0, c.width - 1, 799), 44, fill=(20, 27, 42, 255), outline=(34, 211, 238, 150), width=3)
        d.rounded_rectangle((34, 36, 212, 88), 26, fill=(34, 211, 238, 255))
        d.text((123, 62), p["tag"], font=F("Inter-ExtraBold.otf", 27), fill=(4, 18, 28, 255), anchor="mm")
        d.text((34, 116), p["title"], font=F("Inter-ExtraBold.otf", 46), fill=(255, 255, 255, 255))
        self.card, self.rows = c, []
        for k, v in p["rows"]:
            r = Image.new("RGBA", (c.width - 68, 104), (0, 0, 0, 0))
            d = ImageDraw.Draw(r)
            d.line((0, 0, r.width, 0), fill=(255, 255, 255, 32), width=2)
            d.text((0, 14), k, font=F("Inter-SemiBold.otf", 25), fill=(138, 152, 174, 255))
            d.text((0, 48), v, font=F("Inter-Bold.otf", 36), fill=(244, 248, 255, 255))
            self.rows.append(r)
        b = Image.new("RGBA", (c.width - 68, 96), (0, 0, 0, 0))
        d = ImageDraw.Draw(b)
        d.rounded_rectangle((0, 0, b.width - 1, 95), 34, fill=(34, 197, 94, 255))
        d.text((b.width // 2, 48), p["button"], font=F("Inter-ExtraBold.otf", 38), fill=(255, 255, 255, 255), anchor="mm")
        self.btn = b

    def screen(self, t):
        im, a = self.base.copy(), ease((t - .3) / .4)
        c = self.card.copy()
        for i, r in enumerate(self.rows + [self.btn]):
            k = ease((t - .55 - .16 * i) / .3)
            if k > 0:
                q = r.copy()
                q.putalpha(q.getchannel("A").point(lambda v: int(v * k)))
                c.alpha_composite(q, (34, int(196 + i * 116 + 26 * (1 - k)) + (16 if i == len(self.rows) else 0)))
        if a > 0:
            c.putalpha(c.getchannel("A").point(lambda v: int(v * a)))
            im.alpha_composite(c, (42, int(280 + 160 * (1 - a))))
        return np.array(im)

    def frame(self, bg, t, dur):
        s = cv2.resize(bg, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
        im = cv2.convertScaleAbs(cv2.resize(cv2.GaussianBlur(s, (0, 0), 9), (W, H)), alpha=.55)
        e = ease(t / .6)
        ry, rx, rz = 24 - 34 * e + 5 * t, 5 - 2 * e, 5 - 7 * e
        cy, sc = H * .5 + 900 * (1 - e), 1.12 + .03 * t
        w, h = self.PW, self.PH
        scr = self.screen(t)
        mask = scr[..., 3]
        P = project(w, h, rx, ry, rz, sc, W / 2, cy)
        sh = cv2.GaussianBlur(cv2.resize(plate(mask, project(w, h, rx, ry, rz, sc * 1.03, W / 2 + 24, cy + 46, 60)), (W // 4, H // 4)), (0, 0), 14)
        im = (im * (1 - cv2.merge([cv2.resize(sh, (W, H))] * 3) / 255 * .75)).astype(np.uint8)
        for k in range(12, 0, -1):
            m = plate(mask, project(w, h, rx, ry, rz, sc, W / 2, cy, k * 3))
            im[m > 128] = (58 + 5 * (12 - k), 62 + 5 * (12 - k), 72 + 5 * (12 - k))
        over(im, plate(scr, P))
        gl = np.zeros((h, w), np.uint8)
        x = int(-300 + 900 * min(1, t / 1.6))
        cv2.fillPoly(gl, [np.int32([[x, 0], [x + 130, 0], [x - 270, h], [x - 400, h]])], 26, cv2.LINE_AA)
        gl = cv2.bitwise_and(cv2.GaussianBlur(gl, (0, 0), 16), mask)
        return add(im, cv2.merge([plate(gl, P)] * 3))


# ------------------------------------------------------------------ sound
def score(cuts, title, end, total):
    n = int(total * SR)
    t = np.arange(n) / SR
    rg = np.random.default_rng(2)
    L = np.zeros(n)
    bpm = 100
    b = 60 / bpm

    def put(x, at, g=1.0):
        i = int(at * SR)
        if 0 <= i < n:
            m = min(len(x), n - i)
            L[i:i + m] += x[:m] * g

    def env(d, k):
        x = np.arange(int(d * SR)) / SR
        return x, np.exp(-x * k)
    x, e = env(.45, 9)
    kick = np.sin(2 * np.pi * (46 * x + 9 * (1 - np.exp(-x * 34)))) * e
    x, e = env(.22, 22)
    clap = np.diff(rg.normal(0, 1, len(x)), prepend=0) * e * .5
    x, e = env(.05, 90)
    hat = np.diff(rg.normal(0, 1, len(x)), prepend=0) * e * .35
    x, e = env(1.7, 2.6)
    boom = np.sin(2 * np.pi * (34 * x + 14 * (1 - np.exp(-x * 14)))) * e + rg.normal(0, 1, len(x)) * np.exp(-x * 14) * .35
    roots = [55.0, 43.65, 65.41, 49.0]
    beat = 0
    while beat * b < total - 1.0:
        at = beat * b
        r = roots[(beat // 4) % 4]
        x, e = env(b * .95, 3.2)
        put(np.tanh(2.2 * np.sin(2 * np.pi * r * x)) * e, at, .30)
        put(kick, at, .75 if beat % 2 == 0 else .35)
        if beat % 2:
            put(clap, at, .42)
        for k in (0, .5, .75):
            put(hat, at + k * b, .5)
        for k, iv in enumerate((2, 3, 4, 3)):
            x, e = env(.38, 9)
            f = r * 2 * (iv if iv != 3 else 2.997) / (1 if iv < 4 else 1)
            put((np.sin(2 * np.pi * f * x) + .4 * np.sin(4 * np.pi * f * x)) * e, at + k * b / 4, .085)
        beat += 1

    def noise(d, up):
        m = int(d * SR)
        s = np.cumsum(rg.normal(0, 1, m))
        s = np.diff(s - np.convolve(s, np.ones(240) / 240, "same"), prepend=0) + rg.normal(0, .25, m)
        u = np.linspace(0, 1, m)
        return s * (u ** 2.4 if up else np.sin(np.pi * u) ** 2)
    for c in cuts:
        put(noise(.34, False), c - .17, .16)
    put(noise(1.3, True), title - 1.3, .20)
    put(boom, title, .85)
    put(boom, end, .45)
    for k, f in enumerate((880, 1108.7, 1318.5, 1760)):
        x, e = env(1.6, 3)
        put(np.sin(2 * np.pi * f * x) * e, end + .08 * k, .05)
    L *= np.clip((total - t) / .8, 0, 1)
    return np.tanh(L * 1.1)


def rd(p):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def build(cid, clips, out, stills=None):
    spec = json.load(open(os.path.join(ROOT, "content", "commercials", cid + ".json")))
    work = tempfile.mkdtemp()
    os.environ.update(IRUN_NARRATOR="kokoro", IRUN_NARRATOR_BLEND=spec["voice"], IRUN_NARRATOR_SPEED=str(spec.get("speed", 1)), IRUN_QUIET="1")
    import narrator
    segs = spec["segments"]
    narrator.main(work, [s["vo"] for s in segs])
    vo = [rd(os.path.join(work, f"vo{i + 1}.wav")) for i in range(len(segs))]
    durs = []
    for s, v in zip(segs, vo):
        lo = 3.4 if s.get("end") else 2.5 if s.get("title") else 1.5
        durs.append(round(max(lo, len(v) / SR + (1.3 if s.get("end") else .22)) * FPS) / FPS)
    st = np.r_[0, np.cumsum(durs)]
    total = float(st[-1])
    obj = []
    for s in segs:
        c = Clip(os.path.join(clips, s["clip"]), s["start"], s.get("cx", .5), s.get("move", "in")) if s.get("clip") else None
        obj.append((c, Title(spec) if s.get("title") else End(spec) if s.get("end") else Phone(s["phone"]) if s.get("phone") else None))
    import service_batch as sb
    bug = np.array(sb.logo_tile(74))

    def draw(k, t):
        c, o = obj[k]
        if o is None or isinstance(o, Phone):
            f = grade(c.frame(t, min(1, t / durs[k])))
            return o.frame(f, t, durs[k]) if o else f
        return o.frame(t, durs[k])

    ti, ei = next(i for i, s in enumerate(segs) if s.get("title")), next(i for i, s in enumerate(segs) if s.get("end"))
    N = int(round(total * FPS))
    sil = os.path.join(work, "v.mp4")
    pr = None if stills else subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-b:v", "12M", "-maxrate", "16M", "-bufsize", "24M", "-pix_fmt", "yuv420p", sil], stdin=subprocess.PIPE)
    want = {int(x * FPS) for x in stills} if stills else None
    for i in range(N):
        if want is not None and i not in want:
            continue
        t = i / FPS
        k = min(len(segs) - 1, int(np.searchsorted(st, t + 1e-6, "right") - 1))
        im = draw(k, t - st[k])
        T = 4
        a, z = i - round(st[k] * FPS), round(st[k + 1] * FPS) - i
        if k < ti - 0 and z <= T and k + 1 < ti:
            im = whip(im, -W * .9 * ((T - z + 1) / T) ** 2)
        if 0 < k < ti and a < T:
            im = whip(im, W * .9 * (1 - (a + 1) / T) ** 2)
        if k < ti:
            over(im, bug, 54, 150, .95)
        im = grain(im, i)
        if want is not None:
            Image.fromarray(im).save(f"{out}_{t:05.2f}.jpg", quality=92)
        else:
            pr.stdin.write(im.tobytes())
    if stills:
        print("segments", [round(float(x), 2) for x in st])
        return
    pr.stdin.close()
    if pr.wait():
        raise RuntimeError("video encode failed")
    mus = score([float(x) for x in st[1:ti]], float(st[ti]), float(st[ei]), total)
    v = np.zeros(len(mus))
    for s0, x in zip(st, vo):
        i = int((s0 + .06) * SR)
        m = min(len(x), len(v) - i)
        v[i:i + m] += x[:m]
    en = np.convolve(np.abs(v), np.ones(4410) / 4410, "same")
    mix = v * 1.0 + mus * .34 * (1 - .5 * np.clip(en * 9, 0, 1))
    wav = os.path.join(work, "a.wav")
    sb.write_wav(wav, (mix / max(1, np.abs(mix).max() * 1.02)).astype(np.float32))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", sil, "-i", wav, "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1:LRA=6", "-ar", "48000",
                    "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out], check=True)
    print(f"{out} {total:.1f}s cuts {[round(float(x), 2) for x in st]}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("id")
    ap.add_argument("--clips", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stills", help="comma-separated seconds: save frames instead of the video")
    a = ap.parse_args()
    build(a.id, a.clips, a.out, [float(x) for x in a.stills.split(",")] if a.stills else None)
