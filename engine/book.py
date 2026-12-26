"""iRun Book to Movie: a published book in, a filmable series out (cast.json + episodes.json for engine/movie.py).

  python engine/book.py <book.pdf|.docx|.epub|.txt|.md> <series_dir> --title "RIDE OUT" --author "Elvin Torres Sr."
                        [--chapters 1-3,5] [--eps auto|1|2|3] [--plan-only]

Steps
  1. extract   text from PDF, DOCX, EPUB, TXT or Markdown (no paid service)
  2. chapters  split on the book's own chapter headings; long chapter-less books are cut into ~2,500-word parts
  3. bible     one pass over the whole book: film title, logline, look, and a cast bible with one fixed visual
               description per character (and per age, linked with same_person) so faces stay consistent
  4. adapt     chapter by chapter into ~1-minute episodes (cold-open hook, real dialogue from the book, narration in
               the author's voice, cliffhanger into the next episode), continuity carried from episode to episode
Writes cast.json, episodes.json and book.json (chapter map, logline, which episodes came from which chapter).
The book's text is never written to the series folder: only the adaptation is.
"""
import argparse
import html
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import llm  # noqa: E402
from story import GRADES, LOOK  # noqa: E402

WORDS_PER_EPISODE = 1500  # about one filmed minute per 1,500 words of prose, capped per chapter


# ---------------------------------------------------------------- 1. extract
def extract_text(path):
    ext = path.rsplit(".", 1)[-1].lower()
    if ext == "pdf":
        return _pdf(path)
    if ext == "docx":
        return _docx(path)
    if ext == "epub":
        return _epub(path)
    raw = open(path, "rb").read()
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return _tidy(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return _tidy(raw.decode("utf-8", "ignore"))


def _pdf(path):
    try:
        from pypdf import PdfReader
        pages = [p.extract_text() or "" for p in PdfReader(path).pages]
        text = "\n\n".join(pages)
    except ImportError:
        import subprocess
        text = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True).stdout
    # drop running page numbers and repeated headers on their own line
    text = re.sub(r"(?m)^\s*(page\s*)?\d{1,4}\s*$", "", text, flags=re.I)
    return _tidy(text)


def _docx(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        heading = re.search(r'<w:pStyle w:val="(Heading\d|Title)"', p)
        t = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S))
        t = html.unescape(t).strip()
        if t:
            paras.append(("\n# " + t) if heading else t)
    return _tidy("\n\n".join(paras))


