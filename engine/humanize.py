"""iRun Human Writer: every caption, script, post and email iRun writes goes through this pass so it reads like a
person wrote it, not a machine.

Built on the free MIT humanizer from Jake Schincariol's Instagram Agent Skills (engine/igskills, see SOURCE.md):

  1. invisible   delete zero-width / tag / soft-hyphen characters a keyboard never types
  2. typography  em dash -> comma, curly quotes -> straight, ellipsis char -> "..."
  3. lexicon     154 stock AI words and phrases -> plain words ("leverage" -> "use", "in today's fast-paced world" -> "")
  4. iRun rules  brand names and book titles are never touched, URLs are never touched, max 5 hashtags on a caption
  5. rewrite     (optional, rewrite=True) when the draft still scores machine-like or keeps structural tells
                 ("it's not just X, it's Y", rule-of-three, "stop scrolling"), iRun Brain rewrites it once with the
                 human rules and the result is kept only if it scores higher and keeps every link, hashtag and keyword.

    import humanize
    caption = humanize.caption(caption)                 # posting layer: fast, no network
    text, report = humanize.clean(text, kind="script", rewrite=True)
    html = humanize.clean_html(html)                    # email bodies: text between tags only
    humanize.score(text)                                # 0-100, higher reads more human

CLI:  python3 engine/humanize.py draft.txt [--rewrite] [--json]
"""
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "igskills", "skills", "ig-human")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_hz = _load("ig_humanize", os.path.join(SKILL, "humanize.py"))
_dt = _load("ig_detect", os.path.join(SKILL, "detect.py"))

# Words the shared lexicon would swap that mean something real in iRun's world: a landscape company is a client,
# "The Journey" and "Max's Journey" are titles, "growth hack" is a product term he uses.
KEEP_WORDS = {"journey", "landscape", "hack", "realm", "ecosystem", "iconic", "stunning"}

# Never rewritten, in any case: his brands, apps, books and handles.
PROTECT = [
    "HSW365 Media", "HSW365", "Hoodstar365", "HOODSTAR365", "HOODSTARWORLD: THE JOURNEY", "HOODSTARWORLD",
    "The Journey", "Max's Journey", "Max Journey", "Hoodlum Soldier", "Soldier 2 Convict", "Ride Out",
    "God Who Am I?", "Turn Negative Into Positive", "Respect Da Game", "iRun", "iRUN", "CallTwin", "QUEENEE",
    "SECURED365", "Estimates365", "ESTIMATES365", "Klipit", "SpeekZone", "DISPUTE365", "NIL365", "MANGO", "Mango",
    "Truth Be Told", "TALK365", "SENTINEL365", "HSW365studio", "FLIPIT", "CaptureItLive", "Yogo", "Friendy",
]
# Better plain words for iRun's sales copy than the shared defaults.
OVERRIDES = {"secret sauce": "edge", "game-changer": "big win", "game-changing": "big", "stunning": "sharp",
             "must-have": "worth having", "level up": "step up"}
