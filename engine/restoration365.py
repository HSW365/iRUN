"""Daily original restoration Shorts using iRUN's own free moving-video engine."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
PLAN = json.loads((ROOT / "config/restoration365.json").read_text())
RECEIPTS = ROOT / "content/review/restoration365/receipts"
CACHE = ROOT / ".restoration-cache"
OUT = ROOT / "out/restoration365"
HANDLE = "hsw365media01"
TODAY = dt.datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def run(*args):
    subprocess.run(list(map(str, args)), cwd=ROOT, check=True)


def select_episode():
    for p in RECEIPTS.glob("ep*.json"):
        r = json.loads(p.read_text())
        if r["state"] != "published":
            raise RuntimeError("Previous upload is uncertain or not public; reconcile YouTube Studio before retrying.")
        if r.get("date") == TODAY:
            print("Today's episode already published: " + r.get("url", ""), file=sys.stderr)
            return None
    return next((e for e in PLAN["episodes"] if not (RECEIPTS / f"ep{e['number']:02}.json").exists()), None)


def shots(e):
    v = e["vehicle"]
    if e["category"] == "boat":
        phases = [
            f"Slow dolly around the weathered {v} resting securely on a cradle in {e['discovery']}, oxidized finish, dusty fittings and leaves being brushed away.",
            "Gloved hands gently wash years of dust from the hull; streams of water drain off the old finish. Macro close-up.",
            "A technician removes clouded chrome trim and sets it on a padded bench; close-up of the screwdriver and fasteners.",
            "Close-up of a technician carefully sanding a worn hull surface with dust extraction; steady sweeping motion.",
            f"Time lapse of the finished hull being polished, revealing {e['finish']}; a cloth passes over the reflective surface.",
            "Close-up of clean chrome fittings being refitted; the polished deck and newly upholstered cockpit remain visible.",
            "Restored boat at the dock at golden hour, gentle water ripples and a slow tracking reveal from bow to stern."
        ]
    elif e["category"] == "motorcycle":
        phases = [
            f"Slow tracking shot of a neglected {v} in {e['discovery']}; dusty tank, tarnished metal, cobwebs, gloved hands uncover it.",
            "Gloved hands use a detailing brush and wash away grime from the tank, water droplets run down the surface.",
            "Close-up of a technician placing aged tank trim and side cover fasteners in a parts tray, no sparks or flying fragments.",
            "Macro shot of a technician cleaning and buffing the exposed engine casing on a bench, textured metal becoming clean.",
            f"Restored {e['finish']} tank receives a careful polishing pass; moving reflection follows the cloth.",
            "Technician refits the restored side cover and checks the cleaned chrome on the assembled bike; close camera track.",
            "Fully restored motorcycle outside the garage at sunset, slow orbit, wheels stationary, sunlight on paint and chrome."
        ]
    else:
        phases = [
            f"Slow dolly toward a neglected {v} in {e['discovery']}, dull paint and localized rust, gloved hands pull away a dusty cover.",
            "Close roof and fender angle: thick wash foam and water stream off the body as a worker moves a detailing brush.",
            "Close-up of gloved hands removing tarnished trim and placing visible fasteners on a padded bench.",
            "Close-up of a worker in eye and respiratory protection gently sanding a worn repair panel with dust extraction.",
            f"Time lapse polishing pass along newly refinished {e['finish']} body panel, realistic reflections and a clean edge.",
            "Macro shot of refurbished wheel and trim, a technician refits a polished piece and wipes the finished chrome.",
            "Fully restored car outside the original shop at golden hour, slow cinematic orbit revealing showroom paint and classic stance."
        ]
    return [f"Photorealistic documentary-style AI restoration simulation of the SAME {v}; retain exact body geometry, {e['identity']}. "
            f"Final finish {e['finish']}; before restoration preserve its aged version. {p} "
            "One continuous physically plausible action, real motion throughout, stable object shapes, no morphing, no jump cuts, no text, no logos. "
            "Authentic synchronized workshop ASMR: gentle tools, water, cloth and natural ambience only; no speech, no singing, no music. Vertical 9:16." for p in phases]


def verified_token():
    import requests
    import youtube
    try:
        token = youtube.access_token(HANDLE)
        r = requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                         headers={"Authorization": "Bearer " + token}, timeout=30)
        r.raise_for_status()
        records = r.json().get("items", [])
        handles = [x.get("snippet", {}).get("customUrl", "").lower().lstrip("@") for x in records]
        if handles != [HANDLE]:
            raise ValueError("Channel mismatch")
        return token, records[0]["id"]
    except Exception:
        raise RuntimeError("YouTube OAuth or exact @hsw365media01 identity verification failed. No upload started.") from None


def render(e):
    import free_motion as fm
    import cinema_quality as cq
    if not fm.available():
        raise RuntimeError("HF_TOKEN missing: iRUN free motion cannot render. No slideshow fallback.")
    OUT.mkdir(parents=True, exist_ok=True)
    work = CACHE / f"ep{e['number']:02}"
    work.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, prompt in enumerate(shots(e)):
        key = hashlib.sha256(prompt.encode()).hexdigest()[:12]
        frame = work / f"{i}-{key}.png"
        video = work / f"{i}-{key}.mp4"
        seed = (e["number"] * 1009 + i * 37)
        if not frame.exists():
            fm.still(prompt, seed, str(frame))
        if not video.exists():
            fm.clip(str(frame), prompt, 8, seed, str(video))
        try:
            cq.inspect_clip(str(video), 8, audio=True, motion=True)
        except Exception:
            video.unlink(missing_ok=True)
            raise
        part = OUT / f"shot{i}.mp4"
        vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30,format=yuv420p,drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:text=AI RESTORATION SIMULATION:fontsize=40:fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=16:x=48:y=120"
        run("ffmpeg", "-y", "-v", "error", "-i", video, "-t", "8", "-vf", vf, "-af",
            "aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:8", "-c:v", "libx264",
            "-preset", "fast", "-crf", "18", "-c:a", "aac", "-b:a", "192k", part)
        parts.append(part)
    listing = OUT / "concat.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts))
    final = OUT / f"ep{e['number']:02}.mp4"
    run("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listing,
        "-c", "copy", "-movflags", "+faststart", final)
    quality = cq.inspect_clip(str(final), 55.5, audio=True, motion=True)
    if quality["height"] != 1920 or quality["width"] != 1080 or not 55.5 <= quality["seconds"] <= 57:
        raise RuntimeError("Unexpected final length or format.")
    return final, quality


def save_receipt(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + "\n")
    run("git", "add", path)
    run("git", "commit", "-m", f"Restoration365 episode {record['episode']} {record['state']} [skip ci]")
    run("git", "pull", "--rebase", "origin", "main")
    run("git", "push", "origin", "HEAD:main")


def publish(e, file, quality):
    import requests
    token, channel = verified_token()
    path = RECEIPTS / f"ep{e['number']:02}.json"
    receipt = {"state":"upload_started","episode":e["number"],"date":TODAY,"channel":"@" + HANDLE,
               "channel_id":channel,"sha256":hashlib.sha256(file.read_bytes()).hexdigest(),"quality":quality}
    # Reserve durably BEFORE any network upload. An ambiguous failure must be reconciled.
    save_receipt(path, receipt)
    title = f"{e['vehicle']} | AI Restoration ASMR"
    tags = ["HSW365", "restoration", "ASMR", e["vehicle"], e["category"], "AI restoration"]
    desc = f"An original AI-generated restoration simulation of a {e['vehicle']}, created with iRUN by HSW365 Media. This is fictional footage, not a real restoration or a repair tutorial. Subscribe for daily classics. #HSW365 #Restoration #ASMR #Shorts"
    meta = {"snippet":{"title":title,"description":desc,"tags":tags,"categoryId":"2"},
            "status":{"privacyStatus":"public","selfDeclaredMadeForKids":False,"containsSyntheticMedia":True}}
    size = file.stat().st_size
    auth = {"Authorization":"Bearer " + token}
    try:
        r = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                          headers={**auth,"Content-Type":"application/json","X-Upload-Content-Type":"video/mp4","X-Upload-Content-Length":str(size)},
                          json=meta,timeout=60)
        r.raise_for_status()
        with file.open("rb") as f:
            u = requests.put(r.headers["Location"], data=f, headers={"Content-Type":"video/mp4","Content-Length":str(size)},timeout=900)
        u.raise_for_status()
        body = u.json()
        ident = body["id"]
        check = requests.get("https://www.googleapis.com/youtube/v3/videos",params={"part":"snippet,status","id":ident},headers=auth,timeout=30)
        check.raise_for_status()
        data = check.json()["items"][0]
        public = data["status"]["privacyStatus"] == "public" and data["snippet"]["channelId"] == channel
        receipt.update(state="published" if public else "needs_reconciliation",post_id=ident,
                       privacy=data["status"]["privacyStatus"],url=f"https://www.youtube.com/watch?v={ident}")
        save_receipt(path, receipt)
        if not public:
            raise RuntimeError("Upload was not confirmed public on the requested channel.")
        print("Verified publication: " + receipt["url"])
    except Exception:
        raise RuntimeError("Upload uncertain or not public. Check receipt and YouTube Studio before retrying.") from None


def main():
    e = select_episode()
    if not e:
        print("No episode due; queue exhausted or today's publication already confirmed.", file=sys.stderr)
        return
    if "--select" in sys.argv:
        print(f"episode={e['number']:02}")
        return
    if "--plan" in sys.argv:
        print(json.dumps({"episode":e,"shots":shots(e)},indent=2))
        return
    # Verify destination before using any GPU allowance, and again before upload.
    verified_token()
    file, quality = render(e)
    publish(e, file, quality)


if __name__ == "__main__":
    main()
