"""An artifact's VIEW (design study 2026-11-21, steps B1 and B2a): how a saved table is
shown, never what it holds.

⚠ The api (api/modules/artview.py) and the chat service (agent/artview.py) hold this SAME
file, byte for byte (test_ask_artifacts pins it, as it pins arttable): the page's controls
and the artifact chat's set_view are checked by one rule, and the api checks again before
anything is stored.

A table version keeps its checked DATA and a small VIEW. A view only picks, orders,
relabels, filters, sorts and cuts the saved rows, and picks a chart: it can never add or
change a value. validate_view refuses anything it does not name; apply_view derives the
table to draw, which is checked again by the table checker before anyone sees it;
describe_view says what changed, from the settings alone (never from a model).

Dependency-free, so tests load it by path.
"""
from __future__ import annotations

import re

TITLE_CHARS = 200

VIEW_KEYS = ("title", "caption", "columns", "labels", "filters", "sort", "limit", "chart")
FILTER_OPS = ("eq", "ne", "contains", "gt", "gte", "lt", "lte")
NUMBER_OPS = ("gt", "gte", "lt", "lte")
NUMERIC_FORMATS = ("money", "number")
CHART_KINDS = ("bar", "column")
MAX_FILTERS = 5
MAX_ROWS = 50                 # arttable.MAX_ROWS: a saved table never has more
LABEL_CHARS = 80
CAPTION_CHARS = 500
FILTER_VALUE_CHARS = 200


# Words a person or the artifact chat writes (title, caption, column names) are not figures
# (review 2026-11-22 C1): a number in them must be one the table itself shows, and a column
# name may not add a unit ("Amount ($K)" relabelling dollars as thousands). A small count
# ("top 10") or a year is words, unless money or a percent is written on it.
_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_UNIT = re.compile(r"[$%€£]|\b(?:k|m|b|bn|mm|thousands?|millions?|billions?|trillions?|percent|000s?)\b", re.IGNORECASE)
# A magnitude in WORDS scales a figure without a digit the check sees ("45 billion dollars",
# "in thousands"): a title or caption may use one only if the table's own title or column names do
# (re-review 2026-11-23 C3).
_MAGNITUDE = re.compile(r"\b(?:thousands?|millions?|billions?|trillions?|000s?|bn|mm)\b", re.IGNORECASE)


def _norm_figure(s: str) -> str:
    s = s.replace(",", "")
    return s.rstrip("0").rstrip(".") if "." in s else s


def _backed_figures(table: dict) -> set:
    out = set()
    texts = [str(table.get("title") or "")] + [str(c.get("label") or "") for c in table.get("columns") or []]
    for r in table.get("rows") or []:
        for v in (r.values() if isinstance(r, dict) else []):
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float)):
                out.add(_norm_figure(repr(float(v))))
                if float(v).is_integer():
                    out.add(str(int(v)))
            else:
                texts.append(str(v))
    for t in texts:
        out.update(_norm_figure(m) for m in _FIGURE.findall(t))
    return out


def unbacked_figure(text: str, table: dict, backed: set | None = None):
    """The first number in `text` the table does not show, or None."""
    backed = _backed_figures(table) if backed is None else backed
    for m in _FIGURE.finditer(text or ""):
        raw = m.group()
        if _norm_figure(raw) in backed:
            continue
        money = text[m.start() - 1:m.start()] in ("$", "€", "£") or text[m.end():m.end() + 1] == "%"
        if raw.isdigit() and not money and (int(raw) <= MAX_ROWS or 1900 <= int(raw) <= 2100):
            continue
        return raw
    return None


def _units(text: str) -> set:
    return {u.lower() for u in _UNIT.findall(text or "")}


def _magnitudes(text: str) -> set:
    return {u.lower().rstrip("s") for u in _MAGNITUDE.findall(text or "")}


def _columns_named(table: dict) -> str:
    return ", ".join(c["label"] for c in table.get("columns") or [])


