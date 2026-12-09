"""Data tables beside an answer (phase C of the Workspace redesign, owner 2026-10-06):
"artifacts are built from DATA (tables, charts, evidence), never written by the model."

A Databook MCP tool may return, beside the text the model reads, the rows it just
read (api/mcp_server.py `_art_table`, in the result's structuredContent). The agent
keeps them, checked here, and the page draws them (js/ask.js, textContent only).

⚠ Only the DATABOOK server's tables are kept. govoss.cat is a third party: whatever
its results carry is never shown to a reader as Databook data.
⚠ Everything is re-checked here, whatever the server sent: the shape, the formats,
sizes, and links (https://databook.nyc only). A field this file does not name is
dropped, so nothing new reaches a page without someone adding it here.
"""
from __future__ import annotations

import json

DATA_SERVERS = frozenset({"databook"})       # common.SERVERS keys whose tables are kept
FORMATS = frozenset({"text", "money", "number", "date", "link"})
CHART_KINDS = frozenset({"bar", "column"})
SITE = "https://databook.nyc/"
MAX_ROWS = 50
MAX_COLUMNS = 12
MAX_TILES = 6
MAX_PER_TURN = 6
MAX_BYTES = 200_000          # one table, as JSON
TEXT_CHARS = 500
MAX_CALL_BYTES = 2_000       # the recorded lookup {tool, args}, as JSON (design study 2026-11-21, A1)


def _s(v, n: int = TEXT_CHARS) -> str:
    return v[:n] if isinstance(v, str) else ""


def _url(v) -> str:
    return v if isinstance(v, str) and v.startswith(SITE) and len(v) <= 1000 else ""


def _scalar(v):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v
    return _s(v) if isinstance(v, str) else None


def clean_table(raw, tool: str) -> dict | None:
    """One table as the page may draw it, or None when it is not one."""
    if not isinstance(raw, dict) or raw.get("kind") != "table":
        return None
    cols = []
    for c in (raw.get("columns") or [])[:MAX_COLUMNS]:
        if not isinstance(c, dict) or c.get("format") not in FORMATS:
            return None
        key, label = _s(c.get("key"), 64), _s(c.get("label"), 80)
        if not key or not label or key.startswith("_") or key.endswith("__text"):
            return None
        col = {"key": key, "label": label, "format": c["format"]}
        if c.get("href_key"):
            col["href_key"] = _s(c["href_key"], 64)
        cols.append(col)
    rows_in = raw.get("rows")
    if not cols or not isinstance(rows_in, list) or not rows_in:
        return None
    rows = []
    for r in rows_in[:MAX_ROWS]:
        if not isinstance(r, dict):
            return None
        row = {}
        for c in cols:
            row[c["key"]] = _scalar(r.get(c["key"]))
            row[c["key"] + "__text"] = _s(r.get(c["key"] + "__text"))
            if c.get("href_key"):
                row[c["href_key"]] = _url(r.get(c["href_key"]))
        if r.get("_highlight") is True:
            row["_highlight"] = True
        rows.append(row)
    tiles = [{"label": _s(t.get("label"), 80), "text": _s(t.get("text"), 40)}
             for t in (raw.get("tiles") or [])[:MAX_TILES]
             if isinstance(t, dict) and _s(t.get("label")) and _s(t.get("text"))]
    total = raw.get("total_rows")
    table = {"kind": "table", "tool": tool, "id": _s(raw.get("id"), 80) or tool,
             "title": _s(raw.get("title"), 200) or tool, "columns": cols, "rows": rows, "tiles": tiles,
             "total_rows": total if isinstance(total, int) and total >= len(rows) else len(rows),
             "source_url": _url(raw.get("source_url")), "note": _s(raw.get("note"))}
    chart = _chart(raw.get("chart"), cols)
    if chart:
        table["chart"] = chart
    if len(json.dumps(table)) > MAX_BYTES:
        return None
    return table


def _chart(raw, cols) -> dict | None:
    """A chart the page may draw from the table's own rows: one value column, money
    or a count (never two stacked or added), labelled by another column. Anything
    else is dropped (the table still shows)."""
    if not isinstance(raw, dict) or raw.get("kind") not in CHART_KINDS:
        return None
    by_key = {c["key"]: c for c in cols}
    label, value = raw.get("label"), raw.get("value")
    if label not in by_key or value not in by_key or label == value:
        return None
    if by_key[value]["format"] not in ("money", "number"):
        return None
    return {"kind": raw["kind"], "label": label, "value": value}


def _plain(v, depth: int = 0):
    """Tool arguments as plain JSON values (Gemini hands over its own map and list
    types), or raise ValueError for anything else."""
    if depth > 6:
        raise ValueError("too deep")
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if hasattr(v, "items"):
        return {str(k): _plain(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)) or (hasattr(v, "__iter__") and not isinstance(v, (bytes, bytearray))):
        return [_plain(x, depth + 1) for x in v]
    raise ValueError(type(v).__name__)


def with_call(table: dict, tool: str, args) -> dict:
    """The table with the lookup that made it, {"tool", "args"}, so a saved artifact can be
    run again with the same or changed arguments (design study 2026-11-21, A1). A call
    that is not plain JSON, or is over MAX_CALL_BYTES, is left off: the table is kept."""
    try:
        call = {"tool": tool, "args": _plain(args if args is not None else {})}
        if not isinstance(call["args"], dict) or len(json.dumps(call)) > MAX_CALL_BYTES:
            return table
    except (ValueError, TypeError, RecursionError):
        return table
    return {**table, "call": call}


def from_result(result, tool: str, args=None) -> list:
    """The checked tables a Databook tool result carries (none for an error), each with
    the call that made it when `args` is given."""
    if getattr(result, "isError", False):
        return []
    sc = getattr(result, "structuredContent", None)
    raw = sc.get("artifacts") if isinstance(sc, dict) else None
    if not isinstance(raw, list):
        return []
    tables = [t for t in (clean_table(a, tool) for a in raw[:MAX_PER_TURN]) if t]
    return tables if args is None else [with_call(t, tool, args) for t in tables]
