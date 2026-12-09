"""The homepage City Briefing feed (api/routers/data_pipeline._build_briefing and
app/resources/views/root.blade.php), fixed 2026-10-13:
- its council block reads the /council page's own rows (get_hearings, #799): New York
  time, a deferred hearing says DEFERRED in its title, no second reading of the mirror;
- the page never shows made-up items: it used to fall back to invented "realistic NYC
  data" whenever the api failed or returned nothing;
- "today" is New York's date, not the reader's clock."""
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def _council_block():
    src = _src("api", "routers", "data_pipeline.py")
    i = src.index("# ── 9. Council Hearings")
    return src[i:src.index("# Filter out items with no date", i)]


def test_the_feed_reads_the_council_pages_own_rows():
    block = _council_block()
    assert "await get_hearings(days_ahead=7, days_behind=7)" in block
    for gone in ("utcnow", "api.github.com", "raw.githubusercontent.com", "strptime"):
        assert gone not in block, f"the feed re-reads the mirror its own way: {gone}"


def test_a_deferred_hearing_says_so_in_its_title():
    block = _council_block()
    assert 'if r.get("deferred"):' in block and 'title = f"DEFERRED: {title}"' in block
    assert '"deferred": bool(r.get("deferred"))' in block


def test_the_page_shows_no_made_up_items():
    v = _src("app", "resources", "views", "root.blade.php")
    assert "var FEED = [];" in v and not re.search(r"\bMOCK\b", v)
    for invented in ("Speed Camera Program Renewal", "Commissioner Appointment", "realistic NYC data —", "dOff(3), context"):
        assert invented not in v, invented
    # A failed or empty feed says so; it never renders anything else.
    assert v.count("briefingUnavailable(") == 4  # defined; api failed; api empty; nothing this fortnight
    tail = v[v.index("fetch('{{ \\App\\Custom\\DatabookAPI::url(\"/pipeline/briefing\") }}')"):]
    assert "FEED = data;" in tail and "using mock" not in tail


def test_today_is_new_yorks_date():
    v = _src("app", "resources", "views", "root.blade.php")
    assert "timeZone: 'America/New_York'" in v and "function nyToday()" in v
    assert "var d = new Date(nyToday() + 'T12:00:00');" in v
    assert "{weekday: 'long', timeZone: 'America/New_York'}" in v and "DBDate.date(nyToday())" in v, "the date header"


def _crol_block():
    src = _src("api", "routers", "data_pipeline.py")
    i = src.index("WHERE \"SectionName\" = 'Public Hearings and Meetings'")
    return src[i - 400:src.index("[briefing] hearings error", i)]


def test_the_city_record_hearings_are_new_yorks_week_uncut_and_never_midnight():
    block = _crol_block()
    assert "current_date" not in block, "the database clock is UTC"
    assert block.count("(now() AT TIME ZONE 'America/New_York')::date") == 2
    assert "LIMIT 15" not in block, "kept the oldest 15: upcoming hearings fell off"
    assert "crolnotice.event_when(dt_raw)" in block and '"time": dt_raw' not in block
    assert '"title": crolnotice.title(r)' in block


def _groups(v):
    """The briefing's tabs: {key: [sections]} from the view's GROUPS."""
    block = v[v.index("var GROUPS = ["):v.index("];", v.index("var GROUPS = ["))]
    return {k: re.findall(r"'([a-z]+)'", secs)
            for k, secs in re.findall(r"key: '([a-z]+)'.*?sections: \[([^\]]*)\]", block)}


def _api_sections():
    return set(re.findall(r'"s": "([a-z]+)"', _src("api", "routers", "data_pipeline.py")))


def test_the_page_shows_every_section_the_api_sends_in_exactly_one_tab():
    """A section with no tab is dropped without a word: the page lost all 33 Council
    hearings on 2026-10-13 that way. Since the tabs (2026-11-04) Public and Council
    hearings are ONE tab."""
    v = _src("app", "resources", "views", "root.blade.php")
    groups = _groups(v)
    assert len(groups) >= 5, f"parsed {groups} -- vacuous"
    sent = _api_sections()
    assert {"hearing", "council", "contracts", "vendors"} <= sent, sent
    placed = [s for secs in groups.values() for s in secs]
    missing = sorted(sent - set(placed))
    assert not missing, f"sections the api sends that no tab shows: {missing}"
    assert len(placed) == len(set(placed)), f"a section in two tabs: {placed}"
    assert groups["hearings"] == ["hearing", "council"]


def test_the_briefing_is_tabs_not_six_stacked_lists():
    """Owner, 2026-11-04: the briefing was ~1,500px of stacked lists. Tabs, six items
    each, "Show all" in place; the by-section/by-date toggle is gone."""
    v = _src("app", "resources", "views", "root.blade.php")
    assert 'role="tablist"' in v and "var SHOWN = 6;" in v and "briefing-more" in v
    for gone in ("renderBySection", "renderAllWindows", "Group by Date", "toggle-btn", "time-window"):
        assert gone not in v, gone
    # every feed string is escaped before it reaches the page
    row = v[v.index("function rowHtml(m)"):v.index("var groups = [], current")]
    assert "+ m.title +" not in row and "esc(m.title)" in row and "esc(m.url" in row


def test_a_hearing_is_titled_by_its_bodys_own_name():
    block = _council_block()
    assert 'title = r.get("committee") or "City Council"' in block
    assert 'f"Committee on {' not in block, "made 'Committee on Subcommittee on …'"