def validate_view(table: dict, view) -> dict:
    """The view as stored, or ValueError saying in words what is wrong. Every key, column
    and operator must be one this table and this file know."""
    if not isinstance(view, dict):
        raise ValueError("A view is a set of settings.")
    unknown = sorted(set(view) - set(VIEW_KEYS))
    if unknown:
        raise ValueError(f"Unknown setting: {', '.join(unknown)}.")
    by = {c["key"]: c for c in table.get("columns") or []}

    def col(key, what: str) -> dict:
        if not isinstance(key, str) or key not in by:
            raise ValueError(f"That column is not in this table ({what}). Its columns: {_columns_named(table)}.")
        return by[key]

    out: dict = {}
    backed = None
    for key, cap in (("title", TITLE_CHARS), ("caption", CAPTION_CHARS)):
        if view.get(key) is not None:
            t = " ".join(str(view[key]).split())[:cap]
            if t:
                backed = _backed_figures(table) if backed is None else backed
                bad = unbacked_figure(t, table, backed)
                if bad:
                    raise ValueError(f"A {key} may name only figures the table shows, and {bad} is not one of them.")
                own = _magnitudes(" ".join([str(table.get("title") or "")] + [str(c.get("label") or "") for c in table.get("columns") or []]))
                extra = sorted(_magnitudes(t) - own)
                if extra:
                    raise ValueError(f"A {key} may not scale the table's figures ({', '.join(extra)}): say it in the table's own terms.")
                out[key] = t
    if view.get("columns") is not None:
        cols = view["columns"]
        if not isinstance(cols, list) or not cols:
            raise ValueError("A table keeps at least one column.")
        seen = []
        for k in cols:
            col(k, "columns")
            if k not in seen:
                seen.append(k)
        if seen != list(by):                     # every column in the saved order is no setting
            out["columns"] = seen
    if view.get("labels") is not None:
        if not isinstance(view["labels"], dict):
            raise ValueError("Column names are given as column: name.")
        labels = {}
        for k, v in view["labels"].items():
            col(k, "labels")
            name = " ".join(str(v or "").split())[:LABEL_CHARS]
            if name and name != by[k]["label"]:
                backed = _backed_figures(table) if backed is None else backed
                if unbacked_figure(name, table, backed) or _units(name) - _units(by[k]["label"]):
                    raise ValueError(f"A column's new name may not add a figure or a unit: {by[k]['label']} keeps its own.")
                # C3: never another column's name (swapping "Amount" and "Paid" would relabel the figures).
                if any(c["key"] != k and name.lower() == str(c["label"]).lower() for c in table.get("columns") or []):
                    raise ValueError(f"{name} is another column's name: a column cannot take it.")
                labels[k] = name
        if labels:
            out["labels"] = labels
    if view.get("filters") is not None:
        fs = view["filters"]
        if not isinstance(fs, list) or len(fs) > MAX_FILTERS:
            raise ValueError(f"At most {MAX_FILTERS} filters.")
        clean = []
        for f in fs:
            if not isinstance(f, dict) or set(f) - {"key", "op", "value"}:
                raise ValueError("A filter is a column, a test and a value.")
            c = col(f.get("key"), "filter")
            op, v = f.get("op"), f.get("value")
            if op not in FILTER_OPS:
                raise ValueError(f"Unknown test {op!r}: use one of {', '.join(FILTER_OPS)}.")
            if op in NUMBER_OPS:
                if c["format"] not in NUMERIC_FORMATS:
                    raise ValueError(f"{c['label']} is not a number, so it cannot be compared with {op}.")
                if isinstance(v, str):
                    try:
                        v = float(v.replace(",", "").replace("$", "").strip())
                    except ValueError:
                        raise ValueError(f"{v!r} is not a number.") from None
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                    raise ValueError("Compare a number with a number.")
            else:
                if isinstance(v, bool) or not isinstance(v, (str, int, float)):
                    raise ValueError("A filter's value is a word or a number.")
                v = str(v).strip()[:FILTER_VALUE_CHARS]
                if not v:
                    raise ValueError("A filter needs a value.")
            clean.append({"key": f["key"], "op": op, "value": v})
        if clean:
            out["filters"] = clean
    if view.get("sort") is not None:
        s = view["sort"]
        if not isinstance(s, dict) or set(s) - {"key", "dir"} or s.get("dir", "asc") not in ("asc", "desc"):
            raise ValueError("Sort by a column, asc or desc.")
        col(s.get("key"), "sort")
        out["sort"] = {"key": s["key"], "dir": s.get("dir", "asc")}
    if view.get("limit") is not None:
        n = view["limit"]
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_ROWS:
            raise ValueError(f"Show between 1 and {MAX_ROWS} rows.")
        rows = table.get("rows")
        if not (isinstance(rows, list) and n >= len(rows)):   # every saved row already shows: no setting
            out["limit"] = n
    if "chart" in view:
        ch = view["chart"]
        if ch is None:
            if table.get("chart") or table.get("has_chart"):  # no chart, even if the data came with one
                out["chart"] = None                           # (none on a table saved without one is no setting)
        else:
            if not isinstance(ch, dict) or set(ch) - {"kind", "label", "value"} or ch.get("kind") not in CHART_KINDS:
                raise ValueError(f"A chart is one of: {', '.join(CHART_KINDS)}.")
            lab, val = col(ch.get("label"), "chart label"), col(ch.get("value"), "chart value")
            if lab is val:
                raise ValueError("A chart's labels and values are two different columns.")
            if val["format"] not in NUMERIC_FORMATS:
                raise ValueError(f"{val['label']} is not a number, so it cannot be charted.")
            chart = {"kind": ch["kind"], "label": ch["label"], "value": ch["value"]}
            if chart != table.get("chart"):      # the saved chart, restated, is no setting
                out["chart"] = chart
    return out


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _text(row: dict, key: str) -> str:
    t = row.get(key + "__text")
    return str(t if t not in (None, "") else (row.get(key) if row.get(key) is not None else "")).lower()


