"""Saved chat artifacts (design study 2026-11-21, Hub f20b70c9, A3): the rules that need no
database. Their SQL runs against a real Postgres in test_ask_sql_pg.py (ASK_TEST_PG_DSN)."""
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(ROOT)


def _load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_t", os.path.join(ROOT, "modules", f"{name}.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


aa = _load("askartifacts")
av = _load("artview")


def test_the_api_and_agent_view_rules_are_the_same_file():
    api = open(os.path.join(ROOT, "modules", "artview.py"), encoding="utf-8").read()
    agent = open(os.path.join(REPO, "agent", "artview.py"), encoding="utf-8").read()
    assert api == agent, "agent/artview.py must be a byte-identical copy of api/modules/artview.py"


def test_the_api_and_agent_table_checkers_are_the_same_file():
    with open(os.path.join(ROOT, "modules", "arttable.py"), "rb") as a, \
            open(os.path.join(REPO, "agent", "artifacts.py"), "rb") as b:
        assert a.read() == b.read(), "api/modules/arttable.py must stay a byte copy of agent/artifacts.py"


def test_public_data_tools_are_exactly_the_open_mcps_read_only_tools():
    src = open(os.path.join(ROOT, "mcp_server.py"), encoding="utf-8").read()
    read_only = set(re.findall(r"@mcp\.tool\(annotations=READ_ONLY_ANNOTATIONS\)\s*\n(?:@[^\n]*\n)*async def (\w+)", src))
    writers = set(re.findall(r'@mcp\.tool\(annotations=\{"readOnlyHint": False[^\n]*\n[^\n]*\n(?:@[^\n]*\n)*async def (\w+)', src))
    assert len(read_only) >= 50 and len(writers) >= 3, "non-vacuity: the server's tools were found"
    assert aa.PUBLIC_DATA_TOOLS == read_only, sorted(aa.PUBLIC_DATA_TOOLS ^ read_only)
    assert not aa.PUBLIC_DATA_TOOLS & writers


def test_a_table_from_an_open_tool_is_unrestricted_and_anything_else_is_restricted():
    assert aa.restricted_for_table({"tool": "get_spending"}, None) is None
    assert aa.restricted_for_table({"tool": "get_spending"}, "csr") is None, "open data stays open in a project chat"
    assert aa.restricted_for_table({"tool": "read_site_document"}, "csr") == "csr"
    assert aa.restricted_for_table({"tool": "made_up"}, None) == aa.NO_PROJECT
    assert aa.restricted_for_table({}, None) == aa.NO_PROJECT


def test_a_document_that_cited_a_project_source_is_restricted_to_that_project():
    open_entry = {"answer": "x", "sources": [{"kind": "city", "n": 1}], "artifacts": [{"tool": "get_spending"}]}
    assert aa.restricted_for_doc(open_entry, None) is None
    assert aa.restricted_for_doc(open_entry, "csr") == "csr", "a project chat's answer may lean on its site"
    for kind in aa.PROJECT_SOURCE_KINDS:
        assert aa.restricted_for_doc({"sources": [{"kind": kind}]}, None) == aa.NO_PROJECT, kind
    assert aa.restricted_for_doc({"sources": ["not a dict"]}, None) == aa.NO_PROJECT, "fail closed"
    assert aa.restricted_for_doc({"artifacts": [{"tool": "made_up"}]}, None) == aa.NO_PROJECT


def test_restricted_to_is_never_cleared():
    """Set once, at save (or copied by copy); no SQL anywhere updates it."""
    for path in ("routers/ask_artifacts.py", "modules/askartifacts.py", "routers/ask.py"):
        src = open(os.path.join(ROOT, path), encoding="utf-8").read()
        for upd in re.findall(r"UPDATE ask_artifact\b[^\"]*", src):
            assert "restricted_to" not in upd, (path, upd)


def test_ids_are_opaque_and_the_router_spells_the_same_pattern():
    ids = {aa.new_id() for _ in range(200)}
    assert len(ids) == 200 and all(re.fullmatch(aa.ID_PATTERN, i) for i in ids)
    router = open(os.path.join(ROOT, "routers", "ask_artifacts.py"), encoding="utf-8").read()
    assert f'ARTIFACT_ID = r"{aa.ID_PATTERN}"' in router


