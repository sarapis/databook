"""Sign Databook records as Typed Standards records (docs/TYPED-STANDARDS.md).

    python sign_typed_records.py snapshots          # dry run: what would be signed
    python sign_typed_records.py snapshots --apply  # sign changed queue rows (sealed)
    python sign_typed_records.py opinions  --apply  # sign build-vs-buy opinions (sealed)
    python sign_typed_records.py reviews   --apply  # sign accepted reviews, their evidence, AI questions (sealed)
    python sign_typed_records.py notebook typed/notebooks/<name>.json --apply   # public
    python sign_typed_records.py host --apply       # rebuild https://databook.nyc/typed/
    python sign_typed_records.py summaries --apply  # sign changed community summaries (PUBLIC) + rebuild the host
    python sign_typed_records.py nightly --apply    # snapshots + opinions + reviews + summaries

Runs ONLY in the `typed-sign` job container (`docker compose run --rm --no-deps
typed-sign …`): it needs Node and the `typedstandards` wrapper, which the api image
does not carry. modules/typedrecords.py says what each record holds.

A dry run touches nothing: no DDL, no signing, no seed read, no file written to the
served directory. It reads the queue and the table (if it exists) and says what an
--apply would do; `host` and `notebook` dry runs build into a temporary directory and
verify it there.

Exit codes: 0 ok; 1 the queue read returned no rows, a verification failed, or the
signing key changed under existing records; 2 bad arguments; 3 no usable seed.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from modules import autoload  # noqa: F401  (sys.path + config bootstrap)
from postgrex import PostgresModelAsync  # noqa: E402
from modules import typedrecords as tr  # noqa: E402
from modules import contractreviews as cv  # noqa: E402

API_URL = os.environ.get("DATABOOK_API_URL", "http://api:8000").rstrip("/")
SEED_FILE = Path(os.environ.get("TYPED_SEED_FILE", "/run/secrets/typed_signing_seed"))
HOST_DIR = Path(os.environ.get("TYPED_HOST_DIR", "/srv/typed"))
HERE = Path(__file__).resolve().parent
SEED_ENV = "TYPEDSTANDARDS_SIGNING_SEED_B64"


class Stop(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_seed() -> str:
    """The seed, for --apply only. The wrapper's CLI reads it from the environment it
    inherits; it is set here, once, and never printed."""
    try:
        seed = SEED_FILE.read_text().strip()
        if len(base64.b64decode(seed, validate=True)) != 32:
            raise ValueError("not 32 bytes")
    except (OSError, ValueError) as e:
        raise Stop(f"no usable signing seed at {SEED_FILE}: {e} "
                   "(scripts/typed-signing-key.sh makes one)", 3)
    os.environ[SEED_ENV] = seed
    return seed


def wrapper():
    import typedstandards  # only in the typed-sign image
    return typedstandards


# ── the table ─────────────────────────────────────────────────────────────────

async def table_exists(name: str = "typed_record") -> bool:
    rows = await PostgresModelAsync.select_safe("SELECT to_regclass($1) IS NOT NULL AS ok", [name])
    return bool(rows and rows[0]["ok"])


async def ensure_schema() -> None:
    for stmt in [s.strip() for s in tr.SCHEMA.split(";") if s.strip()]:
        await PostgresModelAsync.execute(stmt)


async def insert(kind: str, subject: str, signed: dict, *, visibility: str,
                 content_sha256: str | None = None, target_hash: str | None = None,
                 submission_id: int | None = None) -> None:
    node = signed.get("package") or signed.get("node")
    envelope = signed.get("envelopeHash") or signed.get("nodeId")
    await PostgresModelAsync.execute(
        """INSERT INTO typed_record (envelope_hash, kind, subject, target_hash, submission_id,
                                     content_sha256, visibility, signer, signed)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
        [envelope, kind, subject, target_hash, submission_id, content_sha256, visibility,
         node["signer"]["identifier"], json.dumps(signed, ensure_ascii=False)])


