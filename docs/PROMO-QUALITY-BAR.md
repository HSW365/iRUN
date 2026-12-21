# Promo video quality bar (set Dec 16 2026)

Elvin's reference: the Gemini-made HSW365 Lead Network ad
(`assets/ads/built/lead-network-partner-ad.mp4`). Every iRun promo video should
match this look. Judged from stills of the 10 s cut.

## What makes it work
- **Real-looking people at real work.** Photoreal workers on the job (truck cab,
  sandblasting, epoxy floor, kitchen install, sewer dig, gate, chimney). Natural
  light, dirt, sweat, sparks. No cartoon, no stock-avatar look, no glossy AI sheen.
- **One idea, shown fast.** Each shot is a different trade, ~1 s each, all tied by
  the same prop (the phone lighting up with "HSW365 Lead Network - incoming call").
- **Cinematic grade.** Muted, cool, slightly desaturated tones; deep shadows;
  shallow depth of field; vertical 9:16, 24 fps.
- **One accent color.** Electric cyan for every glow, outline, text and the phone
  ring rings. Nothing else competes.
- **Neon outline words, one per beat.** "YOUR PHONE RINGING." / "THE" / "LEADS"
  slammed in cyan outline type over the shot, then gone.
- **Payoff.** Opens on a tired worker in his truck, closes on the same kind of
  worker smiling as the call comes in, with a lightning flash into the end card.
- **Clean end card.** HSW365 Media shield logo top center, two-line headline,
  price line in cyan, one CTA line, phone mockup + QR with "Scan to sign up".

## Rules for every build
- The QR must be real and scannable. AI video models draw fake QR codes: always
  overlay a real QR (engine/qr.py) to the product's live sign-up page, and hold
  the end card at least 3-4 s so people can scan it.
- Prices on the end card must match the live page.
- HSW365 Media logo on every video.


## Approved iRUN commercial reference (Dec 20, 2026)

Elvin's latest 20-second iRUN cinematic reference establishes the minimum creative
target: realistic actors in a night office, cinematic black/cyan lighting, moving
AI command-center imagery, an iRUN metallic logo reveal, and a clear HSW365.NET brand
destination. Its holographic imagery is a visual metaphor, not product screenshots.
Use this look for the new iRUN commercial; adapt the mood to the subject of other films.

### Presenter-led sales commercials

- Open with an original, professional on-camera spokesperson addressing the audience
  directly in the first two seconds. Use continuous face and body movement, natural
  eye contact, posture and gestures. The same actor, wardrobe and location must remain
  consistent. No still-portrait animation, robotic voice, or text slideshow substitution.
- Show real iRUN product capabilities with verified interface footage, intercut with
  cinematic B-roll where appropriate. Do not fabricate the interface or promise sales,
  reach, revenue or autonomous actions that a plan does not support.
- Record/generate the approved dialogue verbatim. Verify natural pronunciation, including
  "iRUN" (eye-run) and "HSW365.NET" (H-S-W three-six-five dot net), intelligibility,
  and convincing mouth/phoneme synchronization. Use natural speech and a clean mix:
  target -16 LUFS integrated stereo (or -19 LUFS mono), true peak no higher than -1 dBTP;
  duck music under every line. These are delivery targets, not proof of intelligibility.
- Native 1080p or better master; deliver 16:9 for the cinematic master and separately
  composed 9:16 for Reels/Shorts as requested. Consistent 24 or 30 fps, stable subject
  detail, controlled highlights and cinematic depth. No upscaling a visibly degraded
  source and labeling it as native high resolution.
- Typeset verified brand, prices, CTA and captions in post-production, never rely on
  generative text inside video. Use HSW365 Media branding. Review a real QR if included.
- **Release gate:** inspect every shot, listen to the entire final audio on a phone and
  headphones, verify spoken words and caption text against the script, check lip-sync,
  cut continuity, correct feature descriptions, readable final CTA and matching live price.
  Reject silent, clipped, robotic, flickering, warped or otherwise defective outputs.
  Automated media probes are necessary but cannot certify artistic quality or lip-sync.
  Do not publish a render that has not passed review.
- Use an available genuine motion/dialogue-capable engine in Cinema mode; no silent
  conversion of an unavailable motion generation into a slideshow. If no suitable
  provider or approved credit budget exists, preserve the brief as a draft and mark
  render blocked. Do not purchase credits or post automatically.

### iRUN commercial — approved-reference storyboard (production brief, awaiting render)

Length: about 25 seconds. Dark, sophisticated black/cyan technology commercial.
Cast: an original poised adult woman, professional black tailored wardrobe; natural,
warm sales delivery. Establish her in a real night office. Show verified iRUN UI in
medium close-up, with tasteful cinematic cutaways as visualization.

| Time | Picture | Dialogue / audio |
| --- | --- | --- |
| 0–5 s | Spokesperson faces camera in a night office, slow push-in. | "Still spending hours trying to market your business?" |
| 5–10 s | Presenter gestures toward genuine iRUN product footage. | "Meet iRUN, your AI-powered marketing team." |
| 10–17 s | Show Ad Studio, video generation, and the approved outreach workflow. | "Create ads and videos, plan content, and manage outreach with AI agents." |
| 17–21 s | Return to the same presenter, direct eye contact. | "All Access starts at sixteen ninety-nine a month." |
| 21–25 s | Metallic iRUN reveal, HSW365 Media credit and clean HSW365.NET destination. | "Explore iRUN at HSW three-six-five dot net." |

Verify the All Access pricing and features immediately before rendering. Where the CTA
needs a direct link, use https://hsw365.github.io/iRUN/all-access.html. Add AI-generated
content disclosure when applicable. Draft only; do not publish without review.