def test_a_saved_answer_keeps_its_text_without_the_removed_note_and_its_sources():
    entry = {"answer": "Paid $1.8M.\n\n[1 statement(s) removed: a figure no source returned]", "removed": [["x", ["$9"]]],
             "sources": [{"n": 1, "kind": "city", "title": "t"}, "junk"]}
    c = aa.doc_content(entry, [])
    assert c["body_md"] == "Paid $1.8M." and c["sources"] == [{"n": 1, "kind": "city", "title": "t"}]
    assert c["human_edited"] is False and c["removed"] == [["x", ["$9"]]]


def test_a_saved_table_keeps_its_call_beside_its_data():
    c = aa.table_content({"id": "t", "rows": [], "call": {"tool": "get_spending", "args": {"q": 1}}}, "2026-11-21T00:00:00+00:00")
    assert "call" not in c["data"] and c["call"] == {"tool": "get_spending", "args": {"q": 1}} and c["view"] == {}


def test_only_the_owner_reads_an_artifact():
    assert aa.readable(7, {"owner_person_id": 7})
    assert not aa.readable(8, {"owner_person_id": 7}) and not aa.readable(7, None)
    # An admin's takedown (a later step sets taken_down_at): gone for its owner too.
    assert not aa.readable(7, {"owner_person_id": 7, "taken_down_at": "2026-11-22T00:00:00+00:00"})


def test_every_route_is_the_persons_and_uncached():
    src = open(os.path.join(ROOT, "routers", "ask_artifacts.py"), encoding="utf-8").read()
    src = src[:src.index("# ── called by routers/ask.py")]
    chunks = src.split("@router.")[1:]
    assert len(chunks) == 10, len(chunks)
    for c in chunks:
        name = re.search(r"async def (\w+)", c).group(1)
        assert "await ask._person(request)" in c, f"{name}: the signed-in person"
        assert "return _ok(" in c, f"{name}: answers through _ok (no-store)"
    # Errors are private and uncached too (review 2026-11-22): every raise goes through _fail.
    assert "raise HTTPException" not in src


# ── views (B1) ────────────────────────────────────────────────────────────────

VT = {"kind": "table", "tool": "get_spending", "id": "sp1", "title": "Sample: paid by vendor",
      "columns": [{"key": "vendor", "label": "Vendor", "format": "link", "href_key": "vendor_url"},
                  {"key": "agency", "label": "Agency", "format": "text"},
                  {"key": "paid", "label": "Paid", "format": "money"}],
      "rows": [{"vendor": "Sample Carting", "vendor_url": "https://databook.nyc/v/1", "agency": "Dept A", "paid": 100, "paid__text": "$100"},
               {"vendor": "Sample Salt", "vendor_url": "https://databook.nyc/v/2", "agency": "Dept B", "paid": 300, "paid__text": "$300"},
               {"vendor": "Sample Fleet", "vendor_url": "", "agency": "Dept A", "paid": None, "paid__text": ""},
               {"vendor": "Sample Ferry", "vendor_url": "", "agency": "Dept A", "paid": 200, "paid__text": "$200"}],
      "tiles": [{"label": "Paid", "text": "$600"}], "total_rows": 40, "source_url": "", "note": "",
      "chart": {"kind": "bar", "label": "vendor", "value": "paid"}}


def _refused(view, words):
    try:
        av.validate_view(VT, view)
    except ValueError as e:
        assert words in str(e), str(e)
        return
    raise AssertionError(f"accepted {view}")