async def our_signer() -> str | None:
    """The did:key every existing record is signed by, or None before the first one.
    One key for everything (host-core 0.1 serves one signer per registry)."""
    rows = await PostgresModelAsync.select_safe(
        "SELECT DISTINCT signer FROM typed_record LIMIT 2")
    if len(rows) > 1:
        raise Stop("typed_record holds more than one signer; refusing to add a third")
    return rows[0]["signer"] if rows else None


def check_signer(signed: dict, expected: str | None) -> str:
    node = signed.get("package") or signed.get("node")
    got = node["signer"]["identifier"]
    if expected and got != expected:
        raise Stop(f"the seed signs as {got}, but existing records are signed by {expected}: "
                   "the key changed. Nothing was stored.")
    return got


# ── snapshots ─────────────────────────────────────────────────────────────────

def fetch_queue() -> list[tuple[dict, str]]:
    """Every queue row with the public URL of the page it came from."""
    rows: list[tuple[dict, str]] = []
    page, total = 1, None
    while total is None or len(rows) < total:
        url = tr.queue_url(page, origin=API_URL)
        with urllib.request.urlopen(url, timeout=300) as r:
            payload = json.load(r)
        expiring = payload.get("expiring") or {}
        total = int(expiring.get("total") or 0)
        batch = expiring.get("contracts") or []
        if not batch:
            break
        rows += [(row, tr.queue_url(page)) for row in batch]
        page += 1
    if not rows or len(rows) != total:
        raise Stop(f"the queue read returned {len(rows)} rows of {total}: refusing to sign a partial queue")
    return rows


async def run_snapshots(apply: bool) -> bool:
    """Sign every queue row whose bytes changed, PUBLIC (owner, 2026-10-07, plan §7.7:
    publish the snapshots so "Verify" works for anyone; they hold only City data the
    queue already serves). Snapshots signed while they were sealed are published on
    the first --apply. Returns whether anything public changed (the host is rebuilt)."""
    rows = fetch_queue()
    latest: dict[str, str] = {}
    sealed = 0
    if await table_exists():
        for r in await PostgresModelAsync.select_safe(
                """SELECT DISTINCT ON (subject) subject, content_sha256 FROM typed_record
                   WHERE kind = 'contract-snapshot' ORDER BY subject, created_at DESC"""):
            latest[r["subject"]] = r["content_sha256"]
        sealed = (await PostgresModelAsync.select_safe(
            "SELECT count(*) AS n FROM typed_record WHERE kind = 'contract-snapshot' AND visibility = 'sealed'"))[0]["n"]
    todo = []
    for row, url in rows:
        data = tr.snapshot_bytes(row)
        sha = tr.sha256_hex(data)
        if latest.get(row["contract_id"]) != sha:
            todo.append((row["contract_id"], data, sha, url))
    new = sum(1 for c, *_ in todo if c not in latest)
    print(f"[typed] queue: {len(rows)} contracts; {len(todo)} to sign "
          f"({new} new, {len(todo) - new} changed), {len(rows) - len(todo)} unchanged; "
          f"{sealed} signed snapshots still sealed, to publish")
    if not apply or not (todo or sealed):
        return False
    load_seed()
    await ensure_schema()
    if sealed:
        await PostgresModelAsync.execute(
            "UPDATE typed_record SET visibility = 'public' WHERE kind = 'contract-snapshot' AND visibility = 'sealed'")
        print(f"[typed] published {sealed} contract snapshots signed before (plan §7.7)")
    if not todo:
        return True
    ts = wrapper()
    expected = await our_signer()
    fetched_at = now_iso()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "row.json"
        for i, (contract_id, data, sha, url) in enumerate(todo, 1):
            out.write_bytes(data)
            signed = ts.sign(tr.snapshot_input(contract_id, url, fetched_at), output_file=out)
            expected = check_signer(signed, expected)
            if signed["package"]["contentHash"]["sha256"] != sha:
                raise Stop(f"{contract_id}: the signed contentHash is not the row's SHA-256")
            await insert("contract-snapshot", contract_id, signed, visibility="public",
                         content_sha256=sha)
            if i % 250 == 0:
                print(f"[typed] signed {i}/{len(todo)}")
    print(f"[typed] signed {len(todo)} contract snapshots as {expected}")
    return True


