"""An org row's free text as it leaves the api: the register's literal escapes turned into what they meant.

221 rows of `wegov_orgs.description` (every community board, most BIDs and the political consultants, measured
2026-12-06) carry the two characters backslash and n where a line break was meant: an import wrote the escape,
not the break. Every profile printed them as text ("Neighborhoods: … \\n- Chair: …"). The data stays as loaded;
each payload that serves org rows passes through `clean`, beside orgprivate.strip, so the app, the snippet and
the schema.org block all read real line breaks (test_org_text.py).

Dependency-free so tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

TEXT_COLUMNS = ("description",)


def text(s):
    """`s` with literal \\r\\n, \\n and \\t escapes made real, trailing spaces trimmed from each line."""
    if not isinstance(s, str) or "\\" not in s:
        return s
    s = s.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", " ")
    return "\n".join(line.rstrip() for line in s.split("\n"))


def clean(out):
    """`out` with each row's TEXT_COLUMNS cleaned: a `{"rows": [...]}` payload, a bare list of rows, or one row.
    Anything else (an error response) passes through."""
    if isinstance(out, dict) and isinstance(out.get("rows"), list):
        rows = out["rows"]
    elif isinstance(out, list):
        rows = out
    elif isinstance(out, dict):
        rows = [out]
    else:
        return out
    for r in rows:
        if isinstance(r, dict):
            for c in TEXT_COLUMNS:
                if c in r:
                    r[c] = text(r[c])
    return out
