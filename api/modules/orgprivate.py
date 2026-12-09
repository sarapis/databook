"""The organization register's PRIVATE columns, kept out of every public payload.

`wegov_orgs` is read with `SELECT *` / `org.*` by the public org endpoints
(/get/orgs/all, /agencies, /directory, /chart, /profile/{id}, the district lists and
/places), so every column the table gains is published unless it is named here.
Found 2026-11-14: /get/orgs/all served `internal_notes` (the editors' notes, edited only
through the gated /admin/orgs) and `airtable_id` (the legacy Airtable key) to anyone.
Nothing on the site renders either; the admin editor reads them from /admin/orgs.

Dependency-free so tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

PRIVATE_COLUMNS = ("internal_notes", "airtable_id")

# Columns kept out of public payloads because nobody has reviewed them, not because they
# are private. `tags`: the agencies' subject tags, legacy values from the retired Airtable
# base (158 of the 267 City Agencies, 15 values), written by no code and reviewed by no
# one, and many are wrong (Correction "Civic Services", Emergency Management "Social
# Services"). Owner, 2026-11-14: hidden until they are reviewed. The column and its data
# stay (test_org_subject_tags.py).
UNREVIEWED_COLUMNS = ("tags",)


def strip(out):
    """`out` with PRIVATE_COLUMNS and UNREVIEWED_COLUMNS removed from every row: a `{"rows": [...]}` payload, a
    bare list of rows, or one row. Anything else (an error response) passes through."""
    if isinstance(out, dict) and isinstance(out.get("rows"), list):
        for r in out["rows"]:
            _drop(r)
    elif isinstance(out, list):
        for r in out:
            _drop(r)
    elif isinstance(out, dict):
        _drop(out)
    return out


def _drop(r):
    if isinstance(r, dict):
        for c in PRIVATE_COLUMNS + UNREVIEWED_COLUMNS:
            r.pop(c, None)