# ── opinions ──────────────────────────────────────────────────────────────────

async def run_opinions(apply: bool) -> None:
    if not await table_exists():
        print("[typed] opinions: no typed_record table yet (run snapshots --apply first)")
        return
    if not await table_exists("annotation_submission"):
        print("[typed] opinions: no annotation_submission table (annotations never enabled here)")
        return
    pending = await PostgresModelAsync.select_safe(
        """SELECT s.id, s.target_id, s.value->>'opinion' AS opinion, s.body, s.person_id,
                  (SELECT t.envelope_hash FROM typed_record t
                    WHERE t.kind = 'contract-snapshot' AND t.subject = s.target_id
                    ORDER BY t.created_at DESC LIMIT 1) AS snapshot
             FROM annotation_submission s
            WHERE s.kind = 'opinion' AND s.field = 'build_vs_buy' AND s.status = 'counted'
              AND NOT EXISTS (SELECT 1 FROM typed_record t
                               WHERE t.kind = 'opinion' AND t.submission_id = s.id)
            ORDER BY s.id""")
    stale = await PostgresModelAsync.select_safe(
        """SELECT t.envelope_hash, s.status FROM typed_record t
             JOIN annotation_submission s ON s.id = t.submission_id
            WHERE t.kind = 'opinion' AND s.status IN ('voided', 'superseded')
              AND NOT EXISTS (SELECT 1 FROM typed_record w
                               WHERE w.kind = 'withdrawal' AND w.target_hash = t.envelope_hash)""")
    unsure = [p for p in pending if p["opinion"] not in tr.OPINION_TYPES]
    waiting = [p for p in pending if p["opinion"] in tr.OPINION_TYPES and not p["snapshot"]]
    ready = [p for p in pending if p["opinion"] in tr.OPINION_TYPES and p["snapshot"]]
    print(f"[typed] opinions: {len(ready)} to sign, {len(unsure)} unsure (not signed), "
          f"{len(waiting)} waiting for a snapshot; {len(stale)} to withdraw")
    if not apply or not (ready or stale):
        return
    seed = load_seed()
    ts = wrapper()
    signer = await our_signer()
    if signer is None:
        raise Stop("no signed snapshot yet, so no signer to attest as")
    for p in ready:
        node = ts.attest(tr.opinion_input(p["opinion"], p["snapshot"],
                                          tr.rater_label(p["person_id"], seed), p["body"], signer))
        check_signer(node, signer)
        await insert("opinion", p["target_id"], node, visibility="sealed",
                     target_hash=p["snapshot"], submission_id=p["id"])
    for s in stale:
        node = ts.withdraw(tr.withdrawal_input(s["envelope_hash"], f"the opinion was {s['status']}", signer))
        check_signer(node, signer)
        await insert("withdrawal", s["envelope_hash"], node, visibility="sealed",
                     target_hash=s["envelope_hash"])
    print(f"[typed] signed {len(ready)} opinions and {len(stale)} withdrawals")


# ── reviews (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md §5.1, PR 4) ─────────────────

def _json_col(v):
    return json.loads(v) if isinstance(v, str) else v


async def _review_tables_exist() -> bool:
    for t in ("contract_review", "review_evidence", "answer_record"):
        if not await table_exists(t):
            return False
    return True


async def _snapshot_for(contract_id: str, content_sha256: str, before) -> tuple[str | None, bool]:
    """The signed snapshot of exactly the facts a review judged, or else the latest one
    signed before it was submitted (and False, so the record says it is not exact)."""
    exact = await PostgresModelAsync.select_safe(
        """SELECT envelope_hash FROM typed_record WHERE kind = 'contract-snapshot'
            AND subject = $1 AND content_sha256 = $2 ORDER BY created_at DESC LIMIT 1""",
        [contract_id, content_sha256])
    if exact:
        return exact[0]["envelope_hash"], True
    near = await PostgresModelAsync.select_safe(
        """SELECT envelope_hash FROM typed_record WHERE kind = 'contract-snapshot'
            AND subject = $1 AND created_at <= $2 ORDER BY created_at DESC LIMIT 1""",
        [contract_id, before])
    return (near[0]["envelope_hash"], False) if near else (None, False)


