"""iRun Hive: one mission, a swarm of AI agents working it at the same time.

How it works (the queen/worker swarm idea, built on iRun Brain so it stays free):
  queen     the Queen agent turns one mission into squads, each with its own squad queen and worker agents
            (up to 64 agents), and gives every task a complexity from 1 to 5
  route     simple tasks (1-2) go to one fast free model; mid tasks (3) to the best single model for the job;
            heavy tasks (4-5) go to a team of top models plus a judge (iRun Brain team mode). That's where the
            savings come from: most tasks never need the expensive path
  work      worker agents run in parallel; each squad queen reviews her workers' results and merges them
  learn     the Queen scores every heavy result; what scored well is kept in content/hive/memory.json as a
            "lesson" per role, and the next mission's agents in that role start from those lessons, so the hive
            gets better over time
  report    content/hive/runs/<id>.json + .md: the plan, every agent's work, the merged deliverable and the
            calls saved versus sending every task to the team

The Hive only thinks and writes. It never sends, posts, pays or emails anything.

  python engine/hive.py "Get 20 paying subscribers for Estimates365 this month" [--agents 40] [--workers 6]
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import brain  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HOME = os.path.join(ROOT, "content", "hive")
MEMORY = os.path.join(HOME, "memory.json")
MAX_AGENTS = 64
BRAND = ("You work for HSW365 Media (founder Elvin Torres Sr., Hoodstar365): apps, AI tools, streetwear, books, music"
         " and speaking. Store: hsw365.net. Brand line: Turn Negative Into Positive. Be concrete and practical.")
JOBS = ("write", "sales", "script", "caption", "code", "plan", "chat")


def log(*a):
    print("[hive]", *a, flush=True)


def load_memory():
    try:
        return json.load(open(MEMORY))
    except (OSError, ValueError):
        return {"lessons": {}, "missions": 0, "calls": {"solo": 0, "best": 0, "team": 0}}


def save_memory(mem):
    os.makedirs(HOME, exist_ok=True)
    json.dump(mem, open(MEMORY, "w"), indent=1)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "mission"


# ---------------------------------------------------------------- queen
def plan(mission, agents, mem):
    roles = ", ".join(sorted(mem["lessons"])[:30]) or "none yet"
    sys_p = (BRAND + " You are the Queen agent of the iRun Hive. Split the mission into 2-6 squads that can work at"
             " the same time. Each squad has a squad queen and worker agents. Give each worker ONE concrete task"
             " that produces a finished piece of work (copy, a list, a plan, a script, code, research notes), a role"
             " name (2-3 words, reuse an existing role when it fits), a job type from: write, sales, script, caption,"
             " code, plan, chat, and a complexity 1-5 (1 = quick and simple, 5 = hard, high stakes). Nobody sends,"
             " posts, pays or emails anything: workers only prepare work for the owner. Return JSON: {\"squads\":"
             " [{\"name\": str, \"queen\": str, \"goal\": str, \"workers\": [{\"role\": str, \"task\": str, \"job\":"
             " str, \"complexity\": int}]}]}")
    data = brain.ask_json(sys_p, f"Mission: {mission}\nUse at most {agents} worker agents in total.\n"
                                 f"Roles the hive already has lessons for: {roles}", job="plan", team=True)
    squads, n = [], 0
    for s in data.get("squads", [])[:6]:
        ws = []
        for w in s.get("workers", []):
            if n >= agents:
                break
            job = w.get("job") if w.get("job") in JOBS else "write"
            c = max(1, min(5, int(w.get("complexity") or 3)))
            ws.append({"role": str(w.get("role") or "worker")[:40], "task": str(w.get("task") or "")[:600],
                       "job": job, "complexity": c})
            n += 1
        if ws:
            squads.append({"name": str(s.get("name") or "Squad")[:60], "queen": str(s.get("queen") or "Squad queen")[:60],
                           "goal": str(s.get("goal") or "")[:400], "workers": ws})
    if not squads:
        raise RuntimeError("The Queen couldn't plan this mission. Try saying it another way.")
    return squads


# ---------------------------------------------------------------- route + work
def lane(c):
    return "solo" if c <= 2 else "best" if c == 3 else "team"


def work(mission, squad, w, mem):
    lessons = mem["lessons"].get(w["role"].lower(), [])[-3:]
    les = ("\nLessons from earlier missions for this role (use what fits):\n- " + "\n- ".join(lessons)) if lessons else ""
    sys_p = (BRAND + f" You are a worker agent in the iRun Hive. Role: {w['role']}. Squad: {squad['name']}"
             f" (goal: {squad['goal']}). Deliver the finished work itself, ready to use, not advice about it."
             " Never claim you sent, posted or contacted anything." + les)
    route = lane(w["complexity"])
    try:
        if route == "team":
            out = brain.think(sys_p, f"Mission: {mission}\nYour task: {w['task']}", max_tokens=2500, job=w["job"], team=True)
        else:
            out = brain.think(sys_p, f"Mission: {mission}\nYour task: {w['task']}",
                              max_tokens=900 if route == "solo" else 1800, job=w["job"], team=False)
        return {**w, "route": route, "model": out.get("model"), "text": out.get("text", "").strip()}
    except Exception as e:  # noqa: BLE001
        return {**w, "route": route, "error": str(e)[:300], "text": ""}


def review(mission, squad, results):
    """The squad queen merges her workers' results into one deliverable."""
    body = "\n\n".join(f"### {r['role']}: {r['task']}\n{r['text'][:2500]}" for r in results if r.get("text"))
    if not body:
        return ""
    return brain.ask_text(BRAND + f" You are {squad['queen']}, the squad queen. Merge your workers' results into one"
                                  " clean deliverable for the owner: keep the best, cut repeats, fix mistakes, keep it"
                                  " ready to use. Start with a two-line summary.",
                          f"Mission: {mission}\nSquad goal: {squad['goal']}\n\nWorker results:\n{body}",
                          max_tokens=3000, job="plan", team=False)


