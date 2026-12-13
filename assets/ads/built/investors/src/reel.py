"""HSW365 investor Reel: 1080x1920, 30fps, timed to the narration word timings."""
import sys, subprocess, numpy as np, wave
sys.path.insert(0, '/home/user/build')
from PIL import Image, ImageDraw
from kit import font, logo, INK, INK2, LINE, CREAM, MUTED, ACCENT, APPS

W, H, FPS, DUR = 1080, 1920, 30, 17.6
M = 84
DIM = (110, 122, 144)

def ease(t):
    t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3

def text_img(s, fname, size, fill, track=0):
    f = font(fname, size)
    d = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    if track:
        w = int(sum(d.textlength(c, font=f) for c in s) + track * (len(s) - 1)) + 4
    else:
        w = int(d.textlength(s, font=f)) + 4
    asc, desc = f.getmetrics()
    im = Image.new('RGBA', (w, asc + desc + 4), (0, 0, 0, 0)); dd = ImageDraw.Draw(im)
    if track:
        x = 0
        for c in s:
            dd.text((x, 0), c, font=f, fill=fill); x += dd.textlength(c, font=f) + track
    else:
        dd.text((0, 0), s, font=f, fill=fill)
    return im

def fit(s, fname, size, maxw):
    d = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    while d.textlength(s, font=font(fname, size)) > maxw: size -= 2
    return size

# elements: (scene, appear_t, img, x, y)
E = []
def add(scene, t, s, fname, size, fill, x, y, track=0, maxw=None):
    if maxw: size = fit(s, fname, size, maxw)
    im = text_img(s, fname, size, fill, track); E.append((scene, t, im, x, y)); return im

FW = W - 2 * M
# scene windows
SC = [(0.0, 4.2), (4.2, 8.85), (8.85, 12.5), (12.5, 13.98), (13.98, DUR)]

# S0
add(0, 0.08, '13', 'InterDisplay-Black', 420, CREAM, M - 14, 330)
add(0, 0.72, 'AI APPS.', 'InterDisplay-Black', 150, CREAM, M, 800, maxw=FW)
add(0, 1.84, 'Built.', 'InterDisplay-Black', 120, MUTED, M, 1010)
add(0, 2.56, 'Priced.', 'InterDisplay-Black', 120, MUTED, M, 1150)
add(0, 3.44, 'Live.', 'InterDisplay-Black', 120, ACCENT, M, 1290)
# S1
rows = [(4.48, 'Answer calls.', 'CallTwin'), (5.6, 'Write estimates.', 'Estimates365'), (6.64, 'Post content.', 'iRun'), (7.84, 'Guard data.', 'SECURED365')]
add(1, 4.32, 'WHAT THEY DO', 'Inter-SemiBold', 26, ACCENT, M, 380, track=7)
for i, (t, a, b) in enumerate(rows):
    y = 470 + i * 250
    add(1, t, a, 'InterDisplay-Black', 104, CREAM, M, y, maxw=FW)
    add(1, t + 0.12, b.upper(), 'Inter-SemiBold', 28, MUTED, M + 4, y + 140, track=6)
# S2
add(2, 8.96, 'Invest in', 'InterDisplay-Black', 150, CREAM, M, 520)
add(2, 9.6, 'one app.', 'InterDisplay-Black', 150, CREAM, M, 700)
add(2, 10.4, 'STARTING AT', 'Inter-SemiBold', 30, MUTED, M + 4, 960, track=7)
add(2, 10.88, '$25,000', 'InterDisplay-Black', 230, ACCENT, M - 8, 1010, maxw=FW + 10)
add(2, 11.3, 'Equity in any single app, by private agreement.', 'Inter-Regular', 34, MUTED, M, 1320, maxw=FW)
# S3
add(3, 12.6, 'Or own', 'InterDisplay-Black', 190, CREAM, M, 640)
add(3, 13.12, 'them all.', 'InterDisplay-Black', 190, ACCENT, M, 860, maxw=FW)

LOGO = logo(110)
TAG1 = text_img('INVESTOR OPPORTUNITY', 'Inter-SemiBold', 24, CREAM, 6)
TAG2 = text_img('HSW365 MEDIA LLC  ·  2026', 'Inter-Medium', 20, MUTED, 4)
DISC = text_img('Not an offer to sell securities. Any investment is by private agreement only.', 'Inter-Regular', 22, DIM)
ROSTER = [text_img(a[0].upper(), 'InterDisplay-Black', 92, INK2 + (255,)) for a in APPS]
END = Image.open('/mnt/project-files/hsw365-investors/promo/hsw365-investor-flyer-story-1080x1920.png').convert('RGB')

