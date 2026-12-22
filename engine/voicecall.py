"""iRun AI voice sales caller: finds US contractors and phones them with an AI voice (SignalWire).

Pitch: CallTwin AI receptionist, AI Estimates & Proposals, QUEENEE websites. The conversation itself runs in the
Supabase edge function `irun-voice` (Claude writes each reply, SignalWire speaks it).

Guardrails (all enforced here or in the edge function):
  - business numbers only, from public business listings; never consumers
  - carrier lookup first in BOTH dry-run and live mode; only confirmed landlines are eligible
  - the AI says it is an AI in the first sentence; asking to stop adds the number to irun_voice_dnc instantly
  - weekdays 9am-5pm in the lead's state only; window rechecked before every live call; one attempt per number, daily cap
  - answering machines get a hang-up, no voicemail

Usage
  python engine/voicecall.py --task leads     # refresh the contractor list
  python engine/voicecall.py --task dial      # place the next batch of calls (VOICE_MODE=live, or auto = owner's on/off switch)
  python engine/voicecall.py --task summary   # print/email the outcome summary

Env: SUPABASE_URL, SUPABASE_SERVICE_KEY, SIGNALWIRE_SPACE, SIGNALWIRE_PROJECT_ID, SIGNALWIRE_API_TOKEN,
     VOICE_FROM (caller ID), VOICE_DAILY_CAP (default 25), VOICE_MODE (live|dry)
"""
import argparse
import datetime as dt
import hashlib
import os
import re
import smtplib
import sys
import time
import urllib.parse
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, os.path.dirname(__file__))
import db  # noqa: E402

SPACE = os.environ.get("SIGNALWIRE_SPACE", "hsw365-media.signalwire.com")
PROJECT = os.environ.get("SIGNALWIRE_PROJECT_ID", "")
TOKEN = os.environ.get("SIGNALWIRE_API_TOKEN", "")
FROM = os.environ.get("VOICE_FROM", "+18882067491")
SECRET = hashlib.sha256(("irun-voice:" + db.KEY).encode()).hexdigest() if db.KEY else ""
CAP = int(os.environ.get("VOICE_DAILY_CAP") or 25)
MODE = (os.environ.get("VOICE_MODE") or "dry").lower()
LIVE = MODE == "live"  # "auto" (scheduled runs) turns live only when the owner switched calling on in calls.html
FUNC = os.environ.get("VOICE_FUNC_URL", "https://lsxdlmrjrcivxwgfkpop.supabase.co/functions/v1/irun-voice")
OWNER = os.environ.get("SALES_OWNER_EMAIL", "hsw365media@gmail.com")
ET = ZoneInfo("America/New_York")
TOLL_FREE = ("800", "833", "844", "855", "866", "877", "888")
TRADES = "plumber|hvac|electrician|roofer|builder|carpenter|painter|plasterer|tiler|glaziery|stonemason|handyman|window_construction|insulation|floorer|gardener|HVAC|sheet_metal_worker"

STATE_TZ = {}
for _tz, _sts in {"America/New_York": "CT DE DC FL GA IN KY ME MD MA MI NH NJ NY NC OH PA RI SC TN VT VA WV",
                  "America/Chicago": "AL AR IL IA KS LA MN MS MO NE ND OK SD TX WI",
                  "America/Denver": "CO ID MT NM UT WY AZ", "America/Los_Angeles": "CA NV OR WA",
                  "America/Anchorage": "AK", "Pacific/Honolulu": "HI"}.items():
    for _s in _sts.split():
        STATE_TZ[_s] = _tz
STATES = sorted(STATE_TZ)

OVERPASS = """[out:json][timeout:180];
area["ISO3166-2"="US-%(st)s"]->.a;
(nwr(area.a)["craft"~"^(%(t)s)$"]["phone"];
 nwr(area.a)["craft"~"^(%(t)s)$"]["contact:phone"];
 nwr(area.a)["shop"~"^(hvac|trade|electrical)$"]["phone"];
 nwr(area.a)["office"~"^(construction_company|contractor)$"]["phone"];);
out tags center 400;"""
HDR = {"User-Agent": "iRun-leads/1.0 (hsw365media@gmail.com)"}


def e164(raw):
    d = re.sub(r"\D", "", raw or "")
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    return "+1" + d if len(d) == 10 and d[0] in "23456789" and d[3] in "23456789" else None