async def run_reviews(apply: bool) -> None:
    if not await table_exists() or not await _review_tables_exist():
        print("[typed] reviews: no reviews here yet (tables absent)")
        return
    pending = await PostgresModelAsync.select_safe(
        """SELECT r.* FROM contract_review r
            WHERE r.status = 'accepted'
              AND NOT EXISTS (SELECT 1 FROM typed_record t WHERE t.kind = 'review' AND t.subject = r.id::text)
            ORDER BY r.id""")
    stale = await PostgresModelAsync.select_safe(
        """SELECT t.envelope_hash, r.status FROM typed_record t
             JOIN contract_review r ON t.kind = 'review' AND t.subject = r.id::text
            WHERE r.status IN ('superseded', 'voided', 'rejected', 'dismissed')
              AND NOT EXISTS (SELECT 1 FROM typed_record w
                               WHERE w.kind = 'withdrawal' AND w.target_hash = t.envelope_hash)""")
    questions = []
    if await table_exists("review_question_ai"):
        questions = await PostgresModelAsync.select_safe(
            """SELECT q.* FROM review_question_ai q
                WHERE NOT EXISTS (SELECT 1 FROM typed_record t WHERE t.kind = 'ai-questions'
                                   AND t.subject = q.contract_id || ':' || q.content_sha256)
                ORDER BY q.created_at""")
    print(f"[typed] reviews: {len(pending)} to sign, {len(stale)} to withdraw; "
          f"{len(questions)} AI question sets to sign")
    if not apply or not (pending or stale or questions):
        return
    seed = load_seed()
    await ensure_schema()
    ts = wrapper()
    signer = await our_signer()
    if signer is None:
        raise Stop("no signed snapshot yet, so no signer to sign reviews as")
    signed_n = {"evidence": 0, "review": 0, "ai-questions": 0, "withdrawal": 0, "waiting": 0}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "content.json"

        async def sign_bytes(kind, subject, data, input_, **cols):
            out.write_bytes(data)
            signed = ts.sign(input_, output_file=out)
            check_signer(signed, signer)
            await insert(kind, subject, signed, visibility="sealed", content_sha256=tr.sha256_hex(data), **cols)
            signed_n[kind] += 1
            return signed["envelopeHash"]

        for q in questions:
            snap, _ = await _snapshot_for(q["contract_id"], q["content_sha256"], q["created_at"])
            await sign_bytes("ai-questions", f"{q['contract_id']}:{q['content_sha256']}",
                             tr.questions_bytes(q["contract_id"], q["content_sha256"], _json_col(q["questions"]), q["model"]),
                             tr.questions_input(q["contract_id"], snap), target_hash=snap)

        for r in pending:
            snap, exact = await _snapshot_for(r["contract_id"], r["content_sha256"], r["created_at"])
            if snap is None:
                signed_n["waiting"] += 1      # signed once its contract has a snapshot
                continue
            answers = await PostgresModelAsync.select_safe(
                """SELECT a.id, a.question, a.answer, a.model, a.created_at, a.tools, a.evidence
                     FROM review_evidence e JOIN answer_record a ON a.id = e.answer_record_id
                    WHERE e.id = ANY($1::bigint[]) ORDER BY a.id""", [list(r["evidence_ids"] or [])])
            if not answers:
                raise Stop(f"review {r['id']}: its evidence answers are gone; refusing to sign a review with none")
            evidence_hashes = []
            for a in answers:
                have = await PostgresModelAsync.select_safe(
                    "SELECT envelope_hash FROM typed_record WHERE kind = 'evidence' AND subject = $1",
                    [f"answer:{a['id']}"])
                if have:
                    evidence_hashes.append(have[0]["envelope_hash"])
                    continue
                row = {**a, "tools": _json_col(a["tools"]), "evidence": _json_col(a["evidence"]),
                       "created_at": a["created_at"].isoformat()}
                evidence_hashes.append(await sign_bytes(
                    "evidence", f"answer:{a['id']}", tr.evidence_bytes(row), tr.evidence_input(a["id"])))
            review = {**r, "created_at": r["created_at"].isoformat()}
            await sign_bytes("review", str(r["id"]),
                             tr.review_bytes(review, tr.rater_label(r["person_id"], seed)),
                             tr.review_input(r["id"], r["contract_id"], snap, evidence_hashes, exact),
                             target_hash=snap, submission_id=r["id"])

        for w in stale:
            node = ts.withdraw(tr.withdrawal_input(w["envelope_hash"], f"the review was {w['status']}", signer))
            check_signer(node, signer)
            await insert("withdrawal", w["envelope_hash"], node, visibility="sealed", target_hash=w["envelope_hash"])
            signed_n["withdrawal"] += 1
    print(f"[typed] reviews: signed {signed_n['review']} reviews, {signed_n['evidence']} evidence answers, "
          f"{signed_n['ai-questions']} AI question sets, {signed_n['withdrawal']} withdrawals; "
          f"{signed_n['waiting']} waiting for a snapshot")


