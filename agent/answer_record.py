"""File an agent answer with Databook (POST /provenance/answers), which stores it with
the City files it rested on and pins them in the raw archive.

The key is Databook's AGENT_RECORD_KEY, accepted by that endpoint only, read from
DATABOOK_AGENT_RECORD_KEY or ~/.config/databook/agent_record_key. No key = answers
are not filed (the eval still runs and writes its local results).
"""
from __future__ import annotations

import json
import os
import urllib.request

URL = os.environ.get("DATABOOK_ANSWERS_URL", "https://api.databook.nyc/provenance/answers")
KEY_FILE = os.path.expanduser("~/.config/databook/agent_record_key")
UA = "Mozilla/5.0 (compatible; databook-civic-ai-agent/1; +https://databook.nyc)"  # api 403s bare UAs


def key():
    k = os.environ.get("DATABOOK_AGENT_RECORD_KEY")
    if k:
        return k.strip()
    if os.path.exists(KEY_FILE):
        return open(KEY_FILE, encoding="utf-8").read().strip() or None
    return None


def file_answer(question: str, answer: str, model: str, tools: list, client: str = "civic-ai-eval",
                timeout: int = 120):
    """Returns {'id', 'created_at', 'evidence'}, or {'error': ...}; None without a key."""
    k = key()
    if not k:
        return None
    body = json.dumps({"question": question, "answer": answer, "model": model,
                       "tools": sorted(set(tools)), "client": client}).encode()
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Content-Type": "application/json", "X-Agent-Key": k, "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:  # noqa: BLE001 - filing never sinks an eval run
        return {"error": f"{type(e).__name__}: {e}"}


def summary(record) -> str:
    """One line for the console: id and the evidence by kind and pin outcome."""
    if not record:
        return "not filed (no key)"
    if "error" in record:
        return f"not filed: {record['error'][:80]}"
    kinds = {}
    for e in record.get("evidence", []):
        tag = e["kind"] + (f":{e['pin']}" if "pin" in e else "")
        kinds[tag] = kinds.get(tag, 0) + 1
    return f"record {record['id']}: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items()))