_PROTECT_RE = re.compile("|".join(re.escape(p) for p in sorted(PROTECT, key=len, reverse=True)))
_HANDLE_RE = re.compile(r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.]+|(?<![\w.])[@#][\w.]+")

_LEX = None


def lexicon():
    global _LEX
    if _LEX is None:
        lex = _hz.load_lexicon()
        lex = dict(lex)
        lex["words"] = [e for e in lex["words"] if e["find"].lower() not in KEEP_WORDS]
        lex["phrases"] = [e for e in lex["phrases"] if e["find"].lower() not in KEEP_WORDS]
        for e in lex["words"] + lex["phrases"]:
            if e["find"].lower() in OVERRIDES:
                e["replace"] = OVERRIDES[e["find"].lower()]
        _LEX = lex
    return _LEX


def _shield(text):
    found = []

    def stash(m):
        found.append(m.group(0))
        return f"\x01P{len(found) - 1}\x01"

    text = _HANDLE_RE.sub(stash, text)
    text = _PROTECT_RE.sub(stash, text)
    return text, found


def _unshield(text, found):
    for i, v in reversed(list(enumerate(found))):
        text = text.replace(f"\x01P{i}\x01", v)
    return text


def _passes(text):
    """The deterministic part: invisible, typography, lexicon, with brands, handles, hashtags and URLs shielded."""
    if not text or not text.strip():
        return text, {"invisible": [], "typographic": [], "lexical": [], "structures": []}
    lead = re.match(r"\s*", text).group(0)
    tail = re.search(r"\s*$", text).group(0)
    shielded, found = _shield(text)
    # A comma the writer put at the end of a line ("Hi Joe,") is theirs: keep it and the blank line after it.
    shielded = re.sub(r",(?=[ \t]*\n)", "\x02", shielded)
    shielded = re.sub(r"\n[ \t]*\n", "\n\x03\n", shielded)
    out, report = _hz.humanize(shielded, lexicon())
    out = out.replace("\x03", "").replace("\x02", ",")
    out = re.sub(r"\n{3,}", "\n\n", out)
    out = _unshield(out.strip(), found)
    report["structures"] = _hz.scan_structures(out, lexicon())
    return lead + out + tail, report


def score(text):
    """0-100 human score from the five-check panel (sentence variation, specifics, stock words, typography, voice)."""
    try:
        lex = lexicon()
        checks = [
            _dt.check_burstiness(text), _dt.check_specificity(text), _dt.check_slop(text, lex),
            _dt.check_fingerprint(text), _dt.check_voice(text, lex),
        ]
        return round(sum(c[0] for c in checks) / len(checks))
    except Exception:  # noqa: BLE001 - a scoring hiccup must never stop a post
        return None


def _hashtags(text):
    return re.findall(r"(?<![\w&])#\w+", text)


BRAND_TAG = re.compile(r"hsw365|hoodstar|irun|calltwin|queenee|secured365|estimates365|klipit|speekzone", re.I)


def cap_hashtags(text, limit=5):
    """Instagram caps a post at 5 hashtags (Dec 2025). Drop dead-weight tags (#fyp, #viral), keep brand tags first,
    then the earliest topic tags, up to `limit`."""
    dead = {"#fyp", "#foryou", "#foryoupage", "#viral", "#explorepage", "#explore", "#trending"}
    tags = []
    for t in _hashtags(text):
        if t.lower() not in dead and t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    brand = [t for t in tags if BRAND_TAG.search(t)][:2]
    keep = {t.lower() for t in brand}
    for t in tags:
        if len(keep) >= limit:
            break
        keep.add(t.lower())
    used = set()

    def pick(m):
        low = m.group(0).lower()
        if low in keep and low not in used:
            used.add(low)
            return m.group(0)
        return ""

    out = re.sub(r"(?<![\w&])#\w+", pick, text)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"(?m)[ \t]+$", "", out)
    return out.strip()


REWRITE_SYSTEM = """You edit marketing copy so it reads like a real person wrote it, not an AI. Keep the meaning,
the facts, every link, every @handle, every #hashtag, every price, every product name and the call to action exactly.
Rules: no em dashes. No "it's not just X, it's Y". No lists of three adjectives. No "stop scrolling", "let that sink
in", "in today's world", "game-changer", "unlock", "elevate", "seamless", "leverage". No emoji bullets. Mix short and
long sentences. Plain words a person says out loud. Contractions are fine. Same length or shorter.
Return ONLY the rewritten text, nothing before or after it."""


def _keeps_facts(before, after):
    urls = set(re.findall(r"https?://\S+", before))
    tags = {t.lower() for t in _hashtags(before)}
    names = {m.group(0) for m in _PROTECT_RE.finditer(before)}
    prices = set(re.findall(r"\$\d[\d,.]*", before))
    low = after.lower()
    return (all(u in after for u in urls) and all(t in low for t in tags)
            and all(n in after for n in names) and all(p in after for p in prices))