# ── the public community summary (PR 5) ───────────────────────────────────────

async def run_summaries(apply: bool) -> bool:
    """Sign each contract's community summary when it changes: PUBLIC, computed only
    from SIGNED accepted reviews (so anyone holding them can recompute it), never
    below cv.MIN_RATERS people. A newer summary supersedes the older one, which stays
    served. Returns whether anything was signed (the host is then rebuilt)."""
    if not await table_exists() or not await table_exists("contract_review"):
        print("[typed] summaries: no reviews here yet (tables absent)")
        return False
    rows = await PostgresModelAsync.select_safe(
        """SELECT r.contract_id, r.person_id, r.recommendation, r.value_for_money, r.oss_opportunity,
                  r.status, t.envelope_hash
             FROM contract_review r
             JOIN typed_record t ON t.kind = 'review' AND t.subject = r.id::text
            WHERE r.status = 'accepted'
            ORDER BY r.contract_id, r.id""")
    by_contract: dict[str, list] = {}
    for r in rows:
        by_contract.setdefault(r["contract_id"], []).append(r)
    todo = []
    for cid, rs in by_contract.items():
        summary = cv.summarize(rs)
        if summary is None:
            continue
        hashes = [r["envelope_hash"] for r in rs]
        data = tr.summary_bytes(cid, summary, hashes)
        prev = await PostgresModelAsync.select_safe(
            """SELECT envelope_hash, subject, content_sha256 FROM typed_record
                WHERE kind = 'summary' AND subject LIKE $1 ORDER BY created_at DESC LIMIT 1""",
            [tr.summary_prefix(cid) + "%"])
        if prev and prev[0]["content_sha256"] == tr.sha256_hex(data):
            continue
        todo.append((cid, data, hashes, prev[0] if prev else None))
    print(f"[typed] summaries: {len(by_contract)} contracts with signed accepted reviews; {len(todo)} summaries to sign")
    if not apply or not todo:
        return False
    load_seed()
    await ensure_schema()
    ts = wrapper()
    signer = await our_signer()
    if signer is None:
        raise Stop("no signer yet")
    now = dt.datetime.now(dt.timezone.utc)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "summary.json"
        for cid, data, hashes, prev in todo:
            out.write_bytes(data)
            name = tr.summary_name(cid, now, tr.sha256_hex(data))
            signed = ts.sign(tr.summary_input(cid, hashes, f"Community review of {cid}"), output_file=out)
            check_signer(signed, signer)
            await insert("summary", name, signed, visibility="public", content_sha256=tr.sha256_hex(data))
            if prev:
                node = ts.attest(tr.supersedes_input(prev["envelope_hash"], signed["envelopeHash"], signer))
                check_signer(node, signer)
                await insert("supersession", prev["subject"], node, visibility="public",
                             target_hash=prev["envelope_hash"])
            print(f"[typed] summary {name}: {signed['envelopeHash']}" + (f", superseding {prev['subject']}" if prev else ""))
    return True


