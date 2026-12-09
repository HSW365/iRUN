"""Owner-only HSW365 revenue coordination, using the existing iRun catalog.

Produces a draft task board; never sends, publishes, spends, or changes prices.
The board is persisted to the existing activity feed by the nightly operator.
"""
import datetime as dt
import json
from pathlib import Path
from urllib.parse import urlsplit

CATALOG = Path(__file__).resolve().parents[1] / "config" / "products.json"
FOCUS = ("website-elite", "queenee", "calltwin", "operator", "shopteam", "affiliate")
ALLOWED_HOSTS = {"hsw365.net", "www.hsw365.net"}


def is_owner_company(company):
    source = str(company.get("source_url") or "").strip()
    try:
        host = urlsplit(source if "://" in source else "https://" + source).hostname
    except ValueError:
        return False
    return company.get("plan") == "comp" and company.get("status") == "active" and host in ALLOWED_HOSTS


def load_catalog():
    with CATALOG.open(encoding="utf-8") as f:
        return json.load(f)["products"]


def build_plan(products, day=None):
    by_id = {p["id"]: p for p in products}
    offers = []
    for key in FOCUS:
        if key not in by_id:
            continue
        p = by_id[key]
        offers.append({k: p.get(k) for k in ("id", "name", "link", "audience", "pitch")})
    ids = [p["id"] for p in offers]
    def task(agent, action, keys):
        return {"agent": agent, "action": action,
                "offers": [k for k in keys if k in ids], "status": "draft",
                "requires_owner_approval": True}
    return {
        "date": day or dt.date.today().isoformat(),
        "status": "draft",
        "objective": "Grow verified HSW365 sales and retained subscriptions",
        "store": "https://hsw365.net",
        "offers": offers,
        "tasks": [
            task("Sales", "Prepare personalized proposals and demos for qualified inbound business leads; hand off custom quotes.", FOCUS[:3]),
            task("Marketing", "Draft three distinct organic campaign concepts with product-specific calls to action.", FOCUS[2:5]),
            task("Content", "Prepare video briefs for the existing iRun engine; do not put them in the live queue before approval.", FOCUS[:5]),
            task("Commerce", "Verify checkout links, current price, billing terms and mobile funnel before launch.", FOCUS[:5]),
            task("CRM", "Draft permitted follow-ups for existing prospects; respect opt-outs and suppression.", FOCUS[:5]),
            task("Growth", "Prepare an affiliate campaign using the current program terms, without income guarantees.", ("affiliate",)),
            task("Finance", "Reconcile paid orders, refunds and recurring renewals from authorized payment data; mark missing metrics unknown.", FOCUS[:5]),
            task("Technology", "Check publishing, email and checkout integrations; report missing permissions, do not bypass them.", FOCUS[:5]),
        ],
        "guardrails": ["No unverified claims, invented pricing or guaranteed earnings.",
                       "No posting, sending, ad spend or price changes from this planner.",
                       "Use approved connectors and existing suppression rules.",
                       "Track paid revenue separately from leads and booked contract value."],
        "metrics": {"paid_revenue": None, "refunds": None, "active_paid_subscriptions": None,
                    "qualified_leads": None, "conversion_rate": None},
    }


def coordinate(company):
    if not is_owner_company(company):
        return None
    import db
    plan = build_plan(load_catalog(), dt.datetime.now(dt.timezone.utc).date().isoformat())
    db.insert("irun_activity", {
        "company_id": company["id"], "agent": "empire",
        "action": "HSW365 growth: draft cross-agent campaign board; owner approval required",
        "detail": plan,
    })
    return plan


if __name__ == "__main__":
    # Offline preview: catalog only, no external actions or credentials.
    print(json.dumps(build_plan(load_catalog()), indent=2))
