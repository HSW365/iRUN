"""iRun Real Reels: vertical Reels cut from real footage of real people (free Mixkit stock video), not AI people.

  python engine/real_reel.py calltwin            one service from config/real_reels.json
  python engine/real_reel.py                     every service in the file

Each Reel: 3 real clips (phone-shot feel, real people in real places) cropped to 9:16, big white-box hook text, word-by-word
captions, the service's own free narrator voice (Kokoro), a soft beat, the HSW365 Media logo on every frame and an end
card with the live price and a QR to the sign-up. Footage: Mixkit Stock Video Free License (free for commercial use).
Output: assets/facebook/reels/<id>/reel.mp4 + info.json, listed in assets/facebook/reels/ready.json with approved:false.
Nothing posts until the owner approves a Reel (approved:true); the Facebook Page autopilot only uses approved ones.
"""
import json
import os
import re
import subprocess
import sys

import numpy as np
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import service_batch as sb  # noqa: E402

CFG = os.path.join(ROOT, "config", "real_reels.json")
OUT = os.path.join(ROOT, "assets", "facebook", "reels")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}


def mixkit_clips(term, n=6):
    """Real-footage mp4 links from a Mixkit free stock search."""
    slug = re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-")
    html = requests.get(f"https://mixkit.co/free-stock-video/{slug}/", headers=UA, timeout=40).text
    urls = re.findall(r"https://assets\.mixkit\.co/videos/(?:preview/)?[\w/-]+?\.mp4", html)
    if not urls:
        ids = list(dict.fromkeys(re.findall(r"/free-stock-video/[a-z0-9-]+-(\d{2,6})/", html)))
        urls = [f"https://assets.mixkit.co/videos/{i}/{i}-720.mp4" for i in ids]
    seen, out = set(), []
    for u in urls:
        key = re.sub(r"-(360|720|1080|large|small)\.mp4$", "", u)
        if key in seen:
            continue
        seen.add(key)
        out.append(re.sub(r"-(360|small)\.mp4$", "-720.mp4", u))
    return out[:n]


def download(url, path):
    r = requests.get(url, headers=UA, timeout=120, stream=True)
    r.raise_for_status()
    with open(path, "wb") as f:
        for ch in r.iter_content(1 << 16):
            f.write(ch)
    return os.path.getsize(path) > 50_000


