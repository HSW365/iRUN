"""iRun Facebook Page autopilot: the organic "AI Facebook page" method, run for the HSW365 Media Page.

  python engine/facebook_page.py plan        render the value cards and fill content/facebook/queue.json 7 days ahead
  python engine/facebook_page.py post        post every queued item whose time has come (only when the autopilot is on)
  python engine/facebook_page.py preview     render the cards and print the next posts, nothing else

The method (config/facebook_page.json): one niche the Page owns, the same three times every day, and a mix of formats
each day: a value card people save and share (09:00 ET), a swipe carousel (13:00 ET) and a Reel (19:00 ET).
Hook first, short lines, a question at the end for comments, 3 to 4 hashtags, the HSW365 Media logo and a QR to the
matching sign-up on every post. Organic only: nothing here touches ads, boosts or budgets.

Content comes from what iRun already makes: value cards are drawn here, carousels come from the graded slideshows
(assets/ads/slideshows/ready.json) and Reels from the service ads (assets/ads/services/<id>/reel.mp4). When the card
bank runs out, new cards are written by iRun Brain (engine/llm.py, the free writer) and the cycle goes on forever.

Posting needs the Page connected on facebook.html (irun-fb-auth function: Page token in irun_tokens as
"facebook:<account>", refresh_value = Page id) and the owner's go on that page (irun_settings fbpage_live:<account> = "true").
Until then every run only plans and renders.
"""
import datetime as dt
import io
import json
import os
import re
import sys
import time
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, os.path.dirname(__file__))
import db  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CFG = os.path.join(ROOT, "config", "facebook_page.json")
SERVICES = os.path.join(ROOT, "config", "service_ads.json")
QUEUE = os.path.join(ROOT, "content", "facebook", "queue.json")
CARDS = os.path.join(ROOT, "assets", "facebook", "cards")
FONTS = os.path.join(ROOT, "assets", "fonts")
LOGO = os.path.join(ROOT, "assets", "flyers", "src", "hsw365media-logo.png")
GRAPH = "https://graph.facebook.com/v23.0"
W, H = 1080, 1350
DAYS_AHEAD = 7


# ---------------------------------------------------------------- config
def load(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")


def services():
    return {s["id"]: s for s in (load(SERVICES, {}) or {}).get("services", [])}


# ---------------------------------------------------------------- drawing
def font(kind, size):
    files = {"cond": "BarlowCondensed-ExtraBold.ttf", "semi": "Inter-SemiBold.otf", "bold": "Inter-Bold.otf",
             "black": "Inter-ExtraBold.otf", "mono": "SpaceMono-Bold.ttf"}
    return ImageFont.truetype(os.path.join(FONTS, files[kind]), int(size))


def rgb(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def lum(h):
    r, g, b = rgb(h)[:3]
    return 0.299 * r + 0.587 * g + 0.114 * b


def glow(cv, center, radius, color, alpha):
    layer = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x, y = center
    d.ellipse((x - radius, y - radius, x + radius, y + radius), fill=rgb(color, alpha))
    cv.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius * 0.55)))


def grain(cv, amount=10):
    import numpy as np
    a = np.array(cv).astype("int16")
    noise = np.random.default_rng(7).integers(-amount, amount + 1, a.shape[:2], dtype="int16")
    for c in range(3):
        a[..., c] = np.clip(a[..., c] + noise, 0, 255)
    return Image.fromarray(a.astype("uint8"), "RGBA")


def words_marked(text):
    """'Every *job* counts' -> [('Every', False), ('job', True), ('counts', False)]."""
    out, hot, prev = [], False, " "
    for tok in re.split(r"(\*)", text):
        if tok == "*":
            hot = not hot
            continue
        for k, w in enumerate(tok.split()):
            # "*job*." -> the dot sticks to "job"; "a *job*" keeps its space
            glue = k == 0 and bool(out) and not tok[:1].isspace() and not prev[-1:].isspace()
            out.append((w, hot, glue))
        if tok:
            prev = tok
    return out


def join_marked(ws):
    return "".join(("" if (i == 0 or g) else " ") + x for i, (x, _, g) in enumerate(ws))


