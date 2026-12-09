"""Turn recorded review decisions into seed rows — Phase 1 of the review app.

    docker compose exec -T api python export_review_decisions.py program-names
    docker compose exec -T api python export_review_decisions.py program-names \
        --emit api/seed/program_curated.csv
    docker compose exec -T api python export_review_decisions.py program-names \
        --mark-exported api/seed/program_curated.csv
    docker compose run --rm --no-deps api python export_review_decisions.py \
        org-matching --apply-live

⭐ SINCE 2026-10-08 THIS IS THE HAND PATH, NOT THE ONLY ONE. A decision on
org-matching applies to its crosswalk when it is recorded; a daily workflow
(.github/workflows/review-seed-pr.yml) opens the seed PR through
/review/seed-sync/*, which calls `sync_plan` / `sync_mark` / `record_pr` below
with MAIN's seed content — the same collect -> emit_plan -> appended_text path
as --emit, so the two cannot drift. The box still holds no write credential:
the workflow commits, with GitHub's token. The steps below stay valid by hand.

⚠ NO `> file` REDIRECT. `--emit` writes the seed itself — see below for why the
redirect was a data-loss bug rather than a style choice.

⚠⚠ WHY THIS IS A SCRIPT AND NOT A BUTTON. The box's deploy key is READ-ONLY —
measured, `git push --dry-run` on prod is refused. So the app cannot commit, and
that is the design rather than an obstacle (docs/REVIEW-APP-SCOPE.md §6.2): every
curated change still passes code review, and no web-facing process holds a
credential that can write to the repository. This writes the seed; a human reads
the diff and commits it.

HOW IT IS MEANT TO BE RUN, and the ORDER MATTERS
================================================
    1. ... --emit api/seed/program_curated.csv         WRITES that file
    2. git diff                                        read it
    3. commit, open a PR, merge
    4. ... --mark-exported api/seed/program_curated.csv   only now, and NAMING
                                                          the seed you exported

Step 4 may run before OR after the builder that applies the seed is re-run.
After it, a decided item is applied and drops out of the queue, so its decision
reads as an orphan; one whose row is in the seed ("landed", Queue.in_seed) is
still marked. (2026-10-08: five NYCHA decisions could not be marked after the
crosswalk rebuild and needed a hand-written UPDATE.) ⚠ Marking CHECKS the seed:
a decision whose row is not in the named seed is refused, never marked on trust.

⚠⚠ STEP 4 IS PER-SEED, NOT PER-QUEUE. This queue writes accepts to
`program_curated.csv` and rejects to `program_name_rejected.csv`, and `--emit`
handles ONE file per run. A bare `--mark-exported` used to mark every pending
decision, so exporting one file and then marking would mark the OTHER file's
decisions exported without them ever being written — lost, and invisible,
because the queue then stops offering them. It now refuses when the pending
decisions span more than one seed, and tells you which.

⚠⚠ STEP 4 IS SEPARATE ON PURPOSE AND MUST NOT BE FOLDED INTO STEP 1. If a
decision were marked exported before the commit landed, a failed or abandoned
PR would leave it looking exported while absent from the seed — silently lost,
and invisible because the queue would stop offering it. Marking is therefore an
explicit second invocation, after the change is actually in git.

⚠ `--emit` REWRITES the seed in place: existing content byte-identical, with new
rows appended. It does not rewrite curated prose — an item that already has a row
is REFUSED with its name, because merging a changed decision into hand-written
reasoning is a judgement a script should not make.

⚠⚠ IT USED TO PRINT FOR A `> seed.csv` REDIRECT, AND THAT WAS A DATA-LOSS BUG.
`api/seed` was BAKED INTO THE IMAGE, so `--emit X > X` read the container's copy
and wrote the host's — two different files. The container's went stale the moment
rows were committed and stayed stale until the next api rebuild, so a SECOND
export would have silently dropped the first one's rows. The length guard could
not catch it either: it compared the output against the same stale copy it had
read. Fixed at both ends — `api/seed` is bind-mounted from the checkout
(docker-compose.yml) so there is one file, and the write goes to the file that
was read, atomically. Do not reintroduce the redirect.
"""
import argparse
import asyncio
import csv
import io
import re
import os
import sys

import asyncpg

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))

try:
    import dbcreds
    import reviewqueue as rq
except ImportError:                                     # pragma: no cover
    from modules import dbcreds
    from modules import reviewqueue as rq

