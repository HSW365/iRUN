"""Respect Da Game self-hosted episodes: get each uploaded episode ready for podcast apps.

For every uploaded episode not handled yet (rdg_episodes.ai_status = 'todo', status = 'ready'):
  1. measure its length; turn WAV/FLAC/very large files into a 128 kbps MP3 that every podcast app plays
  2. transcribe the first ~12 minutes with faster-whisper (free, runs on the GitHub runner)
  3. write a title and short show notes from what is said, in his voice (Claude, via engine/llm.py)
The owner's own title is never overwritten; notes are only filled when empty. If transcription or the
title step fails, the file-name title stays and the episode still goes out on its date.

    python engine/rdg_ai.py [--limit 6]
"""
import json
import os
import subprocess
import sys
import tempfile

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402

BUCKET = "podcast-audio"
SAMPLE_SEC = 12 * 60
PLAYABLE = {"audio/mpeg", "audio/mp3", "audio/mp4", "audio/x-m4a", "audio/m4a", "audio/aac"}

SYSTEM = """You title episodes of RESPECT DA GAME, the podcast hosted by Hoodstar365 (Elvin Torres Sr.):
U.S. Army veteran, author of Hoodlum Soldier, recording artist and founder of HSW365 Media, from New Jersey.
The show is real talk on life, hustle, faith, money, current events and culture from an urban American view.

From the transcript of the start of an episode, write:
- "title": 4 to 9 words, the real topic of the episode in plain words people search for, punchy, in his voice.
  Title Case. No episode numbers, no emojis, no hashtags, no quotes, no clickbait he doesn't say.
- "notes": 2 to 3 sentences of show notes, first person plural or his voice ("We get into..."), naming the
  main topics actually discussed and why they matter. Then one line: "Hosted by Hoodstar365." Nothing invented:
  only what the transcript supports. No links, no contact details.
Return JSON only: {"title": "...", "notes": "..."}"""


def probe_seconds(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout.strip()
    try:
        return int(float(out))
    except ValueError:
        return 0


def storage_upload(path, local, mime):
    with open(local, "rb") as f:
        r = requests.post(f"{db.URL}/storage/v1/object/{BUCKET}/{path}", data=f,
                          headers={"apikey": db.KEY, "Authorization": f"Bearer {db.KEY}", "Content-Type": mime, "x-upsert": "true"},
                          timeout=900)
    r.raise_for_status()
    return f"{db.URL}/storage/v1/object/public/{BUCKET}/{path}"


def storage_remove(path):
    requests.delete(f"{db.URL}/storage/v1/object/{BUCKET}", json={"prefixes": [path]},
                    headers={"apikey": db.KEY, "Authorization": f"Bearer {db.KEY}"}, timeout=60)


_model = None


def transcribe(path):
    global _model
    from faster_whisper import WhisperModel
    if _model is None:
        _model = WhisperModel(os.environ.get("RDG_WHISPER", "base.en"), device="cpu", compute_type="int8")
    segs, _ = _model.transcribe(path, beam_size=1, vad_filter=True, language="en")
    return " ".join(s.text.strip() for s in segs).strip()


def handle(ep, work):
    fields = {}
    src = os.path.join(work, "src")
    with requests.get(ep["audio_url"], stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(src, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    secs = probe_seconds(src)
    if secs:
        fields["duration_sec"] = secs
    big = (ep.get("bytes") or os.path.getsize(src)) > 160 * 1048576
    if (ep.get("mime") or "").lower() not in PLAYABLE or big:
        mp3 = os.path.join(work, "ep.mp3")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-vn", "-ac", "2", "-ar", "44100", "-b:a", "128k", mp3], check=True)
        new_path = ep["audio_path"].rsplit(".", 1)[0] + ".mp3"
        fields.update(audio_url=storage_upload(new_path, mp3, "audio/mpeg"), audio_path=new_path, mime="audio/mpeg",
                      bytes=os.path.getsize(mp3))
        if new_path != ep["audio_path"]:
            storage_remove(ep["audio_path"])
        print(f"  converted to MP3 ({fields['bytes'] // 1048576} MB)")
    clip = os.path.join(work, "clip.wav")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-t", str(SAMPLE_SEC), "-ac", "1", "-ar", "16000", clip], check=True)
    try:
        text = transcribe(clip)
    except Exception as e:  # noqa: BLE001
        text = ""
        print("  transcribe failed:", e)
    if text:
        fields["transcript"] = text[:20000]
    if len(text) > 200:
        import llm
        if not llm.available():
            raise RuntimeError("no ANTHROPIC_API_KEY for titles")
        out = llm.ask_json(SYSTEM, f"Current working title (from the file name): {ep['title']}\n\nTranscript:\n{text[:14000]}", max_tokens=600)
        title = str(out.get("title", "")).strip().strip('"')[:120]
        notes = str(out.get("notes", "")).strip()[:1500]
        if title and ep.get("title_source") != "owner":
            fields.update(title=title, title_source="ai")
        if notes and not (ep.get("notes") or "").strip():
            fields["notes"] = notes
        fields["ai_status"] = "done"
    else:
        fields.update(ai_status="failed", ai_error="Not enough speech to title it; kept the file name.")
    return fields


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 6
    if not db.enabled():
        print("no SUPABASE_URL / SUPABASE_SERVICE_KEY; nothing to do")
        return
    eps = db.select("rdg_episodes", f"status=eq.ready&ai_status=eq.todo&order=pub_at.asc&limit={limit}&select=*")
    print(f"{len(eps)} episode(s) to get ready")
    for ep in eps:
        print("-", ep["file_name"])
        with tempfile.TemporaryDirectory() as work:
            try:
                fields = handle(ep, work)
            except Exception as e:  # noqa: BLE001
                fields = {"ai_status": "failed", "ai_error": str(e)[:300]}
                print("  failed:", e)
        db.update("rdg_episodes", {"id": ep["id"]}, fields)
        print("  ->", json.dumps({k: v for k, v in fields.items() if k != "transcript"})[:300])


if __name__ == "__main__":
    main()
