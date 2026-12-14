"""iRUN -> MANGO: operator-selected business leads and optional local AI drafts.

No automated calls, message delivery, paid AI API, or background jobs.
Run from a trusted machine. Never commit credentials or customer CSVs.
"""
import argparse
import csv
import ipaddress
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

PHONE = re.compile(r"^\+[1-9][0-9]{7,14}$")

def loopback_url(value):
    u = urllib.parse.urlsplit(value)
    if u.scheme != "http" or u.username or u.password or u.query or u.fragment:
        raise ValueError("Use a trusted local HTTP endpoint")
    try:
        if not ipaddress.ip_address(u.hostname or "").is_loopback:
            raise ValueError("Only literal loopback IP endpoints are supported")
    except ValueError:
        raise ValueError("Use a literal loopback endpoint such as http://127.0.0.1:8080")
    return value.rstrip("/")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

def post(base, path, data, key=None, timeout=30):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(loopback_url(base) + path, data=json.dumps(data).encode(), headers=headers, method="POST")
    with OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read(1048576))

def selected_rows(source):
    with open(source, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("reviewed", "").strip().lower() != "yes":
                continue
            if row.get("do_not_contact", "").strip().lower() != "no":
                continue
            company = row.get("company", "").strip()[:160]
            phone = row.get("phone", "").strip()
            if company and PHONE.fullmatch(phone):
                yield {"company": company, "phone": phone, "contact": row.get("contact", "").strip()[:160]}

def draft(trade, use_model=False):
    fallback = ("Hi, this is HSW365 Media. Is now a good time for a brief business conversation? "
                "We build websites and business workflows for contractors, including call handling "
                "and estimating tools. Would you be open to a short demonstration? "
                "If not, no problem. We will honor any request not to contact you.")
    if not use_model:
        return fallback
    model = os.environ.get("IRUN_LOCAL_MODEL", "").strip()
    if not model:
        return fallback
    try:
        result = post(os.getenv("IRUN_LOCAL_AI_URL", "http://127.0.0.1:11434"), "/api/chat", {
            "model": model, "stream": False, "messages": [
                {"role": "system", "content": "Draft a short, truthful, human-reviewed B2B call introduction. Ask permission to continue. No fake claims, invented prices, urgency, guarantees or impersonation. Never suggest unsolicited automated calls."},
                {"role": "user", "content": "Adapt this introduction for the following trade: " + trade[:80] + "\n" + fallback}
            ]}, timeout=45)
        return result.get("message", {}).get("content", "").strip()[:2000] or fallback
    except (OSError, ValueError, TypeError, AttributeError):
        return fallback

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    load = sub.add_parser("import-leads")
    load.add_argument("csv")
    load.add_argument("--apply", action="store_true", help="Write reviewed leads to local MANGO. Default dry run.")
    text = sub.add_parser("draft")
    text.add_argument("--trade", default="contractor")
    text.add_argument("--local-ai", action="store_true")
    args = parser.parse_args()
    if args.command == "draft":
        print(draft(args.trade, args.local_ai))
        return
    rows = list(selected_rows(args.csv))
    if not args.apply:
        print(f"Dry run: {len(rows)} reviewed leads eligible for import. No writes.")
        return
    key = os.getenv("MANGO_API_KEY", "")
    if len(key) < 32:
        parser.error("Set MANGO_API_KEY before importing")
    base = os.getenv("MANGO_URL", "http://127.0.0.1:8080")
    added = duplicate = failed = 0
    for row in rows:
        try:
            post(base, "/api/leads", row, key)
            added += 1
        except urllib.error.HTTPError as e:
            if e.code == 409: duplicate += 1
            else: failed += 1
        except (OSError, ValueError): failed += 1
    print(f"Added {added}, duplicate {duplicate}, failed {failed}. No calls or messages sent.")
    if failed:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