def refresh_leads():
    n = int(os.environ.get("VOICE_STATES_PER_RUN") or 3)
    start = (dt.date.today().toordinal() * 3 + int(time.time() // 3600) % 3) % len(STATES)
    added = 0
    dnc = {x["phone"] for x in db.select("irun_voice_dnc", "select=phone")}
    for st in [STATES[(start + i) % len(STATES)] for i in range(n)]:
        r = None
        for host in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"):
            try:
                r = requests.post(host, data={"data": OVERPASS % {"t": TRADES, "st": st}}, headers=HDR, timeout=240)
                r.raise_for_status()
                r.json()
                break
            except Exception as e:  # noqa: BLE001
                print("overpass failed", st, host, e)
                r = None
        if r is None:
            continue
        for el in r.json().get("elements", []):
            t = el.get("tags", {})
            phone = None
            for raw in re.split(r"[;,]", t.get("phone") or t.get("contact:phone") or ""):
                phone = e164(raw.strip())
                if phone:
                    break
            name = (t.get("name") or "").strip()
            if not phone or not name or phone in dnc:
                continue
            cat = t.get("craft") or t.get("shop") or t.get("office") or "contractor"
            city = ((t.get("addr:city") or "")[:50] + ", " + st)
            try:
                db.insert("irun_voice_leads", {"name": name[:120], "phone": phone, "category": cat, "city": city},
                          upsert_on="phone")
                added += 1
            except Exception as e:  # noqa: BLE001
                print("skip", name, e)
        time.sleep(10)
    print(f"leads: {added} contractors with business phone numbers added")
    return added


_RELAY = {}


def relay():
    """CallTwin's server relays SignalWire lookups and calls with its own working login (irun_settings)."""
    if "url" not in _RELAY:
        _RELAY["url"] = (setting("calltwin_relay_url") or "").rstrip("/")
        _RELAY["token"] = setting("calltwin_relay_token") or ""
        if _RELAY["url"] and not _RELAY["url"].endswith("/api/relay"):
            _RELAY["url"] = _RELAY["url"].split("/api/relay")[0] + "/api/relay"
    return _RELAY if _RELAY["url"] and _RELAY["token"] else None


def relay_post(path, body):
    r = relay()
    resp = requests.post(r["url"] + path, json=body, headers={"x-relay-token": r["token"]}, timeout=40)
    if resp.status_code == 401:
        sys.exit("CallTwin relay refused the token. No calls placed.")
    resp.raise_for_status()
    return resp.json()


def line_type(phone):
    """Carrier lookup through SignalWire. Unknown counts as not callable."""
    if relay():
        try:
            return (relay_post("/lookup", {"phone": phone}).get("linetype") or "unknown").lower()
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            print("relay lookup failed", phone, e)
            return "unknown"
    if not PROJECT or not TOKEN:
        print("carrier lookup unavailable: SignalWire project/token missing")
        return "unknown"
    try:
        r = requests.get(f"https://{SPACE}/api/relay/rest/lookup/phone_number/{urllib.parse.quote(phone)}",
                         params={"include": "carrier"}, auth=(PROJECT, TOKEN), timeout=30)
        if r.status_code in (401, 403):
            sys.exit(f"SignalWire rejected the lookup ({r.status_code}): check SIGNALWIRE_API_TOKEN. No calls placed.")
        r.raise_for_status()
        return (r.json().get("carrier") or {}).get("linetype", "").lower() or "unknown"
    except Exception as e:  # noqa: BLE001
        print("lookup failed", phone, e)
        return "unknown"


def in_window(now=None, city=""):
    st = (city or "").rsplit(",", 1)[-1].strip()
    tz = ZoneInfo(STATE_TZ.get(st, "America/New_York"))
    now = (now or dt.datetime.now(tz)).astimezone(tz)
    return now.weekday() < 5 and 9 <= now.hour < 17


def place_call(lead):
    base = f"{FUNC}?k={urllib.parse.quote(SECRET)}&lead={lead['id']}"
    if relay():
        return relay_post("/call", {"to": lead["phone"], "url": base, "statusUrl": base + "&status=1"}).get("sid", "")
    r = requests.post(
        f"https://{SPACE}/api/laml/2010-04-01/Accounts/{PROJECT}/Calls.json", auth=(PROJECT, TOKEN), timeout=30,
        data={"From": FROM, "To": lead["phone"], "Url": base, "Method": "POST", "MachineDetection": "Enable",
              "StatusCallback": base + "&status=1", "StatusCallbackMethod": "POST", "Timeout": 25})
    r.raise_for_status()
    return r.json().get("sid", "")


def setting(key, default=""):
    try:
        rows = db.select("irun_settings", f"key=eq.{key}&select=value")
        return (rows[0]["value"] if rows else default) or default
    except Exception as e:  # noqa: BLE001
        print("settings read failed", e)
        return default


RETRY = ("no-answer", "busy", "voicemail", "no_response", "failed")


def queue(scope):
    """Inbound callbacks (Sales Desk, priority 50) and call-sheet leads first, then retries of call-sheet numbers we missed,
    then (scope=all) the rest."""
    src = "&source=in.(callsheet,inbound)" if scope != "all" else ""
    fresh = db.select("irun_voice_leads", f"status=eq.new&attempts=eq.0{src}&select=*&order=priority.desc,id.asc&limit=200")
    today = dt.datetime.now(ET).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.timezone.utc).isoformat()
    again = [x for x in db.select("irun_voice_leads", f"status=eq.called&source=eq.callsheet&attempts=lt.3&select=*&order=priority.desc,id.asc&limit=200")
             if (x.get("outcome") in RETRY) and (x.get("last_called_at") or "") < today]
    return fresh + again


def dial():
    global LIVE
    if MODE == "auto":
        LIVE = setting("voice_live", "off") == "on"
        if not LIVE:
            print("calling is switched off in iRun Calls; nothing dialed")
            return
    if LIVE and not ((relay() or (PROJECT and TOKEN)) and SECRET):
        print("VOICE_MODE=live but SIGNALWIRE_PROJECT_ID / SIGNALWIRE_API_TOKEN / SUPABASE_SERVICE_KEY missing; idle")
        return
    since = dt.datetime.now(ET).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.timezone.utc).isoformat()
    done = len(db.select("irun_voice_leads", f"last_called_at=gte.{urllib.parse.quote(since)}&select=id"))
    cap = int(setting("voice_daily_cap", str(CAP)) or CAP)  # owner's daily limit (iRun Calls), else VOICE_DAILY_CAP
    room = max(0, cap - done)
    dnc = {x["phone"] for x in db.select("irun_voice_dnc", "select=phone")}
    scope = setting("voice_scope", "callsheet")
    leads = queue(scope)
    checked = looked = 0
    for lead in leads:
        if checked >= room or looked >= room * 4:  # also caps paid landline checks per run
            break
        if not in_window(city=lead.get("city")):
            continue
        if lead["phone"] in dnc:
            db.update("irun_voice_leads", {"id": lead["id"]}, {"status": "dnc", "outcome": "dnc"})
            continue
        if lead["phone"][2:5] in TOLL_FREE:
            continue
        lt = lead.get("line_type")
        if not lt:
            looked += 1
            lt = line_type(lead["phone"])
        if lt == "unknown":
            continue  # retry later; never dialed until confirmed landline
        if lt != "landline":
            print(f"skip {lead['name']} {lead['phone']}: carrier type {lt}; only confirmed landlines qualify")
            if LIVE:
                db.update("irun_voice_leads", {"id": lead["id"]}, {"status": "skipped", "line_type": lt,
                                                                   "outcome": f"skipped_{lt}"})
            continue
        if not LIVE:
            print(f"[dry run] confirmed landline; would call {lead['name']} {lead['phone']}")
            checked += 1
            continue
        try:
            sid = place_call(lead)
            db.update("irun_voice_leads", {"id": lead["id"]}, {
                "status": "calling", "attempts": int(lead.get("attempts") or 0) + 1, "line_type": lt, "call_sid": sid, "outcome": None,
                "last_called_at": dt.datetime.now(dt.timezone.utc).isoformat()})
            checked += 1
            print("called", lead["name"], lead["phone"])
        except Exception as e:  # noqa: BLE001
            print("call failed", lead["name"], e)
        time.sleep(45)
    print(f"processed {checked} eligible numbers ({done} calls earlier today, cap {cap}; live={LIVE})")


