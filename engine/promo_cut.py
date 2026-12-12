"""Cut a client promo from supplied footage (e.g. scenes filmed in ElevenLabs / Veo) plus pre-rendered brand layers.

  python engine/promo_cut.py content/ads/newark-holiday/spec.json

Spec:
  out_dir        where the finished files go (inside the repo)
  name           file name stem
  scenes         [{"src": url, "in": s, "dur": s}]  cut in order; footage is fetched once
  end            {"src": url, "in": s, "dur": s, "card": png}  blurred scene under a full-frame end card
  overlays       [{"png": path, "start": s, "end": s}]  static layers with short fades
  slam           {"dir": path, "start": s, "end": s}  PNG frame sequence (30 fps), last frame held
  vo             {"src": url, "delay": s}
  score          {"src": url, "under": 0.22, "open": 0.5}  music level under the voice and outside it
  flyers         [{"photo": url, "overlay": png, "w": px, "h": px, "y0": px, "out": file, "pdf": bool}]
Nothing is posted anywhere.
"""
import json
import os
import subprocess
import sys
import tempfile

import requests
from PIL import Image

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
W, H, FPS = 1080, 1920, 30


def fetch(url, path):
    if not os.path.exists(path):
        r = requests.get(url, timeout=600)
        r.raise_for_status()
        with open(path, "wb") as f:
            f.write(r.content)
    return path


def run(cmd):
    print("+", " ".join(cmd[:6]), "...", flush=True)
    subprocess.run(cmd, check=True)


def rp(p):
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def cut_video(spec, work, out_dir):
    srcs = {}
    for i, s in enumerate(spec["scenes"] + [spec["end"]]):
        if s["src"] not in srcs:
            srcs[s["src"]] = fetch(s["src"], os.path.join(work, f"src{len(srcs)}.mp4"))
    grade = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30," \
            "eq=contrast=1.04:saturation=1.03,noise=alls=5:allf=t,vignette=PI/5"
    parts = []
    for i, s in enumerate(spec["scenes"]):
        p = os.path.join(work, f"part{i}.mp4")
        run(["ffmpeg", "-y", "-v", "error", "-ss", str(s["in"]), "-t", str(s["dur"]), "-i", srcs[s["src"]],
             "-vf", grade, "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", p])
        parts.append(p)
    e = spec["end"]
    p = os.path.join(work, "part_end.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-ss", str(e["in"]), "-t", str(e["dur"]), "-i", srcs[e["src"]],
         "-loop", "1", "-t", str(e["dur"]), "-i", rp(e["card"]),
         "-filter_complex", f"[0:v]{grade},gblur=sigma=18,eq=brightness=-0.06[b];[1:v]format=rgba,fade=in:st=0:d=0.35:alpha=1[c];"
                            "[b][c]overlay=0:0:format=auto,format=yuv420p[v]",
         "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", p])
    parts.append(p)
    lst = os.path.join(work, "list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{x}'\n" for x in parts)
    base = os.path.join(work, "base.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", base])
    total = sum(s["dur"] for s in spec["scenes"]) + e["dur"]

    # brand layers
    inputs, chains, last = ["-i", base], [], "0:v"
    k = 1
    for o in spec.get("overlays", []):
        d = o["end"] - o["start"]
        inputs += ["-loop", "1", "-t", f"{d:.3f}", "-i", rp(o["png"])]
        chains.append(f"[{k}:v]format=rgba,fade=in:st=0:d=0.12:alpha=1,fade=out:st={max(0, d - 0.12):.3f}:d=0.12:alpha=1,"
                      f"setpts=PTS+{o['start']:.3f}/TB[o{k}];[{last}][o{k}]overlay=0:0:eof_action=pass:enable='between(t,{o['start']:.3f},{o['end']:.3f})'[v{k}]")
        last, k = f"v{k}", k + 1
    sl = spec.get("slam")
    if sl:
        frames = sorted(x for x in os.listdir(rp(sl["dir"])) if x.endswith(".png"))
        seq = os.path.join(work, "slamseq")
        os.makedirs(seq, exist_ok=True)
        n = int(round((sl["end"] - sl["start"]) * FPS))
        for i in range(n):
            src = os.path.join(rp(sl["dir"]), frames[min(i, len(frames) - 1)])
            dst = os.path.join(seq, f"f{i:04d}.png")
            if not os.path.exists(dst):
                os.symlink(os.path.abspath(src), dst)
        inputs += ["-framerate", str(FPS), "-i", os.path.join(seq, "f%04d.png")]
        d = sl["end"] - sl["start"]
        chains.append(f"[{k}:v]format=rgba,fade=out:st={max(0, d - 0.12):.3f}:d=0.12:alpha=1,setpts=PTS+{sl['start']:.3f}/TB[o{k}];"
                      f"[{last}][o{k}]overlay=0:0:eof_action=pass:enable='between(t,{sl['start']:.3f},{sl['end']:.3f})'[v{k}]")
        last, k = f"v{k}", k + 1

    # sound: voice + music, music lifts where the voice is quiet
    vo = fetch(spec["vo"]["src"], os.path.join(work, "vo.mp3"))
    sc = fetch(spec["score"]["src"], os.path.join(work, "score.mp3"))
    inputs += ["-i", vo, "-i", sc]
    dly = int(spec["vo"].get("delay", 0) * 1000)
    vo_end = spec["vo"].get("delay", 0) + float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", vo]).decode().strip())
    under, open_ = spec["score"].get("under", 0.22), spec["score"].get("open", 0.5)
    chains.append(f"[{k}:a]adelay={dly}|{dly},apad,atrim=0:{total:.3f},volume=1.15[va];"
                  f"[{k + 1}:a]atrim=0:{total:.3f},volume='if(between(t,{spec['vo'].get('delay', 0):.2f},{vo_end + 0.15:.2f}),{under},{open_})':eval=frame,"
                  f"afade=t=in:st=0:d=0.4,afade=t=out:st={total - 1.6:.3f}:d=1.6[ma];"
                  f"[va][ma]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
    out = os.path.join(out_dir, f"{spec['name']}.mp4")
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(chains),
         "-map", f"[{last}]", "-map", "[a]", "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
         "-profile:v", "high", "-pix_fmt", "yuv420p", "-maxrate", "14M", "-bufsize", "28M",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", out])
    # stills for review
    for t in (1.0, 5.5, 9.0, 11.2, 13.5, 18.0):
        run(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", out, "-frames:v", "1", "-vf", "scale=540:-1",
             os.path.join(out_dir, f"{spec['name']}-frame-{t:04.1f}.jpg")])
    return out


def make_flyers(spec, work, out_dir):
    for f in spec.get("flyers", []):
        photo = Image.open(fetch(f["photo"], os.path.join(work, "photo.png"))).convert("RGBA")
        s = W / photo.width
        photo = photo.resize((W, int(photo.height * s)), Image.LANCZOS)
        y0 = f.get("y0", 0)
        c = photo.crop((0, y0, f["w"], y0 + f["h"]))
        c.alpha_composite(Image.open(rp(f["overlay"])).convert("RGBA"))
        png = os.path.join(out_dir, f["out"])
        c.convert("RGB").save(png, optimize=True)
        if f.get("pdf"):
            c.convert("RGB").save(png.rsplit(".", 1)[0] + ".pdf", "PDF", resolution=150.0)


def main(path):
    spec = json.load(open(rp(path)))
    out_dir = rp(spec["out_dir"])
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        make_flyers(spec, work, out_dir)
        cut_video(spec, work, out_dir)
    print("done:", sorted(os.listdir(out_dir)))


if __name__ == "__main__":
    main(sys.argv[1])
