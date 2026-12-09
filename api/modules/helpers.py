"""AI helpers: small AI features placed around the site (docs/AI-HELPERS-PLAN.md).

A helper is ONE entry here (what the api enforces: who may use it, its caps, its inputs, how
many refinements) and one in agent/helpers.py (what the chat service runs: its prompt and
tools). test_helpers.py pins that the two registries name the same helpers with the same
limits. A new helper is configuration plus its card renderer, never a new pipeline.

Switches (owner decisions 1 and 2, 2026-12-02), each off unless set:
  HELPERS=on          signed-in people may use the helpers (no `ai` grant needed)
  HELPERS_PUBLIC=on   signed-out readers too, behind Turnstile (failing closed without its secret)

Caps (decision 7: never counted against the `ai` grant's questions): per helper, a day, as rows
of `ask_public_usage` whose subject names the helper (`helper:<key>:person:<id>`,
`helper:<key>:device:<hmac>`, `helper:<key>:ip:<hmac>`), so every run's cost also reaches the
site's one daily ceiling (ask.SPENT_TODAY_SQL). Helpers stop at HELPERS_CEILING_SHARE of that
ceiling (default half), so a public helper cannot starve the chat.

Runs (`helper_run`, §5) are PRIVATE: REVOKEd from the open MCP's role and checked. A signed-out
run is deleted after RETENTION_DAYS unless it was rated (decision 5).

Dependency-free so tests load it by path.
"""
from __future__ import annotations

import os
import re
from typing import Optional

REQUEST_CHARS = 500
RETENTION_DAYS = 30
CEILING_SHARE_DEFAULT = 0.5

# No borough (the plan's §6.1 listed one): neither the title figures nor the postings carry a
# borough Databook can filter on, so asking for one would promise what the run cannot do.
EDUCATION = {
    "none": "No high school diploma",
    "high_school": "High school diploma or equivalent",
    "associate": "Associate degree or some college",
    "bachelor": "Bachelor's degree",
    "graduate": "Graduate degree",
}

HELPERS = {
    "job-finder": {
        "name": "Job finder",
        "purpose": "Suggest civil service titles and jobs for the work a person describes",
        "audience": ("signed_in", "public"),
        "caps": {"person": 20, "device": 5, "ip": 30},
        "max_refinements": 3,
        "max_cards": 8,
        "cards": "title",
        "refusal": "This box only suggests City job titles and postings for the work you describe.",
    },
}
KEY = r"^[a-z][a-z0-9-]{1,31}$"


def get(key: str) -> Optional[dict]:
    return HELPERS.get(key) if isinstance(key, str) else None


def _on(env: str) -> bool:
    return os.environ.get(env, "off").strip().lower() == "on"


def signed_in_on() -> bool:
    return _on("HELPERS")


def public_on() -> bool:
    return _on("HELPERS") and _on("HELPERS_PUBLIC")


def ceiling_share() -> float:
    raw = os.environ.get("HELPERS_CEILING_SHARE", "").strip()
    try:
        v = float(raw) if raw else CEILING_SHARE_DEFAULT
    except ValueError:
        return CEILING_SHARE_DEFAULT
    return min(max(v, 0.0), 1.0)