def _date_key(row: dict, key: str):
    """A date cell as (year, month, day), or None. Contract term dates are MM/DD/YYYY TEXT
    (sorting the text sorts by month); ISO YYYY-MM-DD is read too."""
    s = str(row.get(key) or row.get(key + "__text") or "").strip()[:10]
    try:
        if len(s) == 10 and s[2] == "/" and s[5] == "/":
            return int(s[6:10]), int(s[0:2]), int(s[3:5])
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            return int(s[0:4]), int(s[5:7]), int(s[8:10])
    except ValueError:
        return None
    return None


def _passes(row: dict, f: dict) -> bool:
    k, op, v = f["key"], f["op"], f["value"]
    if op in NUMBER_OPS:
        x = row.get(k)
        if not _is_num(x):
            return False
        return {"gt": x > v, "gte": x >= v, "lt": x < v, "lte": x <= v}[op]
    s, t = _text(row, k), str(v).lower()
    return {"eq": s == t, "ne": s != t, "contains": t in s}[op]


def apply_view(table: dict, view: dict) -> dict:
    """The table to draw: the saved data seen through a VALIDATED view. Values are copied,
    never computed. Returns the table plus `rows_saved` and `rows_matching` so the page can
    say what a filter or a cut hides."""
    by = {c["key"]: c for c in table["columns"]}
    keep = view.get("columns") or [c["key"] for c in table["columns"]]
    labels = view.get("labels") or {}
    rows = list(table.get("rows") or [])
    saved = len(rows)
    for f in view.get("filters") or []:
        rows = [r for r in rows if _passes(r, f)]
    matching = len(rows)
    s = view.get("sort")
    if s:
        k, desc = s["key"], s["dir"] == "desc"
        fmt = by[k]["format"]
        if fmt in NUMERIC_FORMATS:
            keyf = (lambda r: r[k] if _is_num(r.get(k)) else None)
        elif fmt == "date":
            keyf = (lambda r: _date_key(r, k))
        else:
            keyf = (lambda r: _text(r, k) or None)
        have = [r for r in rows if keyf(r) is not None]
        miss = [r for r in rows if keyf(r) is None]
        have.sort(key=keyf, reverse=desc)
        rows = have + miss                       # blanks last, either way
    if view.get("limit"):
        rows = rows[:view["limit"]]
    out = {k: v for k, v in table.items() if k not in ("columns", "rows", "chart", "tiles", "total_rows", "title")}
    out.update({
        "title": view.get("title") or table.get("title"),
        "columns": [{**by[k], "label": labels.get(k, by[k]["label"])} for k in keep],
        "rows": rows,
        # Tiles summarise the WHOLE lookup: shown only while every saved row is.
        "tiles": [] if view.get("filters") else list(table.get("tiles") or []),
        # With a filter the count is of the saved rows that match; otherwise the lookup's own.
        "total_rows": matching if view.get("filters") else max(table.get("total_rows") or 0, len(rows)),
    })
    chart = view["chart"] if "chart" in view else table.get("chart")
    if chart and chart.get("label") in keep and chart.get("value") in keep:
        out["chart"] = chart
    return {"table": out, "rows_saved": saved, "rows_matching": matching}


