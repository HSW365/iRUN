"""iRun Instagram Agents: 13 Instagram growth agents, built on the free MIT Instagram Agent Skills pack by Jake
Schincariol (engine/igskills, see SOURCE.md), run through iRun Brain and the iRun Human Writer.

Agents (each one is that skill's playbook plus HSW365's brand rules):
  reel       hooks scored against 26 formulas, spoken script, on-screen text, timed beat sheet
  hooks      10 hook options, each scored 0-100, strongest first
  caption    caption + linted (125-char visible line, one ask, max 5 hashtags, search terms)
  hashtags   up to 5 specific topic tags + the search phrases to put in the caption
  carousel   cover + slide-by-slide copy (1080x1350)
  story      the day's story frames and stickers
  reply      replies to comments under his own posts (drafts, never auto-posted)
  comment    comments to leave on other people's posts (drafts)
  dm         DM drafts: keyword delivery, first message, follow-ups (drafts)
  plan       the week: what, which format, when
  audit      what worked on the account and what to stop (reads the account's own posts and insights)
  profile    score the profile out of 100 on the 12-part rubric and rewrite what loses points
  repurpose  one long piece -> a week of reels and carousels
  viral      rank reels you collected by how far each beat its own account (outlier multiple)
  times      best posting times from the account's own engagement by weekday and hour (ET)

Posting is untouched: iRun's existing schedules, accounts and approval rules still decide what goes out and when.
Reply, comment and DM agents only draft.

CLI:
  python3 engine/ig_agents.py hooks --topic "CallTwin answers missed calls for plumbers"
  python3 engine/ig_agents.py caption --topic "..." --keywords "ai receptionist,missed calls"
  python3 engine/ig_agents.py weekly            # times + audit + profile + plan + reply drafts -> irun_settings
"""
import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import statistics
import sys
from collections import defaultdict

import humanize

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.join(HERE, "igskills", "skills")
GRAPH = "https://graph.instagram.com/v23.0"


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SK, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hookscore = _load("ig_hookscore", "ig-reel/hookscore.py")
captionlint = _load("ig_caption", "ig-caption/caption.py")
beats = _load("ig_beats", "ig-reel/beats.py")
swipe = _load("ig_swipe", "ig-viral/swipe.py")

BRAND = (
    "You work inside iRun for HSW365 Media, run by Hoodstar365 (Elvin Torres Sr.): solo founder, U.S. Army veteran, "
    "author and artist whose philosophy is \"Turn Negative Into Positive\". Voice: direct, confident, street-smart, "
    "motivational, no corporate fluff. Rules: organic growth only, never suggest paid ads. Never mention TikTok. "
    "Never invent numbers, testimonials, results or features. Links are not clickable in captions: point people to "
    "the link in bio, the first comment, or 'scan the QR' on the video. Up to 5 hashtags. Every post shows the "
    "HSW365 Media logo and a QR to the product's sign-up. Write like a person talks, never like an AI."
)

TOOLNOTE = ("You cannot run the scripts the playbook mentions: iRun runs them on your answer afterwards (hook "
            "scoring, caption lint, beat timing, humanizer). Answer with ONLY the JSON asked for.")

