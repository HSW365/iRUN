# iRUN LTX-2.5 Video Studio

Server-side integration scaffolding for LTX-2.5 and a one-minute cinematic workflow.

**Important:** Native LTX-2.5 clips are limited to short durations (up to 20 seconds for Fast at supported settings). A 60-second film is assembled from multiple generated shots/clips, stitched and audio-mixed server-side. This orchestrates the official model/API; it does not clone model weights.

## One-minute workflow
- Set target duration to 60 seconds.
- Plan six 10-second scenes (or smaller supported clips).
- Apply a persistent character bible, wardrobe, setting, style, and continuity notes to each prompt.
- Generate clips at 24 FPS and supported resolution/model settings.
- Track jobs, retry failures, store clips, and assemble with FFmpeg.
- Optional narration, soundtrack, subtitles and end-card layers.
- Reserve subscriber credits before generation and release unused credits on failure/completion.

Official docs: https://docs.ltx.io/models/ltx-2-5/ and https://docs.ltx.io/pricing/

Keep LTX_API_KEY server-side, never in frontend code.