def wrap_marked(d, words, f, width):
    lines, cur = [], []
    for w in words:
        test = join_marked(cur + [w])
        if cur and d.textlength(test, font=f) > width:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def wrap(d, text, f, width):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if cur and d.textlength(t, font=f) > width:
            lines.append(cur)
            cur = w
        else:
            cur = t
    return lines + ([cur] if cur else [])


def logo_tile(h):
    lg = Image.open(LOGO).convert("RGBA")
    lg = lg.resize((int(lg.width * h / lg.height), h), Image.LANCZOS)
    pad = int(h * 0.16)
    tile = Image.new("RGBA", (lg.width + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle((0, 0, tile.width - 1, tile.height - 1), radius=int(h * 0.2), fill=(6, 6, 8, 240))
    tile.alpha_composite(lg, (pad, pad))
    return tile


def qr_tile(link, size):
    import segno
    buf = io.BytesIO()
    segno.make(link, error="h").save(buf, kind="png", scale=20, border=0, dark="#0a0a0f", light="#ffffff")
    pad = int(size * 0.08)
    code = Image.open(buf).convert("RGBA").resize((size - 2 * pad, size - 2 * pad), Image.NEAREST)
    t = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(t).rounded_rectangle((0, 0, size - 1, size - 1), radius=int(size * 0.1), fill=(255, 255, 255, 255))
    t.alpha_composite(code, (pad, pad))
    return t


def render_card(card, svc, n, eyebrow=None, out_name=None):
    """One 4:5 value card: eyebrow, giant hook with the key word in the service accent, 3 numbered points, QR band."""
    a1, a2 = svc.get("accent", ["#38BDF8", "#8BF7FF"])[:2]
    base = svc.get("base", "#07080d")
    cv = Image.new("RGBA", (W, H), rgb(base))
    glow(cv, (W - 80, 120), 520, a1, 120)
    glow(cv, (60, H - 260), 460, a2, 70)
    # hairline grid for depth
    grid = Image.new("RGBA", cv.size, (0, 0, 0, 0))
    g = ImageDraw.Draw(grid)
    for x in range(0, W, 90):
        g.line((x, 0, x, H), fill=(255, 255, 255, 10))
    for y in range(0, H, 90):
        g.line((0, y, W, y), fill=(255, 255, 255, 10))
    cv.alpha_composite(grid)
    cv = grain(cv, 7)
    d = ImageDraw.Draw(cv)
    M = 72

    # top bar: logo left, eyebrow chip right
    lg = logo_tile(84)
    cv.alpha_composite(lg, (M, 60))
    eb = eyebrow or f"SAVE THIS  \u2022  TIP {n:02d}"
    fe = font("mono", 26)
    ew = d.textlength(eb, font=fe)
    ex, ey = W - M - ew - 40, 60 + (lg.height - 58) // 2
    dark_ink = lum(a1) > 150
    d.rounded_rectangle((ex, ey, ex + ew + 40, ey + 58), 29, fill=rgb(a1, 255))
    d.text((ex + 20 + ew / 2, ey + 29), eb, font=fe, fill=(10, 10, 14, 255) if dark_ink else (255, 255, 255, 255), anchor="mm")

    # layout: hook + points must sit between the top bar and the QR band, so the hook shrinks until both fit
    qs = 210
    by = H - qs - 64
    fp = font("semi", 40)
    rows = [wrap(d, p, fp, W - 2 * M - 150) for p in card["points"][:3]]
    ph = sum(max(1, len(r)) * 52 + 34 for r in rows) + 26
    words = words_marked(card["hook"].upper())
    size = 150
    while True:
        fh = font("cond", size)
        lines = wrap_marked(d, words, fh, W - 2 * M)
        lh = int(size * 0.96)
        if (len(lines) <= 4 and 210 + len(lines) * lh + 66 + ph <= by - 46) or size <= 72:
            break
        size -= 4
    y = 210
    for line in lines:
        x = M
        for i, (w, hot, glue) in enumerate(line):
            if i and not glue:
                x += d.textlength(" ", font=fh)
            d.text((x + 4, y + 5), w, font=fh, fill=(0, 0, 0, 140))
            d.text((x, y), w, font=fh, fill=rgb(a1) if hot else (255, 255, 255, 255))
            x += d.textlength(w, font=fh)
        y += lh
    d.rounded_rectangle((M, y + 30, M + 140, y + 38), 4, fill=rgb(a1))

    # points panel
    py = y + 66
    panel = Image.new("RGBA", (W - 2 * M, ph), (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle((0, 0, panel.width - 1, ph - 1), 28, fill=(255, 255, 255, 20), outline=(255, 255, 255, 46), width=2)
    cv.alpha_composite(panel, (M, py))
    ry = py + 26
    fn = font("cond", 44)
    for i, r in enumerate(rows):
        cx, cy = M + 62, ry + 26
        d.ellipse((cx - 28, cy - 28, cx + 28, cy + 28), fill=rgb(a1))
        d.text((cx, cy + 1), str(i + 1), font=fn, fill=(10, 10, 14, 255) if dark_ink else (255, 255, 255, 255), anchor="mm")
        for j, line in enumerate(r):
            d.text((M + 122, ry + j * 52), line, font=fp, fill=(236, 238, 245, 255))
        ry += max(1, len(r)) * 52 + 34

    # QR band
    q = qr_tile(svc["link"], qs)
    cv.alpha_composite(q, (M, by))
    tx = M + qs + 40
    cta = (svc.get("cta") or f"SCAN TO GET {svc['name']}").upper()
    fc = font("cond", 64)
    cl = wrap(d, cta, fc, W - tx - M)[:2]
    for k, line in enumerate(cl):
        d.text((tx, by + 8 + k * 62), line, font=fc, fill=(255, 255, 255, 255))
    ny = by + 8 + len(cl) * 62 + 14
    d.text((tx, ny), svc["name"], font=font("bold", 34), fill=rgb(a1))
    d.text((tx, ny + 46), svc.get("price", ""), font=font("semi", 28), fill=(200, 204, 214, 255))

    os.makedirs(CARDS, exist_ok=True)
    out = os.path.join(CARDS, out_name or f"{n:03d}-{card['service']}.jpg")
    cv.convert("RGB").save(out, quality=92, optimize=True)
    return os.path.relpath(out, ROOT)


# ---------------------------------------------------------------- captions
def fb_caption(text, link, tags_base, extra_tags=None, limit_tags=4):
    """Instagram copy -> Facebook copy: no 'link in bio', the link written out, 3 to 4 hashtags."""
    body = re.sub(r"(?i)\s*(or )?tap the link in (our |my )?bio( to [^.\n]*)?", "", text or "")
    body = re.sub(r"(?i)link in bio\.?", "", body)
    tags = re.findall(r"#\w+", body)
    body = re.sub(r"(?:\s*#\w+)+\s*$", "", body).rstrip()
    keep = []
    def _as_list(v):
        if not v:
            return []
        if isinstance(v, str):
            return re.findall(r"#\w+", v) or [f"#{w}" for w in v.replace(",", " ").split()]
        return list(v)
    extra_tags, tags_base = _as_list(extra_tags), _as_list(tags_base)
    for t in extra_tags + tags + tags_base:
        if t.lower() not in [k.lower() for k in keep]:
            keep.append(t)
    keep = keep[:limit_tags - 1] + [t for t in tags_base if t.lower() not in [k.lower() for k in keep[:limit_tags - 1]]][:1]
    mid = f"\n\n\U0001F449 {link}" if link else ""
    return f"{body}{mid}\n\n{' '.join(keep[:limit_tags])}".strip()


def card_caption(card, svc, base_tags):
    hook = card["hook"].replace("*", "")
    pts = "\n".join(f"{i + 1}. {p}" for i, p in enumerate(card["points"][:3]))
    text = (f"{hook}\n\n{pts}\n\n{card['q']}\n\n"
            f"{svc['name']}: {svc.get('price', '')}. Scan the QR on the card or tap the link to start.")
    return fb_caption(text, svc["link"], base_tags, card.get("tags"))


# ---------------------------------------------------------------- libraries
def carousels(only=None):
    """Graded slideshow carousels; only=the Page's niche (its services), so the Page stays on one topic."""
    rows = load(os.path.join(ROOT, "assets", "ads", "slideshows", "ready.json"), []) or []
    out = []
    for r in rows:
        if not r.get("passed") or (only and r.get("item") not in only):
            continue
        imgs = [os.path.join(r["dir"], s) for s in r.get("slides", [])]
        if len(imgs) >= 2 and all(os.path.exists(os.path.join(ROOT, p)) for p in imgs):
            out.append({"key": f"{r['item']}/{r['fmt']}", "images": imgs, "caption": r.get("caption", ""), "link": r.get("link", "")})
    # interleave: one carousel per service before any service repeats
    seen, order = {}, []
    for o in out:
        item = o["key"].split("/")[0]
        seen[item] = seen.get(item, -1) + 1
        if item not in order:
            order.append(item)
        o["_rank"] = (seen[item], order.index(item))
    return sorted(out, key=lambda o: o["_rank"])


def reels():
    """Only Reels with real-looking people that passed the owner's look (assets/facebook/reels/ready.json).
    The older 3D cartoon service Reels are never used on the Page."""
    rows = load(os.path.join(ROOT, "assets", "facebook", "reels", "ready.json"), []) or []
    return [{"key": r["key"], "video": r["video"], "caption": r.get("caption", ""), "link": r["link"]}
            for r in rows if r.get("approved") and os.path.exists(os.path.join(ROOT, r.get("video", "")))]


def new_cards(cfg, svcs, used):
    """When the bank runs out, iRun Brain writes 7 more cards in the same shape (free writer)."""
    try:
        import llm
        ids = list(svcs)
        sys_p = ("You write value posts for the HSW365 Media Facebook Page (AI tools for contractors and local small businesses). "
                 "Return JSON {\"cards\": [...]} with 7 items: service (one of the given ids), hook (max 9 words, one key word "
                 "wrapped in *asterisks*), points (3 strings, max 7 words each, no statistics or numbers you can't prove), "
                 "q (a question owners will answer in the comments), tags (3 Facebook hashtags). Plain, confident, no hype words.")
        user = json.dumps({"services": {k: {"name": v["name"], "price": v.get("price")} for k, v in svcs.items()},
                           "avoid_hooks": [c["hook"] for c in used][-40:], "ids": ids})
        got = (llm.ask_json(sys_p, user, max_tokens=3000, job="facebook-cards") or {}).get("cards") or []
        return [c for c in got if c.get("service") in svcs and c.get("hook") and len(c.get("points") or []) >= 3 and c.get("q")]
    except Exception as e:  # noqa: BLE001 - the queue just reuses the bank
        print(f"[facebook] brain cards skipped: {e}")
        return []


# ---------------------------------------------------------------- planning
def slot_time(day, hhmm, tz):
    h, m = map(int, hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(h, m), tzinfo=ZoneInfo(tz)).astimezone(dt.timezone.utc)


def plan():
    cfg = load(CFG)
    svcs = services()
    q = load(QUEUE, None) or {"account": cfg["account"], "page_name": cfg.get("page_name", ""), "next": {"card": 0, "carousel": 0, "reel": 0}, "items": []}
    tz = cfg.get("timezone", "America/New_York")
    now = dt.datetime.now(dt.timezone.utc)
    have = {i["id"] for i in q["items"]}
    lib = {"carousel": carousels(set(svcs)), "reel": reels()}
    bank = cfg["cards"] + (q.get("extra_cards") or [])
    today = now.astimezone(ZoneInfo(tz)).date()
    added = 0
    for k in range(DAYS_AHEAD + 1):
        day = today + dt.timedelta(days=k)
        for slot in cfg["slots"]:
            at = slot_time(day, slot["time"], tz)
            iid = f"{day.isoformat()}-{slot['time'].replace(':', '')}-{slot['kind']}"
            if at < now or iid in have:
                continue
            kind = slot["kind"]
            if kind == "card":
                n = q["next"]["card"]
                if n >= len(bank):
                    more = new_cards(cfg, svcs, bank)
                    if more:
                        q.setdefault("extra_cards", []).extend(more)
                        bank = cfg["cards"] + q["extra_cards"]
                c = bank[n % len(bank)]
                svc = svcs.get(c["service"])
                if not svc:
                    q["next"]["card"] = n + 1
                    continue
                item = {"kind": "photo", "image": render_card(c, svc, n % len(bank) + 1),
                        "caption": card_caption(c, svc, cfg["hashtags_base"]), "link": svc["link"], "source": f"card:{n % len(bank) + 1}"}
                q["next"]["card"] = n + 1
            else:
                pool = lib[kind]
                if not pool:
                    continue
                n = q["next"][kind]
                src = pool[n % len(pool)]
                q["next"][kind] = n + 1
                item = {"kind": kind, "caption": fb_caption(src["caption"], src["link"], cfg["hashtags_base"]),
                        "link": src["link"], "source": f"{kind}:{src['key']}"}
                item["images" if kind == "carousel" else "video"] = src["images" if kind == "carousel" else "video"]
            item.update({"id": iid, "at": at.isoformat().replace("+00:00", "Z"), "done": False})
            q["items"].append(item)
            have.add(iid)
            added += 1
    # "Looking to partner with a [trade] pro" posts: one a day at partner_time, each posted once. People who comment or
    # message the Page get answered from the Replies panel on facebook.html (the owner presses Send).
    posted = set(q.setdefault("partners", []))
    pending = [pp for pp in cfg.get("partner_posts", []) if pp["id"] not in posted]
    day = today
    while pending and day <= today + dt.timedelta(days=DAYS_AHEAD + len(pending)):
        at = slot_time(day, cfg.get("partner_time", "12:00"), tz)
        taken = any(i["at"][:10] == at.isoformat()[:10] and i.get("source", "").startswith("partner:") for i in q["items"])
        if at >= now and not taken:
            pp = pending.pop(0)
            svc = svcs.get("queenee") or next(iter(svcs.values()))
            card = {"service": "queenee", "hook": pp["hook"], "points": pp["points"]}
            img = render_card(card, {**svc, "cta": "COMMENT OR MESSAGE US"}, 0, eyebrow="NOW PARTNERING", out_name=f"{pp['id']}.jpg")
            q["items"].append({"kind": "photo", "image": img, "link": svc["link"], "source": f"partner:{pp['id']}",
                               "caption": fb_caption(pp["caption"], "", cfg["hashtags_base"], pp.get("tags")),
                               "id": f"{at.date().isoformat()}-{cfg.get('partner_time', '12:00').replace(':', '')}-{pp['id']}",
                               "at": at.isoformat().replace("+00:00", "Z"), "done": False})
            q["partners"].append(pp["id"])
            added += 1
        day += dt.timedelta(days=1)
    allowed = {sl["kind"] for sl in cfg["slots"]}
    live_reels = {r["video"] for r in lib["reel"]}
    q["items"] = [i for i in q["items"] if i.get("done") or (
        (i["kind"] == "photo" and "card" in allowed) or (i["kind"] == "carousel" and "carousel" in allowed)
        or (i["kind"] == "reel" and i.get("video") in live_reels))]
    q["items"].sort(key=lambda i: i["at"])
    done = [i for i in q["items"] if i.get("done")]
    q["items"] = done[-60:] + [i for i in q["items"] if not i.get("done")]
    q["updated_at"] = now.isoformat()
    save(QUEUE, q)
    print(f"[facebook] planned {added} new posts; {sum(not i['done'] for i in q['items'])} waiting")
    return q


# ---------------------------------------------------------------- posting
def _setting(key):
    rows = db.select("irun_settings", f"key=eq.{key}&select=value")
    return rows[0]["value"] if rows else None


def live(account):
    return db.enabled() and str(_setting(f"fbpage_live:{account}") or "") == "true"


def credentials(account):
    t = db.get_token(f"facebook:{account}") if db.enabled() else None
    if not (t and t.get("value") and t.get("refresh_value")):
        raise RuntimeError(f"The Facebook Page for {account} isn't connected. Connect it on facebook.html.")
    return t["value"], t["refresh_value"]


def _check(r, what):
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:300]}
    if not r.ok or "error" in body:
        raise RuntimeError(f"Facebook {what} failed: {r.status_code} {str(body)[:400]}")
    return body


def _photo(tok, pid, path, published, message=None):
    import humanize
    message = humanize.caption(message) if message else message
    data = {"access_token": tok, "published": "true" if published else "false"}
    if message:
        data["message"] = message
    with open(os.path.join(ROOT, path), "rb") as f:
        return _check(requests.post(f"{GRAPH}/{pid}/photos", data=data, files={"source": f}, timeout=180), "photo upload")


def post_photo(tok, pid, it):
    r = _photo(tok, pid, it["image"], True, it["caption"])
    pid_post = r.get("post_id") or r.get("id")
    return pid_post, f"https://www.facebook.com/{pid_post}"


def post_carousel(tok, pid, it):
    ids = [_photo(tok, pid, p, False)["id"] for p in it["images"][:10]]
    import humanize
    data = {"message": humanize.caption(it["caption"]), "access_token": tok}
    for i, mid in enumerate(ids):
        data[f"attached_media[{i}]"] = json.dumps({"media_fbid": mid})
    r = _check(requests.post(f"{GRAPH}/{pid}/feed", data=data, timeout=120), "carousel post")
    return r["id"], f"https://www.facebook.com/{r['id']}"


def post_reel(tok, pid, it):
    path = os.path.join(ROOT, it["video"])
    start = _check(requests.post(f"{GRAPH}/{pid}/video_reels", data={"upload_phase": "start", "access_token": tok}, timeout=60), "reel start")
    vid = start["video_id"]
    with open(path, "rb") as f:
        _check(requests.post(start["upload_url"], data=f, timeout=900, headers={
            "Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(os.path.getsize(path))}), "reel upload")
    _check(requests.post(f"{GRAPH}/{pid}/video_reels", timeout=60, data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED", "description": __import__("humanize").caption(it["caption"])[:2200], "access_token": tok}), "reel publish")
    for _ in range(40):
        time.sleep(6)
        st = requests.get(f"{GRAPH}/{vid}", params={"fields": "status", "access_token": tok}, timeout=30).json().get("status", {})
        if st.get("video_status") == "error":
            raise RuntimeError(f"Facebook processing failed: {st}")
        if (st.get("publishing_phase") or {}).get("status") == "complete":
            break
    return vid, f"https://www.facebook.com/reel/{vid}"


def post():
    q = load(QUEUE)
    if not q:
        print("[facebook] nothing planned")
        return
    account = q["account"]
    if not live(account):
        print(f"[facebook] autopilot is off for {account}: nothing posts until the owner's go on facebook.html")
        return
    tok, pid = credentials(account)
    now = dt.datetime.now(dt.timezone.utc)
    went_live = _setting(f"fbpage_live_at:{account}") or ""
    try:
        live_at = dt.datetime.fromisoformat(str(went_live).replace("Z", "+00:00"))
    except ValueError:
        live_at = None
    sent = 0
    for it in q["items"]:
        if it.get("done") or dt.datetime.fromisoformat(it["at"].replace("Z", "+00:00")) > now:
            continue
        if (it.get("tries") or 0) >= 3:
            continue
        at = dt.datetime.fromisoformat(it["at"].replace("Z", "+00:00"))
        # posts timed before the owner's go never go out, so the first post is the one he saw on facebook.html;
        # a post more than 3 hours late is skipped, so an outage never floods the Page
        if (live_at and at < live_at) or now - at > dt.timedelta(hours=3):
            it.update({"done": True, "skipped": "before go-live" if live_at and at < live_at else "late"})
            continue
        try:
            fn = {"photo": post_photo, "carousel": post_carousel, "reel": post_reel}[it["kind"]]
            post_id, url = fn(tok, pid, it)
            it.update({"done": True, "post_id": post_id, "url": url, "posted_at": dt.datetime.now(dt.timezone.utc).isoformat()})
            sent += 1
            print(f"[facebook] posted {it['id']} -> {url}")
        except Exception as e:  # noqa: BLE001 - recorded and retried on the next run
            it["tries"] = (it.get("tries") or 0) + 1
            it["last_error"] = str(e)[:400]
            print(f"[facebook] {it['id']} failed: {e}")
        save(QUEUE, q)
    save(QUEUE, q)
    print(f"[facebook] posted {sent}")


def preview():
    q = plan()
    for it in [i for i in q["items"] if not i["done"]][:3]:
        print("\n---", it["id"], it["kind"], it.get("image") or it.get("video") or it.get("images", [""])[0])
        print(it["caption"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    {"plan": plan, "post": post, "preview": preview}[cmd]()
