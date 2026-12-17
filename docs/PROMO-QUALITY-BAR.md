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
