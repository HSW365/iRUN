"""Respect Da Game self-hosted episodes: get each uploaded episode ready for podcast apps.

For every uploaded episode not handled yet (rdg_episodes.ai_status = 'todo', status 'ready' or 'processing'):
  0. join a big upload that came in 40 MB pieces (status 'processing') back into one file
  1. measure its length; turn WAV/FLAC/too-big files into an MP3 every podcast app plays, small enough for
     storage (about 50 MB per file: 128 kbps up to ~50 minutes, lower bitrates for longer episodes)
  2. transcribe the first ~12 minutes with faster-whisper (free, runs on the GitHub runner)
  3. write a title and short show notes from what is said, in his voice (Claude, via engine/llm.py)
The owner's own title is never overwritten; notes are only filled when empty. If transcription or the
title step fails, the file-name title stays and the episode still goes out on its date.

    python engine/rdg_ai.py [--limit 6]
"""
import json
import os
import re
import subprocess
import sys
import tempfile

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402

BUCKET = "podcast-audio"
SAMPLE_SEC = 12 * 60
LIMIT = 48 * 1048576  # storage takes about 50 MB per object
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


def _json(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError(f"no JSON in reply: {(text or '')[:200]}")
    return json.loads(m.group(0))


_llm = None
LOCAL_REPO = "Qwen/Qwen2.5-3B-Instruct-GGUF"
LOCAL_FILE = "qwen2.5-3b-instruct-q4_k_m.gguf"


def local_title(user):
    global _llm
    if _llm is None:
        from huggingface_hub import hf_hub_download
        from llama_cpp import Llama
        path = hf_hub_download(LOCAL_REPO, LOCAL_FILE)
        _llm = Llama(model_path=path, n_ctx=4096, n_threads=os.cpu_count() or 4, verbose=False)
    # keep the prompt inside the small model's window: ~1,500 words of transcript is plenty to title it
    head, _, tr = user.partition("Transcript:")
    out = _llm.create_chat_completion(
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": head + "Transcript:" + tr[:7000]}],
        response_format={"type": "json_object"}, temperature=0.4, max_tokens=300)
    return _json(out["choices"][0]["message"]["content"])


def write_title(user):
    """iRun Brain first, Claude only when IRUN_BRAIN_CLAUDE=on, then a free open model run on the runner."""
    errs = []
    try:  # iRun Brain first: free top models, merged by a judge
        import brain
        if brain.configured():
            return _json(brain.ask_text(SYSTEM, user, max_tokens=600, job="caption"))
    except Exception as e:  # noqa: BLE001
        errs.append(f"brain: {str(e)[:150]}")
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key and os.environ.get("IRUN_BRAIN_CLAUDE", "").lower() == "on":
        for model in dict.fromkeys([os.environ.get("IRUN_MODEL", ""), "claude-sonnet-4-5", "claude-haiku-4-5"]):
            if not model:
                continue
            r = requests.post("https://api.anthropic.com/v1/messages", timeout=120,
                              headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                              json={"model": model, "max_tokens": 600, "system": SYSTEM, "messages": [{"role": "user", "content": user}]})
            if r.ok:
                text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
                try:
                    return _json(text)
                except ValueError as e:
                    errs.append(f"{model}: {e}")
                    continue
            msg = ""
            try:
                msg = r.json().get("error", {}).get("message", "")
            except ValueError:
                msg = r.text[:200]
            errs.append(f"{model}: HTTP {r.status_code} {msg}"[:200])
            if r.status_code in (401, 403) or "credit" in msg.lower() or "billing" in msg.lower():
                break
    # Free fallback: a small open model (Qwen2.5 3B) run on the GitHub runner itself; no key, no account.
    try:
        return local_title(user)
    except Exception as e:  # noqa: BLE001
        errs.append(f"local: {e}"[:200])
    print("  title writers:", " | ".join(errs))
    raise RuntimeError(errs[-1] if errs else "no title writer")


def handle(ep, work):
    fields = {}
    src = os.path.join(work, "src")
    parts = int(ep.get("parts") or 0)
    pub = f"{db.URL}/storage/v1/object/public/{BUCKET}/"
    urls = [pub + ep["audio_path"] + f".part{k:02d}" for k in range(parts)] if parts else [ep["audio_url"]]
    with open(src, "wb") as f:
        for u in urls:
            with requests.get(u, stream=True, timeout=120) as r:
                r.raise_for_status()
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
    size = os.path.getsize(src)
    if parts:
        print(f"  joined {parts} pieces ({size // 1048576} MB)")
    secs = probe_seconds(src)
    if secs:
        fields["duration_sec"] = secs
    if (ep.get("mime") or "").lower() not in PLAYABLE or size > LIMIT or parts:
        mp3 = os.path.join(work, "ep.mp3")
        kbps = 128
        if secs:
            fit = LIMIT * 8 / secs / 1000 * 0.97
            kbps = next((b for b in (128, 112, 96, 80, 64, 56, 48, 40, 32) if b <= fit), 32)
        ch = "2" if kbps >= 96 else "1"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-vn", "-ac", ch, "-ar", "44100", "-b:a", f"{kbps}k", mp3], check=True)
        new_path = ep["audio_path"].rsplit(".", 1)[0] + ".mp3"
        fields.update(audio_url=storage_upload(new_path, mp3, "audio/mpeg"), audio_path=new_path, mime="audio/mpeg",
                      bytes=os.path.getsize(mp3))
        if new_path != ep["audio_path"]:
            storage_remove(ep["audio_path"])
        for k in range(parts):
            storage_remove(ep["audio_path"] + f".part{k:02d}")
        print(f"  converted to MP3 at {kbps} kbps ({fields['bytes'] // 1048576} MB)")
    if parts:
        fields.update(status="ready", parts=0)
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
        # The audio work above is saved even if the title step fails; the file-name title then stays.
        try:
            out = write_title(f"Current working title (from the file name): {ep['title']}\n\nTranscript:\n{text[:14000]}")
            title = str(out.get("title", "")).strip().strip('"')[:120]
            notes = str(out.get("notes", "")).strip()[:1500]
            if title and ep.get("title_source") != "owner":
                fields.update(title=title, title_source="ai")
            if notes and not (ep.get("notes") or "").strip():
                fields["notes"] = notes
            fields["ai_status"] = "done" if title else "failed"
            if not title:
                fields["ai_error"] = "The title writer gave no title; kept the file name."
        except Exception as e:  # noqa: BLE001
            print("  title failed:", e)
            fields.update(ai_status="failed", ai_error=("Title step failed; kept the file name. " + str(e))[:300])
    else:
        fields.update(ai_status="failed", ai_error="Not enough speech to title it; kept the file name.")
    return fields


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 6
    if not db.enabled():
        print("no SUPABASE_URL / SUPABASE_SERVICE_KEY; nothing to do")
        return
    eps = db.select("rdg_episodes", f"status=in.(ready,processing)&ai_status=eq.todo&order=pub_at.asc&limit={limit}&select=*")
    print(f"{len(eps)} episode(s) to get ready")
    for ep in eps:
        print("-", ep["file_name"])
        with tempfile.TemporaryDirectory() as work:
            try:
                fields = handle(ep, work)
            except Exception as e:  # noqa: BLE001
                # A piece-by-piece upload that couldn't be joined stays 'todo' and is tried again next run.
                fields = {"ai_error": str(e)[:300]}
                if not ep.get("parts"):
                    fields["ai_status"] = "failed"
                print("  failed:", e)
        db.update("rdg_episodes", {"id": ep["id"]}, fields)
        print("  ->", json.dumps({k: v for k, v in fields.items() if k != "transcript"})[:300])


if __name__ == "__main__":
    main()
