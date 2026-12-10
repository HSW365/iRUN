"""iRun Auto-Reply (ManyChat-style) for Instagram.
Every run: finds new comments on recent posts -> public thank-you reply + private DM (comment private reply),
and new inbound DMs -> thank-you DM. State in config/autoreply_state.json so nobody gets answered twice.
Note: Instagram's API exposes comments, DMs, mentions and story replies. It does NOT expose likes, follows,
shares or reposts to any app (ManyChat included), so those can't be answered automatically."""
import json, os, sys, requests
sys.path.insert(0, os.path.dirname(__file__))
import instagram

GRAPH = instagram.GRAPH
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config/autoreply.json")))
STATE_P = os.path.join(ROOT, "config/autoreply_state.json")
state = json.load(open(STATE_P)) if os.path.exists(STATE_P) else {"comments": [], "dm_users": [], "seeded": False}
done_c, done_u = set(state["comments"]), set(state["dm_users"])


def get(path, tok, **p):
    p["access_token"] = tok
    return requests.get(f"{GRAPH}/{path}", params=p, timeout=30).json()


def main():
    if not CFG.get("enabled"):
        return print("auto-reply off")
    acct = CFG.get("account", "hoodstar365")
    tok = instagram.access_token(acct)
    uid = str(instagram.user_id(tok, acct))
    me = get("me", tok, fields="username").get("username", "")
    seeding = not state.get("seeded")  # first run: mark old comments seen, don't spam history
    sent = 0
    media = get(f"{uid}/media", tok, fields="id", limit=CFG.get("lookback_posts", 25)).get("data", [])
    for m in media:
        for c in get(f"{m['id']}/comments", tok, fields="id,username,from,text", limit=50).get("data", []):
            if c["id"] in done_c or c.get("username") == me:
                continue
            done_c.add(c["id"])
            if seeding:
                continue
            r1 = requests.post(f"{GRAPH}/{c['id']}/replies", timeout=30,
                               data={"message": f"@{c.get('username','')} {CFG['public_reply']}", "access_token": tok}).json()
            r2 = requests.post(f"{GRAPH}/{uid}/messages", timeout=30, json={
                "recipient": {"comment_id": c["id"]}, "message": {"text": CFG["dm_reply"]}},
                params={"access_token": tok}).json()
            print("comment", c["id"], "reply:", r1.get("id") or r1, "dm:", r2.get("message_id") or r2)
            sent += 1
    convs = get(f"{uid}/conversations", tok, platform="instagram", fields="participants,messages.limit(1){from,message}").get("data", [])
    for cv in convs:
        msgs = cv.get("messages", {}).get("data", [])
        if not msgs:
            continue
        frm = msgs[0].get("from", {})
        sid = frm.get("id")
        if not sid or frm.get("username") == me or sid in done_u:
            continue
        done_u.add(sid)
        if seeding:
            continue
        txt = CFG["dm_keywords_reply"] if "invest" in (msgs[0].get("message") or "").lower() else CFG["dm_reply"]
        r = requests.post(f"{GRAPH}/{uid}/messages", timeout=30, json={"recipient": {"id": sid}, "message": {"text": txt}},
                          params={"access_token": tok}).json()
        print("dm", sid, r.get("message_id") or r)
        sent += 1
    state.update(comments=list(done_c)[-5000:], dm_users=list(done_u)[-5000:], seeded=True)
    json.dump(state, open(STATE_P, "w"))
    print(f"auto-reply: {sent} sent{' (seed run)' if seeding else ''}")


if __name__ == "__main__":
    main()