def test_words_written_on_a_table_name_only_figures_it_shows_and_add_no_unit():
    # Review 2026-11-22 C1: a caption the chat wrote ("total $3.2 billion") or a column renamed
    # "Paid ($K)" went out on shared pages and embeds unchecked.
    _refused({"caption": "These vendors were paid $3.2 billion"}, "3.2 is not one of them")
    _refused({"caption": "In all $600 was paid"}, "600 is not one of them")      # a total the table does not show
    _refused({"title": "Paid 45% more"}, "45")
    _refused({"labels": {"paid": "Paid ($K)"}}, "may not add a figure or a unit")
    _refused({"labels": {"paid": "Paid, thousands"}}, "may not add a figure or a unit")
    _refused({"labels": {"agency": "Agency 7.5"}}, "may not add a figure or a unit")
    ok = av.validate_view(VT, {"title": "Top 10 vendors in FY2026", "caption": "Sample Salt was paid $300, the most.",
                               "labels": {"paid": "Amount paid", "vendor": "Vendor name"}})
    assert ok["caption"].endswith("the most.") and ok["labels"] == {"paid": "Amount paid", "vendor": "Vendor name"}
    assert av.unbacked_figure("Paid 1,000 times", VT) == "1,000"
    assert av.unbacked_figure("$40 in fees", VT) == "40", "money written on a small number is a figure"
    # Re-review 2026-11-23 C3: a magnitude in words, "(000s)" as a unit, and a swapped name.
    _refused({"caption": "These vendors were paid 45 billion dollars"}, "may not scale")
    _refused({"title": "Paid, in thousands"}, "may not scale")
    _refused({"labels": {"paid": "Paid (000s)"}}, "may not add a figure or a unit")
    _refused({"labels": {"vendor": "Agency"}}, "another column's name")


def test_set_view_refuses_an_unknown_column_operator_or_key():
    _refused({"html": "<b>x</b>"}, "Unknown setting: html")
    _refused({"columns": ["vendor", "amount"]}, "Its columns: Vendor, Agency, Paid")
    _refused({"columns": []}, "at least one column")
    _refused({"filters": [{"key": "paid", "op": "regex", "value": "1"}]}, "Unknown test")
    _refused({"filters": [{"key": "agency", "op": "gt", "value": 1}]}, "not a number")
    _refused({"filters": [{"key": "paid", "op": "gt", "value": "lots"}]}, "not a number")
    _refused({"filters": [{"key": "paid", "op": "eq", "value": 1, "extra": 1}]}, "column, a test and a value")
    _refused({"filters": [{"key": "agency", "op": "eq", "value": "x"}] * 6}, "At most 5")
    _refused({"sort": {"key": "paid", "dir": "sideways"}}, "asc or desc")
    _refused({"limit": 0}, "between 1 and 50")
    _refused({"limit": True}, "between 1 and 50")
    _refused({"chart": {"kind": "pie", "label": "vendor", "value": "paid"}}, "bar, column")
    _refused({"chart": {"kind": "bar", "label": "paid", "value": "agency"}}, "cannot be charted")
    _refused({"chart": {"kind": "bar", "label": "paid", "value": "paid"}}, "two different columns")
    _refused({"labels": {"nope": "x"}}, "not in this table")
    # what it accepts, normalised: a number given as text, a label equal to the saved one dropped
    v = av.validate_view(VT, {"filters": [{"key": "paid", "op": "gte", "value": "$1,000"}],
                              "labels": {"paid": "Paid", "agency": " Who  paid "}, "columns": ["vendor", "vendor", "paid"]})
    assert v == {"filters": [{"key": "paid", "op": "gte", "value": 1000.0}], "labels": {"agency": "Who paid"},
                 "columns": ["vendor", "paid"]}


def test_a_view_never_changes_the_stored_data():
    import copy
    before = copy.deepcopy(VT)
    view = av.validate_view(VT, {"columns": ["paid", "vendor"], "labels": {"paid": "Amount"},
                                 "filters": [{"key": "agency", "op": "eq", "value": "dept a"}],
                                 "sort": {"key": "paid", "dir": "desc"}, "limit": 2, "title": "Dept A"})
    d = av.apply_view(VT, view)
    assert VT == before, "the saved table is untouched"
    t = d["table"]
    assert [c["key"] for c in t["columns"]] == ["paid", "vendor"] and t["columns"][0]["label"] == "Amount"
    assert [r["vendor"] for r in t["rows"]] == ["Sample Ferry", "Sample Carting"], "highest first, blanks last, cut to 2"
    assert d["rows_saved"] == 4 and d["rows_matching"] == 3 and t["total_rows"] == 3
    assert t["tiles"] == [] and t["title"] == "Dept A"
    saved = {(r["vendor"], r["paid"]) for r in VT["rows"]}
    assert all((r["vendor"], r["paid"]) in saved for r in t["rows"]), "every value shown is a saved one"
    # the chart goes with a hidden column; null removes it; absent keeps the saved one
    assert t["chart"] == VT["chart"], "both its columns are kept"
    assert "chart" not in av.apply_view(VT, av.validate_view(VT, {"columns": ["vendor", "agency"]}))["table"]
    assert av.apply_view(VT, {})["table"]["chart"] == VT["chart"]
    assert "chart" not in av.apply_view(VT, av.validate_view(VT, {"chart": None}))["table"]
    # ascending text sort, blanks last; no filter keeps the lookup's own total and tiles
    t = av.apply_view(VT, av.validate_view(VT, {"sort": {"key": "paid", "dir": "asc"}}))["table"]
    assert [r["paid"] for r in t["rows"]] == [100, 200, 300, None] and t["total_rows"] == 40 and t["tiles"]