def clean(text, kind="post", rewrite=False, max_hashtags=None):
    """Return (clean_text, report). kind: caption | script | post | email | reply. Never raises."""
    if not isinstance(text, str) or not text.strip():
        return text, {"score": None, "changes": 0}
    try:
        out, rep = _passes(text)
        if max_hashtags:
            out = cap_hashtags(out, max_hashtags)
        before = score(out)
        rewrote = False
        if rewrite and len(out.split()) >= 12 and (rep["structures"] or (before is not None and before < 65)):
            try:
                import llm
                cand = llm.ask_text(REWRITE_SYSTEM, out, max_tokens=1200, job="write").strip().strip('"')
                cand, rep2 = _passes(cand)
                if max_hashtags:
                    cand = cap_hashtags(cand, max_hashtags)
                after = score(cand)
                if cand and _keeps_facts(out, cand) and (after or 0) > (before or 0) \
                        and len(cand) <= max(len(out) * 1.25, len(out) + 40):
                    out, rep, before, rewrote = cand, rep2, after, True
            except Exception as e:  # noqa: BLE001
                rep["rewrite_error"] = str(e)[:160]
        changes = sum(h["count"] for k in ("invisible", "typographic", "lexical") for h in rep.get(k, []))
        rep.update({"score": before, "changes": changes, "rewrote": rewrote, "kind": kind})
        return out, rep
    except Exception as e:  # noqa: BLE001 - the writer pass must never block a post or an email
        return text, {"score": None, "changes": 0, "error": str(e)[:160]}


def text(t, kind="post", rewrite=False):
    return clean(t, kind=kind, rewrite=rewrite)[0]


def caption(t, rewrite=False):
    """Posting-layer pass for Instagram / Facebook / YouTube / Pinterest captions."""
    return clean(t, kind="caption", rewrite=rewrite, max_hashtags=5)[0]


_TAG_RE = re.compile(r"(<(script|style)\b.*?</\2>|<[^>]+>)", re.S | re.I)


def _seg(seg):
    """One run of text between two tags. Leading punctuation (". " after a </b>) is kept as it is."""
    if not re.search(r"[A-Za-z]", seg):
        return seg
    m = re.match(r"^[^A-Za-z0-9]*", seg)
    head = m.group(0)
    return head + _passes(seg[len(head):])[0]


def clean_html(html):
    """Run the deterministic passes on the visible text of an HTML email, never on tags, styles or scripts."""
    if not isinstance(html, str) or "<" not in html:
        return text(html, kind="email")
    try:
        out, pos = [], 0
        for m in _TAG_RE.finditer(html):
            out.append(_seg(html[pos:m.start()]))
            out.append(m.group(0))
            pos = m.end()
        out.append(_seg(html[pos:]))
        return "".join(out)
    except Exception:  # noqa: BLE001
        return html


def apply(data, keys=("caption", "beats", "say", "scenes", "title", "body", "subject", "text", "hook", "slides")):
    """Clean the copy fields of a writer's JSON result in place (strings, lists of strings, list of scene dicts)."""
    if isinstance(data, dict):
        for k, v in list(data.items()):
            if k not in keys and k not in ("vo", "cap", "line", "headline", "cta"):
                if isinstance(v, (dict, list)):
                    apply(v, keys)
                continue
            if isinstance(v, str):
                data[k] = caption(v) if k == "caption" else text(v, kind=k)
            elif isinstance(v, list):
                data[k] = [text(x, kind=k) if isinstance(x, str) else apply(x, keys) for x in v]
            elif isinstance(v, dict):
                apply(v, keys)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            data[i] = text(v) if isinstance(v, str) else apply(v, keys)
    return data


def main():
    import argparse
    ap = argparse.ArgumentParser(description="iRun Human Writer")
    ap.add_argument("input", nargs="?", default="-")
    ap.add_argument("--kind", default="post")
    ap.add_argument("--rewrite", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    raw = sys.stdin.read() if a.input == "-" else open(a.input, encoding="utf-8").read()
    out, rep = clean(raw, kind=a.kind, rewrite=a.rewrite, max_hashtags=5 if a.kind == "caption" else None)
    if a.json:
        print(json.dumps({"text": out, "report": rep}, indent=2, ensure_ascii=False))
    else:
        sys.stdout.write(out if out.endswith("\n") else out + "\n")
        print(f"[human score {rep.get('score')} | {rep.get('changes')} fixes | rewrote {rep.get('rewrote')}]",
              file=sys.stderr)


if __name__ == "__main__":
    main()
