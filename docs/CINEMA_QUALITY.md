# iRUN Cinema Quality

The visual benchmark is original live-action-style footage: coherent cast and wardrobe,
intentional wide/medium/close/reaction coverage, natural movement and expression, practical
lighting, intelligible dialogue, and clean finished audio. This is not an integration with
the reference video's producer.

## What is changing

- Movie, music video, short film and UGC generation use richer identity/scene continuity,
  camera, lighting and physical-motion direction. The existing ElevenLabs dialogue route
  now requests the actual scripted line and synchronized audio rather than a silent walking shot.
- Cinema mode refuses missing footage, short clips, low native resolution (minimum 720 px
  short edge), obviously frozen frames, and missing or nearly silent required audio.
  It preserves the full motion sequence rather than replacing failures with stills.
- Music performance in Cinema mode stays on audio-reference-capable model routes.
  Dialogue stays on dialogue-capable routes. Cast-reference failures are not retried
  with no references in Cinema mode.
- Caption ads and faceless videos support real forward-only B-roll with the existing
  captions, brand overlays and audio mix. Cinema mode does not fill gaps with reverse loops,
  held images or Ken Burns animation.
- Finished motion productions retain the existing 1080p delivery pipeline and audio mix.
  Square/widescreen/vertical shape depends on the existing generator.

## Enable

Standard jobs remain unchanged in cost/routing; new prompt direction also applies to
existing motion routes. No additional account or subscription is automatically purchased.
Cinema is a stricter delivery mode, not a new model or a guarantee of quality.
Actual generated motion consumes the selected provider's existing credits, and failed
provider renders can also consume credits. Check available credits before enabling.

Owner music video / short film / UGC brief:
```json
{"quality":"cinema","engine":"elevenlabs","kind":"short_film","style":"cinematic"}
```
Use your existing full brief (including description/chapters, desired duration and assets).
Or use `python engine/musicvideo.py PHOTO SONG OUTPUT --kind short_film --engine elevenlabs --cinema`.
ElevenLabs requires a configured key/available credits and a motion-capable plan. The Pollinations
route requires the existing key and explicit `IRUN_VIDEO_FREE=0`. Without a director brief
containing chapters, Cinema also requires the existing script-planning provider.

For member video jobs an operator can set repository Actions variables
`IRUN_CINEMA_QUALITY=1` and the chosen existing motion provider:
`IRUN_VIDEO_ENGINE=elevenlabs` or `IRUN_VIDEO_FREE=0` with the corresponding configured key.
Do not enable a credit-consuming mode until the operator has approved the provider budget.

For an episode, set `"quality": "cinema"` in its episode or cast JSON, or use
`python engine/movie.py SERIES EPISODE OUTPUT --cinema`. Use existing motion-provider
configuration or supply original moving footage for each shot.

For caption ads, put `"quality":"cinema"` in the spec. Supply a B-roll file at least as
long as the ad or a configured provider and a supported shot duration. For longer ads,
supply original, pre-edited moving footage; Cinema does not loop.
For faceless scripts, put `"quality":"cinema"` at the top level. Each scene can supply
a local `"clip"` path; otherwise it must be generated with the existing Pollinations
motion provider, using the scene image as reference. Long lines need a supplied clip
or shorter narration. The final CTA uses the final scene's moving footage.

## Verification

Run `python -m unittest discover -s tests -p test_cinema_quality.py -v`.
The tests use local synthetic FFmpeg footage only and do not call providers.
The quantitative gate checks media integrity and obvious failures; it cannot verify
the identity of a character, dialogue word accuracy, phoneme-level lip-sync,
artistic taste, or whether a generated clip matches the reference's production value.
Review generated footage and audio before publication.