AGENTS = {
    "reel": ("ig-reel", "script", '{"hooks":["5 hook options"],"script":"the spoken script","onscreen":["on-screen '
             'text per beat"],"caption":"...","hashtags":["up to 5, no #"]}'),
    "hooks": ("ig-reel", "script", '{"hooks":["10 hook options, each under 12 words, each a different formula"]}'),
    "caption": ("ig-caption", "caption", '{"job":"A or B","caption":"the full caption, hashtags on the last line",'
                '"first_comment":"optional, for a link","alt_text":"optional"}'),
    "hashtags": ("ig-caption", "caption", '{"hashtags":["up to 5 specific topic tags, no #"],"search_terms":["2-3 '
                 'phrases people type, to use as words in the caption"]}'),
    "carousel": ("ig-carousel", "write", '{"cover":"cover line","slides":[{"headline":"...","body":"..."}],'
                 '"caption":"...","alt_text":"..."}'),
    "story": ("ig-story", "write", '{"frames":[{"text":"...","sticker":"poll|question|quiz|link|slider|none",'
              '"note":"..."}]}'),
    "reply": ("ig-reply", "chat", '{"replies":[{"comment":"the comment","priority":"lead|question|praise|critic|'
              'skip","reply":"the reply, or empty to skip"}]}'),
    "comment": ("ig-comment", "chat", '{"comments":["3 comment options"]}'),
    "dm": ("ig-dm", "sales", '{"messages":[{"when":"first|follow-up 1|follow-up 2","text":"..."}]}'),
    "plan": ("ig-plan", "plan", '{"week":[{"day":"Mon","type":"Proof|Teach|Opinion|Story|Offer","format":"Reel|'
             'Carousel|Stories","angle":"...","hook":"...","time_et":"7:00 PM"}],"stories":"daily story idea",'
             '"engage":["what to engage with this week"]}'),
    "audit": ("ig-audit", "plan", '{"working":["..."],"stop":["..."],"next":["3 things to make next"],'
              '"summary":"2 sentences"}'),
    "profile": ("ig-profile", "write", '{"score":0,"items":[{"id":"...","points":0,"of":0,"fix":"..."}],'
                '"name_field":"rewrite","bio":"rewrite, 150 chars max","pinned":["what to pin"]}'),
    "repurpose": ("ig-repurpose", "write", '{"reels":[{"hook":"...","script":"..."}],"carousels":[{"cover":"...",'
                  '"slides":["..."]}]}'),
}


def playbook(skill):
    with open(os.path.join(SK, skill, "SKILL.md"), encoding="utf-8") as f:
        body = f.read()
    body = re.sub(r"^---.*?---\s*", "", body, flags=re.S)  # frontmatter
    return body[:9000]


def system_for(agent):
    skill, _job, schema = AGENTS[agent]
    return f"{BRAND}\n\n{TOOLNOTE}\nReturn ONLY JSON in this shape: {schema}\n\n# Playbook\n{playbook(skill)}"


# ---------------------------------------------------------------- scoring helpers (the pack's own tools)
def score_hook(text):
    _res, overall, verdict, flags = hookscore.run(text)
    return {"hook": text, "score": round(overall), "verdict": verdict, "flags": flags}


NUM = re.compile(r"\d[\d,.]*%?")


def rank_hooks(hooks, facts=None):
    """Score and sort hooks. With facts (the topic and material), a hook quoting a number or percent that is not in
    them is flagged and sinks to the bottom: iRun never ships an invented statistic."""
    known = set(NUM.findall(facts or "")) if facts is not None else None
    seen, out = set(), []
    for h in hooks:
        h = humanize.text(str(h).strip().strip('"'), kind="hook")
        if h and h.lower() not in seen:
            seen.add(h.lower())
            r = score_hook(h)
            if known is not None and not set(NUM.findall(h)) <= known:
                r["flags"].append("Uses a number that is not in your facts")
                r["score"], r["verdict"] = max(0, r["score"] - 40), "WEAK"
            out.append(r)
    return sorted(out, key=lambda r: r["score"], reverse=True)


def strengthen_hook(hook, topic, max_words=9):
    """Used by the script writer: if the first line scores WEAK, the hooks agent writes options and the strongest
    one under max_words replaces it. Returns (hook, score)."""
    first = score_hook(hook)
    if first["verdict"] != "WEAK":
        return hook, first["score"]
    try:
        known = set(re.findall(r"\d[\d,.]*", f"{topic} {hook}"))
        opts = [h for h in rank_hooks(_ask("hooks", f"Topic / product: {topic}\nCurrent hook: {hook}\n"
                                           "Use no number, price or statistic that is not in the topic.").get("hooks") or [])
                if len(h["hook"].split()) <= max_words
                and set(re.findall(r"\d[\d,.]*", h["hook"])) <= known]  # never an invented number or price
        if opts and opts[0]["score"] > first["score"]:
            return opts[0]["hook"], opts[0]["score"]
    except Exception:  # noqa: BLE001 - never block a script over a hook
        pass
    return hook, first["score"]