def learn(mission, results, mem):
    """The Queen scores the heavy work; strong results become lessons for that role."""
    heavy = [r for r in results if r.get("text") and r["route"] in ("team", "best")][:12]
    if not heavy:
        return []
    items = "\n\n".join(f"[{k}] role={r['role']} task={r['task'][:200]}\n{r['text'][:1200]}" for k, r in enumerate(heavy))
    try:
        data = brain.ask_json(BRAND + " You are the Queen agent reviewing your hive's work. Score each item 1-10 for"
                                      " how usable it is as-is. For items scoring 8+, write one short reusable lesson"
                                      " (what made it good, as an instruction for next time, no specifics like names"
                                      " or prices). Return JSON: {\"scores\": [{\"i\": int, \"score\": int,"
                                      " \"lesson\": str}]}", f"Mission: {mission}\n\n{items}", job="plan", team=False)
    except Exception as e:  # noqa: BLE001
        log("review skipped:", str(e)[:120])
        return []
    got = []
    for s in data.get("scores", []):
        i = int(s.get("i", -1))
        if 0 <= i < len(heavy):
            heavy[i]["score"] = int(s.get("score") or 0)
            les = str(s.get("lesson") or "").strip()[:240]
            if heavy[i]["score"] >= 8 and les:
                role = heavy[i]["role"].lower()
                bucket = mem["lessons"].setdefault(role, [])
                if les not in bucket:
                    bucket.append(les)
                    mem["lessons"][role] = bucket[-12:]
                    got.append({"role": role, "lesson": les})
    return got