def test_a_derived_table_passes_the_same_checker_as_the_chat():
    at = _load("arttable")
    view = av.validate_view(VT, {"columns": ["vendor", "paid"], "chart": {"kind": "column", "label": "vendor", "value": "paid"}})
    t = at.clean_table(av.apply_view(VT, view)["table"], "get_spending")
    assert t and t["chart"]["kind"] == "column" and [c["key"] for c in t["columns"]] == ["vendor", "paid"]
    assert t["rows"][0]["vendor_url"] == "https://databook.nyc/v/1"


def test_a_view_change_is_described_from_its_settings():
    old = {}
    new = av.validate_view(VT, {"sort": {"key": "paid", "dir": "desc"}, "columns": ["vendor", "paid"],
                                "chart": {"kind": "column", "label": "vendor", "value": "paid"}})
    assert av.describe_view(VT, old, new) == "Hid Agency; Sorted by Paid, highest first; Made it a column chart of Paid"
    assert av.describe_view(VT, new, {}) == "Showed Agency; Back to the saved order; Back to the saved chart"
    assert av.describe_view(VT, {}, {"sort": {"key": "vendor", "dir": "asc"}}) == "Sorted by Vendor, A to Z"
    assert av.describe_view(VT, {}, {}) == "No change"


# ── run again (B3) ────────────────────────────────────────────────────────────