def lint_caption(text, keywords=None):
    a = captionlint.analyse(text, keywords=keywords or [])
    return {"verdict": a["verdict"], "visible": a["visible"],
            "checks": [c for c in a["checks"] if c["status"] != "PASS"]}


def time_script(script, target=None):
    try:
        a = beats.analyse(script, target=target)
        return {k: a[k] for k in ("total_seconds", "total_words", "beats", "notes") if k in a}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}


def _ask(agent, user, team=None):
    import llm
    _skill, job, _schema = AGENTS[agent]
    return llm.ask_json(system_for(agent), user, max_tokens=3000, job=job, team=team)


# ---------------------------------------------------------------- agents
def run(agent, topic="", keywords=None, context="", data=None):
    """Run one agent. topic: what the post/product is. context: pasted comments, profile, long text, numbers."""
    keywords = [k.strip() for k in (keywords or []) if k.strip()]
    user = f"Topic / product: {topic}\n" + (f"Search terms: {', '.join(keywords)}\n" if keywords else "") \
        + (f"\nMaterial:\n{context[:9000]}\n" if context else "") \
        + (f"\nAccount data (JSON):\n{json.dumps(data)[:9000]}\n" if data else "")
    if agent == "viral":
        rows = swipe.read_rows(context) if os.path.exists(context or "") else _rows_from_text(context)
        return swipe.analyse(rows, swipe.load_formulas(os.path.join(SK, "ig-reel", "hooks.json")))
    if agent == "times":
        return best_times(data)
    out = _ask(agent, user)
    out = humanize.apply(out, keys=("caption", "script", "say", "text", "reply", "body", "headline", "cover",
                                    "slides", "onscreen", "comments", "messages", "angle", "hook", "bio",
                                    "name_field", "summary", "working", "stop", "next", "first_comment"))
    if agent in ("reel", "hooks"):
        out["hooks"] = rank_hooks(out.get("hooks") or [], facts=f"{topic} {context}")
    if agent == "reel" and out.get("script"):
        out["timing"] = time_script(out["script"])
    if out.get("caption"):
        out["caption"] = humanize.caption(out["caption"])
        out["lint"] = lint_caption(out["caption"], keywords)
        fails = [c for c in out["lint"]["checks"] if c["status"] == "FAIL"]
        if fails:  # one fix pass on the linter's FAILs, kept only if it lints better
            try:
                fix = _ask(agent, user + "\nYour last caption failed these checks, fix every one and keep the rest:\n"
                           + "\n".join(f"- {c['check']}: {c['detail']}" for c in fails)
                           + f"\nLast caption:\n{out['caption']}")
                cap2 = humanize.caption(fix.get("caption") or "")
                lint2 = lint_caption(cap2, keywords) if cap2 else None
                if lint2 and sum(c["status"] == "FAIL" for c in lint2["checks"]) < len(fails):
                    out["caption"], out["lint"] = cap2, lint2
            except Exception:  # noqa: BLE001
                pass
    if agent == "hashtags":
        out["hashtags"] = [re.sub(r"\W", "", str(t)) for t in (out.get("hashtags") or [])][:5]
    return out


def _rows_from_text(text):
    """Pasted TSV/CSV: account, url, views, account_median_views, hook."""
    import io
    import csv
    rows = []
    for r in csv.reader(io.StringIO(text or ""), delimiter="\t" if "\t" in (text or "") else ","):
        if len(r) >= 4 and re.match(r"^\d", r[2].strip()):
            rows.append({"account": r[0].strip(), "url": r[1].strip(), "views": int(re.sub(r"\D", "", r[2]) or 0),
                         "median": int(re.sub(r"\D", "", r[3]) or 0) or None,
                         "hook": r[4].strip() if len(r) > 4 else ""})
    rows = [r for r in rows if r["views"] and r["hook"]]
    return rows