# ── notebooks and the public host ─────────────────────────────────────────────

def host_cli(*args: str) -> str:
    done = subprocess.run(["typedstandards-host", *args], capture_output=True, text=True)
    if done.returncode != 0:
        raise Stop(f"typedstandards-host {' '.join(args)} exited {done.returncode}:\n"
                   f"{done.stdout}{done.stderr}")
    return done.stdout


async def public_records() -> list[dict]:
    if not await table_exists():
        return []
    return await PostgresModelAsync.select_safe(
        """SELECT envelope_hash, kind, subject, signed, created_at FROM typed_record
            WHERE visibility = 'public' AND kind NOT IN ('supersession', 'withdrawal')
            ORDER BY created_at, envelope_hash""")


def build_host(records: list[dict], out: Path) -> str:
    """host.json from the public records, then host-core's build and its offline
    verify. Returns verify's output."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "signed").mkdir()
        entries = []
        (work / "attest").mkdir()
        for r in records:
            signed = json.loads(r["signed"])
            ext = signed["package"].get("extensions", {}).get(tr.EXTENSION_KEY, {})
            name = tr.host_name(r["kind"], r["subject"], r["created_at"], r["envelope_hash"])
            (work / "signed" / f"{name}.signed.json").write_text(r["signed"])
            # A public record carries the lifecycle nodes aimed at it (a newer summary
            # superseding it): the record stays served and verifiable, and says so.
            attest = []
            for i, a in enumerate(r.get("attestations") or [], 1):
                path = f"attest/{name}-{i}.json"
                (work / path).write_text(a)
                attest.append(path)
            entries.append({"name": name, "signed": f"signed/{name}.signed.json",
                            "title": ext.get("title") or (f"Contract {r['subject']} as Databook served it"
                                                          if r["kind"] == "contract-snapshot" else r["subject"]),
                            "role": r["kind"],
                            "attestations": attest})
        (work / "host.json").write_text(json.dumps(tr.host_manifest(
            entries, "Built by api/sign_typed_records.py from typed_record; do not edit."), indent=2))
        host_cli("build", "--manifest", str(work / "host.json"), "--out", str(out))
        host_cli("check", "--manifest", str(work / "host.json"), "--out", str(out))
        return host_cli("verify", "--out", str(out))


async def run_host(apply: bool) -> None:
    records = await public_records()
    for r in records:
        r["attestations"] = [a["signed"] for a in await PostgresModelAsync.select_safe(
            """SELECT signed FROM typed_record WHERE kind IN ('supersession', 'withdrawal')
                AND target_hash = $1 ORDER BY created_at""", [r["envelope_hash"]])]
    if not records:
        print("[typed] host: no public records yet; nothing to serve")
        return
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "typed"
        report = build_host(records, out)
        print(report.strip())
        if not apply:
            print(f"[typed] host: dry run built and verified {len(records)} records; served directory untouched")
            return
        HOST_DIR.mkdir(parents=True, exist_ok=True)
        for src in out.rglob("*"):
            if src.is_file():
                dst = HOST_DIR / src.relative_to(out)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
    (HOST_DIR / "verify-output.txt").write_text(report)
    print(f"[typed] host: {len(records)} records served from {HOST_DIR} at {tr.HOST_ORIGIN}/")


def load_spec(path: str) -> dict:
    spec_path = (HERE / path) if not Path(path).is_absolute() else Path(path)
    spec = json.loads(spec_path.read_text())
    for key in ("name", "title", "notebook", "inputs", "prompt"):
        if not spec.get(key):
            raise Stop(f"{spec_path}: missing {key}", 2)
    if not all(u.startswith(tr.API_ORIGIN + "/") for u in spec["inputs"]):
        raise Stop(f"{spec_path}: every input must be a public {tr.API_ORIGIN} URL, so a reader can refetch it", 2)
    spec["notebook_path"] = spec_path.parent / spec["notebook"]
    return spec


async def run_notebook(spec_file: str, apply: bool) -> None:
    spec = load_spec(spec_file)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    name = f"{spec['name']}-{stamp}"
    source = spec["notebook_path"].read_bytes()
    if await table_exists() and await PostgresModelAsync.select_safe(
            "SELECT 1 FROM typed_record WHERE subject = $1 LIMIT 1", [name]):
        raise Stop(f"{name} is already signed: one run of a notebook per day (its record name is the date)")
    ts = wrapper()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        pins = []
        for i, url in enumerate(spec["inputs"], 1):
            pinned = ts.pin(url, save=work / f"input-{i}.json")
            pins.append(pinned.entry)
            print(f"[typed] pinned input-{i}.json: {pinned.entry['arguments']['bytes']} bytes, "
                  f"sha256 {pinned.entry['arguments']['sha256'][:16]}…")
        (work / "notebook.ipynb").write_bytes(source)
        run = subprocess.run(["jupyter", "nbconvert", "--to", "notebook", "--execute",
                              "--ExecutePreprocessor.timeout=600", "--output", "executed.ipynb",
                              "notebook.ipynb"], cwd=work, capture_output=True, text=True)
        if run.returncode != 0:
            raise Stop(f"the notebook failed to run:\n{run.stderr[-3000:]}")
        print(f"[typed] executed {spec['notebook']} over {len(pins)} pinned inputs")
        if not apply:
            print(f"[typed] notebook: dry run; would sign {len(pins)} retrieval records and {name}")
            return
        load_seed()
        await ensure_schema()
        expected = await our_signer()
        retrievals = []
        for i, entry in enumerate(pins, 1):
            r_name = f"{name}-input-{i}"
            signed = ts.sign(tr.retrieval_input(r_name, entry, f"{spec['title']}, input {i}"),
                             output_file=work / f"input-{i}.json")
            expected = check_signer(signed, expected)
            await insert("retrieval", r_name, signed, visibility="public",
                         content_sha256=entry["arguments"]["sha256"])
            retrievals.append(signed["envelopeHash"])
        signed = ts.sign(tr.notebook_input(name, spec["prompt"], retrievals,
                                           hashlib.sha256(source).hexdigest(), spec["title"]),
                         output_file=work / "executed.ipynb")
        check_signer(signed, expected)
        await insert("notebook", name, signed, visibility="public",
                     content_sha256=tr.sha256_hex((work / "executed.ipynb").read_bytes()))
        print(f"[typed] signed {name}: {signed['envelopeHash']}")
    await run_host(apply=True)


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=["snapshots", "opinions", "reviews", "summaries", "notebook", "host", "nightly"])
    ap.add_argument("spec", nargs="?", help="notebook spec (typed/notebooks/<name>.json)")
    ap.add_argument("--apply", action="store_true", help="sign and store (default: dry run)")
    args = ap.parse_args()
    if (args.what == "notebook") != bool(args.spec):
        ap.error("a spec is given with `notebook`, and only with it")
    try:
        public_changed = False
        if args.what in ("snapshots", "nightly"):
            public_changed = await run_snapshots(args.apply)
        if args.what in ("opinions", "nightly"):
            await run_opinions(args.apply)
        if args.what in ("reviews", "nightly"):
            await run_reviews(args.apply)
        if args.what in ("summaries", "nightly"):
            public_changed = await run_summaries(args.apply) or public_changed
        if public_changed:
            await run_host(apply=True)
        if args.what == "notebook":
            await run_notebook(args.spec, args.apply)
        if args.what == "host":
            await run_host(args.apply)
    except Stop as e:
        print(f"[typed] ERROR: {e}", file=sys.stderr)
        return e.code
    finally:
        await PostgresModelAsync.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