def _epub(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        opf = next((n for n in names if n.endswith(".opf")), None)
        order = []
        if opf:
            o = z.read(opf).decode("utf-8", "ignore")
            items = dict(re.findall(r'<item[^>]*id="([^"]+)"[^>]*href="([^"]+)"', o))
            base = os.path.dirname(opf)
            for idref in re.findall(r'<itemref[^>]*idref="([^"]+)"', o):
                if idref in items:
                    order.append(os.path.normpath(os.path.join(base, items[idref])).replace("\\", "/"))
        order = [n for n in order if n in names] or sorted(n for n in names if n.endswith((".xhtml", ".html", ".htm")))
        parts = []
        for n in order:
            h = z.read(n).decode("utf-8", "ignore")
            h = re.sub(r"(?is)<(script|style).*?</\1>", "", h)
            h = re.sub(r"(?is)<h[1-3][^>]*>(.*?)</h[1-3]>", lambda m: "\n# " + re.sub("<[^>]+>", "", m.group(1)) + "\n", h)
            h = re.sub(r"(?i)</p>|<br\s*/?>", "\n\n", h)
            parts.append(html.unescape(re.sub(r"<[^>]+>", "", h)))
    return _tidy("\n\n".join(parts))


def _tidy(t):
    t = t.replace("\r\n", "\n").replace("\r", "\n").replace("­", "")
    t = re.sub(r"-\n(?=[a-z])", "", t)          # re-join words hyphenated across lines
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


# ---------------------------------------------------------------- 2. chapters
NUM_WORDS = ("one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
             "seventeen|eighteen|nineteen|twenty|thirty|forty")
HEADING = re.compile(
    r"(?im)^[ \t]*(?:#\s*)?((?:chapter|ch\.|part|book)\s+(?:\d+|[ivxlc]+|(?:" + NUM_WORDS + r")(?:[- ](?:" + NUM_WORDS +
    r"))?)\b[^\n]{0,80}|prologue\b[^\n]{0,60}|epilogue\b[^\n]{0,60}|introduction\b[^\n]{0,40})[ \t]*$")
MD_HEADING = re.compile(r"(?m)^#\s+(.{2,90})$")


def split_chapters(text, target_words=2500):
    """[{n, title, text, words}] using the book's own chapter headings when it has them."""
    marks = [(m.start(), m.group(1).strip()) for m in HEADING.finditer(text)]
    if len(marks) < 2:
        marks = [(m.start(), m.group(1).strip()) for m in MD_HEADING.finditer(text)]
    chapters = []
    if len(marks) >= 2:
        # a table of contents lists every heading close together: keep the last run of real chapters
        bodies = []
        for i, (pos, title) in enumerate(marks):
            end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
            body = text[pos:end].split("\n", 1)[-1].strip()
            bodies.append((title, body))
        pre = text[:marks[0][0]].strip()
        for title, body in bodies:
            if len(body.split()) < 120:  # a TOC line or a part divider: fold into the next chapter
                continue
            chapters.append({"title": _title_case(title), "text": body})
        if pre and len(pre.split()) > 400:
            chapters.insert(0, {"title": "Opening", "text": pre})
    if not chapters:
        words = text.split()
        paras, cur, cur_n = re.split(r"\n\s*\n", text), [], 0
        for p in paras:
            cur.append(p)
            cur_n += len(p.split())
            if cur_n >= target_words:
                chapters.append({"title": f"Part {len(chapters) + 1}", "text": "\n\n".join(cur)})
                cur, cur_n = [], 0
        if cur and (cur_n > 150 or not chapters):
            chapters.append({"title": f"Part {len(chapters) + 1}", "text": "\n\n".join(cur)})
        if not chapters and words:
            chapters.append({"title": "Part 1", "text": text})
    for i, c in enumerate(chapters, 1):
        c["n"] = i
        c["words"] = len(c["text"].split())
    return chapters


def _title_case(t):
    t = re.sub(r"\s+", " ", t).strip(" .:-")
    return t.title() if t.isupper() else t


def parse_range(spec, last):
    """'1-3,5' -> [1, 2, 3, 5]; '' or 'all' -> every chapter."""
    if not spec or str(spec).strip().lower() == "all":
        return list(range(1, last + 1))
    out = []
    for part in str(spec).split(","):
        a, _, b = part.strip().partition("-")
        if a.strip().isdigit():
            out += range(int(a), int(b or a) + 1)
    return [n for n in dict.fromkeys(out) if 1 <= n <= last]


def episodes_for(chapter, eps):
    if str(eps).isdigit():
        return max(1, min(5, int(eps)))
    return max(1, min(4, round(chapter["words"] / WORDS_PER_EPISODE)))


# ---------------------------------------------------------------- 3. bible
BIBLE_SYSTEM = """You are the showrunner adapting a published book into a realistic, prestige-quality vertical and
widescreen drama series of ~1-minute episodes. Read the book digest and return ONLY JSON:
{"film": "SERIES TITLE IN CAPS (1-3 words, usually the book's title)",
 "logline": "one sentence",
 "accent": "#hex accent color that fits the book's mood",
 "look": "camera and film-stock description for the whole series",
 "grades": {"street|camp|war|home|healing or a new short id": "lighting and color mood"},
 "cast": {"snake_case_id": "fixed visual description: name, age, ethnicity, build, skin tone, hair, face, a
          distinguishing mark, usual clothes"},
 "same_person": {"older_id": "younger_id"},
 "voices": {"snake_case_id": "optional kokoro voice id"}}
Rules: one cast id per character per life stage (e.g. ali_teen, ali_vet) and link stages with same_person. Describe
each character so an image model draws the SAME face every time: concrete, visual, no personality words. Keep
real-world events and places as the book tells them. The author's own life story is told respectfully and truthfully.
Never name or depict a real public figure; give real people in the book neutral descriptions. Up to 20 cast ids.
Use 3 to 6 grades. Keep content suitable for YouTube and Instagram."""

ADAPT_SYSTEM = """You adapt one chapter of a published book into ~1-minute filmed episodes for an AI film engine.
Return ONLY JSON: {"episodes": [{"title": "...", "next": "", "score": "music prompt, no vocals",
  "shots": [{"t": "act|talk|vo", "g": "grade id", "c": ["cast id"], "v": "one filmable action with the camera move",
             "s": "talk: 'cast_id: line | cast_id: line' (max 2 speakers, max 14 words each); vo: narration (max 18 words)",
             "loc": "optional place super in CAPS", "d": 4}]}]}
Rules: 8 to 10 shots per episode, total 50-65 seconds. Shot 1 is a cold-open hook from the chapter's most gripping
moment. At least 3 talk shots that use the book's own dialogue where it exists. "vo" is the narrator telling the
story in the book's voice (first person if the book is first person). End each episode on a cliffhanger. Use ONLY the
cast ids and grade ids you are given; at most 3 characters on screen. "v" describes what the camera sees: no
on-screen text, no logos, no real public figures. d is 4 to 8. Stay true to the book: do not invent major events."""


def _digest(chapters, budget=180_000):
    """The whole book, trimmed evenly to fit one request."""
    total = sum(len(c["text"]) for c in chapters) or 1
    out = []
    for c in chapters:
        share = max(1500, int(budget * len(c["text"]) / total))
        t = c["text"]
        if len(t) > share:
            t = t[:share * 2 // 3] + "\n[...]\n" + t[-share // 3:]
        out.append(f"## {c['n']}. {c['title']}\n{t}")
    return "\n\n".join(out)


def make_bible(title, author, chapters):
    user = f"Book: {title}\nAuthor: {author}\n\n{_digest(chapters)}"
    b = llm.ask_json(BIBLE_SYSTEM, user, max_tokens=8000)
    grades = {**GRADES, **{k: v for k, v in (b.get("grades") or {}).items() if re.fullmatch(r"[a-z_]{2,16}", k)}}
    cast = {k: v for k, v in (b.get("cast") or {}).items() if re.fullmatch(r"[a-z0-9_]{1,24}", k) and v}
    if not cast:
        raise ValueError("the book bible came back with no characters")
    return {
        "film": (b.get("film") or title).upper()[:30],
        "logline": b.get("logline", ""),
        "look": (b.get("look") or LOOK).rstrip(". ") + ", vertical 9:16 frame",
        "grades": grades,
        "cast": cast,
        "same_person": {k: v for k, v in (b.get("same_person") or {}).items() if k in cast and v in cast and k != v},
        "voices": {k: v for k, v in (b.get("voices") or {}).items() if k in cast and re.fullmatch(r"[ab][mf]_[a-z]+", str(v))},
        "accent": b.get("accent") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(b.get("accent", ""))) else "#d62027",
    }


# ---------------------------------------------------------------- 4. adapt
def adapt_chapter(bible, chapter, n_eps, first_n, story_so_far, title):
    cast_list = "\n".join(f"- {k}: {v}" for k, v in bible["cast"].items())
    user = (f"Series: {bible['film']} (from the book {title})\nLogline: {bible['logline']}\n"
            f"Grade ids: {', '.join(bible['grades'])}\nCast ids:\n{cast_list}\n\n"
            f"Story so far (previous episodes): {story_so_far or 'this is the start of the series'}\n\n"
            f"Write exactly {n_eps} episode(s), numbered from {first_n}.\n\n"
            f"CHAPTER {chapter['n']}: {chapter['title']}\n{chapter['text'][:60000]}")
    data = llm.ask_json(ADAPT_SYSTEM, user, max_tokens=16000)
    eps = data.get("episodes") or []
    if not eps:
        raise ValueError(f"chapter {chapter['n']} came back empty")
    return eps[:n_eps]


def clean_episode(e, bible):
    shots = []
    for s in e.get("shots", []):
        if not s.get("v"):
            continue
        t = s.get("t") if s.get("t") in ("act", "talk", "vo") else "act"
        if t != "act" and not s.get("s"):
            t = "act"
        sh = {"t": t, "g": s.get("g") if s.get("g") in bible["grades"] else next(iter(bible["grades"])),
              "c": [c for c in s.get("c", []) if c in bible["cast"]][:3], "v": str(s["v"])[:400],
              "d": max(4, min(8, int(s.get("d", 5) or 5)))}
        if t != "act":
            sh["s"] = str(s["s"])[:220]
        if s.get("loc"):
            sh["loc"] = str(s["loc"]).upper()[:40]
        shots.append(sh)
    if len(shots) < 4:
        raise ValueError(f"episode '{e.get('title')}' has too few filmable shots")
    return {"title": str(e.get("title") or "Untitled")[:60], "next": "", "score": e.get("score", ""), "shots": shots}


def adapt(book_path, series_dir, title, author="Elvin Torres Sr.", chapters_spec="all", eps="auto",
          plan_only=False, log=print):
    text = extract_text(book_path)
    if len(text.split()) < 300:
        raise ValueError("Could not read enough text from this file. If it's a scanned PDF, upload the DOCX or TXT.")
    chapters = split_chapters(text)
    picked = parse_range(chapters_spec, len(chapters))
    log(f"[book] {len(text.split())} words, {len(chapters)} chapters, adapting {picked}")
    plan = [{"n": c["n"], "title": c["title"], "words": c["words"], "episodes": episodes_for(c, eps),
             "selected": c["n"] in picked} for c in chapters]
    os.makedirs(series_dir, exist_ok=True)
    book = {"title": title, "author": author, "words": len(text.split()), "chapters": plan}
    if plan_only:
        json.dump(book, open(os.path.join(series_dir, "book.json"), "w"), indent=2)
        return book

    bible = make_bible(title, author, chapters)
    log(f"[book] cast bible: {len(bible['cast'])} characters")
    episodes, so_far = [], ""
    for c in chapters:
        if c["n"] not in picked:
            continue
        n_eps = episodes_for(c, eps)
        raw = adapt_chapter(bible, c, n_eps, len(episodes) + 1, so_far[-3000:], title)
        for e in raw:
            ep = clean_episode(e, bible)
            ep["n"] = len(episodes) + 1
            ep["chapter"] = c["n"]
            episodes.append(ep)
        so_far += " " + " / ".join(f"Ep {e['n']} '{e['title']}'" for e in episodes[-len(raw):])
        for pc in plan:
            if pc["n"] == c["n"]:
                pc["episode_numbers"] = [e["n"] for e in episodes if e["chapter"] == c["n"]]
        log(f"[book] chapter {c['n']} -> episodes {[e['n'] for e in episodes if e['chapter'] == c['n']]}")
    for a, b in zip(episodes, episodes[1:]):
        a["next"] = b["title"]
    cast = {**bible, "quality": "cinema", "credit": f"FROM THE BOOK BY {author.upper()}"[:60], "follow": "SUBSCRIBE @HOODSTAR365",
            "link": "https://www.youtube.com/@hoodstar365", "qr_label": "SCAN TO SUBSCRIBE",
            "next_note": "NEXT EPISODE SOON"}
    json.dump(cast, open(os.path.join(series_dir, "cast.json"), "w"), indent=2)
    json.dump({"episodes": episodes}, open(os.path.join(series_dir, "episodes.json"), "w"), indent=2)
    book.update(logline=bible["logline"], film=bible["film"], episodes=len(episodes))
    json.dump(book, open(os.path.join(series_dir, "book.json"), "w"), indent=2)
    return book


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("book")
    ap.add_argument("series_dir")
    ap.add_argument("--title", required=True)
    ap.add_argument("--author", default="Elvin Torres Sr.")
    ap.add_argument("--chapters", default="all")
    ap.add_argument("--eps", default="auto")
    ap.add_argument("--plan-only", action="store_true")
    a = ap.parse_args()
    print(json.dumps(adapt(a.book, a.series_dir, a.title, a.author, a.chapters, a.eps, a.plan_only), indent=2))
