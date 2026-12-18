"""AI calls for iRun's engines. Shared by the Operator agents, book, music video, website and more.

Everything goes through iRun Brain (engine/brain.py -> the irun-ai gateway): each job is routed to the best free
model for it, and important work is answered by several models and merged by a judge model.
Set IRUN_BRAIN_OFF=1 on a workflow to keep it on the old direct-Claude path.
"""
import json
import os
import re

import requests

import brain

MODEL = os.environ.get("IRUN_MODEL", "claude-sonnet-5-5")
BRAIN = os.environ.get("IRUN_BRAIN_OFF", "") not in ("1", "true", "yes")


def available():
    if BRAIN:
        return True  # the brain always has at least the free writer
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _claude(system, user, max_tokens, model, timeout):
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": model or MODEL, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": user}]},
        timeout=timeout,
    )
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")


def ask_json(system, user, max_tokens=4000, model=None, job=None, team=None):
    if BRAIN:
        return brain.ask_json(system, user, max_tokens=min(max_tokens, 8000), job=job, team=team)
    text = _claude(system, user, max_tokens, model, 300)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"no JSON in model reply: {text[:300]}")
    return json.loads(m.group(0))


def ask_text(system, user, max_tokens=16000, model=None, job=None, team=None):
    if BRAIN:
        return brain.ask_text(system, user, max_tokens=min(max_tokens, 8000), job=job, team=team)
    return _claude(system, user, max_tokens, model, 600)