from config import Config

API_DIR = os.path.dirname(os.path.abspath(__file__))


def seed_full_path(rel_path):
    """Resolve a queue's declared seed path in BOTH layouts.

    ⚠⚠ THIS WAS THE WORST BUG IN THIS SCRIPT AND IT DESTROYED DATA IN TESTING.
    Queues declare their seed as a REPO-relative path (`api/seed/x.csv`), but in
    the api container the tree is rooted at `/app`, so there is no `/app/api`.
    The first version joined against `dirname(dirname(__file__))` — which inside
    the container is `/` — and looked for `/api/seed/program_curated.csv`. That
    does not exist, so the existing content read as EMPTY and `--emit` printed
    only the new rows: the documented `--emit … > seed.csv` would have replaced
    13 curated decisions and every comment block with two lines.

    It failed in the reassuring direction — no error, plausible output — which is
    this repo's oldest defect class. Strip a leading `api/` and resolve against
    the api directory, which is correct in the container and in a checkout.
    """
    rel = rel_path.replace("\\", "/")
    if rel.startswith("api/"):
        rel = rel[len("api/"):]
    return os.path.join(API_DIR, rel)


def _seed_lines(rel_path):
    """The seed file's existing lines, and the keys already present in it.

    ⚠ Read as TEXT, not parsed and rewritten. These files carry comment blocks
    that explain every judgement in them, and a csv round-trip would strip them.

    ⚠⚠ A MISSING FILE RAISES rather than returning empty. An empty read is
    indistinguishable from a correct one to a shell redirect, and the redirect is
    the documented usage — so "I could not find it" must never be able to look
    like "it had nothing in it".
    """
    full = seed_full_path(rel_path)
    if not os.path.exists(full):
        raise SystemExit(
            f"refusing to emit: {rel_path} was not found at {full}. Emitting "
            f"would print only the new rows, and the documented redirect would "
            f"then overwrite the seed with them.")
    text = io.open(full, encoding="utf-8").read()
    return text.splitlines(), seed_keys(text, placeholder_for(rel_path))


def seed_keys(text, placeholder=None):
    """The first-column keys a seed's text already holds (comments and the
    header skipped), lowercased. Shared by the hand export and the daily seed
    PR, which passes MAIN's text rather than the box's file. A PLACEHOLDER row
    (`placeholder(row)` true: publisher-cases' `review` rows) holds no decision,
    so its key is not "already present": a decision replaces it (placed_text)."""
    keys = set()
    for row in _data_rows(text):
        if row and row[0].strip() and row[0].strip() not in ("name", "program_slug") \
                and not (placeholder and placeholder(row)):
            keys.add(row[0].strip().lower())
    return keys


def placeholder_for(rel_path):
    """The placeholder test of the queues writing `rel_path` (Queue.placeholder_row), or
    None when no queue declares one (every other seed: append only, as before)."""
    preds = []
    for q in rq.REGISTRY.values():
        pred = getattr(q, "placeholder_row", None)
        if pred is not None and getattr(q, "seed_path", "") == rel_path:
            preds.append(pred)
    return (lambda row: any(p(row) for p in preds)) if preds else None


