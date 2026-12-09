#!/usr/bin/env python3
"""The weekly Ask Databook eval (owner, 2026-10-12): the chat as prod runs it, scored,
uploaded to the Workspace (/review/evals), and compared with the previous week.

Run by scripts/ask-eval-weekly.sh on the eval machine (Hermes cron launches it detached;
docs/ASK-DATABOOK-OPENROUTER-PLAN.md has the setup). It exists because three faults
on 2026-10-11 were found only by running the eval by hand: a stale mcp container,
four expected answers the data had moved past, and a grading rule out of step with
the chat's scope.

A REGRESSION is a question right last week and failed now (api/modules/evalruns, the
Workspace's one definition). DeepSeek varies run to run (X05 was right 2 of 3 times),
so one flip is not proof: each flipped question is asked twice more, and it is a
confirmed regression only if both fail. The healthchecks.io check fails on a confirmed
regression, on a crashed run, or when too few questions were judged; otherwise it
succeeds with the summary. Nothing here changes prod.

Environment: OPENROUTER_API_KEY, GEMINI_API_KEY, DATABOOK_MCP_KEY,
DATABOOK_AGENT_RECORD_KEY (upload), HC_ASK_EVAL_URL (the check's ping URL; optional).
"""
from __future__ import annotations

import csv
import datetime
import glob
import importlib.util
import json
import os
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
MODEL = os.environ.get("WEEKLY_EVAL_MODEL", "deepseek/deepseek-v4-flash")
SCOPE = os.environ.get("WEEKLY_EVAL_SCOPE", "procurement")
JUDGE = os.environ.get("WEEKLY_EVAL_JUDGE", "gemini-3.5-flash")
LABEL = os.environ.get("WEEKLY_EVAL_LABEL", "weekly")   # a smoke test uses its own, never read as last week
ONLY = [q for q in os.environ.get("WEEKLY_EVAL_ONLY", "").split(",") if q]   # smoke test: a few questions
REASKS = 2              # a flipped question must fail both to count
RESUMES = 2             # a run that dies is resumed (missing questions only) at most this often
TEST_SET = os.path.join(HERE, "..", "api", "seed", "eval_test_set.csv")   # run_eval.TEST_SET
MIN_JUDGED = 0.9        # fewer judged than this share of the questions fails the run

_spec = importlib.util.spec_from_file_location("evalruns", os.path.join(HERE, "..", "api", "modules", "evalruns.py"))
evalruns = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(evalruns)


def load(path) -> dict:
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    # A follow-up row repeats its id with a turn; the last turn is the one graded.
    return {r["id"]: r for r in rows}


def run_eval(label, only=None) -> str:
    """Run the chat eval; return its results file (run_eval prints the path)."""
    cmd = [sys.executable, os.path.join(HERE, "run_eval.py"), "--agent", "openrouter", "--model", MODEL,
           "--scope", SCOPE, "--judge", JUDGE, "--concurrency", "1", "--no-file", "--label", label, "--yes"]
    if only:
        cmd += ["--only", ",".join(only)]
    out = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, timeout=3 * 3600)
    sys.stdout.write(out.stdout[-4000:])
    path = next((ln.split("results:", 1)[1].strip() for ln in out.stdout.splitlines()
                 if ln.startswith("results:")), None)
    if out.returncode != 0 or not path or not os.path.exists(path):
        raise RuntimeError(f"run_eval exited {out.returncode}: {out.stderr[-1500:]}")
    return path