# ---------------------------------------------------------------- live account data (read only)
def _tok(account):
    import instagram
    return instagram.access_token(account)


def _get(path, tok, **params):
    import requests
    params["access_token"] = tok
    r = requests.get(f"{GRAPH}/{path}", params=params, timeout=30)
    return r.json()


def account_data(account, limit=40):
    """Profile + recent posts with engagement and insights. Reads only: never posts."""
    tok = _tok(account)
    me = _get("me", tok, fields="user_id,username,name,biography,website,followers_count,follows_count,media_count")
    media = _get("me/media", tok, fields="id,caption,media_type,media_product_type,timestamp,like_count,"
                 "comments_count,permalink", limit=limit).get("data", [])
    for m in media:
        ins = _get(f"{m['id']}/insights", tok, metric="reach,saved,shares,views,total_interactions")
        for row in ins.get("data", []) or []:
            vals = row.get("values") or [{}]
            m[row["name"]] = vals[0].get("value", row.get("total_value", {}).get("value"))
        m["caption"] = (m.get("caption") or "")[:300]
    online = _get(f"{me.get('user_id', 'me')}/insights", tok, metric="online_followers", period="lifetime")
    return {"profile": me, "media": media, "online_followers": (online.get("data") or [{}])[0].get("values")}


ET = dt.timezone(dt.timedelta(hours=-5))
DEFAULT_TIMES = [("Tue", "7:00 PM"), ("Wed", "12:00 PM"), ("Thu", "7:00 PM"), ("Sat", "10:00 AM"), ("Sun", "6:00 PM")]