def _fold(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def placed_text(text, new_lines, rel_path="seed", placeholder=None):
    """`text` with each new row REPLACING the placeholder row for its key (folded), in
    place and in that line's own ending, and every other new row appended
    (appended_text). Returns (out, lines before, lines after).

    ⚠ A seed whose rows are ONE PER KEY (license_family_publisher.csv: test_publishers.py)
    cannot take a decision appended beside its `review` placeholder. Only a placeholder
    row is ever replaced; every other byte is kept, and the line count may only grow."""
    if placeholder is None:
        return appended_text(text, new_lines, rel_path)
    by_key = {}
    for line in new_lines:
        row = next(csv.reader([line]), [])
        if row and row[0].strip():
            by_key.setdefault(_fold(row[0]), line)
    replaced, out = set(), []
    for raw in text.split("\n"):
        body = raw[:-1] if raw.endswith("\r") else raw
        if body.strip() and not body.lstrip().startswith("#"):
            row = next(csv.reader([body]), [])
            k = _fold(row[0]) if row else ""
            if k in by_key and k not in replaced and placeholder(row):
                raw = by_key[k] + ("\r" if raw.endswith("\r") else "")
                replaced.add(k)
        out.append(raw)
    mid = "\n".join(out)
    before = len(text.splitlines())
    if len(mid.splitlines()) != before:
        raise SystemExit(f"refusing to emit: replacing placeholders changed the line count of {rel_path}")
    rest = [l for l in new_lines
            if _fold(next(csv.reader([l]), [""])[0]) not in replaced]
    if not rest:
        return mid, before, before
    out_text, _b, after = appended_text(mid, rest, rel_path)
    return out_text, before, after


def _data_rows(text):
    # ⚠ One stream, never line by line: csv.reader fed separate lines splits a quoted
    # field with a line break into two rows (review 2026-11-14 L24).
    kept = "\n".join(l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#"))
    return [r for r in csv.reader(io.StringIO(kept)) if r]


def _ending(text):
    """The line ending the seed's DATA rows use (comment lines may differ: the
    NYCHA seed has LF comments and CRLF rows)."""
    data = [l for l in text.split("\n") if l.strip() and not l.lstrip().startswith("#")]
    crlf = sum(1 for l in data if l.endswith("\r"))
    return "\r\n" if data and crlf * 2 >= len(data) else "\n"


def append_rows(rel_path, new_lines):
    """Append `new_lines` (already-formatted CSV lines) to the seed, keeping every
    existing byte. Returns (lines before, lines after).

    ⚠⚠ BYTE-PRESERVING. This rewrote the file as `"\n".join(splitlines())`,
    which turned the NYCHA seed's 214 CRLF rows into LF: a 5-row export became
    a 230-line diff (2026-10-08), and a reviewer reading that diff cannot see
    which rows changed. New rows take the data rows' own ending.

    ⚠ Atomic: same directory, so os.replace cannot leave a half-written seed if
    this is interrupted; and it writes the file it read (see the redirect note
    in main)."""
    target = seed_full_path(rel_path)
    with io.open(target, encoding="utf-8", newline="") as fh:
        text = fh.read()
    out, before, after = placed_text(text, new_lines, rel_path, placeholder_for(rel_path))
    tmp = target + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(out)
    os.replace(tmp, target)
    return before, after


def appended_text(text, new_lines, rel_path="seed"):
    """`text` with `new_lines` appended, every existing byte kept, new rows in
    the data rows' own line ending. Returns (out, lines before, lines after).
    ⚠ Refuses (SystemExit) to emit anything shorter than, or not starting
    with, what it read. The ONE implementation for the hand export (which
    writes the file) and the daily seed PR (which returns it)."""
    before = len(text.splitlines())
    end = _ending(text)
    if text and not text.endswith("\n"):
        text += end
    out = text + "".join(l + end for l in new_lines)
    after = len(out.splitlines())
    # ⚠ Cheap assertion: an emit must be strictly LONGER than the file it
    # replaces, and must start with every byte it read.
    if after < before or not before or not out.startswith(text):
        raise SystemExit(
            f"refusing to emit: read {before} existing line(s) from {rel_path}, "
            f"which cannot be right — writing this would truncate the seed.")
    return out, before, after


def emit_plan(pending, rel_path, present):
    """Which of `pending`'s rows go into `rel_path`, given the keys it already
    holds: (new csv lines, refused [(item_id, key)], emitted [the pending
    entries that contributed]). ⚠ An item whose key is already present is
    REFUSED, never merged: a changed decision against curated prose is a
    judgement for a person. Two pending decisions for ONE key (recorded under a
    source's old name and the merged queue) keep the NEWEST; the other is
    refused, so a seed never gets two rows for one key."""
    refused, taken, winners = [], {}, set()
    mine = [p for p in pending if p["path"] == rel_path]
    # decide the winners newest first ...
    for i, p in sorted(enumerate(mine), key=lambda t: t[1].get("decided_at") or "", reverse=True):
        keys = [str(r[0]).strip().lower() for r in p["rows"]]
        clash = [k for k in keys if k in present or k in taken]
        if clash:
            refused.extend((p["item_id"], k) for k in clash)
            continue
        taken.update((k, p["item_id"]) for k in keys)
        winners.add(i)
    # ... and write them in the export's own (item) order, as before
    emitted = [p for i, p in enumerate(mine) if i in winners]
    new = [_csv_line(r) for p in emitted for r in p["rows"]]
    return new, refused, emitted


def _csv_line(row):
    # ⚠ Written with a REAL line terminator, then trimmed (review 2026-11-14 L24): with
    # lineterminator="" the csv module does not quote a field holding a line break, so a
    # multi-line note was emitted unquoted, as two broken seed rows.
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerow([("" if c is None else str(c))
                                                     for c in row])
    out = buf.getvalue()
    return out[:-2] if out.endswith("\r\n") else out


async def collect(conn, queue_name, seed_rows_of=None):
    """(queue, pending, skipped, orphans, landed). `seed_rows_of(path)` says
    which seed decides "landed": the box's file by default; the daily seed PR
    passes main's."""
    seed_rows_of = seed_rows_of or rq._seed_rows_of
    q = rq.REGISTRY.get(queue_name)
    if not q:
        raise SystemExit(f"unknown queue {queue_name!r}; "
                         f"expected one of {sorted(rq.REGISTRY)}")
    items = {i.item_id: i for i in await q.fetch(conn, limit=20000)}
    decisions = await rq.decisions_for(conn, queue_name)
    links = await rq.links_for(conn, queue_name)

    pending, skipped, orphans, landed = [], [], [], []
    for item_id, d in sorted(decisions.items()):
        if d["exported"]:
            skipped.append((item_id, "already exported"))
            continue
        item = items.get(item_id)
        if item is None:
            # The item is gone. If its seed already records THIS decision, the
            # seed was merged and applied (a rebuild drops a decided item from the
            # queue): it LANDED, and --mark-exported may mark it.
            try:
                path = q.seed_path_for(d["verb"], item_id)
            except ValueError:
                path = ""
            # ⚠ The seed must hold THE ANSWER the decider gave, not only a row of the same
            # kind (review 2026-11-20 L23): a YES on supplier B whose seed row is a YES on A
            # was marked exported and never emitted. `want` is the row this decision would
            # have written from what its decider was shown; None where the queue cannot
            # build it (an unbound decision, a queue keyed otherwise): key and kind, as before.
            landed_rows = getattr(q, "landed_rows", None)
            want = landed_rows(item_id, d["verb"],
                               d.get("seen") if (d.get("proposal_sig") or "").strip() else None) \
                if landed_rows else None
            if path and q.in_seed(item_id, d["verb"], seed_rows_of(path), want=want):
                landed.append({"item_id": item_id, "verb": d["verb"], "path": path,
                               "rows": [], "want": want, "actor": d["actor"], "sources": 0,
                               "landed": True, "decided_at": d.get("decided_at")})
                continue
            # ⚠ A decision whose candidate no longer exists and that no seed
            # records. NOT dropped silently: the generator may have moved, and a
            # decision the export cannot place is exactly the thing that would
            # vanish unnoticed. Never marked.
            orphans.append(item_id)
            continue
        # ⚠ BOUND TO WHAT THE DECIDER SAW (review 2026-11-20 M16). A decision recorded
        # with a proposal_sig exports only while the item still proposes the value its
        # decider was shown (`seen`). A rebuild that moved the candidate (a YES on
        # supplier X, the row now proposing Y) makes it an ORPHAN: reported, never
        # emitted, never marked. Writing the row from the item's CURRENT proposal put
        # a YES for a supplier nobody looked at into the seed. A decision from before
        # decisions carried what they were shown (no sig) cannot be checked here.
        sig = (d.get("proposal_sig") or "").strip()
        if sig and rq.seen_text(getattr(item, "proposal_value", None)) != d.get("seen"):
            print(f"cannot export {item_id}: decided on {d.get('seen')!r}, the item now "
                  f"proposes {getattr(item, 'proposal_value', None)!r}; decide it again",
                  file=sys.stderr)
            orphans.append(item_id)
            continue
        # ⚠ An UNBOUND YES (recorded before 2026-11-14, nothing says what it was shown)
        # cannot be checked, so it is an orphan too (owner's call via the coordinating
        # session, review 2026-11-20 M16), as apply_recorded already refuses to re-apply
        # it. An unbound NO or amend still exports: a NO only holds a candidate back.
        if not sig and d["verb"] == rq.ACCEPT:
            print(f"cannot export {item_id}: decided before 2026-11-14 without a record of "
                  f"what was shown: decide it again", file=sys.stderr)
            orphans.append(item_id)
            continue
        decision = rq.Decision(item_id=item_id, verb=d["verb"],
                               value=d["value"], note=d["note"] or "",
                               actor=d["actor"], proposal_sig=sig,
                               seen=d.get("seen") if sig else None)
        # ⭐ ONLY FLAGGED LINKS BECOME Source CLAUSES. The reviewer picks; an
        # export that published every link would put leads behind a provenance
        # claim about a named City program.
        clauses = rq.source_clauses(links.get(item_id, []))
        try:
            rows = q.seed_rows(item, decision)
        except ValueError as exc:
            # ⚠ ONE item that cannot be serialized (a YES with no id) must not
            # stop the queue's other decisions from exporting: it is reported as
            # an orphan, loudly, and never marked.
            print(f"cannot export {item_id}: {exc}", file=sys.stderr)
            orphans.append(item_id)
            continue
        if clauses:
            rows = [list(r) for r in rows]
            # The note is the LAST column in both seed shapes.
            for r in rows:
                note = (r[-1] or "").rstrip()
                r[-1] = (note + " " if note else "") + " ".join(clauses)
        pending.append({"item_id": item_id, "verb": d["verb"],
                        # per ITEM: a merged queue's sources each have their own seed
                        "path": q.seed_path_for(d["verb"], item_id), "rows": rows,
                        "actor": d["actor"], "sources": len(clauses),
                        "decided_at": d.get("decided_at")})
    return q, pending, skipped, orphans, landed


def unmarked_rows(q, to_mark, text):
    """The decisions about to be marked that the seed's `text` does NOT hold.

    ⚠⚠ THE DAILY SYNC'S CHECK (`_in_text`), not a first-column lookup. Matching
    only the key marked a decision exported when the seed held an OLDER answer
    for the same key (a reviewer changed their mind after the seed PR: reviewqueue
    resets exported_at), so the new answer was never offered again. Every row
    the decision would write must be there VERBATIM; a landed decision is
    re-checked the same way (its queue can tell from the id)."""
    return [p["item_id"] for p in to_mark if not _in_text(q, p, text)]


async def mark_checked(conn, q, to_mark):
    """Mark `to_mark` exported, each only if it is STILL the decision that was
    checked: `exported_at IS NULL AND decided_at = <as read>` (sync_mark's
    guard). A decision changed between the read and the write is left
    unexported, and returned, so the queue keeps offering it.
    Returns (marked item ids, item ids left unmarked)."""
    import datetime as _dt
    marked, changed = [], []
    async with conn.transaction():
        for p in to_mark:
            if not p.get("decided_at"):
                changed.append(p["item_id"])
                continue
            done = await conn.fetchval(
                "UPDATE review_decision SET exported_at = now() "
                " WHERE queue = $1 AND item_id = $2 AND decided_at = $3 AND exported_at IS NULL "
                "RETURNING 1", q.name, p["item_id"],
                _dt.datetime.fromisoformat(p["decided_at"]))
            (marked if done else changed).append(p["item_id"])
    return marked, changed


def marking_plan(pending, arg):
    """Which pending decisions a --mark-exported run may mark, or refuse.

    ⚠⚠ EXTRACTED SO IT CAN BE TESTED WITH REAL INPUTS. The bug this replaces —
    `--emit` is per-seed while marking was per-queue — was invisible to every
    source scan in test_review_export.py, because nothing about it shows up in a
    string the file contains. It is control flow, so it needs a callable.

    `arg` is True for a bare `--mark-exported`, or the seed path it names.
    Returns (to_mark, remaining, target); raises SystemExit to refuse.
    """
    paths = sorted({p["path"] for p in pending})
    target = arg if isinstance(arg, str) else None

    # ⚠⚠ REFUSE rather than guess. Marking every pending decision when only one
    # seed was exported is exactly how a decision ends up looking exported while
    # absent from the seed — lost, and invisible, because the queue then stops
    # offering it.
    if target is None and len(paths) > 1:
        detail = "\n".join(
            f"    {pa}   ({sum(1 for p in pending if p['path'] == pa)} "
            f"decision(s))" for pa in paths)
        raise SystemExit(
            "refusing to mark: these decisions span more than one seed, and "
            "--emit writes one at a time.\n" + detail +
            "\n  Export and commit each, then mark each: "
            "--mark-exported <that seed path>")
    if target is not None and target not in paths:
        raise SystemExit(
            f"refusing to mark: no pending decision belongs in {target!r}. "
            f"Pending seeds are: {', '.join(paths)}")

    to_mark = [p for p in pending if target is None or p["path"] == target]
    return to_mark, len(pending) - len(to_mark), target or paths[0]


# ---------------------------------------------------------------------------
# THE DAILY SEED PR (owner, 2026-10-08): .github/workflows/review-seed-pr.yml
# calls these through /review/seed-sync/* with MAIN's seed content. Same
# collect -> emit_plan -> appended_text path as --emit above; nothing forked.
# ---------------------------------------------------------------------------

def seed_backed_queues():
    """Every queue whose decisions land in a version-controlled seed, the hidden
    match sources included (decisions recorded under their names before
    2026-10-08 are theirs to export)."""
    return [q for q in rq.REGISTRY.values() if getattr(q, "seed_in_git", False)]


def seed_paths():
    """Every seed file a seed-backed queue writes, repo-relative."""
    out = set()
    for q in seed_backed_queues():
        for src in (getattr(q, "sources", None) or {q.name: q}).values():
            for verb in getattr(src, "verbs", ()):
                if verb in rq.SEEDING_VERBS:
                    out.add(src.seed_path_for(verb))
            # A seed chosen per ITEM (license-replacements: a person's suggestion goes to
            # its own seed) is declared by the queue, since no verb alone names it.
            out.update(getattr(src, "extra_seed_paths", ()))
    return sorted(p for p in out if p)


def _in_text(q, p, text):
    """Does `text` (a seed's content) hold THIS decision? A queue that can tell
    from the id (MatchQueue: key AND kind of answer) says so; otherwise every
    row the decision would write must be there VERBATIM — a row for the same
    key saying something else is a conflict, never a mark."""
    rows = _data_rows(text)
    if rq._can_tell(q):
        # ⚠ The rows the decision writes go WITH it (review 2026-11-14 M6): a queue
        # that compared only key and kind of answer marked a CHANGED decision exported
        # when the seed held the older answer. A landed decision (its item gone) has
        # no rows: it is checked against the row collect() built from what its decider
        # was shown (`want`, review 2026-11-20 L23), or by key and kind when it has none.
        if p["rows"]:
            return q.in_seed(p["item_id"], p["verb"], rows, want=p["rows"])
        return q.in_seed(p["item_id"], p["verb"], rows, want=p.get("want"))
    # Parsed rows, never physical lines: a quoted note with a line break spans two
    # lines and never matched one (review 2026-11-14 L24: such a decision could never
    # be marked exported).
    have = {tuple(r) for r in rows}
    return bool(p["rows"]) and all(
        tuple("" if c is None else str(c) for c in r) in have for r in p["rows"])


async def _sync_collect(conn, seeds):
    """Every seed-backed queue's pending + landed decisions, each tagged with its
    queue and whether main's seed (in `seeds`) already holds it."""
    out, orphans, errors = [], [], []
    for q in seed_backed_queues():
        try:
            # ⚠ Its own (sub)transaction: one queue's failing query must not
            # abort the reads of the queues after it.
            async with conn.transaction():
                _q, pending, _skipped, orph, landed = await collect(
                    conn, q.name, seed_rows_of=lambda path: _data_rows(seeds.get(path) or ""))
        except (Exception, SystemExit) as exc:          # noqa: BLE001 - reported, not fatal
            errors.append(f"{q.name}: {type(exc).__name__}: {exc}")
            continue
        orphans += [f"{q.name}:{o}" for o in orph]
        for p in pending + landed:
            p["queue"] = q.name
            text = seeds.get(p["path"])
            p["in_main"] = text is not None and _in_text(q, p, text)
            out.append(p)
    return out, orphans, errors


def _public(p):
    return {k: p.get(k) for k in ("queue", "item_id", "verb", "actor", "decided_at", "path")}


async def sync_plan(conn, seeds):
    """READ-ONLY. {path: main's content} in; per seed, the content the daily PR
    commits (main's bytes + the new rows), the decisions it carries, the ones
    main already holds (to mark), and every refusal and orphan, out."""
    entries, orphans, errors = await _sync_collect(conn, seeds)
    markable = [_public(p) for p in entries if p["in_main"]]
    waiting = [p for p in entries if not p["in_main"] and not p.get("landed")]
    files, carried, refused = {}, [], []
    for path in sorted({p["path"] for p in waiting}):
        text = seeds.get(path)
        if text is None:
            errors.append(f"{path}: main's content was not sent, so nothing for it is emitted")
            continue
        ph = placeholder_for(path)
        new, refusals, emitted = emit_plan(waiting, path, seed_keys(text, ph))
        refused += [{"item_id": i, "key": k, "path": path,
                     "reason": "the seed already has a row for this key saying something else: "
                               "merge it by hand"} for i, k in refusals]
        if not new:
            continue
        try:
            content, before, after = placed_text(text, new, path, ph)
        except SystemExit as exc:
            errors.append(str(exc))
            continue
        files[path] = {"content": content, "added": len(new), "lines_before": before,
                       "lines_after": after}
        carried += [_public(p) for p in emitted]
    return {"files": files, "decisions": carried, "markable": markable,
            "refused": refused, "orphans": orphans, "errors": errors}


async def sync_mark(conn, seeds):
    """Mark exported every decision MAIN's seed holds (checked, never trusted),
    each only if it is still the decision that was checked (`decided_at`), so a
    change of mind between the check and the write is never marked."""
    import datetime as _dt
    entries, _orphans, errors = await _sync_collect(conn, seeds)
    marked = []
    async with conn.transaction():
        for p in entries:
            if not p["in_main"] or not p.get("decided_at"):
                continue
            done = await conn.fetchval(
                "UPDATE review_decision SET exported_at = now() "
                " WHERE queue = $1 AND item_id = $2 AND decided_at = $3 AND exported_at IS NULL "
                "RETURNING 1", p["queue"], p["item_id"],
                _dt.datetime.fromisoformat(p["decided_at"]))
            if done:
                marked.append(_public(p))
    return {"marked": marked, "still_pending": sum(1 for p in entries if not p["in_main"]),
            "errors": errors}


async def record_pr(conn, pr, decisions):
    """The daily workflow opened (or updated) seed PR `pr` carrying `decisions`:
    remember it on each, if it is still that decision and not yet exported."""
    import datetime as _dt
    n = 0
    async with conn.transaction():
        for d in decisions:
            done = await conn.fetchval(
                "UPDATE review_decision SET export_pr = $4, export_pr_at = now() "
                " WHERE queue = $1 AND item_id = $2 AND decided_at = $3 AND exported_at IS NULL "
                "RETURNING 1", d["queue"], d["item_id"],
                _dt.datetime.fromisoformat(d["decided_at"]), int(pr))
            n += 1 if done else 0
    return n


async def apply_live_all(conn):
    """Apply every recorded decision a live-capable source does not hold yet
    (reviewqueue.apply_recorded), then rewrite the derived files. The hand
    path for decisions recorded before this existed, or after a failed write."""
    merged = rq.REGISTRY.get("org-matching")
    out = {}
    async with conn.transaction():
        for src in merged.sources.values():
            out[src.name] = await rq.apply_recorded(conn, src)
    out["republished"] = await merged.republish(conn)
    return out


async def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("queue")
    ap.add_argument("--emit", metavar="SEED",
                    help="print one seed file in full, with new rows appended")
    # ⚠⚠ TAKES THE SEED IT IS MARKING FOR, because `--emit` is PER-PATH and this
    # was not. A queue can write to more than one seed — program-names sends
    # accepts to program_curated.csv and rejects to program_name_rejected.csv —
    # so emitting one file, committing it, then running a bare --mark-exported
    # marked the OTHER file's decisions exported without them ever being
    # written. Silently lost, and invisible, because the queue then stops
    # offering them. That is the same failure the step-4 warning above
    # describes, one grain down: the ORDER was right and the SCOPE was wrong.
    ap.add_argument("--mark-exported", nargs="?", const=True, default=False,
                    metavar="SEED",
                    help="⚠ ONLY after the rows are committed and merged. Takes "
                         "the seed path you exported; required when the pending "
                         "decisions span more than one seed")
    # ⚠ Writes the CROSSWALKS (and the NYCHA link file), never a seed or git.
    ap.add_argument("--apply-live", action="store_true",
                    help="apply recorded org-matching decisions the crosswalks do not "
                         "hold yet, and rewrite the NYCHA link file (queue must be org-matching)")
    args = ap.parse_args()

    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        if args.apply_live:
            if args.queue != "org-matching":
                raise SystemExit("--apply-live applies org-matching (its sources) only")
            out = await apply_live_all(conn)
            for k, v in out.items():
                print(f"[apply-live] {k}: {v}")
            return 0
        q, pending, skipped, orphans, landed = await collect(conn, args.queue)

        if args.emit:
            lines, present = _seed_lines(args.emit)
            new, refused, _emitted = emit_plan(pending, args.emit, present)
            # ⚠ Refusals go to STDERR, historically because a `> seed.csv`
            # redirect would swallow them. The redirect is gone (see below) but
            # stderr is still right: a silent refusal is a decision quietly not
            # exported.
            for item_id, key in refused:
                print(f"REFUSED {item_id}: {key!r} already has a row in "
                      f"{args.emit} — merge it by hand", file=sys.stderr)
            if not new:
                print(f"no new rows for {args.emit}", file=sys.stderr)
            if not lines:
                raise SystemExit(
                    f"refusing to emit: read 0 existing lines from {args.emit}, "
                    f"which cannot be right — writing this would truncate the seed.")

            # ⚠⚠ WRITES THE FILE IT READ, RATHER THAN PRINTING FOR A REDIRECT.
            # `--emit X > X` read X inside the container and wrote X on the
            # host, and those were DIFFERENT FILES: api/seed was baked into the
            # image, so the copy read went stale the moment rows were committed
            # and stayed stale until the next api rebuild. A second export would
            # then have silently dropped the first one's rows — and the length
            # guard above could not see it, because it compared against the same
            # stale copy. api/seed is now bind-mounted from the checkout
            # (docker-compose.yml) so there is ONE file; writing it in place is
            # what makes that structural rather than a convention.
            #
            # append_rows: atomic, byte-preserving, refuses to shorten.
            before, after = append_rows(args.emit, new)
            print(f"wrote {len(new)} new row(s) to {args.emit} "
                  f"({before} -> {after} lines). Read the diff, "
                  f"commit, THEN --mark-exported {args.emit}", file=sys.stderr)
            return 0

        # report mode
        print(f"[export] queue {q.name}")
        print(f"[export] {len(pending)} decision(s) ready, "
              f"{len(skipped)} already exported, {len(orphans)} orphaned")
        by_path = {}
        for p in pending:
            by_path.setdefault(p["path"], []).append(p)
        for path, ps in sorted(by_path.items()):
            print(f"\n  -> {path}   ({len(ps)} row group(s))")
            for p in ps:
                src = f"  +{p['sources']} source(s)" if p["sources"] else ""
                print(f"     {p['verb']:<7} {p['item_id']:<22} by {p['actor']}{src}")
                for r in p["rows"]:
                    print(f"       {_csv_line(r)[:150]}")
        if landed:
            print(f"\n  {len(landed)} decision(s) already in their seed (the queue no "
                  f"longer lists the item, e.g. after a rebuild): --mark-exported "
                  f"marks them: {[p['item_id'] for p in landed][:8]}")
        if orphans:
            # ⚠ Loud, not a footnote: a decision the export cannot place is the
            # one that disappears without anyone noticing.
            print(f"\n  ⚠ {len(orphans)} decision(s) name a candidate that no "
                  f"longer exists or is no longer the one proposed: {orphans[:8]}")
        if not pending:
            print("\n  nothing to export.")
        else:
            print(f"\n  next: --emit <seed path> > <that file>, read the diff, "
                  f"commit, THEN --mark-exported")

        if args.mark_exported:
            if not pending and not landed:
                print("\n[export] nothing to mark.")
                return 0
            to_mark, remaining, where = marking_plan(pending + landed, args.mark_exported)
            # ⚠ Verified, never trusted: every decision marked must have its row in
            # the seed it is marked for, or it would read as exported while absent.
            missing = unmarked_rows(q, to_mark, "\n".join(_seed_lines(where)[0]))
            if missing:
                raise SystemExit(
                    f"refusing to mark: {len(missing)} decision(s) are not in "
                    f"{where} as recorded (no row, or a row saying something "
                    f"else): {missing[:8]}. Is the seed PR merged and pulled?")
            marked, changed = await mark_checked(conn, q, to_mark)
            print(f"\n[export] marked {len(marked)} decision(s) exported "
                  f"for {where}.")
            if changed:
                print(f"[export] ⚠ {len(changed)} decision(s) changed since they "
                      f"were read and were NOT marked: {changed[:8]}")
            # ⚠ Say what is STILL unexported. A silent partial mark reads as a
            # completed export.
            if remaining:
                print(f"[export] {remaining} decision(s) in other seeds remain "
                      f"unexported.")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":                              # pragma: no cover
    Config.load(file=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "env.yaml"))
    sys.exit(asyncio.run(main()) or 0)