# How a sort reads, per column format: (ascending, descending).
SORT_WORDS = {"money": ("lowest first", "highest first"), "number": ("lowest first", "highest first"),
              "date": ("earliest first", "latest first"), "text": ("A to Z", "Z to A"), "link": ("A to Z", "Z to A")}

_OP_WORDS = {"eq": "is", "ne": "is not", "contains": "contains", "gt": "is over", "gte": "is at least",
             "lt": "is under", "lte": "is at most"}


def _value_words(v) -> str:
    """A filter's value as a reader writes it: 18,000,000, not 18000000.0."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{int(v):,}" if float(v).is_integer() else f"{v:,}"
    return str(v)


def describe_view(table: dict, old: dict, new: dict) -> str:
    """What changed between two validated views, in words, from the settings alone (never
    from a model, so it cannot carry an invented figure). The version's note, and later
    the artifact chat's reply."""
    by = {c["key"]: c["label"] for c in table.get("columns") or []}
    fmt = {c["key"]: c["format"] for c in table.get("columns") or []}
    name = lambda k: by.get(k, k)
    parts = []
    if old.get("title") != new.get("title"):
        parts.append(f"Renamed it “{new['title']}”" if new.get("title") else "Went back to its saved title")
    if old.get("caption") != new.get("caption"):
        parts.append("Changed the caption" if new.get("caption") else "Removed the caption")
    before, after = old.get("columns") or list(by), new.get("columns") or list(by)
    if before != after:
        hid = [name(k) for k in before if k not in after]
        shown = [name(k) for k in after if k not in before]
        if hid:
            parts.append("Hid " + ", ".join(hid))
        if shown:
            parts.append("Showed " + ", ".join(shown))
        if not hid and not shown:
            parts.append("Reordered the columns")
    if old.get("labels") != new.get("labels"):
        parts.append("Renamed columns")
    if old.get("filters") != new.get("filters"):
        fs = new.get("filters") or []
        parts.append("Showing only rows where " + " and ".join(
            f"{name(f['key'])} {_OP_WORDS[f['op']]} {_value_words(f['value'])}" for f in fs) if fs else "Removed the filters")
    if old.get("sort") != new.get("sort"):
        s = new.get("sort")
        if s:
            order = SORT_WORDS.get(fmt.get(s["key"]), SORT_WORDS["text"])[s["dir"] == "desc"]
            parts.append(f"Sorted by {name(s['key'])}, {order}")
        else:
            parts.append("Back to the saved order")
    if old.get("limit") != new.get("limit"):
        parts.append(f"Showing the first {new['limit']} rows" if new.get("limit") else "Showing every row")
    if ("chart" in old, old.get("chart")) != ("chart" in new, new.get("chart")):
        ch = new.get("chart", "keep")
        parts.append("Removed the chart" if ch is None else "Back to the saved chart" if ch == "keep"
                     else f"Made it a {ch['kind']} chart of {name(ch['value'])}")
    return "; ".join(parts) or "No change"
