"""Script writer: iRun Brain (several top models + a judge) turns a product + angle into a short-form video script."""
import json
import os
import re
import requests

import humanize
import llm
import seo

MODEL = os.environ.get("IRUN_MODEL", "claude-sonnet-5-5")

DEFAULT_VOICE = ("HSW365 Media, run by Hoodstar365: a solo founder and U.S. Army veteran whose philosophy is "
                 "\"Turn Negative Into Positive\". Direct, confident, street-smart, motivational, no corporate fluff.")

SYSTEM = """You write short-form vertical video scripts (TikTok / Instagram Reels) for this brand:
{voice}

Hard rules:
- 45-75 spoken words total. First beat is a scroll-stopping hook under 9 words.
- 5 to 7 beats. Each beat is one short on-screen line (max 9 words) that is ALSO spoken.
- No prices, no discounts, no income claims, no guarantees, no fake testimonials, no fake statistics.
- Only describe what the product actually does per the pitch given. Do not invent features.
- No emojis anywhere. No hashtags inside beats.
- The last beat is the call to action and must contain the keyword in capitals.
- Search: TikTok, Reels and Shorts index the spoken words and on-screen text. Say the search phrase you are
  given (or a natural close variant of it) out loud in the first or second beat, and open the caption with it.
- The hook must open a loop or name a pain the viewer feels right now, so they watch to the end.
Return ONLY JSON: {"beats": [..], "emphasis": [one word from each beat to highlight, same length as beats],
"caption": "...", "hashtags": ["..."]}.
Caption: 1-3 sentences, ends with the CTA line provided. 4-6 relevant hashtags without the # sign."""


def write_script(product, angle, platform, cta, avoid_hooks=(), voice=None):
    user = (
        f"Product: {product['name']}\nWhat it does: {product['pitch']}\nWho it's for: {product['audience']}\n"
        f"Angle for this video: {angle}\nPlatform: {platform}\nKeyword: {product['keyword']}\n"
        f"Search phrase buyers type: {(product.get('seo') or {}).get('search') or seo.DEFAULTS.get(product.get('id'), {}).get('search') or product['name']}\n"
        f"Call to action to use (spoken as last beat, adapted naturally): {cta}\n"
        + (f"Do not reuse these recent hooks: {list(avoid_hooks)}\n" if avoid_hooks else "")
    )
    data = llm.ask_json(SYSTEM.replace("{voice}", voice or DEFAULT_VOICE), user, max_tokens=1200, job="script")
    beats = [re.sub(r"[^\x00-\x7F]+", "", b).strip() for b in data["beats"] if b.strip()]
    emph = data.get("emphasis") or []
    emph = (emph + [""] * len(beats))[: len(beats)]
    tags = [t.lstrip("#").replace(" ", "") for t in data.get("hashtags", [])][:5]
    # iRun Human Writer: strip AI tells from every beat (keeping each emphasis word findable) and the caption.
    clean = [humanize.text(b, kind="script") or b for b in beats[:-1]] + beats[-1:]  # last beat = CTA, kept word for word
    emph = [e if (not e or e.lower() in c.lower()) else (max(c.split(), key=len) if c.split() else e)
            for e, c in zip(emph, clean)]
    # Instagram hooks agent: a WEAK first line (scored on 5 properties, 26 formulas) is swapped for a stronger one.
    if len(clean) > 1:
        try:
            import ig_agents
            new, _score = ig_agents.strengthen_hook(clean[0], f"{product['name']}: {product['pitch']}")
            if new != clean[0]:
                clean[0] = new
                emph[0] = max(new.split(), key=len).strip(".,!?") if new.split() else emph[0]
        except Exception as e:  # noqa: BLE001
            print(f"[writer] hook check skipped: {e}")
    cap = humanize.text(data["caption"].strip(), kind="caption", rewrite=True)
    return {"beats": clean, "emphasis": emph, "caption": cap, "hashtags": tags}


FACELESS_SYSTEM = """You write faceless short-form vertical videos (TikTok / Reels / YouTube Shorts): a voiceover over a
sequence of AI-generated images, with captions. You are writing for this brand:
{voice}

Hard rules:
- 6 to 9 scenes. Each scene has "say" (one spoken sentence, 5-16 words) and "visual" (the picture for that line).
- 70-120 spoken words total. Scene 1 is a scroll-stopping hook under 10 words, spoken in the first second:
  open on the most dramatic moment, a bold claim or an unanswered question. Never open with a greeting, a name,
  "in this video" or a slow setup. Scene 1's visual is the most striking image of the whole video.
- Open a loop early (a question the viewer needs answered) and close it only near the end, so they watch to the last second.
- When an episode number is given, write it as one episode of an ongoing series and end the caption with a
  one-line tease of the next episode, so viewers follow to catch it.
- "visual" is a concrete, filmable image description: subject, setting, light, mood. No text or words in the
  image, no logos, no brand names, no real or famous people, no children. Keep one consistent world across scenes.
- Only true statements. No invented statistics, no invented quotes, no made-up stories about real people,
  no income claims, no guarantees, no prices, no medical or legal advice.
- No emojis. No hashtags inside "say".
- The last scene's "say" is the call to action given to you, word for word.
Return ONLY JSON: {"title": "under 60 characters", "scenes": [{"say": "...", "visual": "..."}],
"caption": "1-3 sentences", "hashtags": ["4-6 tags without #"]}"""


def write_faceless(series, idea, cta, avoid_hooks=(), voice=None, episode=None):
    """iRun Brain turns an idea (or a series angle) into a faceless video script."""
    user = (
        f"Series: {series['name']}\nWhat the series is about: {series['topic']}\nWho watches: {series['audience']}\n"
        f"Idea for this video: {idea}\nCall to action (last scene, word for word): {cta}\n"
        + (f"Do not reuse these recent hooks: {list(avoid_hooks)}\n" if avoid_hooks else "")
        + (f"This is episode {episode} of the series. Next episode is {episode + 1}.\n" if episode else "")
    )
    data = llm.ask_json(FACELESS_SYSTEM.replace("{voice}", voice or DEFAULT_VOICE), user, max_tokens=2000, job="script")
    for sc in (data.get("scenes") or [])[:-1]:  # the last scene is the CTA, kept word for word
        if isinstance(sc, dict) and sc.get("say"):
            sc["say"] = humanize.text(sc["say"], kind="script") or sc["say"]
    if data.get("caption"):
        data["caption"] = humanize.text(data["caption"], kind="caption", rewrite=True)
    if data.get("title"):
        data["title"] = humanize.text(data["title"], kind="title")
    return data
