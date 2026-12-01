"""On-page SEO audit of iRun's sites using Claude SEO (MIT, AgriciDaniel/claude-seo). No API key needed.

  python engine/seo_audit.py https://hsw365.net https://hsw365.github.io/iRUN/
"""
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "work", "solo-stack", "claude-seo")
OUT = os.path.join(ROOT, "content", "seo")


def slug(url):
    base = re.sub(r"[^a-z0-9]+", "-", url.lower().split("://", 1)[-1]).strip("-")[:60]
    return f"{base}-{hashlib.sha1(url.encode()).hexdigest()[:6]}"


def audit(url, saved=None):
    source = ["--file", os.path.abspath(saved), "--base-url", url] if saved else ["--url", url]
    p = subprocess.run([sys.executable, os.path.join(TOOL, "scripts", "page_checks.py"), *source, "--json"],
                       capture_output=True, text=True, timeout=180)
    try:
        report = json.loads(p.stdout)
    except ValueError:
        report = {"error": (p.stderr or p.stdout or "no output").strip()[-600:]}
    failed = p.returncode != 0 or bool(report.get("error"))
    return {"url": url, "date": datetime.date.today().isoformat(), "ok": not failed, "report": report}


def main(args):
    # "url" audits the live page; "url=file.html" audits a saved copy of it.
    saved = {u: f for u, _, f in (a.partition("=") for a in args) if f and os.path.isfile(f)}
    urls = [a.partition("=")[0] if a.partition("=")[0] in saved else a for a in args]
    urls = [u for u in urls if re.match(r"https?://", u)]
    if not urls:
        sys.exit("give at least one http(s) URL")
    os.makedirs(OUT, exist_ok=True)
    index_path = os.path.join(OUT, "index.json")
    index = json.load(open(index_path)) if os.path.exists(index_path) else []
    bad = 0
    for url in urls:
        r = audit(url, saved.get(url))
        name = slug(url) + ".json"
        with open(os.path.join(OUT, name), "w") as f:
            json.dump(r, f, indent=1)
        index = [{"url": url, "date": r["date"], "ok": r["ok"], "file": name}] + [i for i in index if i["url"] != url]
        bad += not r["ok"]
        print(("ok     " if r["ok"] else "FAILED ") + url)
    with open(index_path, "w") as f:
        json.dump(index, f, indent=1)
    if bad == len(urls):
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