def scene_at(t):
    for i, (a, b) in enumerate(SC):
        if a <= t < b: return i, t - a
    return len(SC) - 1, t - SC[-1][0]

rng = np.random.default_rng(3)

def frame(n):
    t = n / FPS
    s, ts = scene_at(t)
    if s == 4:
        z = 1.0 + 0.035 * min(1, ts / (DUR - SC[4][0]))
        im = END.resize((int(W * z), int(H * z)), Image.LANCZOS)
        im = im.crop(((im.width - W) // 2, (im.height - H) // 2, (im.width - W) // 2 + W, (im.height - H) // 2 + H)).convert('RGBA')
        a = ease(ts / 0.35)
        base = Image.new('RGBA', (W, H), INK + (255,))
        im = Image.blend(base, im, a)
    else:
        im = Image.new('RGBA', (W, H), INK + (255,))
        if s == 3:  # faint roster drifting behind
            y0 = 340 - int(ts * 50)
            for i, r in enumerate(ROSTER):
                im.alpha_composite(r, (M, y0 + i * 112))
        im.alpha_composite(LOGO, (M, 150))
        im.alpha_composite(TAG1, (W - M - TAG1.width, 186)); im.alpha_composite(TAG2, (W - M - TAG2.width, 226))
        d = ImageDraw.Draw(im)
        # accent rule that wipes in at each scene start
        d.line((M, 300, W - M, 300), fill=LINE, width=2)
        d.line((M, 300, M + int((W - 2 * M) * ease(ts / 0.5)), 300), fill=ACCENT, width=3)
        for sc, t0, el, x, y in E:
            if sc != s or t < t0 - 0.02: continue
            k = ease((t - t0) / 0.22)
            if k <= 0: continue
            e = el if k >= 1 else Image.fromarray((np.array(el) * np.array([1, 1, 1, k])).astype(np.uint8), 'RGBA')
            im.alpha_composite(e, (int(x), int(y + (1 - k) * 46)))
        im.alpha_composite(DISC, ((W - DISC.width) // 2, 1640))
    a = np.array(im.convert('RGB')).astype(np.int16)
    a += rng.normal(0, 4, (H, W, 1)).astype(np.int16)
    return np.clip(a, 0, 255).astype(np.uint8)

def bed(path):
    sr = 44100; n = int(DUR * sr); tt = np.arange(n) / sr
    drone = 0.08 * np.sin(2 * np.pi * 55 * tt) + 0.04 * np.sin(2 * np.pi * 82.4 * tt) + 0.025 * np.sin(2 * np.pi * 110 * tt + 0.3 * np.sin(2 * np.pi * 0.2 * tt))
    drone *= np.minimum(1, tt / 1.2) * np.minimum(1, (DUR - tt) / 1.5)
    out = drone.copy()
    hits = [0.08, 1.84, 2.56, 3.44, 4.48, 5.6, 6.64, 7.84, 8.96, 10.88, 12.96, 13.98]
    noise = np.random.default_rng(1).normal(0, 1, n)
    for h in hits:
        i = int(h * sr); L = int(0.9 * sr); seg = np.arange(min(L, n - i)) / sr
        env = np.exp(-seg * 7)
        boom = 0.45 * np.sin(2 * np.pi * (48 + 40 * np.exp(-seg * 30)) * seg) * env
        click = 0.08 * noise[i:i + len(seg)] * np.exp(-seg * 60)
        out[i:i + len(seg)] += boom + click
    # riser into the end card
    r0, r1 = int(12.6 * sr), int(13.98 * sr); seg = np.arange(r1 - r0) / sr
    out[r0:r1] += 0.06 * noise[r0:r1] * (seg / seg[-1]) ** 2
    out = np.tanh(out * 1.2) * 0.8
    pcm = (out * 32767).astype(np.int16)
    with wave.open(path, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())

if __name__ == '__main__':
    out = sys.argv[1]
    bed(out.replace('.mp4', '-bed.wav'))
    p = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                          '-c:v', 'libx264', '-preset', 'medium', '-crf', '19', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out], stdin=subprocess.PIPE)
    for n in range(int(DUR * FPS)):
        p.stdin.write(frame(n).tobytes())
    p.stdin.close(); p.wait(); print('done', out)