def test_only_an_open_tools_recorded_lookup_runs_again_and_changes_are_plain():
    assert aa.rerunnable({"tool": "get_spending", "args": {"agency": "Dept A"}})
    assert not aa.rerunnable({"tool": "read_site_document", "args": {}}), "a project tool"
    assert not aa.rerunnable({"tool": "get_spending"}) and not aa.rerunnable(None)
    call = {"tool": "get_spending", "args": {"agency": "Dept A", "fiscal_year": 2026}}
    assert aa.merged_args(call, {"fiscal_year": 2027}) == {"agency": "Dept A", "fiscal_year": 2027}
    assert aa.merged_args(call, {"agency": None}) == {"fiscal_year": 2026}
    assert aa.merged_args(call, None) == call["args"]
    for bad in ({"a b": 1}, {"x": {"nested": 1}}, {"x": "y" * 3000}, ["fiscal_year"]):
        try:
            aa.merged_args(call, bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")
    assert aa.describe_rerun(call["args"], call["args"]) == "Ran the lookup again"
    assert aa.describe_rerun(call["args"], {"fiscal_year": 2027}) == \
        "Ran the lookup again with fiscal_year: 2027, without agency"


def test_dates_sort_as_dates_not_as_text():
    """Contract term dates are MM/DD/YYYY text: sorted as text they order by month (the
    eval of 2026-11-22 showed "latest end date first" read "Z to A")."""
    t = {"columns": [{"key": "id", "label": "Contract", "format": "text"}, {"key": "end", "label": "End date", "format": "date"}],
         "rows": [{"id": "a", "end": "12/31/2026"}, {"id": "b", "end": "01/15/2028"}, {"id": "c", "end": ""},
                  {"id": "d", "end": "2027-06-30"}]}
    view = av.validate_view(t, {"sort": {"key": "end", "dir": "desc"}})
    assert [r["id"] for r in av.apply_view(t, view)["table"]["rows"]] == ["b", "d", "a", "c"], "latest first, blank last"
    assert av.describe_view(t, {}, view) == "Sorted by End date, latest first"
    up = av.validate_view(t, {"sort": {"key": "end", "dir": "asc"}})
    assert [r["id"] for r in av.apply_view(t, up)["table"]["rows"]] == ["a", "d", "b", "c"]


def test_restating_the_saved_chart_is_no_setting():
    assert av.validate_view(VT, {"chart": dict(VT["chart"])}) == {}
    assert av.validate_view(VT, {"chart": {**VT["chart"], "kind": "column"}})["chart"]["kind"] == "column"


def test_settings_that_change_nothing_are_no_setting():
    """Prod, 2026-11-22: asked "latest first, and hide Agency" of a 25-row table saved without
    a chart, the model also sent limit 25 and chart null, and the note said "Showing the first
    25 rows; Removed the chart". Neither changed anything, so neither is a setting."""
    bare = {k: v for k, v in VT.items() if k != "chart"}
    assert av.validate_view(bare, {"chart": None}) == {}, "no chart to remove"
    assert av.validate_view(VT, {"chart": None}) == {"chart": None}, "a saved chart is removed"
    assert av.validate_view(VT, {"limit": len(VT["rows"])}) == {}, "every saved row already shows"
    assert av.validate_view(VT, {"limit": 50}) == {}
    assert av.validate_view(VT, {"limit": 3}) == {"limit": 3}
    view = av.validate_view(bare, {"sort": {"key": "paid", "dir": "desc"}, "chart": None, "limit": 4})
    assert av.describe_view(bare, {}, view) == "Sorted by Paid, highest first"


def test_a_footnote_with_no_source_is_taken_out():
    """A document's chat can only look up Databook's open tools, which number no sources,
    so a [^n] it writes beyond the saved list would lead nowhere (open item from B4)."""
    sources = [{"n": 1, "kind": "web", "title": "Sample page"}, {"n": 2, "kind": "web", "title": "Another"}]
    body = "Exams wait.[^1] The median was 350 days.[^2] A new claim.[^3] Typed.[^12]"
    assert aa.known_marks_only(body, sources) == "Exams wait.[^1] The median was 350 days.[^2] A new claim. Typed."
    assert aa.known_marks_only("Plain [^1] text", []) == "Plain  text"
    assert aa.known_marks_only("No marks, 350 days.", None) == "No marks, 350 days."
    assert aa.known_marks_only("A link [note](https://databook.nyc) and [1]", sources) == \
        "A link [note](https://databook.nyc) and [1]", "only footnote marks"


def test_a_document_chats_new_sources_are_open_lookups_numbered_after_its_own():
    """agent/artifact_doc's sources_add: only a Databook lookup ("city"), numbered after the
    sources the document lists, a databook.nyc link or none; fictional values."""
    assert aa.sources_max({"sources": [{"n": 1}, {"n": 4}, "x"]}) == 4 and aa.sources_max({}) == 0
    ok = {"n": 5, "kind": "city", "title": "Spending: Sample", "link": "https://databook.nyc/v/1-sample", "passage": "p"}
    raw = [ok,
           {**ok, "n": 5},                                   # a repeated number
           {**ok, "n": 3},                                   # collides with one it lists
           {**ok, "n": 6, "kind": "document"},               # a project's kind: never from this chat
           {**ok, "n": 7, "link": "https://example.org/x"},  # a link off the site: kept, unlinked
           {**ok, "n": 8, "title": " "}, {**ok, "n": True}, "x"]
    out = aa.clean_sources_add(raw, 4, 10)
    assert [(s["n"], s["link"]) for s in out] == [(5, "https://databook.nyc/v/1-sample"), (7, None)]
    assert set(out[0]) == {"n", "kind", "title", "link", "version", "mark", "passage"}
    assert len(aa.clean_sources_add([{**ok, "n": n} for n in range(5, 15)], 4, 3)) == 3, "the list's cap"
    assert aa.clean_sources_add(None, 0, 10) == [] and aa.clean_sources_add("x", 0, 10) == []