def cap(key: str, kind: str) -> int:
    """Runs a day for one kind of subject (person, device, ip). HELPER_<KEY>_<KIND> overrides it;
    a value that is not a whole number fails closed to the registry's."""
    h = HELPERS[key]
    env = f"HELPER_{key.upper().replace('-', '_')}_{kind.upper()}"
    raw = os.environ.get(env, "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return int(h["caps"][kind])


def subject(key: str, kind: str, value) -> str:
    """A usage row's subject: the helper, the kind, and the person id or an HMAC (never a raw
    device id or address: ask.subject_hash makes those)."""
    return f"helper:{key}:{kind}:{value}"


def clean_inputs(key: str, raw) -> dict:
    """The job finder's optional fields as stored, or ValueError in the reader's words."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("Those details could not be read.")
    out: dict = {}
    p = raw.get("min_pay")
    if p not in (None, ""):
        try:
            p = int(str(p).replace(",", "").replace("$", "").strip())
        except ValueError:
            raise ValueError("Type the lowest yearly pay as a whole number of dollars.")
        if not 0 <= p <= 500_000:
            raise ValueError("Type the lowest yearly pay as a number of dollars a year, up to 500,000.")
        out["min_pay"] = p
    e = raw.get("education")
    if e not in (None, ""):
        if e not in EDUCATION:
            raise ValueError("Pick your education from the list.")
        out["education"] = e
    x = raw.get("exam_ok")
    if x not in (None, ""):
        out["exam_ok"] = x in (True, "1", "true", "yes", 1)
    return out


def clean_request(text) -> str:
    """The request as the model sees it: whitespace folded, at most REQUEST_CHARS. ValueError
    when there is nothing to search for."""
    t = " ".join(str(text or "").split())
    if not t:
        raise ValueError("Describe the work you are looking for.")
    if len(t) > REQUEST_CHARS:
        raise ValueError(f"Keep it under {REQUEST_CHARS} characters.")
    return t


# ── the run store (§5) ──────────────────────────────────────────────────────

TABLES = ("helper_run",)
DDL = """
CREATE TABLE IF NOT EXISTS helper_run (
    id              BIGSERIAL PRIMARY KEY,
    helper          TEXT NOT NULL,
    charge_id       BIGINT UNIQUE,
    prompt_sha      TEXT,
    model           TEXT,
    request         TEXT NOT NULL,
    inputs          JSONB NOT NULL DEFAULT '{}'::jsonb,
    earlier         JSONB NOT NULL DEFAULT '[]'::jsonb,   -- the requests this one refines, oldest first
    refine_of       BIGINT,
    round           INT NOT NULL DEFAULT 1,
    outcome         TEXT NOT NULL CHECK (outcome IN ('answered', 'out_of_scope')),
    output          JSONB NOT NULL DEFAULT '{}'::jsonb,   -- the model's suggestions and note, grounded
    card_keys       TEXT[] NOT NULL DEFAULT '{}',          -- the suggestions that were real records, in order
    cost_usd        NUMERIC(10, 6),
    person_id       BIGINT,
    device_subject  TEXT,                                  -- a signed-out run's device, as the day's HMAC
    record_id       BIGINT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS helper_run_person ON helper_run (person_id, created_at DESC) WHERE person_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS helper_run_signed_out ON helper_run (created_at) WHERE person_id IS NULL;
"""

# Written once per charge: a settle's retry finds the run already there and returns it.
SAVE_RUN_SQL = """
INSERT INTO helper_run (helper, charge_id, prompt_sha, model, request, inputs, earlier, refine_of, round, outcome,
                        output, card_keys, cost_usd, person_id, device_subject, record_id)
VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7::jsonb, $8, $9, $10, $11::jsonb, $12::text[], $13, $14, $15, $16)
ON CONFLICT (charge_id) DO UPDATE SET record_id = coalesce(helper_run.record_id, EXCLUDED.record_id)
RETURNING id
"""
# The run a refinement continues: only the asker's own (the same person, or the same device today).
OWN_RUN_SQL = """
SELECT id, helper, request, earlier, round, card_keys FROM helper_run
WHERE id = $1 AND helper = $2 AND ((person_id IS NOT NULL AND person_id = $3) OR
                                   (person_id IS NULL AND $3::bigint IS NULL AND device_subject = $4))
"""
HELPER_SPENT_SQL = ("SELECT coalesce(sum(cost_usd), 0)::float8 AS spent FROM ask_public_usage "
                    "WHERE day = $1 AND subject LIKE 'helper:%'")
FAILED_TODAY_SQL = ("SELECT count(*)::int AS n FROM ask_ticket "
                    "WHERE day = $2 AND outcome = 'failed' AND mode = 'helper' AND subject = $1")
# Decision 5: a signed-out run is kept RETENTION_DAYS, longer only while a rating holds it.
EXPIRE_SQL = """
DELETE FROM helper_run h WHERE h.person_id IS NULL AND h.created_at < now() - make_interval(days => $1)
  {rated} RETURNING h.record_id
"""
EXPIRE_RATED_CLAUSE = "AND NOT EXISTS (SELECT 1 FROM ask_feedback f WHERE f.helper_run_id = h.id)"
EXPIRE_RECORDS_SQL = ("DELETE FROM answer_record WHERE id = ANY($1::bigint[]) AND person_id IS NULL "
                      "AND visibility = 'private' AND client LIKE 'helper:%'")
MINE_SQL = ("SELECT id, helper, request, round, outcome, card_keys, created_at FROM helper_run "
            "WHERE person_id = $1 ORDER BY created_at DESC LIMIT 100")
DELETE_MINE_SQL = "DELETE FROM helper_run WHERE id = $1 AND person_id = $2 RETURNING record_id"
FORGET_SQL = "DELETE FROM helper_run WHERE person_id = $1 RETURNING id"


SUGGESTION_KEY = re.compile(r"^[0-9A-Za-z]{1,8}$")


def answer_text(note: str, cards: list[dict], whys: dict) -> str:
    """What the private answer record keeps: the note and each card with its why line."""
    lines = [note.strip()] if note and note.strip() else []
    for c in cards:
        why = whys.get(c["code"])
        lines.append(f"- {c['title']} ({c['code']})" + (f": {why}" if why else ""))
    return "\n".join(lines) or "(no suggestions)"
