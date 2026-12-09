"""Upload eval runs (agent/results/*.jsonl, written by run_eval.py) to Databook, where the
Workspace's Databook Maintenance pages read them (owner, 2026-10-09; api/routers/evals.py).

    python3 agent/upload_eval.py agent/results/2026-10-09-p3-control-ds-rows-chat-gemini-3.8-flash-judge-gemini-3.5-flash.jsonl
    python3 agent/upload_eval.py agent/results/2026-10-09-*.jsonl        # several; each is one run

A run is one results file: uploading the same file again replaces that run. The key is
the agent's own (answer_record.key(): DATABOOK_AGENT_RECORD_KEY or
~/.config/databook/agent_record_key), never the machine key.
"""
from __future__ import annotations

import csv
import json
import os
import ssl
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import answer_record  # noqa: E402

URL = os.environ.get("DATABOOK_EVALS_URL", "https://api.databook.nyc/review/evals/runs")
TEST_SET = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "api", "seed", "eval_test_set.csv")
ANSWER_CHARS = 8000
LIVE_CHARS = 3000        # live_reference.BUDGET, and the api's limit (modules/evalpublic.LIVE_CHARS)      # the pages show verdicts and reasons; keep a request well under nginx's body limit


GRADED_AS = ("expected_answer", "grading", "wrong_answer_to_catch")


def questions() -> dict:
    """{id: the test set's row}. Each result carries its question text and, as `graded_as`,
    the expected answer and grading the judge was given (Check the judge shows those, not a
    row edited since)."""
    with open(TEST_SET, encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def ran_by() -> str | None:
    """Who ran the eval (DATABOOK_EVAL_RAN_BY, else git's user.email): they may not approve
    a test-question change the run prompted."""
    who = os.environ.get("DATABOOK_EVAL_RAN_BY", "").strip()
    if who:
        return who
    try:
        return subprocess.check_output(["git", "config", "user.email"], text=True,
                                       cwd=os.path.dirname(os.path.abspath(__file__))).strip() or None
    except Exception:
        return None


def run_from_file(path: str, qtext: dict | None = None, git_sha: str | None = None,
                  who: str | None = None) -> dict:
    """One results file -> the upload body. The run's identity is the file's name
    (run_eval.results_path): `<date>-<label>-<agent model>-judge-<judge>.jsonl`."""
    qtext = qtext if qtext is not None else questions()
    stem = os.path.basename(path)[:-len(".jsonl")] if path.endswith(".jsonl") else os.path.basename(path)
    records = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    if not records:
        raise ValueError(f"{path}: no results")
    first = records[0]
    agent_model, judge = first.get("agent_model") or "", first.get("judge_model") or ""
    run_on = stem[:10] if len(stem) > 10 and stem[4] == "-" and stem[7] == "-" else None
    label = stem[11:] if run_on else stem
    suffix = f"-{agent_model.replace('/', '_')}-judge-{judge}"
    if agent_model and label.endswith(suffix):
        label = label[:-len(suffix)]
    results = []
    for r in records:
        row = qtext.get(r["id"])
        row = row if isinstance(row, dict) else {"question": row} if row else {}
        results.append({
            "id": r["id"], "turn": int(r.get("turn") or 1), "category": r.get("category"),
            "question": row.get("question"), "verdict": r.get("verdict") or "error", "reason": r.get("reason"),
            "answer": (r.get("answer") or "")[:ANSWER_CHARS] or None,
            "tools": r.get("tools") if isinstance(r.get("tools"), list) else None,
            "route": r.get("route") if isinstance(r.get("route"), dict) else None,
            "removed": r.get("removed") if isinstance(r.get("removed"), list) else None,
            "cost_usd": r.get("cost_usd"), "elapsed_s": r.get("elapsed_s"),
            "graded_as": {k: row.get(k) for k in GRADED_AS} if row.get("expected_answer") is not None else None,
            # The same-run live figure the judge was shown (M7: shown beside the expected answer).
            "live_reference": (r.get("live_reference") or "")[:LIVE_CHARS] or None,
        })
    return {"run_key": stem, "label": label, "run_on": run_on, "agent_model": agent_model or None,
            "judge_model": judge or None, "scope": first.get("scope"), "via": first.get("via"),
            "git_sha": git_sha, "ran_by": who, "results": results}


def _git_sha() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short=12", "HEAD"],
                                       cwd=os.path.dirname(os.path.abspath(__file__)), text=True).strip()
    except Exception:
        return None


def _tls():
    """python.org's macOS Python ships no CA bundle (CERTIFICATE_VERIFY_FAILED on the
    first upload, 2026-10-09): use certifi's when it is installed, else the system's."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def upload(body: dict, key: str, timeout: int = 60) -> dict:
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST", headers={
        "Content-Type": "application/json", "X-Agent-Key": key, "User-Agent": answer_record.UA})
    with urllib.request.urlopen(req, timeout=timeout, context=_tls()) as r:
        return json.loads(r.read().decode())


def main(paths) -> int:
    k = answer_record.key()
    if not k:
        print("no agent record key (DATABOOK_AGENT_RECORD_KEY or ~/.config/databook/agent_record_key): nothing uploaded")
        return 1
    if not paths:
        print(__doc__)
        return 2
    qtext, sha, who, failed = questions(), _git_sha(), ran_by(), 0
    for p in paths:
        try:
            body = run_from_file(p, qtext, sha, who)
            got = upload(body, k)
            print(f"uploaded {body['label']} ({body['run_on']}): run {got.get('id')}, {got.get('results')} results")
        except (ValueError, urllib.error.URLError, OSError) as e:
            failed += 1
            detail = e.read().decode()[:300] if isinstance(e, urllib.error.HTTPError) else str(e)
            print(f"FAILED {p}: {detail}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