def run_resumable(label, only=None) -> str:
    """A full run that survives its process dying: run_eval APPENDS each answer to the
    run's file as it goes, so a resume is the same run limited to the questions not yet in
    it (a follow-up row asks its own parent first, so it resumes alone). The weekly run
    of 2026-10-12 would have died at question 84 of 103 on one 502 during a deploy."""
    todo = only
    for attempt in range(RESUMES + 1):
        try:
            return run_eval(label, only=todo)    # a run that finishes has recorded every question it was given
        except RuntimeError as e:
            path = next(iter(sorted(glob.glob(os.path.join(
                RESULTS, f"{datetime.date.today().isoformat()}-{label}-chat-*.jsonl")))[-1:]), None)
            if not path or attempt == RESUMES:
                raise
            want = only or [r["id"] for r in csv.DictReader(open(TEST_SET, encoding="utf-8"))
                            if (r.get("retired") or "").strip().lower() != "yes"]
            done = set(load(path))
            todo = [q for q in want if q not in done]
            if not todo:
                return path
            print(f"resuming {label} after {type(e).__name__}: {len(todo)} questions missing")


def previous(current) -> str | None:
    """Last week's full run: the newest `weekly` results file before this one."""
    # `-chat-`: run_eval names a chat run <date>-<label>-chat-<model>-judge-<judge>.jsonl; the
    # one-question re-asks (`weekly-reask1-chat-...`) must never be read as last week.
    files = sorted(f for f in glob.glob(os.path.join(RESULTS, f"*-{LABEL}-chat-*.jsonl")) if f != current)
    return files[-1] if files else None


def ping(suffix, body):
    url = os.environ.get("HC_ASK_EVAL_URL", "").strip()
    if not url:
        return
    req = urllib.request.Request(url.rstrip("/") + suffix, data=body.encode()[:10000], method="POST")
    try:
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:  # noqa: BLE001 - a failed ping must not hide the run's own outcome
        print(f"healthchecks ping failed: {type(e).__name__}")


def main() -> int:
    ping("/start", "")
    try:
        path = run_resumable(LABEL, only=ONLY or None)
        now = load(path)
        up = subprocess.run([sys.executable, os.path.join(HERE, "upload_eval.py"), path],
                            cwd=HERE, capture_output=True, text=True, timeout=300)
        uploaded = (up.stdout.strip().splitlines() or [up.stderr.strip()[-300:]])[-1]

        judged = sum(1 for r in now.values() if r.get("verdict") in evalruns.RIGHT | evalruns.FAILED)
        s = evalruns.summary({v: sum(1 for r in now.values() if r.get("verdict") == v)
                              for v in {r.get("verdict") for r in now.values()}})
        lines = [f"Ask Databook weekly eval: {MODEL}, scope {SCOPE}, judge {JUDGE}",
                 f"{len(now)} questions: {s['right']} right, {s['failed']} failed ({s['wrong']} wrong), "
                 f"{s['not_judged']} not judged", uploaded]

        prev_path = previous(path)
        confirmed = []
        if prev_path:
            flips = [c for c in evalruns.compare(load(prev_path), now) if c["kind"] == "regression"]
            lines.append(f"vs {os.path.basename(prev_path)}: {len(flips)} flipped right -> failed")
            for c in flips:
                fails = 0
                for i in range(REASKS):
                    again = load(run_eval(f"{LABEL}-reask{i + 1}", only=[c["qid"]]))
                    fails += again.get(c["qid"], {}).get("verdict") in evalruns.FAILED
                verdict = "CONFIRMED regression" if fails == REASKS else f"variance ({REASKS - fails}/{REASKS} re-asks right)"
                lines.append(f"- {c['qid']} ({c['category']}): {verdict}: {(c['b_reason'] or '')[:160]}")
                if fails == REASKS:
                    confirmed.append(c["qid"])
        else:
            lines.append("no previous weekly run to compare with")

        report = "\n".join(lines)
        print(report)
        if confirmed or judged < MIN_JUDGED * len(now):
            ping("/fail", report)
            return 1
        ping("", report)
        return 0
    except Exception as e:  # noqa: BLE001 - every failure reaches the check
        msg = f"Ask Databook weekly eval FAILED: {type(e).__name__}: {str(e)[:1500]}"
        print(msg)
        ping("/fail", msg)
        return 2


if __name__ == "__main__":
    sys.exit(main())