# ---------------------------------------------------------------- mission
def run(mission, agents=40, workers=6, out_dir=None):
    agents = max(2, min(MAX_AGENTS, int(agents)))
    mem = load_memory()
    started = dt.datetime.now(dt.timezone.utc)
    rid = started.strftime("%Y%m%d-%H%M") + "-" + slug(mission)
    log("mission", rid)
    squads = plan(mission, agents, mem)
    tasks = [(s, w) for s in squads for w in s["workers"]]
    log(f"{len(squads)} squads, {len(tasks)} agents")
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        results = list(ex.map(lambda sw: (sw[0]["name"], work(mission, sw[0], sw[1], mem)), tasks))
    by = {}
    for name, r in results:
        by.setdefault(name, []).append(r)
    flat = [r for _, r in results]
    for s in squads:
        s["results"] = by.get(s["name"], [])
        try:
            s["deliverable"] = review(mission, s, s["results"])
        except Exception as e:  # noqa: BLE001
            s["deliverable"] = ""
            log("squad review failed:", str(e)[:120])
    lessons = learn(mission, flat, mem)
    count = {k: sum(1 for r in flat if r["route"] == k) for k in ("solo", "best", "team")}
    team_size = 4  # a team call = about 3 models + a judge
    spent = count["solo"] + count["best"] + count["team"] * team_size
    all_team = len(flat) * team_size
    saved = round(100 * (1 - spent / all_team)) if all_team else 0
    for k in count:
        mem["calls"][k] = mem["calls"].get(k, 0) + count[k]
    mem["missions"] = mem.get("missions", 0) + 1
    save_memory(mem)
    report = {"id": rid, "mission": mission, "started": started.isoformat(timespec="seconds"),
              "finished": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "agents": len(flat), "squads": squads, "routes": count, "calls_saved_pct": saved,
              "new_lessons": lessons, "failed": sum(1 for r in flat if r.get("error"))}
    out_dir = out_dir or os.path.join(HOME, "runs")
    os.makedirs(out_dir, exist_ok=True)
    json.dump(report, open(os.path.join(out_dir, rid + ".json"), "w"), indent=1)
    md = [f"# iRun Hive mission: {mission}", "",
          f"{len(flat)} agents in {len(squads)} squads. Routes: {count['solo']} quick, {count['best']} best-model,"
          f" {count['team']} team. About {saved}% fewer AI calls than sending every task to the full team.", ""]
    for s in squads:
        md += [f"## {s['name']} (led by {s['queen']})", s.get("deliverable") or "_No merged result._", ""]
    open(os.path.join(out_dir, rid + ".md"), "w").write("\n".join(md))
    idx = os.path.join(HOME, "index.json")
    try:
        index = json.load(open(idx))
    except (OSError, ValueError):
        index = []
    index = [{"id": rid, "mission": mission, "agents": len(flat), "squads": len(squads), "saved": saved,
              "finished": report["finished"]}] + [i for i in index if i["id"] != rid]
    json.dump(index[:50], open(idx, "w"), indent=1)
    log("done", rid, count, f"saved {saved}%", f"lessons +{len(lessons)}")
    return report


def queued():
    """Missions waiting in content/hive/queue/*.json ({"mission": str, "agents": int}); each runs once."""
    q = os.path.join(HOME, "queue")
    for p in sorted(os.listdir(q)) if os.path.isdir(q) else []:
        if not p.endswith(".json"):
            continue
        f = os.path.join(q, p)
        try:
            job = json.load(open(f))
        except ValueError:
            continue
        if job.get("done"):
            continue
        try:
            rep = run(job["mission"], job.get("agents", 40), job.get("workers", 6))
            job.update(done=True, run=rep["id"])
        except Exception as e:  # noqa: BLE001
            job.update(done=True, error=str(e)[:300])
        json.dump(job, open(f, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mission", nargs="?", help="what the hive should get done; leave out to run the queue")
    ap.add_argument("--agents", type=int, default=40)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    if a.mission:
        run(a.mission, a.agents, a.workers)
    else:
        queued()
