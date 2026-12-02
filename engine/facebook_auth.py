"""One-time Facebook Page login for an iRun account. Run on your PC:
    set FB_APP_ID=...   set FB_APP_SECRET=...        (your Meta app: developers.facebook.com, add the Facebook Login product)
    (optional, to save the login straight into iRun)  set SUPABASE_URL=...  set SUPABASE_SERVICE_KEY=...
    python engine/facebook_auth.py --account hoodstar365 [--page "Page name"]
Add https://hsw365.github.io/iRUN/callback.html under Facebook Login > Valid OAuth Redirect URIs first.
Open the printed link, approve, copy the code shown on the callback page, paste it here.
The Page token made from a long-lived login does not expire. With the Supabase variables set it is saved for that
account; without them it is printed: for hoodstar365 put the two values in GitHub secrets
FACEBOOK_PAGE_ID and FACEBOOK_PAGE_TOKEN.
"""
import argparse
import os
import secrets
import sys
import urllib.parse

import requests

sys.path.insert(0, os.path.dirname(__file__))
import accounts  # noqa: E402
import db  # noqa: E402

GRAPH = "https://graph.facebook.com/v23.0"
SCOPES = "pages_show_list,pages_read_engagement,pages_manage_posts"

ap = argparse.ArgumentParser()
ap.add_argument("--account", default=accounts.LEAD, help="account id from config/accounts.json")
ap.add_argument("--page", help="Page name, if the login manages more than one Page")
a = ap.parse_args()
accounts.get(a.account)  # fail early on a typo

REDIRECT = os.environ.get("FB_REDIRECT_URI", "https://hsw365.github.io/iRUN/callback.html")
app_id, app_secret = os.environ["FB_APP_ID"], os.environ["FB_APP_SECRET"]
url = "https://www.facebook.com/v23.0/dialog/oauth?" + urllib.parse.urlencode({
    "client_id": app_id, "redirect_uri": REDIRECT, "scope": SCOPES, "response_type": "code",
    "state": secrets.token_urlsafe(12)})
print(f"\nLog in as the owner of the Facebook Page for @{a.account} and approve:\n\n" + url + "\n")
code = urllib.parse.unquote(input("Paste the code: ").strip())


def get(path, **params):
    r = requests.get(f"{GRAPH}/{path}", params=params, timeout=30).json()
    if "error" in r:
        raise SystemExit(f"Failed: {r['error'].get('message')}")
    return r


short = get("oauth/access_token", client_id=app_id, client_secret=app_secret, redirect_uri=REDIRECT, code=code)
long_ = get("oauth/access_token", grant_type="fb_exchange_token", client_id=app_id, client_secret=app_secret,
            fb_exchange_token=short["access_token"])
pages = get("me/accounts", access_token=long_["access_token"], fields="id,name,access_token", limit=100)["data"]
if not pages:
    raise SystemExit("This login manages no Facebook Pages. Make sure you are an admin of the Page and approved it.")
if a.page:
    pages = [p for p in pages if p["name"].lower() == a.page.lower()]
    if not pages:
        raise SystemExit("No Page with that name on this login.")
if len(pages) > 1:
    raise SystemExit("More than one Page on this login, rerun with --page: " + ", ".join(p["name"] for p in pages))
pg = pages[0]
print("Page =", pg["name"], " id =", pg["id"])
if db.enabled():
    db.set_token(accounts.token_name("facebook", a.account), pg["access_token"], pg["id"])
    print(f"\nSaved. iRun can now post to Facebook for @{a.account}.")
else:
    print("\nFACEBOOK_PAGE_ID =", pg["id"])
    print("FACEBOOK_PAGE_TOKEN =", pg["access_token"])
