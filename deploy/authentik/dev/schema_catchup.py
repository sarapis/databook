"""Bring the harness's databook database up to the contracts table the loader
builds today. Run with the harness up:

    python3 deploy/authentik/dev/schema_catchup.py          # adds what is missing
    python3 deploy/authentik/dev/schema_catchup.py --check  # says what is missing, changes nothing

WHY. The harness `contracts` table is a hand copy of the local stack's (55,806
rows), and pipeline tables have no migrations: the loader DROPs and RENAMEs a
fresh table on every ingest, so a new column exists only after the next load.
The harness never loads, so when #607 added `pending_end_date` the api's
renewal-queue query failed there (UndefinedColumnError) and two checks broke
(2026-10-05). The columns come from the loader's own DDL (`_CONTRACTS_DDL` in
api/data_scheduler.py), never from a list typed here, so the next column added
there is caught too (api/tests/test_harness_schema_catchup.py).

What a catch-up writes is what a load would write for a contract with no
pending amendment: `row_end_date` = the contract's `end_date`; the other new
columns stay NULL. Harness only: prod gets its columns from the loader.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.realpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(HERE, "checks"))

# What a load writes into a new column, for a contract with nothing pending.
BACKFILL = {"row_end_date": "end_date"}


def loader_columns() -> list:
    """[(name, type)] from `_CONTRACTS_DDL` in api/data_scheduler.py, read as text
    (importing the scheduler would start its machinery)."""
    src = open(os.path.join(REPO, "api", "data_scheduler.py"), encoding="utf-8").read()
    m = re.search(r'_CONTRACTS_DDL\s*=\s*"""(.*?)"""', src, re.S)
    if not m:
        raise SystemExit("could not find _CONTRACTS_DDL in api/data_scheduler.py")
    cols = []
    for part in m.group(1).split(","):
        words = part.split()
        if len(words) >= 2:
            cols.append((words[0], " ".join(words[1:])))
    return cols


def psql(sql: str) -> str:
    from common import COMPOSE
    out = subprocess.run(COMPOSE + ["exec", "-T", "pg", "psql", "-U", "postgres", "-d", "databook",
                                    "-At", "-v", "ON_ERROR_STOP=1", "-c", sql],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(out.stderr.strip())
    return out.stdout.strip()


def main(check_only: bool) -> int:
    want = loader_columns()
    have = set(psql("SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'contracts'").split())
    if not have:
        raise SystemExit("the harness has no contracts table at all: copy it from the local stack first")
    missing = [(c, t) for c, t in want if c not in have]
    if not missing:
        print(f"contracts: up to date ({len(want)} loader columns)")
        return 0
    print("contracts is missing: " + ", ".join(c for c, _ in missing))
    if check_only:
        return 1
    stmts = [f"ALTER TABLE contracts ADD COLUMN IF NOT EXISTS {c} {t}" for c, t in missing]
    stmts += [f"UPDATE contracts SET {c} = {src} WHERE {c} IS NULL"
              for c, src in BACKFILL.items() if c in dict(missing)]
    psql("BEGIN; " + "; ".join(stmts) + "; COMMIT;")
    print(f"added {len(missing)} column(s); restart the harness api so it reads them")
    return 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv[1:]))
