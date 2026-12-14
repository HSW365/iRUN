"""Rank growth experiments from verified platform/CRM metrics; no publishing or messaging side effects.

Usage: python engine/growth.py metrics.csv
CSV columns: platform, angle, views, shares, saves, follows, qualified_leads, sales
Each row is one distinct post, measured over the same time window. Missing metrics are
unknown (not zero); only fully observed rows enter the comparison.
"""
import argparse
import csv
import json
from collections import defaultdict

FIELDS = ("views", "shares", "saves", "follows", "qualified_leads", "sales")


def rank(rows, min_views=1000, min_posts=3):
    groups = defaultdict(list)
    rejected = 0
    for row in rows:
        try:
            platform, angle = row["platform"].strip().lower(), row["angle"].strip()
            vals = [int(row[k]) for k in FIELDS]
            if not platform or not angle or vals[0] <= 0 or any(v < 0 for v in vals):
                raise ValueError("invalid metrics")
        except (KeyError, ValueError, TypeError, AttributeError):
            rejected += 1
            continue
        groups[(platform, angle)].append(vals)
    ranked = []
    for (platform, angle), posts in groups.items():
        views, shares, saves, follows, leads, sales = map(sum, zip(*posts))
        if len(posts) < min_posts or views < min_views:
            continue
        # Heuristic, not a revenue forecast. Compare within the same platform.
        score = 1000 * (shares + saves + 3*follows + 8*leads + 20*sales) / views
        ranked.append(dict(platform=platform, angle=angle, posts=len(posts), views=views,
                           follows=follows, qualified_leads=leads, sales=sales,
                           score=round(score, 3)))
    ranked.sort(key=lambda x: (x["platform"], -x["score"], x["angle"]))
    return {"ranked": ranked, "rejected_rows": rejected, "recommendation":
            "Test variations of the highest-scoring angle on each platform; retain an exploration budget. "
            "Do not infer missing metrics or claim guaranteed results."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv")
    p.add_argument("--min-views", type=int, default=1000)
    p.add_argument("--min-posts", type=int, default=3)
    a = p.parse_args()
    if a.min_views < 1 or a.min_posts < 1:
        p.error("minimums must be positive")
    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        print(json.dumps(rank(csv.DictReader(f), a.min_views, a.min_posts), indent=2))


if __name__ == "__main__":
    main()