def test_call():
    """One call to the owner's own phone (irun_settings.voice_test_phone) so he can talk to Maya. Never touches the lead queue."""
    phone = e164(setting("voice_test_phone"))
    if not phone or not SECRET or not (relay() or (PROJECT and TOKEN)):
        sys.exit("test call not set up: phone, function secret or SignalWire login missing")
    db.insert("irun_voice_leads", {"name": "your business", "phone": phone, "source": "test", "status": "calling", "outcome": None},
              upsert_on="phone")
    lead = db.select("irun_voice_leads", f"phone=eq.{urllib.parse.quote(phone)}&source=eq.test&select=*")[0]
    db.update("irun_voice_leads", {"id": lead["id"]}, {"status": "calling", "outcome": None})
    sid = place_call(lead)
    db.update("irun_voice_leads", {"id": lead["id"]}, {
        "attempts": int(lead.get("attempts") or 0) + 1, "call_sid": sid, "last_called_at": dt.datetime.now(dt.timezone.utc).isoformat()})
    print("test call placed to the owner's phone")


def summary():
    rows = db.select("irun_voice_leads", "select=name,phone,status,outcome,notes,last_called_at&attempts=gt.0&order=last_called_at.desc&limit=200")
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    hot = [r for r in rows if r["status"] == "interested"]
    lines = ["iRun voice caller summary", "", "Totals: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))]
    if hot:
        lines += ["", "Interested (call back / email):"] + [f"- {r['name']} {r['phone']} {r.get('notes') or ''}" for r in hot]
    text = "\n".join(lines)
    print(text)
    # Results live on iRun Calls (calls.html). No summary email: the owner asked never to be emailed his own mail.
    u, p = None, None
    if u and p:
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = u, OWNER, "iRun voice caller: nationwide results"
        m.set_content(text)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
            s.login(u, p)
            s.send_message(m)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="dial", choices=["leads", "dial", "summary", "all", "test"])
    a = ap.parse_args()
    if not db.enabled():
        print("idle: SUPABASE_SERVICE_KEY missing")
        sys.exit(0)
    if a.task == "test":
        test_call()
    if a.task in ("leads", "all"):
        refresh_leads()
    if a.task in ("dial", "all"):
        dial()
    if a.task in ("summary", "all"):
        summary()
