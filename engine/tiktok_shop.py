"""HSW365 TikTok Shop organic content planner for iRUN (draft only).

Run from the iRUN repo:
    python engine/tiktok_shop.py --template > shop_metrics.csv
    # Fill with approved listings and actual Seller/Creator Center metrics.
    python engine/tiktok_shop.py --input shop_metrics.csv --date 2026-12-19

Uses no credentials, paid APIs or ad budget. Output is a JSON production brief,
NOT iRUN's live queue: the existing TikTok Content Posting API implementation
does not attach a Shop product. Review real footage and attach the exact
listing in Seller Center/TikTok before publishing. Never invent footage,
discounts, stock levels, testimonials, results, or affiliate earnings.
"""
import argparse
import csv
import datetime as dt
import json
import math
import sys
from zoneinfo import ZoneInfo

ACCOUNT = "hsw365.co"
FIELDS = ("product_id", "title", "listing_type", "approved", "available",
          "asset_reference", "views_7d", "product_clicks_7d", "orders_7d",
          "refunds_7d", "net_value_per_order_usd")
SLOTS = (
    ("09:00", "discovery_demo", "12-20 seconds"),
    ("13:00", "benefits_demo", "15-30 seconds"),
    ("19:00", "purchase_intent", "6-10 seconds"),
)


def integer(value, name):
    result = int(value or 0)
    if result < 0:
        raise ValueError(f"{name} cannot be negative")
    return result


def read_listings(stream):
    reader = csv.DictReader(stream)
    if not reader.fieldnames or set(FIELDS) - set(reader.fieldnames):
        raise ValueError("CSV is missing required columns; use --template")
    seen = set()
    rows = []
    for line, raw in enumerate(reader, start=2):
        if raw["approved"].strip().lower() != "yes" or raw["available"].strip().lower() != "yes":
            continue
        try:
            id_ = raw["product_id"].strip()
            name = raw["title"].strip()
            kind = raw["listing_type"].strip().lower()
            assets = raw["asset_reference"].strip()
            if not id_ or not name or not assets or kind not in ("own", "affiliate"):
                raise ValueError("approved listing requires ID, title, own/affiliate type, and real asset reference")
            if id_ in seen:
                raise ValueError("duplicate product ID")
            views, clicks, orders, refunds = (integer(raw[key], key) for key in FIELDS[6:10])
            if clicks > views or orders > clicks or refunds > orders:
                raise ValueError("inconsistent 7-day funnel counts")
            value = float(raw["net_value_per_order_usd"])
            if not math.isfinite(value):
                raise ValueError("net value must be a finite number")
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError(f"line {line}: {exc}") from exc
        seen.add(id_)
        # Exclude loss-making items, including zero-margin ones. Net value must
        # be a conservative seller contribution or creator commission estimate.
        if value <= 0:
            continue
        rows.append({"id": id_, "title": name, "type": kind, "assets": assets,
                     "views": views, "clicks": clicks, "orders": orders,
                     "refunds": refunds, "net_value": value})
    return rows


def stats(row):
    views, clicks = row["views"], row["clicks"]
    net = row["orders"] - row["refunds"]
    return {
        "ctr": round(clicks / views, 4) if views else None,
        "net_order_rate": round(net / clicks, 4) if clicks else None,
        "estimated_net_value_per_click_usd": round(net * row["net_value"] / clicks, 4) if clicks else None,
        "net_orders": net,
        "tested": clicks >= 100 and net >= 3,
    }


def plan(listings, day):
    if not listings:
        return {"account": ACCOUNT, "status": "needs_verified_listings", "ad_budget_usd": 0,
                "date": day.isoformat(), "briefs": [],
                "next_step": "Supply approved, available Shop listings with real product asset references and positive net value."}
    winners = sorted((r for r in listings if stats(r)["tested"]),
                     key=lambda r: (stats(r)["estimated_net_value_per_click_usd"], stats(r)["net_orders"]), reverse=True)
    tests = sorted((r for r in listings if not stats(r)["tested"]),
                   key=lambda r: (r["clicks"], r["id"]))
    ranked = winners + tests
    # Reserve the first slot for a less-tested product and the purchase-intent
    # slot for a proven one when available. Avoid inventing a winner.
    choices = [tests[0] if tests else ranked[day.toordinal() % len(ranked)],
               ranked[1] if len(ranked) > 1 else ranked[0],
               winners[0] if winners else ranked[0]]
    briefs = []
    for (clock, format_, duration), product in zip(SLOTS, choices):
        title = product["title"]
        if format_ == "discovery_demo":
            hook = f"Take a closer look at {title}."
            shots = ["Open on real product in use, clearly visible.",
                     "Show one real detail or use case from a new angle.",
                     "End on the actual product and its Shop listing."]
        elif format_ == "benefits_demo":
            hook = f"Here's what to check before buying {title}."
            shots = ["Show the exact item from the listing.",
                     "Demonstrate two verified features; natural voiceover or original captions.",
                     "Show size, contents, or fit only if verified; end with the product."]
        else:
            hook = f"Looking for {title}?"
            shots = ["Show a real moving close-up of the product.",
                     "Overlay only a verified feature or current offer, if one exists.",
                     "Show product name and an honest call to action."]
        disclosure = ("Affiliate promotion; may earn commission." if product["type"] == "affiliate"
                      else "HSW365 own-brand promotion.")
        briefs.append({"local_time": clock, "format": format_, "duration": duration,
                       "shop_product_id": product["id"], "product_title": title,
                       "asset_reference": product["assets"], "hook": hook,
                       "shot_list": shots, "caption_draft": f"{hook} Tap the tagged product for current details. {disclosure}",
                       "metrics_7d": stats(product), "status": "draft_requires_review",
                       "review": ["Confirm exact listing is active and in stock.",
                                  "Use original or rights-cleared real footage; no false demo.",
                                  "Confirm any claim and offer against current listing, no fabricated scarcity.",
                                  "Use commercial-use music and apply AI/commercial content disclosures when required.",
                                  "Attach matching Shop product tag in TikTok; verify it before posting."]})
    return {"account": ACCOUNT, "timezone": "America/New_York", "date": day.isoformat(),
            "ad_budget_usd": 0, "status": "draft_only", "briefs": briefs,
            "review_next_day": "Record views, product clicks, attributed orders and refunds. Review net order rate, contribution/commission and content quality. Scale distinct original videos only; stop on violations."}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--template", action="store_true", help="emit blank Seller/Creator Center data entry CSV")
    p.add_argument("--input", help="path to verified listing/metrics CSV")
    p.add_argument("--date", type=dt.date.fromisoformat, default=dt.datetime.now(ZoneInfo("America/New_York")).date())
    args = p.parse_args()
    if args.template:
        csv.writer(sys.stdout).writerow(FIELDS)
        return
    if not args.input:
        p.error("--input or --template required")
    try:
        with open(args.input, newline="", encoding="utf-8-sig") as f:
            output = plan(read_listings(f), args.date)
    except (OSError, ValueError) as exc:
        p.error(str(exc))
    print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