def build(svc, spec, workdir):
    import narrator
    os.makedirs(workdir, exist_ok=True)
    scenes = spec["scenes"]
    clips = []
    for i, sc in enumerate(scenes):
        got = None
        for term in sc["search"]:
            try:
                for k, u in enumerate(mixkit_clips(term)):
                    p = os.path.join(workdir, f"clip{i}_{k}.mp4")
                    if u in [c[1] for c in clips]:
                        continue
                    if download(u, p):
                        got = (p, u)
                        break
            except Exception as e:  # noqa: BLE001
                print(f"[real] {term}: {e}")
            if not got:
                print(f"[real] {term}: nothing usable")
            if got:
                break
        if not got:
            raise RuntimeError(f"no real footage found for scene {i + 1} ({sc['search']})")
        print(f"[real] scene {i + 1}: {got[1]}")
        clips.append(got)
    lines = [sc["vo"] for sc in scenes] + [spec.get("outro", "Scan the code to get started.")]
    vodir = os.path.join(workdir, "vo")
    if spec.get("voice") == "owner":  # Elvin's own cloned voice (engine/myvoice.py); say so on screen and in the caption
        import myvoice
        myvoice.main(vodir, lines)
    else:
        os.environ["IRUN_NARRATOR"] = "kokoro"
        os.environ["IRUN_NARRATOR_BLEND"] = spec.get("voice", svc.get("voice", "af_heart:0.7,af_bella:0.3"))
        narrator.main(vodir, lines)
    vos = [sb.pcm(os.path.join(vodir, f"vo{i + 1}.wav")) for i in range(len(lines))]
    durs = [max(spec.get("min_scene", 3.2), len(v) / sb.SR + 0.6) for v in vos[:-1]] + [max(4.4, len(vos[-1]) / sb.SR + 1.6)]
    lt = sb.logo_tile(88)
    lt_path = os.path.join(workdir, "logo.png")
    lt.save(lt_path)
    segs = []
    for i, ((clip, _), sc) in enumerate(zip(clips, scenes)):
        dur = durs[i]
        frames = sb.caption_frames(sc["cap"])
        caps = []
        for j, fr in enumerate(frames):
            cp = os.path.join(workdir, f"cap{i}_{j}.png")
            fr.save(cp)
            caps.append(cp)
        reveal = min(1.1, dur * 0.45)
        flt = [f"[0:v]scale=-2:1920:flags=lanczos,crop=1080:1920,setsar=1,fps={sb.FPS},"
               f"eq=contrast=1.04:saturation=1.05[bg]"]
        last = "bg"
        for j, cp in enumerate(caps):
            t0 = 0.15 + reveal * j / max(1, len(caps))
            t1 = 0.15 + reveal * (j + 1) / max(1, len(caps)) if j < len(caps) - 1 else dur + 1
            flt.append(f"[{last}][{j + 2}:v]overlay=(W-w)/2:H*0.62:enable='between(t,{t0:.3f},{t1:.3f})'[c{j}]")
            last = f"c{j}"
        flt.append(f"[{last}][1:v]overlay=46:150[v]")
        seg = os.path.join(workdir, f"seg{i}.mp4")
        cmd = ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", clip, "-i", lt_path]
        for cp in caps:
            cmd += ["-i", cp]
        cmd += ["-filter_complex", ";".join(flt), "-map", "[v]", "-t", f"{dur:.3f}", "-r", str(sb.FPS), "-an",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", seg]
        sb.run(cmd)
        segs.append(seg)
    # end card: the service's story ad with logo, price and QR to its sign-up
    story = os.path.join(ROOT, "assets", "ads", "services", svc["id"], "story.png")
    if not os.path.exists(story):
        story = os.path.join(workdir, "story.png")
        sb.static_ad(svc, "story", None).save(story)
    dur = durs[-1]
    nf = int(dur * sb.FPS)
    seg = os.path.join(workdir, "seg_end.mp4")
    sb.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.3f}", "-i", story,
            "-filter_complex", f"[0:v]scale=1188:2112,zoompan=z='min(1+0.0006*on,1.05)':x='iw/2-(iw/zoom/2)':"
                               f"y='ih/2-(ih/zoom/2)':d={nf}:s=1080x1920:fps={sb.FPS}[v]",
            "-map", "[v]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", seg])
    segs.append(seg)
    lst = os.path.join(workdir, "list.txt")
    with open(lst, "w") as f:
        f.write("".join(f"file '{s}'\n" for s in segs))
    silent = os.path.join(workdir, "silent.mp4")
    sb.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent])
    total = sum(durs)
    voice = np.zeros(int((total + 1) * sb.SR), np.float32)
    t = 0.0
    for v, dd in zip(vos, durs):
        s = int((t + 0.22) * sb.SR)
        voice[s:s + len(v)] += v[: max(0, len(voice) - s)]
        t += dd
    music = sb.bed(total + 1, seed=11)
    env = np.convolve(np.abs(voice), np.ones(int(.25 * sb.SR)) / int(.25 * sb.SR), mode="same")
    duck = 1 - 0.7 * np.clip(env / (env.max() + 1e-6) * 4, 0, 1)
    mixa = voice * 0.95 + music * duck * 0.2
    wav = os.path.join(workdir, "mix.wav")
    sb.write_wav(wav, mixa / max(1.0, np.abs(mixa).max() / 0.95))
    od = os.path.join(OUT, svc["id"])
    os.makedirs(od, exist_ok=True)
    out = os.path.join(od, "reel.mp4")
    sb.run(["ffmpeg", "-y", "-v", "error", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=9", "-shortest", "-movflags", "+faststart", out])
    info = {"key": svc["id"], "video": os.path.relpath(out, ROOT), "link": svc["link"], "caption": spec["caption"],
            "footage": [u for _, u in clips], "seconds": round(total, 1)}
    with open(os.path.join(od, "info.json"), "w") as f:
        json.dump(info, f, indent=1)
    return info


def main():
    cfg = json.load(open(CFG))
    svcs = {s["id"]: s for s in json.load(open(os.path.join(ROOT, "config", "service_ads.json")))["services"]}
    want = [a for a in sys.argv[1:]] or list(cfg["reels"])
    ready_path = os.path.join(OUT, "ready.json")
    ready = {r["key"]: r for r in (json.load(open(ready_path)) if os.path.exists(ready_path) else [])}
    for sid in want:
        try:
            spec = cfg["reels"][sid]
            info = build(spec.get("svc") or svcs[sid], spec,  # "svc" inline = a reel that is not in service_ads.json
                         os.path.join(ROOT, "out", "real", sid))
            info["approved"] = ready.get(sid, {}).get("approved", False)
            ready[sid] = info
            print(f"[real] {sid}: {info['video']} ({info['seconds']}s)")
        except Exception as e:  # noqa: BLE001
            print(f"[real] {sid} failed: {e}")
    os.makedirs(OUT, exist_ok=True)
    with open(ready_path, "w") as f:
        json.dump(list(ready.values()), f, indent=1)


if __name__ == "__main__":
    __import__("budget").preflight("real_reel")  # iRun credit check: no surprise limits before a big job
    main()
