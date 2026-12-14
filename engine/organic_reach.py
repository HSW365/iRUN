"""Read actual Instagram reach for recent owner posts; never publish or boost.
Run: python engine/organic_reach.py (requires existing Supabase and Instagram insights access).
"""
import datetime as dt
import json
import urllib.parse

import accounts
import db
import instagram
import requests

TARGET = 1_000_000


def summarize(reach):
    if isinstance(reach, bool) or not isinstance(reach, int) or reach < 0:
        return {"reach": None, "reach_target": TARGET, "target_met": None, "progress_pct": None}
    return {"reach": reach, "reach_target": TARGET, "target_met": reach >= TARGET,
            "progress_pct": round(reach * 100 / TARGET, 2)}


def read_reach(media_id, token):
    response = requests.get(
        f"{instagram.GRAPH}/{urllib.parse.quote(str(media_id), safe='')}/insights",
        params={"metric": "reach", "access_token": token}, timeout=30)
    if not response.ok:
        return None
    for metric in response.json().get("data", []):
        if metric.get("name") == "reach":
            values = metric.get("values") or []
            if values:
                return values[0].get("value")
            return (metric.get("total_value") or {}).get("value")
    return None


def main():
    if not db.enabled():
        raise SystemExit("Supabase is not configured")
    with open(accounts.ROOT + "/config/accounts.json") as f:
        owners = [a["id"] for a in json.load(f)["accounts"] if a.get("type") == "owner"]
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30)).isoformat()
    for account in owners:
        rows = db.select("irun_posts", "account=eq." + urllib.parse.quote(account, safe="")
                         + "&platform=eq.instagram&status=eq.posted&created_at=gte."
                         + urllib.parse.quote(cutoff, safe="")
                         + "&select=id,external_id,result,metrics&order=created_at.desc&limit=100")
        rows = [r for r in rows if r.get("external_id") and
                (r.get("result") or {}).get("growth_target", {}).get("distribution") == "organic"]
        if not rows:
            continue
        try:
            token = instagram.access_token(account)
        except Exception:
            print(f"{account}: insights unavailable (check login)")
            continue
        for row in rows:
            try:
                stats = summarize(read_reach(row["external_id"], token))
                if stats["reach"] is None:
                    print(f"{account}/{row['id']}: reach unavailable")
                    continue
                metrics = dict(row.get("metrics") or {})
                metrics.update(stats, reach_checked_at=dt.datetime.now(dt.timezone.utc).isoformat())
                db.update("irun_posts", {"id": row["id"]}, {"metrics": metrics})
                print(json.dumps({"account": account, "post": row["id"], **stats}))
            except Exception:
                print(f"{account}/{row['id']}: could not refresh insights")


if __name__ == "__main__":
    main()