def best_times(data):
    """Best slots (ET) from the account's own posts: engagement per post, by weekday and hour, vs the median."""
    media = (data or {}).get("media") or []
    pts = []
    for m in media:
        try:
            t = dt.datetime.strptime(m["timestamp"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc)
        except Exception:  # noqa: BLE001
            continue
        eng = (m.get("total_interactions") or (m.get("like_count") or 0) + 2 * (m.get("comments_count") or 0)
               + 2 * (m.get("saved") or 0) + 3 * (m.get("shares") or 0))
        pts.append((t.astimezone(ET), eng, m.get("reach") or m.get("views") or 0))
    if len(pts) < 10:
        return {"source": "default (fewer than 10 posts to learn from)",
                "slots": [{"day": d, "time_et": h} for d, h in DEFAULT_TIMES]}
    med = statistics.median(p[1] for p in pts) or 1
    buckets = defaultdict(list)
    for t, eng, _reach in pts:
        block = (t.hour // 3) * 3
        buckets[(t.strftime("%a"), block)].append(eng / med)
    ranked = sorted(((statistics.mean(v), len(v), k) for k, v in buckets.items() if len(v) >= 2), reverse=True)
    slots = []
    for lift, n, (day, block) in ranked[:5]:
        hour = dt.time(block + 1 if block < 21 else block).strftime("%I:00 %p").lstrip("0")
        slots.append({"day": day, "time_et": hour, "lift": round(lift, 2), "posts": n})
    return {"source": f"{len(pts)} of the account's own posts", "slots": slots or
            [{"day": d, "time_et": h} for d, h in DEFAULT_TIMES]}


def comment_inbox(account, posts=8):
    """Recent comments on the account's own posts that have no reply from the account yet."""
    tok = _tok(account)
    me = _get("me", tok, fields="username")
    out = []
    for m in _get("me/media", tok, fields="id,caption", limit=posts).get("data", []):
        for c in _get(f"{m['id']}/comments", tok, fields="id,text,username,replies{username}",
                      limit=50).get("data", []):
            replied = any(r.get("username") == me.get("username") for r in (c.get("replies") or {}).get("data", []))
            if not replied and c.get("username") != me.get("username"):
                out.append({"post": (m.get("caption") or "")[:80], "comment_id": c["id"], "text": c.get("text", "")})
    return out


def weekly(account):
    """Monday report: best times, audit, profile score, week plan, reply drafts. Saved for igagents.html."""
    import db
    data = account_data(account)
    report = {"account": data["profile"].get("username"), "made": dt.datetime.utcnow().isoformat() + "Z"}
    report["times"] = best_times(data)
    slim = [{k: m.get(k) for k in ("caption", "media_product_type", "timestamp", "like_count", "comments_count",
                                    "reach", "views", "saved", "shares")} for m in data["media"]]
    for name, kw in (("audit", {"data": {"posts": slim}}),
                     ("profile", {"data": {"profile": data["profile"], "recent": slim[:9]}})):
        try:
            report[name] = run(name, topic="HSW365 Media and its apps", **kw)
        except Exception as e:  # noqa: BLE001
            report[name] = {"error": str(e)[:200]}
    try:
        report["plan"] = run("plan", topic="HSW365 Media apps and services: CallTwin, iRun, QUEENEE, Estimates365, "
                             "SECURED365, the books and music", data={"best_times": report["times"],
                                                                         "audit": report.get("audit")})
    except Exception as e:  # noqa: BLE001
        report["plan"] = {"error": str(e)[:200]}
    try:
        inbox = comment_inbox(account)
        if inbox:
            drafts = run("reply", topic="comments under HSW365 Media posts",
                         context="\n".join(f"- {c['text']}" for c in inbox[:30]))
            report["replies"] = {"count": len(inbox), "drafts": drafts.get("replies", [])}
        else:
            report["replies"] = {"count": 0, "drafts": []}
    except Exception as e:  # noqa: BLE001
        report["replies"] = {"error": str(e)[:200]}
    # Saved in iRun's private settings table (not in the public repo or the public Actions log).
    db.insert("irun_settings", {"key": "ig_agents_report", "value": json.dumps(report)}, upsert_on="key")
    return report


def export(path=None):
    """Write the agents' prompts for igagents.html (the site can't read engine/, it isn't published)."""
    path = path or os.path.join(HERE, "..", "assets", "igskills", "agents.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    out = {"source": "Instagram Agent Skills by Jake Schincariol (MIT), adapted for iRun",
           "agents": {a: {"job": AGENTS[a][1], "system": system_for(a)} for a in AGENTS},
           "rewrite": humanize.REWRITE_SYSTEM}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return path


def main():
    if sys.argv[1:2] == ["export"]:
        print(export())
        return
    ap = argparse.ArgumentParser(description="iRun Instagram Agents")
    ap.add_argument("agent", choices=sorted(list(AGENTS) + ["viral", "times", "weekly"]))
    ap.add_argument("--topic", default="")
    ap.add_argument("--keywords", default="")
    ap.add_argument("--context", default="", help="text, or a file path")
    ap.add_argument("--account", default=os.environ.get("IG_AGENTS_ACCOUNT", "hsw365media"))
    a = ap.parse_args()
    ctx = a.context
    if ctx and os.path.exists(ctx) and a.agent != "viral":
        ctx = open(ctx, encoding="utf-8").read()
    if a.agent == "weekly":
        rep = weekly(a.account)
        # Only counts go to the (public) log; the report itself is in irun_settings.
        print(json.dumps({"account": rep.get("account"), "times": rep.get("times"),
                          "profile_score": (rep.get("profile") or {}).get("score"),
                          "reply_drafts": (rep.get("replies") or {}).get("count")}, indent=2))
        return
    data = account_data(a.account) if a.agent in ("times", "audit", "profile") else None
    print(json.dumps(run(a.agent, a.topic, a.keywords.split(","), ctx, data), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
