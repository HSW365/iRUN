"""iRun trailer ads: every ad is a ~19s vertical micro-drama cut like a movie trailer.

Structure (fixed, timings derived from the spec):
  open      cold-open spectacle shot, optional rubber-stamp impact word + ink burst (no logo, no talking)
  title     title slam over red smoke
  scenes    2-5 close-up reaction cuts (~1.1s each) with one-line subtitles; a scene may be a "card"
            (rendered UI panel with flagged rows) instead of a photo
  slams     exactly 3 giant outlined neon words, one per beat, each over its own shot (+ optional progress panel)
  callback  the opening shot again, with the payoff impact word
  payoff    1-2 warm resolution shots
  flash     accent-colour flash
  end       wordmark, tagline, QR straight to the product's sign-up, CTA, fine print
Score is synthesized (booms, braams, risers, ticking pulse). Optional voiceover in the owner's own voice:
  "vo": [{"file": "assets/voice/<slug>/vo1.wav", "at": 0.25, "text": "caption line"}], "vo_captions": true, "duck": 0.6
  (lines are recorded/cloned from assets/voice/elvin_ref.wav with engine/myvoice.py; the score ducks under the voice
  and each line is burned in as a caption). Any segment accepts "dur" to retime it; "title_dur"/"end_dur" at top level.

Shots are full-res 1080x1920 stills made with Canva (see engine/canva_shots.py) in spec["shots_dir"].
Real footage: when <shot>.mp4 sits next to the picture, the ad plays that clip instead (engine/free_motion.py makes
them). iRun only posts a trailer once every shot is a real clip (engine/footage.py).
Optional "motion": {"<shot>": "what moves in it"} directs each clip.

Spec (queue item with "kind": "trailer"):
{
  "kind": "trailer", "account": "hoodstar365", "product": "dispute365", "platform": "instagram",
  "shots_dir": "content/shots/<slug>", "accent": "#ef4444", "title": "DISPUTE365",
  "open": {"shot": "stamp", "impact": "DENIED", "cy": 0.42},
  "scenes": [{"shot": "officer", "sub": "..."}, {"card": {"title": "...", "rows": [["A", "detail"], ...], "tag": "ERROR"}}, ...],
  "slams": [{"word": "FIGHT", "shot": "night"}, {"word": "IT", "shot": "night", "panel": {...}}, {"word": "BACK", "shot": "envelope"}],
  "callback": {"shot": "stamp", "impact": "DELETED"},
  "payoff": [{"shot": "keys"}, {"shot": "hero", "sub": "Turn negative into positive."}],
  "end": {"wordmark": ["DISPUTE", "365"], "tagline": "...", "cta": "SCAN TO SIGN UP", "lines": ["...", "..."],
          "fine": "...", "link": "https://...#signup"},
  "caption": "...", "hashtags": ["..."]
}
Style (all optional; defaults give the original look). Every ad should pick its own so no two share a template:
  "look": "dark" | "bright" | "mono"                 grade
  "title_style": "smoke" | "clean" | "photo" | "wipe"  title card: smoke / black art-film card / over the opening shot / flat accent colour block
  "slam_style": "neon" | "block" | "ghost" | "stamp"   outlined neon / solid filled letters / hairline ghost letters / rubber stamp
  "cut_style": "flash" | "glitch" | "dip" | "whip"   what happens on every cut
  "end_style": "center" | "poster"                   end card layout
  "bug": {"text": "KLIPIT", "pos": "tl"|"tr"|"bl"}   small brand mark burned into every frame before the end card
  "logo": "assets/flyers/src/hsw365media-logo.png"   HSW365 Media logo tile, top-right on every frame and on the end card
  "hook": {"text": "...", "dur": 2.2, "y": 470}       scroll-stopping caption over the first seconds (black on white boxes)
  "end_style": "book"                                 book one-sheet: the real cover (end.cover) or the title, author line,
                                                     QR straight to the book's Amazon page (end.link), end.author / end.badge
  "score": {"shift": 3, "tempo": 1.2}                semitones to transpose the synthesized score, beat-rate multiplier
  "presents": "A KLIPIT FILM"                        line above the title
  "narrator": {"blend": {"bm_george": .65, "bm_daniel": .35}, "tone": "deep"|"bright", "speed": .92, "exag": .5}
                                                     this ad's own narrator voice (see engine/narrator.py)
Open/callback: "impact_color": "#ef4444" gives the stamp its own colour (e.g. a red threat word on a blue ad).
Shot options: "cy"/"cx" focus point (0-1), "zoom" [from, to], "warm" true for golden scenes, "sat" saturation.
Panel: {"label": "APP", "title": "3 ERRORS FOUND", "working": "WRITING...", "done": "3 LETTERS READY", "steps": ["LETTER 1", ...]}

  python engine/trailer.py content/queue/x.json out.mp4             full render
  python engine/trailer.py content/queue/x.json out preview 1.2,8   stills
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import wave

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FONTS = os.path.join(ROOT, "assets", "fonts")
INTER = "/usr/share/fonts/opentype/inter/"
W, H, FPS = 1080, 1920, 30
XB, SB, MONO = "BarlowCondensed-ExtraBold.ttf", "BarlowCondensed-SemiBold.ttf", "SpaceMono-Bold.ttf"
BASE = (10, 10, 15); WHITE = (245, 246, 250); MUTED = (141, 140, 156)


def FB(n, s): return ImageFont.truetype(os.path.join(FONTS, n), s)


def FI(n, s):
    try:
        return ImageFont.truetype(INTER + n, s)
    except OSError:
        return FB(SB, s)


def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def ease(x): x = clamp(x); return 1 - (1 - x) ** 3
def ease_io(x): x = clamp(x); return 3 * x * x - 2 * x * x * x
def hexrgb(h): h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def clean(item):
    """Validate a trailer item. Returns the script dict iRun logs (beats = subtitles + slam words)."""
    for k in ("shots_dir", "title", "open", "scenes", "slams", "callback", "payoff", "end"):
        if k not in item:
            raise ValueError(f"trailer needs '{k}'")
    if len(item["slams"]) != 3:
        raise ValueError("trailer needs exactly 3 slam words")
    if not 2 <= len(item["scenes"]) <= 5 or not 1 <= len(item["payoff"]) <= 2:
        raise ValueError("trailer needs 2-5 scenes and 1-2 payoff shots")
    if not item["end"].get("link"):
        raise ValueError("trailer end card needs the sign-up link for the QR")
    d = os.path.join(ROOT, item["shots_dir"])
    names = [item["open"]["shot"], item["callback"]["shot"]] + [s["shot"] for s in item["scenes"] if "shot" in s] \
        + [s["shot"] for s in item["slams"]] + [s["shot"] for s in item["payoff"]]
    for n in set(names):
        if not any(os.path.exists(os.path.join(d, n + e)) for e in (".jpg", ".png")):
            raise ValueError(f"missing shot {n} in {item['shots_dir']}")
    subs = [s.get("sub", "") for s in item["scenes"] + item["payoff"] if s.get("sub")]
    words = [s["word"] for s in item["slams"]]
    beats = (subs[:2] + words + subs[2:])[:9] or words
    while len(beats) < 3:
        beats.append(item["title"])
    tags = [str(t).lstrip("#").replace(" ", "") for t in item.get("hashtags", [])][:6]
    return {"beats": beats, "emphasis": [""] * len(beats), "caption": str(item.get("caption", "")).strip(), "hashtags": tags}


class Trailer:
    def __init__(self, spec):
        self.s = spec
        self.acc = hexrgb(spec.get("accent", "#ef4444"))
        self.bright = spec.get("look") == "bright"
        self._masks = {}; self._mask = None
        self.mono = spec.get("look") == "mono"  # stark black-and-white, art-film minimal
        sc = spec.get("score") or {}
        self.kshift = 2 ** (float(sc.get("shift", 0)) / 12); self.tempo = float(sc.get("tempo", 1.0))
        d = os.path.join(ROOT, spec["shots_dir"])
        self.img = {}
        for f in os.listdir(d):
            n, e = os.path.splitext(f)
            if n.endswith(".mask"):
                continue
            if e.lower() in (".jpg", ".jpeg", ".png"):
                a = cv2.cvtColor(cv2.imread(os.path.join(d, f)), cv2.COLOR_BGR2RGB)
                if a.shape[:2] != (H, W):
                    a = self._cover(a)
                self.img[n] = a.astype(np.float32)
        self.clips = {n: self._load_clip(os.path.join(d, n + ".mp4")) for n in self.img
                      if os.path.exists(os.path.join(d, n + ".mp4"))}
        self._now = 0.0; self._decoded = (None, None)
        self._timeline()
        for v in spec.get("vo", []):
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", os.path.join(ROOT, v["file"]), "-f", "s16le", "-ac", "1", "-ar", "44100", "-"],
                                 capture_output=True, check=True).stdout
            v["pcm"] = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
            v["len"] = len(v["pcm"]) / 44100
        self._static()

    @staticmethod
    def _cover(a):
        h, w = a.shape[:2]; s = max(W / w, H / h)
        a = cv2.resize(a, (int(w * s + 1), int(h * s + 1)), interpolation=cv2.INTER_LANCZOS4)
        y0 = (a.shape[0] - H) // 2; x0 = (a.shape[1] - W) // 2
        return a[y0:y0 + H, x0:x0 + W]

    def _load_clip(self, path):
        """Frames at FPS as JPEG bytes: a dozen raw 1080x1920 clips would not fit in memory."""
        raw = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-an", "-t", "4", "-vf",
                                f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}",
                                "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"], stdout=subprocess.PIPE)
        out, size = [], W * H * 3
        while True:
            b = raw.stdout.read(size)
            if len(b) < size:
                break
            out.append(cv2.imencode(".jpg", np.frombuffer(b, np.uint8).reshape(H, W, 3), [cv2.IMWRITE_JPEG_QUALITY, 95])[1])
        if raw.wait() or not out:
            raise RuntimeError(f"unreadable clip {path}")
        return out

    def plate(self, name):
        """The picture for this shot right now: the clip's current frame, or the still when there is no clip."""
        fr = self.clips.get(name)
        if not fr:
            return self.img[name]
        key = (name, min(len(fr) - 1, int(self._now * FPS)))
        if self._decoded[0] != key:
            a = cv2.cvtColor(cv2.imdecode(fr[key[1]], cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB).astype(np.float32)
            self._decoded = (key, a)
        return self._decoded[1]

    # ---------- timeline ----------
    def _timeline(self):
        s = self.s; segs = []; t = 0.0
        def add(kind, default, **kw):
            nonlocal t
            dur = float(kw.pop("dur", default))
            segs.append(dict(kind=kind, t0=t, t1=t + dur, **kw)); t += dur
        add("open", 1.8, **s["open"])
        add("title", float(s.get("title_dur", 1.2)))
        for i, sc in enumerate(s["scenes"]):
            add("card" if "card" in sc else "scene", 1.4 if "card" in sc else 1.0 if i == len(s["scenes"]) - 1 else 1.1, **sc)
        for sl in s["slams"]:
            add("slam", 1.1, **sl)
        add("callback", 1.2, **s["callback"])
        for i, p in enumerate(s["payoff"]):
            add("payoff", 1.8 if i == len(s["payoff"]) - 1 else 1.1, **p)
        add("flash", 0.25)
        add("end", float(s.get("end_dur", 3.75)))
        self.segs = segs; self.dur = t; self.n = int(round(t * FPS))
        self.cuts = [g["t0"] for g in segs[1:]]

    # ---------- static layers ----------
    def _static(self):
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        self.yy, self.xx = yy, xx
        self.vig = np.clip(1.25 - 0.85 * (((xx - W / 2) / (W * 0.62)) ** 2 + ((yy - H / 2) / (H * 0.58)) ** 2), 0.18, 1)[..., None]
        if self.bright:
            self.vig = 0.82 + 0.18 * self.vig
        r = np.random.default_rng(7)
        self.grain = [r.normal(0, 7.5, (H // 2, W // 2, 1)).astype(np.float32).repeat(2, 0).repeat(2, 1) for _ in range(8)]
        hot = tuple(min(255, int(c * 0.6 + 255 * 0.4)) for c in self.acc)
        f_slam = FB(XB, 470)
        self.slam = {}
        for sl in self.s["slams"]:
            w = sl["word"].upper()
            ss = self.s.get("slam_style", "neon")
            if ss == "block":    # solid accent letters, thick black keyline, hot glow
                self.slam[w] = (self.text(w, f_slam, fill=(0, 0, 0, 255), stroke=16, stroke_fill=(0, 0, 0, 255), glow=30, spacing=14),
                                self.text(w, f_slam, fill=self.acc + (255,), stroke=0, spacing=14))
            elif ss == "stamp":  # distressed rubber stamp, tilted
                self.slam[w] = (self.stamp_word(w, 330), Image.new("RGBA", (2, 2), (0, 0, 0, 0)))
            elif ss == "ghost":  # hairline white outline, faint fill, soft accent bloom
                self.slam[w] = (self.text(w, f_slam, fill=self.acc + (40,), stroke=3, stroke_fill=(255, 255, 255, 255), glow=34, spacing=30),
                                self.text(w, f_slam, fill=(255, 255, 255, 30), spacing=30))
            else:
                self.slam[w] = (self.text(w, f_slam, stroke=7, stroke_fill=hot + (255,), glow=22, spacing=18),
                                self.text(w, f_slam, stroke=3, stroke_fill=(255, 238, 238, 255), spacing=18))
        f_title = FB(XB, 205)
        title = self.s["title"].upper()
        while f_title.size > 90 and f_title.getlength(title) > W * 0.86:
            f_title = FB(XB, f_title.size - 10)
        self.title = self.text(title, f_title, fill=WHITE + (255,), glow=26, spacing=4)
        self.presents = self.text(self.s.get("presents", "HSW365 MEDIA PRESENTS"), FB(MONO, 30), fill=(200, 200, 210, 255), spacing=8)
        self.title_dark = self.text(title, f_title, fill=(10, 10, 15, 255), spacing=4)
        self.presents_dark = self.text(self.s.get("presents", "HSW365 MEDIA PRESENTS"), FB(MONO, 30), fill=(10, 10, 15, 255), spacing=8)
        f_tc = FB(XB, 150)
        while f_tc.size > 70 and f_tc.getlength(title) + 40 * len(title) > W * 0.9:
            f_tc = FB(XB, f_tc.size - 8)
        self.title_clean = self.text(title, f_tc, fill=WHITE + (255,), spacing=40)
        bug = self.s.get("bug")
        self.bug = None
        if bug:
            self.bug = self.text(bug["text"].upper(), FB(XB, 56), fill=WHITE + (255,), glow=0, spacing=12)
            dot = Image.new("RGBA", (30, 30), (0, 0, 0, 0)); ImageDraw.Draw(dot).ellipse((2, 2, 28, 28), fill=self.acc + (255,))
            self.bug_dot = dot
        self.logo = None
        if self.s.get("logo"):
            lg = Image.open(os.path.join(ROOT, self.s["logo"])).convert("RGBA")
            lh = 118; lg = lg.resize((int(lg.width * lh / lg.height), lh), Image.LANCZOS)
            tile = Image.new("RGBA", (lg.width + 28, lh + 28), (0, 0, 0, 0))
            ImageDraw.Draw(tile).rounded_rectangle((0, 0, tile.width - 1, tile.height - 1), radius=18, fill=(8, 8, 10, 235))
            tile.alpha_composite(lg, (14, 14)); self.logo = tile
        self.impact = {g["impact"]: self.stamp_word(g["impact"], color=g.get("impact_color")) for g in self.segs if g.get("impact")}
        self.hook = None
        hk = self.s.get("hook")
        if hk and hk.get("text"):     # scroll-stopping hook caption: black words on white boxes, first ~2s
            f_h = FI("Inter-ExtraBold.otf", 66); lines = _wrap(hk["text"], f_h, W * 0.8)
            lh = 96; ww = int(max(f_h.getlength(ln) for ln in lines) + 64)
            lay = Image.new("RGBA", (ww, lh * len(lines) + 10), (0, 0, 0, 0)); hd = ImageDraw.Draw(lay)
            for n_, ln in enumerate(lines):
                lw = f_h.getlength(ln) + 56; x0 = (ww - lw) / 2; y0 = n_ * lh
                hd.rounded_rectangle((x0, y0, x0 + lw, y0 + lh - 8), radius=18, fill=(255, 255, 255, 250))
                hd.text((x0 + 28, y0 + 8), ln, font=f_h, fill=(12, 12, 16, 255))
            self.hook = lay; self.hook_dur = float(hk.get("dur", 2.2)); self.hook_y = float(hk.get("y", 470))
        self.f_sub = FI("Inter-SemiBold.otf", 52)
        self.end = self.end_layer()
        self.vo = []
        f_cap = FI("Inter-Bold.otf", 58)
        for v in self.s.get("vo", []):
            lay = None
            if self.s.get("vo_captions", True) and v.get("text"):
                lines = _wrap(v["text"], f_cap, W * 0.84)
                parts = [self.text(ln, f_cap, fill=(255, 255, 255, 255), stroke=5, stroke_fill=(0, 0, 0, 235)) for ln in lines]
                hh = sum(pp.height - 30 for pp in parts) + 30; ww = max(pp.width for pp in parts)
                lay = Image.new("RGBA", (ww, hh), (0, 0, 0, 0)); y = 0
                for pp in parts:
                    lay.alpha_composite(pp, ((ww - pp.width) // 2, y)); y += pp.height - 30
            self.vo.append(dict(v, layer=lay))
        r = np.random.default_rng(3); n = 70
        self.emb = dict(x=r.uniform(0, W, n), y0=r.uniform(0, H, n), v=r.uniform(40, 160, n), s=r.uniform(1.2, 3.6, n), ph=r.uniform(0, 6.28, n))
        self.bursts = []
        for k, g in enumerate(self.segs):
            if g.get("impact"):
                rr = np.random.default_rng(k + 1); m = 170
                ang = rr.uniform(-np.pi, 0.15, m); sp = rr.uniform(0.25, 1, m) * 900
                self.bursts.append(dict(t0=g["t0"] + (1.05 if g["kind"] == "open" else 0.35), vx=np.cos(ang) * sp, vy=np.sin(ang) * sp,
                                        sz=rr.uniform(2, 7, m), life=rr.uniform(0.5, 1.4, m)))
                g["hit"] = self.bursts[-1]["t0"]

    def text(self, text, font, fill=None, stroke=0, stroke_fill=None, glow=0, spacing=0):
        pad = stroke + glow + 20
        tw = int(font.getlength(text) + spacing * max(0, len(text) - 1)) + 2 * pad
        asc, desc = font.getmetrics(); th = asc + desc + 2 * pad
        lay = Image.new("RGBA", (tw, th), (0, 0, 0, 0)); d = ImageDraw.Draw(lay); x = pad
        for ch in text:
            d.text((x, pad), ch, font=font, fill=fill or (0, 0, 0, 0), stroke_width=stroke, stroke_fill=stroke_fill)
            x += font.getlength(ch) + spacing
        if glow:
            g = lay.getchannel("A").filter(ImageFilter.GaussianBlur(glow))
            gl = Image.new("RGBA", lay.size, self.acc + (0,)); gl.putalpha(g.point(lambda v: min(255, int(v * 1.6))))
            gl.alpha_composite(lay); lay = gl
        return lay

    def stamp_word(self, word, size=200, color=None):
        col = hexrgb(color) if color else self.acc
        k = size / 200; f = FB(XB, size); word = word.upper(); tw = int(f.getlength(word) + 120 * k); th = int(300 * k)
        lay = Image.new("RGBA", (tw, th), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
        d.rounded_rectangle((10, 10, tw - 10, th - 10), radius=int(18 * k), outline=col + (255,), width=int(16 * k))
        d.text((int(60 * k), int(18 * k)), word, font=f, fill=col + (255,))
        a = np.asarray(lay).copy()
        noise = cv2.GaussianBlur(np.random.default_rng(len(word)).random((th, tw)).astype(np.float32), (0, 0), 1.6)
        a[..., 3] = (a[..., 3] * np.clip((noise - 0.30) * 3.2, 0.15, 1)).astype(np.uint8)
        return Image.fromarray(a)

    def card(self, c, nflag, scan):
        f_hdr = FB(MONO, 30); f_row = FB(SB, 54); f_rowS = FB(MONO, 26); f_tag = FB(XB, 40)
        rows = c.get("rows", [])[:4]; cw = 900; ch = 140 + 210 * len(rows) - 50
        lay = Image.new("RGBA", (cw, ch), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
        d.rounded_rectangle((0, 0, cw - 1, ch - 1), radius=36, fill=(19, 19, 28, 238), outline=(51, 51, 63, 255), width=2)
        d.text((48, 44), c.get("title", "").upper(), font=f_hdr, fill=MUTED + (255,))
        d.line((48, 100, cw - 48, 100), fill=(51, 51, 63, 255), width=2)
        tag = c.get("tag", "ERROR").upper(); tagw = f_tag.getlength(tag) + 36
        for i, (a_, b_) in enumerate(rows):
            y = 140 + i * 210
            d.text((48, y), a_.upper(), font=f_row, fill=WHITE + (255,))
            d.text((48, y + 72), b_.upper(), font=f_rowS, fill=MUTED + (255,))
            if i < nflag:
                d.rounded_rectangle((cw - 48 - tagw, y + 14, cw - 48, y + 82), radius=12, fill=self.acc + (255,))
                d.text((cw - 48 - tagw + 18, y + 18), tag, font=f_tag, fill=(255, 255, 255, 255))
            if i < len(rows) - 1:
                d.line((48, y + 160, cw - 48, y + 160), fill=(36, 36, 47, 255), width=2)
        if scan is not None:
            sy = int(110 + scan * (ch - 150))
            beam = Image.new("RGBA", (cw, 80), (0, 0, 0, 0)); bd = ImageDraw.Draw(beam)
            for k in range(80):
                bd.line((0, k, cw, k), fill=self.acc + (int(110 * (1 - abs(k - 40) / 40) ** 2),))
            lay.alpha_composite(beam, (0, max(0, min(ch - 80, sy - 40))))
        return lay

    def panel(self, pn, p):
        f_hdr = FB(MONO, 30); f_ui = FB(XB, 92); f_uiS = FB(MONO, 30)
        steps = pn.get("steps", [])[:3]; cw, ch = 900, 560 if steps else 400
        lay = Image.new("RGBA", (cw, ch), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
        d.rounded_rectangle((0, 0, cw - 1, ch - 1), radius=36, fill=(19, 19, 28, 240), outline=(51, 51, 63, 255), width=2)
        d.text((48, 44), pn.get("label", self.s["title"]).upper(), font=f_hdr, fill=self.acc + (255,))
        d.text((48, 110), pn.get("title", "").upper(), font=f_ui, fill=WHITE + (255,))
        d.rounded_rectangle((48, 250, cw - 48, 280), radius=15, fill=(36, 36, 47, 255))
        d.rounded_rectangle((48, 250, 48 + max(30, int((cw - 96) * ease(p))), 280), radius=15, fill=self.acc + (255,))
        msg = pn.get("working", "WORKING...") if p < 1 else pn.get("done", "DONE")
        d.text((48, 312), msg.upper(), font=f_uiS, fill=(MUTED if p < 1 else WHITE) + (255,))
        for k, st in enumerate(steps):
            on = p > (k + 1) / (len(steps) + 0.2); x = 48 + k * 276
            d.rounded_rectangle((x, 380, x + 252, 510), radius=18, fill=(30, 30, 42, 255), outline=(self.acc if on else (51, 51, 63)) + (255,), width=3)
            d.text((x + 24, 404), st.upper(), font=f_uiS, fill=(WHITE if on else MUTED) + (255,))
            d.text((x + 24, 452), "READY" if on else "...", font=f_uiS, fill=(self.acc if on else MUTED) + (255,))
        return lay

    def end_layer(self):
        import segno
        e = self.s["end"]; lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
        wm = e.get("wordmark") or [self.s["title"].upper(), ""]
        if self.s.get("end_style") == "poster":
            return self._end_poster(e, lay, d, wm)
        if self.s.get("end_style") == "book":
            return self._end_book(e, lay, d, wm)
        f_end = FB(XB, 168)
        while f_end.size > 80 and f_end.getlength("".join(wm)) > W * 0.88:
            f_end = FB(XB, f_end.size - 8)
        w1 = f_end.getlength(wm[0]); w2 = f_end.getlength(wm[1]) if len(wm) > 1 else 0; x = (W - w1 - w2) / 2
        d.text((x, 250), wm[0], font=f_end, fill=WHITE + (255,))
        if len(wm) > 1:
            d.text((x + w1, 250), wm[1], font=f_end, fill=self.acc + (255,))
        f_tagl = FB(SB, 62)
        for k, line in enumerate(_wrap(e.get("tagline", ""), f_tagl, W * 0.88)[:2]):
            d.text(((W - f_tagl.getlength(line)) / 2, 460 + k * 70), line, font=f_tagl, fill=(220, 220, 228, 255))
        buf = io.BytesIO(); size, pad = 440, 30
        segno.make(e["link"], error="h").save(buf, kind="png", scale=20, border=0, dark="#0a0a0f", light="#ffffff")
        code = Image.open(buf).convert("RGBA").resize((size - 2 * pad, size - 2 * pad), Image.NEAREST)
        q = Image.new("RGBA", (size, size), (0, 0, 0, 0)); qd = ImageDraw.Draw(q)
        qd.rounded_rectangle((0, 0, size - 1, size - 1), radius=34, fill=(255, 255, 255, 255)); q.alpha_composite(code, (pad, pad))
        lay.alpha_composite(q, ((W - size) // 2, 640))
        f_cta = FB(XB, 64); f_small = FB(MONO, 28); f_tiny = FI("Inter-Medium.otf", 26)
        t = e.get("cta", "SCAN TO SIGN UP").upper(); d.text(((W - f_cta.getlength(t)) / 2, 1112), t, font=f_cta, fill=self.acc + (255,))
        for k, t in enumerate(e.get("lines", [])[:3]):
            fs = f_small
            while fs.size > 18 and fs.getlength(t) > W * 0.92:
                fs = FB(MONO, fs.size - 2)
            d.text(((W - fs.getlength(t)) / 2, 1220 + k * 52), t, font=fs, fill=(WHITE if k == 0 else MUTED) + (255,))
        for k, line in enumerate(_wrap(e.get("fine", ""), f_tiny, W * 0.86)[:2]):
            d.text(((W - f_tiny.getlength(line)) / 2, 1690 + k * 34), line, font=f_tiny, fill=(110, 110, 124, 255))
        t = "HSW365 MEDIA"; d.text(((W - f_small.getlength(t)) / 2, 1770), t, font=f_small, fill=(150, 150, 162, 255))
        if self.logo is not None:  # the HSW365 Media logo goes on every end card
            big = self.logo.resize((int(self.logo.width * 1.6), int(self.logo.height * 1.6)), Image.LANCZOS)
            lay.alpha_composite(big, ((W - big.width) // 2, 1390 + max(0, (270 - big.height) // 2)))
        return lay

    def _end_poster(self, e, lay, d, wm):
        """Left-aligned one-sheet: huge wordmark, accent rule, tagline, QR bottom-left with the call to action beside it."""
        import segno
        f_end = FB(XB, 250); mx = 80
        while f_end.size > 90 and f_end.getlength("".join(wm)) > W - 2 * mx:
            f_end = FB(XB, f_end.size - 8)
        w1 = f_end.getlength(wm[0])
        d.text((mx, 170), wm[0], font=f_end, fill=WHITE + (255,))
        if len(wm) > 1:
            d.text((mx + w1, 170), wm[1], font=f_end, fill=self.acc + (255,))
        d.rectangle((mx, 170 + f_end.size + 30, mx + 190, 170 + f_end.size + 40), fill=self.acc + (255,))
        f_tagl = FB(SB, 66); ty = 170 + f_end.size + 80
        for k, line in enumerate(_wrap(e.get("tagline", ""), f_tagl, W - 2 * mx)[:3]):
            d.text((mx, ty + k * 76), line, font=f_tagl, fill=(226, 226, 232, 255))
        buf = io.BytesIO(); size, pad = 500, 32; qy = 960
        segno.make(e["link"], error="h").save(buf, kind="png", scale=20, border=0, dark="#0a0a0f", light="#ffffff")
        code = Image.open(buf).convert("RGBA").resize((size - 2 * pad, size - 2 * pad), Image.NEAREST)
        q = Image.new("RGBA", (size, size), (0, 0, 0, 0)); qd = ImageDraw.Draw(q)
        qd.rounded_rectangle((0, 0, size - 1, size - 1), radius=30, fill=(255, 255, 255, 255)); q.alpha_composite(code, (pad, pad))
        lay.alpha_composite(q, (mx, qy))
        f_cta = FB(XB, 70); cx0 = mx + size + 44
        for k, line in enumerate(_wrap(e.get("cta", "SCAN TO SIGN UP").upper(), f_cta, W - cx0 - 50)[:4]):
            d.text((cx0, qy + 40 + k * 80), line, font=f_cta, fill=self.acc + (255,))
        f_small = FB(MONO, 28); f_tiny = FI("Inter-Medium.otf", 26)
        for k, t in enumerate(e.get("lines", [])[:3]):
            fs = f_small
            while fs.size > 18 and fs.getlength(t) > W - 2 * mx:
                fs = FB(MONO, fs.size - 2)
            d.text((mx, qy + size + 50 + k * 52), t, font=fs, fill=(WHITE if k == 0 else MUTED) + (255,))
        for k, line in enumerate(_wrap(e.get("fine", ""), f_tiny, W - 2 * mx)[:2]):
            d.text((mx, 1690 + k * 34), line, font=f_tiny, fill=(110, 110, 124, 255))
        d.text((mx, 1770), "HSW365 MEDIA", font=f_small, fill=(150, 150, 162, 255))
        return lay

    def _end_book(self, e, lay, d, wm):
        """Book one-sheet: real cover with a soft shadow (or the title set big), author, QR to the book's Amazon page."""
        import segno
        mx = 80; y = 230 if e.get("cover") else 470
        if self.logo is not None:
            big = self.logo.resize((int(self.logo.width * 1.25), int(self.logo.height * 1.25)), Image.LANCZOS)
            lay.alpha_composite(big, (W - mx - big.width, 70))
        if e.get("badge"):
            fb = FB(MONO, 30); t = e["badge"].upper(); bw = fb.getlength(t) + 44
            d.rounded_rectangle((mx, 92, mx + bw, 150), radius=29, fill=self.acc + (255,))
            d.text((mx + 22, 104), t, font=fb, fill=(10, 10, 14, 255))
        if e.get("cover"):
            cv = Image.open(os.path.join(ROOT, e["cover"])).convert("RGBA")
            ch = 900; cv = cv.resize((int(cv.width * ch / cv.height), ch), Image.LANCZOS)
            sh = Image.new("RGBA", (cv.width + 120, ch + 120), (0, 0, 0, 0))
            ImageDraw.Draw(sh).rectangle((60, 75, 60 + cv.width, 75 + ch), fill=(0, 0, 0, 200))
            sh = sh.filter(ImageFilter.GaussianBlur(26)); cx = (W - cv.width) // 2
            lay.alpha_composite(sh, (cx - 60, y - 60)); lay.alpha_composite(cv, (cx, y))
            y += ch + 40
        else:
            f_end = FB(XB, 210)
            for line in wm:
                if not line: continue
                while f_end.size > 90 and f_end.getlength(line) > W - 2 * mx:
                    f_end = FB(XB, f_end.size - 8)
            for k, line in enumerate([l for l in wm if l]):
                d.text(((W - f_end.getlength(line)) / 2, y), line, font=f_end, fill=(WHITE if k == 0 else self.acc) + (255,))
                y += f_end.size + 6
            f_tagl = FB(SB, 60); y += 20
            for line in _wrap(e.get("tagline", ""), f_tagl, W - 2 * mx)[:3]:
                d.text(((W - f_tagl.getlength(line)) / 2, y), line, font=f_tagl, fill=(226, 226, 232, 255)); y += 70
            y += 30
        f_auth = FB(MONO, 32); t = e.get("author", "").upper()
        if t:
            d.text(((W - f_auth.getlength(t)) / 2, y), t, font=f_auth, fill=(235, 235, 240, 255)); y += 70
        buf = io.BytesIO(); size, pad = 340, 24; qy = max(y + 10, 1300) if e.get("cover") else y + 50
        segno.make(e["link"], error="h").save(buf, kind="png", scale=20, border=0, dark="#0a0a0f", light="#ffffff")
        code = Image.open(buf).convert("RGBA").resize((size - 2 * pad, size - 2 * pad), Image.NEAREST)
        q = Image.new("RGBA", (size, size), (0, 0, 0, 0)); qd = ImageDraw.Draw(q)
        qd.rounded_rectangle((0, 0, size - 1, size - 1), radius=26, fill=(255, 255, 255, 255)); q.alpha_composite(code, (pad, pad))
        lay.alpha_composite(q, (mx, qy))
        f_cta = FB(XB, 66); cx0 = mx + size + 40; ly = qy + 20
        for line in _wrap(e.get("cta", "SCAN TO BUY").upper(), f_cta, W - cx0 - 50)[:3]:
            d.text((cx0, ly), line, font=f_cta, fill=self.acc + (255,)); ly += 74
        f_small = FB(MONO, 26)
        for t in e.get("lines", [])[:3]:
            fs = f_small
            while fs.size > 16 and fs.getlength(t) > W - cx0 - 40:
                fs = FB(MONO, fs.size - 2)
            d.text((cx0, ly + 10), t, font=fs, fill=(WHITE + (255,))); ly += 44
        f_tiny = FI("Inter-Medium.otf", 24)
        for k, line in enumerate(_wrap(e.get("fine", ""), f_tiny, W - 2 * mx)[:2]):
            d.text((mx, 1760 + k * 32), line, font=f_tiny, fill=(130, 130, 144, 255))
        return lay

    # ---------- drawing ----------
    def grade(self, a, warm=0.0, sat=1.0, contrast=1.12):
        if self.mono:  # silver black-and-white: deep blacks, soft whites, no colour cast
            lum = a @ np.array([0.299, 0.587, 0.114], np.float32)
            lum = (lum - 118) * 1.28 + 112
            return np.repeat(np.clip(lum, 0, 255)[..., None], 3, axis=2) * np.array([1.0, 0.99, 0.96], np.float32)
        if self.bright:  # high-key: lift shadows, keep color punchy, no cool crush
            lum = a @ np.array([0.299, 0.587, 0.114], np.float32)
            a = lum[..., None] + (a - lum[..., None]) * sat * 1.12
            a = (a - 128) * min(contrast, 1.05) + 128
            a = a * 0.9 + 30
            hi = np.clip((lum - 120) / 135, 0, 1)[..., None]
            return a + hi * np.array([10, 6, -4], np.float32) * (0.4 + warm)
        lum = a @ np.array([0.299, 0.587, 0.114], np.float32)
        a = lum[..., None] + (a - lum[..., None]) * sat
        a = (a - 128) * contrast + 128
        sh = np.clip(1 - lum / 140, 0, 1)[..., None]
        a = a + sh * np.array([-10, 4, 12], np.float32) * (1 - warm)
        hi = np.clip((lum - 120) / 135, 0, 1)[..., None]
        return a + hi * np.array([14, 6, -10], np.float32) * (0.5 + warm)

    def shot(self, name, p, z0, z1, cx=0.5, cy=0.42, shake=(0, 0), warm=False, sat=1.0, contrast=1.12):
        if name in self.clips:  # the footage moves by itself: keep the framing, drop the fake zoom
            z0 = z1 = min(z0, z1)
        z = z0 + (z1 - z0) * ease_io(p); ox, oy = cx * W, cy * H
        M = np.float32([[z, 0, W / 2 - z * ox + shake[0]], [0, z, H / 2 - z * oy + shake[1]]])
        a = cv2.warpAffine(self.plate(name), M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        mp = os.path.join(ROOT, self.s["shots_dir"], f"{name}.mask.png")
        self._mask = None
        if os.path.exists(mp):  # a composited person: effects like traffic pass behind them
            if name not in self._masks:
                self._masks[name] = cv2.resize(cv2.imread(mp, cv2.IMREAD_GRAYSCALE), (W, H)).astype(np.float32) / 255
            self._mask = cv2.warpAffine(self._masks[name], M, (W, H), flags=cv2.INTER_LINEAR)[..., None]
        return self.grade(a, warm=0.85 if warm else 0.0, sat=sat, contrast=contrast)

    def comp(self, arr, lay, cx, cy, scale=1.0, alpha=1.0, rot=0.0):
        if alpha <= 0.01:
            return arr
        if scale != 1.0:
            lay = lay.resize((max(1, int(lay.width * scale)), max(1, int(lay.height * scale))), Image.LANCZOS)
        if rot:
            lay = lay.rotate(rot, resample=Image.BICUBIC, expand=True)
        l = np.asarray(lay).astype(np.float32)
        x0 = int(cx - l.shape[1] / 2); y0 = int(cy - l.shape[0] / 2)
        sx0, sy0 = max(0, -x0), max(0, -y0); x0c, y0c = max(0, x0), max(0, y0)
        x1c, y1c = min(W, x0 + l.shape[1]), min(H, y0 + l.shape[0])
        if x1c <= x0c or y1c <= y0c:
            return arr
        sub = l[sy0:sy0 + (y1c - y0c), sx0:sx0 + (x1c - x0c)]; a = sub[..., 3:4] / 255 * alpha
        arr[y0c:y1c, x0c:x1c] = arr[y0c:y1c, x0c:x1c] * (1 - a) + sub[..., :3] * a
        return arr

    def subtitle(self, arr, text, a):
        lay = self.text(text, self.f_sub, fill=(250, 250, 252, 255))
        sh = self.text(text, self.f_sub, fill=(0, 0, 0, 200)).filter(ImageFilter.GaussianBlur(6))
        self.comp(arr, sh, W / 2, 1503, alpha=a); return self.comp(arr, lay, W / 2, 1500, alpha=a)

    def embers(self, arr, t, amt):
        if self.mono:
            return
        e = self.emb; ov = np.zeros((H, W), np.float32)
        ys = (e["y0"] - e["v"] * t) % H; xs = e["x"] + 30 * np.sin(t * 1.3 + e["ph"]); fl = 0.5 + 0.5 * np.sin(t * 7 + e["ph"] * 3)
        for X, Y, s, f in zip(xs, ys, e["s"], fl):
            cv2.circle(ov, (int(X), int(Y)), int(s + 0.5), float(0.5 + 0.5 * f), -1, cv2.LINE_AA)
        hot = np.array([min(255, c + 40) for c in self.acc], np.float32)
        arr += (cv2.GaussianBlur(ov, (0, 0), 3) * 1.8 + ov)[..., None] * hot * 0.6 * amt

    def burst(self, arr, t):
        if self.mono:
            return
        for b in self.bursts:
            dt = t - b["t0"]
            if dt < 0 or dt > 1.5:
                continue
            px = 560 + b["vx"] * dt; py = 860 + b["vy"] * dt + 700 * dt * dt; al = np.clip(1 - dt / b["life"], 0, 1)
            ov = np.zeros((H, W), np.float32)
            for X, Y, s, a in zip(px, py, b["sz"], al):
                if a > 0 and 0 <= X < W and 0 <= Y < H:
                    cv2.circle(ov, (int(X), int(Y)), int(s), float(a), -1, cv2.LINE_AA)
            arr += (cv2.GaussianBlur(ov, (0, 0), 6) * 1.5 + ov)[..., None] * np.array(self.acc, np.float32) * 0.9

    def traffic(self, arr, t):
        """Cars racing past at night: head/tail-light streaks whipping across the lower frame, with a bloom."""
        ov = np.zeros((H, W, 3), np.float32)
        for k in range(6):
            lane = 1430 + 95 * (k % 3); spd = 2600 + 900 * ((k * 37) % 5); per = 1.7 + 0.35 * k
            ph = ((t + k * 0.53) % per) / per
            x = -900 + (W + 1800) * ph if k % 2 == 0 else W + 900 - (W + 1800) * ph
            col = (255, 46, 40) if k % 2 == 0 else (255, 244, 220)
            ln = int(spd * 0.22)
            for dy in (0, 26):
                cv2.line(ov, (int(x), lane + dy), (int(x - ln if k % 2 == 0 else x + ln), lane + dy + 4), col, 7, cv2.LINE_AA)
        ov = cv2.GaussianBlur(ov, (0, 0), 3) + cv2.GaussianBlur(ov, (0, 0), 22) * 1.6
        if self._mask is not None:
            ov = ov * (1 - self._mask)
        arr += ov * 0.85

    @staticmethod
    def shake(t, t0, amp=26):
        dt = t - t0
        if dt < 0 or dt > 0.4:
            return (0, 0)
        k = amp * np.exp(-dt * 11); return (k * np.sin(dt * 95), k * np.cos(dt * 77))

    def fade(self, t, g, a=0.15):
        return clamp((t - g["t0"] - a) * 5) * clamp((g["t1"] - 0.05 - t) * 8)

    def frame(self, i):
        t = i / FPS
        g = next((x for x in self.segs if x["t0"] <= t < x["t1"]), self.segs[-1])
        p = (t - g["t0"]) / (g["t1"] - g["t0"]); k = g["kind"]
        zoom = g.get("zoom"); self._now = t - g["t0"]
        if k in ("open", "callback"):
            hit = g.get("hit", g["t0"] + 0.35); sh = self.shake(t, hit)
            z = zoom or ([1.32, 1.16] if k == "open" else [1.2, 1.1])
            arr = self.shot(g["shot"], p, z[0], z[1], g.get("cx", 0.5), g.get("cy", 0.42), sh, contrast=1.2)
            if g.get("impact") and t >= hit:
                q = (t - hit) / 0.1
                self.comp(arr, self.impact[g["impact"]], W / 2 + sh[0], 1280 + sh[1], 1.5 - 0.5 * ease(q), clamp(q * 2), rot=7 if k == "open" else -6)
            self.burst(arr, t)
            if hit <= t < hit + 0.07:
                arr = arr * 0.4 + 255 * 0.6
        elif k == "title":
            src = self.segs[0]["shot"]; ts = self.s.get("title_style", "smoke")
            if ts == "clean":    # black art-film card: tracked wordmark between two hairlines that draw outward
                arr = np.ones((H, W, 3), np.float32) * np.array(BASE, np.float32) * 0.55
                arr += np.exp(-(((self.xx - W / 2) / 700) ** 2 + ((self.yy - H / 2) / 420) ** 2))[..., None] * np.array(self.acc, np.float32) * 0.14
                q = ease(p * 2.2); half = int(W * 0.40 * q)
                for yy_ in (H // 2 - 150, H // 2 + 150):
                    cv2.line(arr, (W // 2 - half, yy_), (W // 2 + half, yy_), tuple(float(c) for c in self.acc), 3, cv2.LINE_AA)
                self.comp(arr, self.title_clean, W / 2, H / 2, 1.06 - 0.06 * ease(p * 2), clamp((p - 0.1) * 4))
                self.comp(arr, self.presents, W / 2, H / 2 - 250, 1.0, clamp((p - 0.2) * 4))
            elif ts == "wipe":   # flat accent block wipes in, ink-black title, diagonal rule texture
                q = ease(p * 4.5); edge = int(W * q)
                arr = np.ones((H, W, 3), np.float32) * np.array(BASE, np.float32)
                col = np.array(self.acc, np.float32)
                tex = (1 - 0.07 * (((self.xx + self.yy) // 46) % 2))[..., None]
                arr[:, :edge] = (col * tex)[:, :edge] * (0.92 + 0.08 * (1 - self.yy[:, :edge, None] / H))
                self.comp(arr, self.title_dark, W / 2, H / 2, 1.12 - 0.12 * ease(p * 3), clamp((p - 0.12) * 6))
                self.comp(arr, self.presents_dark, W / 2, H / 2 - 190, 1.0, clamp((p - 0.25) * 4))
            elif ts == "photo":  # title over the opening shot, pulled back and darkened
                arr = self.shot(src, p, 1.10, 1.02, cy=0.45, contrast=1.1) * (0.5 if not self.bright else 0.62)
                self.comp(arr, self.title, W / 2, H / 2, 1.1 - 0.1 * ease(p * 3), clamp(p * 6))
                self.comp(arr, self.presents, W / 2, H / 2 - 190, 1.0, clamp((p - 0.15) * 4))
                cv2.line(arr, (W // 2 - int(260 * ease(p * 2)), H // 2 + 150), (W // 2 + int(260 * ease(p * 2)), H // 2 + 150), tuple(float(c) for c in self.acc), 8, cv2.LINE_AA)
            else:
                bg = cv2.GaussianBlur(self.shot(src, 0.5, 1.6, 1.6, cy=0.3, sat=0.0, contrast=0.9), (0, 0), 28) * (0.75 if self.bright else 0.35)
                arr = bg * (0.35 + 0.95 * np.array(self.acc, np.float32) / 255)
                self.embers(arr, t, 0.8)
                self.comp(arr, self.title, W / 2, H / 2, 1.14 - 0.14 * ease(p * 3), clamp(p * 6))
                self.comp(arr, self.presents, W / 2, H / 2 - 190, 1.0, clamp((p - 0.15) * 4))
            if t < g["t0"] + 0.06:
                arr = arr * 0.3 + 255 * 0.7
        elif k == "scene":
            z = zoom or [1.08, 1.18]
            arr = self.shot(g["shot"], p, z[0], z[1], g.get("cx", 0.5), g.get("cy", 0.4), warm=g.get("warm", False), sat=g.get("sat", 1.0))
            if g.get("tense"):
                arr = arr * (0.55 + 0.45 * self.vig) + (1 - self.vig) * np.array(self.acc, np.float32) * 0.25
            if g.get("sub"):
                self.subtitle(arr, g["sub"], self.fade(t, g))
        elif k == "card":
            bgname = g.get("bg") or next(iter(self.img))
            arr = cv2.GaussianBlur(self.shot(bgname, 0.3, 1.3, 1.3, sat=0.4), (0, 0), 20) * (0.7 if self.bright else 0.35)
            rows = len(g["card"].get("rows", [])); dur = g["t1"] - g["t0"]
            nflag = min(rows, int(max(0, t - g["t0"] - 0.35) / ((dur - 0.6) / max(1, rows))) + (1 if t - g["t0"] > 0.35 else 0))
            scan = clamp((t - g["t0"] - 0.05) / (dur - 0.25)) if t < g["t1"] - 0.15 else None
            self.comp(arr, self.card(g["card"], nflag, scan), W / 2, H / 2, 1.04 - 0.04 * ease(p), clamp(p * 6))
        elif k == "slam":
            w = g["word"].upper()
            if g.get("panel"):
                arr = cv2.GaussianBlur(self.shot(g["shot"], 0.8, 1.5, 1.5, cx=0.3, cy=0.5), (0, 0), 16) * 0.45
                self.comp(arr, self.panel(g["panel"], clamp(p / 0.85)), W / 2, 1330)
            else:
                z = zoom or [1.06, 1.16]
                arr = self.shot(g["shot"], p, z[0], z[1], g.get("cx", 0.5), g.get("cy", 0.42), self.shake(t, g["t0"], 18), warm=g.get("warm", False))
            q = (t - g["t0"]) / 0.14; outer, core = self.slam[w]
            sc = (1.28 - 0.28 * ease(q)) * min(1.0, W * 0.9 / outer.width)
            rot = -5 if self.s.get("slam_style") == "stamp" else 0
            self.comp(arr, outer, W / 2, H / 2 - 30, sc, clamp(q * 1.4), rot=rot); self.comp(arr, core, W / 2, H / 2 - 30, sc, clamp(q * 1.4) * 0.9, rot=rot)
        elif k == "payoff":
            z = zoom or [1.06, 1.14]
            arr = self.shot(g["shot"], p, z[0], z[1], g.get("cx", 0.5), g.get("cy", 0.42), warm=g.get("warm", True), contrast=1.06)
            if g.get("sub"):
                self.subtitle(arr, g["sub"], self.fade(t, g, 0.3))
        elif k == "flash":
            arr = np.ones((H, W, 3), np.float32) * np.array(self.acc, np.float32) * (1 - 0.6 * p) + 255 * max(0, 0.5 - p)
        else:
            arr = np.ones((H, W, 3), np.float32) * np.array(BASE, np.float32)
            glow = np.exp(-(((self.xx - W / 2) / 520) ** 2 + ((self.yy - 860) / 640) ** 2))[..., None] * (np.array(self.acc, np.float32) * 0.3)
            arr += glow * (0.8 + 0.2 * np.sin(t * 2))
            self.embers(arr, t, 0.6)
            self.comp(arr, self.end, W / 2, H / 2, 1.03 - 0.03 * ease((t - g["t0"]) / 0.5), clamp((t - g["t0"]) * 3))
        if g.get("traffic"):
            self.traffic(arr, t)
        if k not in ("end", "flash") and not (k == "slam" and g.get("panel")):
            for v in self.vo:
                if self.hook is not None and v["at"] < self.hook_dur:
                    continue   # the hook caption already carries the opening line; don't print it twice
                if v["layer"] is not None and v["at"] - 0.05 <= t < v["at"] + v["len"] + 0.15:
                    a = clamp((t - v["at"] + 0.05) * 8) * clamp((v["at"] + v["len"] + 0.15 - t) * 8)
                    self.comp(arr, v["layer"], W / 2, v.get("y", 1580), 1.0, a)
        if self.bug is not None and k not in ("end", "flash", "title"):
            pos = (self.s["bug"].get("pos") or "tl"); bw = self.bug.width + 44
            bx = 70 + bw / 2 if pos in ("tl", "bl") else W - 70 - bw / 2; by = 110 if pos in ("tl", "tr") else H - 110
            self.comp(arr, self.bug_dot, bx - self.bug.width / 2 - 8, by, 1.0, 0.95)
            self.comp(arr, self.bug, bx + 18, by, 1.0, 0.92)
        if self.hook is not None and t < self.hook_dur:
            self.comp(arr, self.hook, W / 2, self.hook_y, 1.14 - 0.14 * ease(t / 0.16),
                      clamp(t / 0.06) * clamp((self.hook_dur - t) / 0.18))
        if self.logo is not None and k not in ("end", "flash"):
            self.comp(arr, self.logo, W - 60 - self.logo.width / 2, 70 + self.logo.height / 2, 0.82, 0.9)
        cs = self.s.get("cut_style", "flash")
        for c in self.cuts:
            d_ = t - c
            if cs == "glitch" and 0 <= d_ < 4 / FPS:
                rr = np.random.default_rng(int(c * 100) + i); dx = int(rr.integers(14, 40)) * (1 if i % 2 else -1)
                arr = np.stack([np.roll(arr[..., 0], dx, 1), arr[..., 1], np.roll(arr[..., 2], -dx, 1)], -1)
                for _ in range(5):
                    y0 = int(rr.integers(0, H - 120)); hh = int(rr.integers(20, 110))
                    arr[y0:y0 + hh] = np.roll(arr[y0:y0 + hh], int(rr.integers(-90, 90)), 1)
                arr = arr * 1.1 + 6
            elif cs == "dip" and -2 / FPS <= d_ < 2 / FPS:
                arr = arr * 0.18
            elif cs == "whip" and 0 <= d_ < 3 / FPS:
                kx = 121 - 30 * int(d_ * FPS); arr = cv2.blur(arr, (kx | 1, 1)) * 1.08
            elif cs == "flash" and 0 <= d_ < 2 / FPS:
                arr = arr * 1.18 + 8
        arr = arr * self.vig + self.grain[i % 8]
        if t > self.dur - 0.5:
            arr *= clamp((self.dur - t) / 0.5)
        return np.clip(arr, 0, 255).astype(np.uint8)

    # ---------- score ----------
    def audio(self, path):
        SR = 44100; D = self.dur; n = int(SR * D); a = np.zeros(n); tt = np.arange(n) / SR; r = np.random.default_rng(11)
        def seg(t0, d):
            i0 = int(t0 * SR); m = max(0, min(n - i0, int(d * SR))); return i0, m, np.arange(m) / SR
        def boom(t0, amp=1.0):
            i0, m, x = seg(t0, 2.2); f = (38 + 110 * np.exp(-x * 9)) * self.kshift
            s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-x * 1.8)
            nz = np.convolve(r.normal(0, 1, m), np.ones(18) / 18, "same") * np.exp(-x * 14)
            a[i0:i0 + m] += amp * (0.95 * s + 0.55 * nz)
        def braam(t0, root=43.65, amp=0.5, d=2.4):
            i0, m, x = seg(t0, d); s = np.zeros(m)
            for mult in (1, 1.5, 2, 2.997, 4):
                for det in (-0.6, 0, 0.7):
                    ph = 2 * np.pi * ((root * self.kshift) * mult + det) * x
                    s += sum(np.sin(k * ph) / k for k in range(1, 7)) / mult
            a[i0:i0 + m] += amp * np.tanh(s * 0.25) * np.clip(x / 0.04, 0, 1) * np.exp(-x * 1.1)
        def riser(t0, t1, amp=0.25):
            if t1 <= t0:
                return
            i0, m, x = seg(t0, t1 - t0); p = x / (t1 - t0); nz = r.normal(0, 1, m)
            hp = nz - np.convolve(nz, np.ones(4) / 4, "same")
            a[i0:i0 + m] += amp * (0.5 * hp + 0.4 * np.sin(2 * np.pi * np.cumsum(200 + 1600 * p ** 2) / SR)) * p ** 2.2
        def tick(t0, amp=0.18):
            i0, m, x = seg(t0, 0.05); a[i0:i0 + m] += amp * np.sin(2 * np.pi * 2600 * x) * np.exp(-x * 120)
        def thump(t0, amp=0.5):
            i0, m, x = seg(t0, 0.4); a[i0:i0 + m] += amp * np.sin(2 * np.pi * np.cumsum((50 + 60 * np.exp(-x * 30)) * self.kshift) / SR) * np.exp(-x * 9)
        def drone(t0, t1, freqs, amp):
            i0, m, x = seg(t0, t1 - t0)
            s = sum(np.sin(2 * np.pi * f * self.kshift * x + 0.3 * np.sin(2 * np.pi * 0.2 * x + k)) for k, f in enumerate(freqs)) / len(freqs)
            a[i0:i0 + m] += amp * s * np.clip(x / 0.5, 0, 1) * np.clip(((t1 - t0) - x) / 0.4, 0, 1)
        def blip(t0, f, amp=0.12, d=0.12):
            i0, m, x = seg(t0, d); a[i0:i0 + m] += amp * np.sin(2 * np.pi * f * x) * np.exp(-x * 30)
        def clang(t0, amp=0.22):
            i0, m, x = seg(t0, 1.2); a[i0:i0 + m] += amp * sum(np.sin(2 * np.pi * f * x) for f in (523, 1371, 2219, 3010)) / 4 * np.exp(-x * 4)
        S = {}
        for g in self.segs:
            S.setdefault(g["kind"], []).append(g)
        op = S["open"][0]; drone(0, op["t1"], (41.2, 61.7, 82.4), 0.16)
        hit = op.get("hit", 1.05); riser(0.1, hit, 0.22); boom(hit, 1.0); clang(hit, 0.25)
        ti = S["title"][0]["t0"]; boom(ti, 0.9); braam(ti, 43.65, 0.55, 2.0)
        mids = [g for g in self.segs if g["kind"] in ("scene", "card")]
        if mids:
            m0, m1 = mids[0]["t0"], mids[-1]["t1"]
            drone(m0, m1, (55, 82.4, 103.8, 164.8), 0.10)
            for k, tb in enumerate(np.arange(m0, m1, 0.5 / self.tempo)):
                thump(tb, 0.42 if k % 2 == 0 else 0.22); tick(tb + 0.25 / self.tempo)
            for g in mids:
                boom(g["t0"], 0.35)
                if g["kind"] == "card":
                    rows = len(g["card"].get("rows", [])); dur = g["t1"] - g["t0"]
                    for j in range(rows):
                        tf = g["t0"] + 0.35 + j * (dur - 0.6) / max(1, rows); blip(tf, 880, 0.16, 0.25); blip(tf + 0.04, 1320, 0.1, 0.2)
            riser(mids[-1]["t0"], m1, 0.3)
        for j, g in enumerate(S["slam"]):
            boom(g["t0"], 1.0); braam(g["t0"], 49.0 if j == 1 else 43.65, 0.5, 1.4)
            if g.get("panel"):
                for q in range(len(g["panel"].get("steps", []))):
                    blip(g["t0"] + 0.05 + 0.3 * q, 1567, 0.1, 0.15)
        cb = S["callback"][0]; riser(S["slam"][-1]["t0"] + 0.1, cb.get("hit", cb["t0"] + 0.35), 0.28)
        boom(cb.get("hit", cb["t0"] + 0.35), 1.0); clang(cb.get("hit", cb["t0"] + 0.35), 0.3)
        p0, p1 = S["payoff"][0]["t0"], S["payoff"][-1]["t1"]
        drone(p0, p1, (130.8, 164.8, 196, 261.6), 0.13)
        for tb in np.arange(p0, p1, 0.43 / self.tempo):
            thump(tb, 0.35); tick(tb + 0.215 / self.tempo, 0.08)
        riser(p1 - 1.0, p1, 0.3)
        fl = S["flash"][0]["t0"]; boom(fl, 1.1); braam(fl, 65.4, 0.45, 2.6)
        drone(fl + 0.3, D, (65.4, 98, 130.8, 196), 0.10)
        ir_n = int(SR * 1.6); ir = r.normal(0, 1, ir_n) * np.exp(-np.arange(ir_n) / SR * 4.2); ir[0] = 0
        mix = a + np.fft.irfft(np.fft.rfft(a, 2 * n) * np.fft.rfft(ir, 2 * n))[:n] * 0.012
        mix *= np.clip((D - tt) / 0.6, 0, 1); mix = np.tanh(mix * 1.2); mix = mix / max(1e-6, np.max(np.abs(mix))) * 0.9
        voice = np.zeros(n)
        for v in self.vo:
            vi = (v["pcm"] * float(v.get("gain", 1.0)))
            i0 = int(v["at"] * SR); m = max(0, min(n - i0, len(vi)))
            voice[i0:i0 + m] += vi[:m]
        if self.vo:
            act = np.convolve((np.abs(voice) > 0.02).astype(float), np.ones(int(SR * 0.25)) / int(SR * 0.25), "same")
            env = 1 - float(self.s.get("duck", 0.6)) * np.clip(act * 3, 0, 1)
            mix = mix * env * 0.85 + voice * 0.95
            mix = np.tanh(mix * 1.05); mix = mix / max(1e-6, np.max(np.abs(mix))) * 0.92
        dl = int(SR * 0.011); R = np.concatenate([np.zeros(dl), mix[:-dl]]) * 0.5 + mix * 0.5
        with wave.open(path, "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
            w.writeframes((np.stack([mix, R], 1) * 32767).astype(np.int16).tobytes())


def _wrap(text, font, maxw):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        test = (cur + " " + w_).strip()
        if font.getlength(test) <= maxw:
            cur = test
        else:
            lines.append(cur); cur = w_
    if cur:
        lines.append(cur)
    return lines


def build(spec, out):
    """Render a trailer item to out (mp4). Returns seconds."""
    clean(spec)
    tr = Trailer(spec)
    wav = os.path.join(tempfile.mkdtemp(prefix="irun-trailer-"), "a.wav"); tr.audio(wav)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                          "-i", "-", "-i", wav, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-maxrate", "12M", "-bufsize", "24M",
                          "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    for i in range(tr.n):
        p.stdin.write(tr.frame(i).tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg failed")
    return tr.dur


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        spec = json.load(f)
    if len(sys.argv) > 3 and sys.argv[3] == "preview":
        tr = Trailer(spec)
        for ts in [float(x) for x in sys.argv[4].split(",")]:
            Image.fromarray(tr.frame(int(round(ts * FPS)))).save(f"{sys.argv[2]}_{ts:.2f}.png")
        print("seconds", tr.dur)
    else:
        print(json.dumps({"out": sys.argv[2], "seconds": build(spec, sys.argv[2])}))
