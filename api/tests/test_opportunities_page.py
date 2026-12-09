"""The public Opportunities list and entry page (docs/OPPORTUNITIES-PLAN.md §5 step 3).

Pinned here:
  - ONE reader: the pages read `/oce/opportunities` only, and the list and the MCP tool
    point at the same list;
  - EVERY AI VALUE CARRIES ITS MARK, site-wide: a view that prints an open-source
    candidate prints its provenance mark beside it (from the payload's `provenance`,
    never inferred), and an AI-coding value renders only through #942's partial
    (test_assessment_units.py); the brief is marked AI;
  - the entry payload: context is labelled by ROLE with no name, contributions carry
    the public-credit setting, and the agency role reads "agency staff (unofficial)";
  - the brief draft-ahead job costs money, so it is a dry run unless --apply.
"""
import importlib.util
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')
LIST = 'app/resources/views/procurement/digital-reform-opportunities.blade.php'
ENTRY = 'app/resources/views/procurement/digital-reform-opportunity.blade.php'
CONTROLLER = 'app/app/Http/Controllers/OpportunitiesController.php'


def _read(rel):
    return io.open(os.path.join(ROOT, rel), encoding='utf-8').read()


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


opp = _load('opportunities_page_mod', 'modules/opportunities.py')


# ── one reader ────────────────────────────────────────────────────────────────

def test_the_pages_read_the_one_list_and_nothing_else():
    src = _read(CONTROLLER)
    reads = re.findall(r"DatabookAPI::reqOCE\w*\('([^'?]+)", src)
    assert reads and all(c.startswith('/oce/opportunities') for c in reads), reads
    # Step 4's form talks to the contribution api as the person, and to nothing else.
    writes = re.findall(r"DatabookAPI::adminReq\('([^'?]+)", src)
    assert all(c.startswith('/opportunity-contribute/') for c in writes), writes
    assert set(re.findall(r"DatabookAPI::(\w+)\(", src)) <= {'reqOCE', 'adminReq'}
    web = _read('app/routes/web.php')
    group = web[web.index("Route::middleware('site-artifact:digital-services')"):]
    group = group[:group.index('\n});')]
    assert "'/sites/digital-services/opportunities'" in group, 'the list is a Digital Services site artifact'
    assert "'/sites/digital-services/opportunities/{kind}/{id}'" in group
    i, j = web.index("/sites/digital-services/opportunities'"), web.index("'/sites/{project}/{doc}'")
    assert i < j, 'declared before /sites/{project}/{doc}, like every page of the site'


def test_the_mcp_and_the_agent_guide_point_at_the_same_list():
    mcp = _read('api/mcp_server.py')
    i = mcp.index('async def get_opportunities(')
    tool = mcp[i:mcp.index('@mcp.tool', i)]
    assert '_ds_get("/oce/opportunities"' in tool and '{DS_SITE}/opportunities' in tool
    guide = _read('api/seed/agent-guide-procurement.md')
    assert 'sites/digital-services/opportunities' in guide and '`GET /oce/opportunities/{kind}/{id}`' in guide
    assert _read('app/resources/data/agent-guide-procurement.md') == guide


def test_the_default_view_is_the_decisions_ahead_soonest_first_both_types():
    """Owner, 2026-10-21: the list opens on future decisions, soonest first, renewals and
    solicitations both; overdue is a filter of its own and so is the planning window.
    (OpportunitiesPageTest renders it; this pins the defaults where they are decided.)"""
    src = _read(CONTROLLER)
    assert "$f['when'] = array_key_exists($when, self::WHENS) ? $when : 'ahead';" in src
    assert "$f['sort'] = array_key_exists($sort, self::SORTS) ? $sort : 'decision';" in src
    assert "'decision' => 'soonest'" in src and "'ahead' => 'ahead'" in src and "'overdue' => 'overdue'" in src
    assert "'planning' => 'planning_window'" in src, 'the planning window is a filter'
    assert "preset" not in src, 'the planning window is no longer a view'
    k = src[src.index("$kind = $request->textQuery('kind'"):]
    assert k.index("in_array($kind, ['renewal', 'upcoming'], true)") < 120, 'no type chosen = both'
    lst = _read(LIST)
    sorts = lst[lst.index('$sortLabels = ['):]
    assert sorts.index("'decision'") < sorts.index("'value'") < sorts.index("'score'")
    kind = lst[lst.index('id="opp-kind"'):lst.index('</select>', lst.index('id="opp-kind"'))]
    assert re.findall(r'<option value="(\w*)"[^>]*>(\w+)<', kind) == [('', 'Both'), ('renewal', 'Renewal'),
                                                                        ('upcoming', 'Solicitation')]
    assert 'Has open-source alternative' in lst and 'name="oss"' in lst
    assert "data-planning-empty" not in lst and "data-empty-explained" in lst, 'every empty combination explains itself'


def test_the_list_has_no_ai_coding_column_and_the_entry_keeps_its_assessment():
    """Owner, 2026-10-21: the AI Coding column left the list; the entry page keeps the
    section and the list keeps the AI-coding FILTER."""
    lst = _read(LIST)
    heads = re.findall(r'<th[^>]*>(.*?)</th>', lst)
    assert heads and not any('ai coding' in h.lower() or 'ai-coding' in h.lower() for h in heads), heads
    assert "partials.ai-coding-assessment" not in lst and 'name="build_ai"' in lst
    assert "@include('procurement.partials.ai-coding-assessment'" in _read(ENTRY)


# Views where "None on record" may still stand for an open-source candidate: only the
# identity-off fallback of "Add an alternative" (no one to credit, so no form to link).
def _unlinked_none_on_record(read=_read):
    bad = []
    for rel in (LIST, ENTRY):
        lines = read(rel).split('\n')
        for k, line in enumerate(lines):
            if 'None on record' in line or 'none on record' in line:
                near = '\n'.join(lines[max(0, k - 3):k + 1])
                if not re.search(r"@if \(\$addAlt\)[\s\S]*@else", near):
                    bad.append(f'{rel}:{k + 1}')
    return bad


def test_where_no_candidate_is_on_record_the_page_offers_add_an_alternative():
    assert not _unlinked_none_on_record(), _unlinked_none_on_record()
    for v in (LIST, ENTRY):
        src = _read(v)
        assert 'Add an alternative' in src and 'OpportunityPage::addAlternativeHref(' in src, v
    helper = _read('app/app/Custom/OpportunityPage.php')
    f = helper[helper.index('function addAlternativeHref('):helper.index('function emptyNote(')]
    assert "route('identity.signin', ['return' => $form])" in f, 'signed out: through sign-in, back to the form'
    assert "'#add-suggest'" in f


def test_the_none_on_record_scan_catches_a_bare_one():
    fake = {LIST: "<td>\n@empty\n<span>None on record</span>\n"}
    assert _unlinked_none_on_record(lambda r: fake.get(r) or _read(r)) == [f'{LIST}:3']


# ── a signed-out reader never gets a Workspace link (site-wide) ──────────────────

# Places that may build a Workspace opportunity URL directly: signed-in-only surfaces
# (the Workspace, /my, the Ask chat) and the code that owns those routes. Everything
# else, every PUBLIC view and helper, links a contract through
# OpportunityPage::contractHref, which gives the Workspace URL only to a signed-in viewer.
SIGNED_IN_ONLY = (
    'app/resources/views/review/', 'app/resources/views/my/', 'app/resources/views/ask/',
    'app/app/Http/Controllers/MyDashboard.php', 'app/app/Http/Controllers/OpportunitiesWorkspace.php',
    'app/app/Http/Controllers/VolunteerApply.php', 'app/app/Custom/WorkspaceMoves.php',
    'app/app/Custom/WorkspaceNav.php',
    'app/app/Custom/OpportunityPage.php',   # contractHref itself: signed in only
)
_WORKSPACE_LINK = re.compile(r"route\('review\.opportunity'|['\"]/review/opportunities/")


def _public_workspace_links(read=_read):
    bad = []
    for top in ('app/resources/views', 'app/app'):
        for base, _dirs, names in os.walk(os.path.join(ROOT, top)):
            for n in names:
                if not n.endswith('.php'):
                    continue
                rel = os.path.relpath(os.path.join(base, n), ROOT)
                if rel.startswith(SIGNED_IN_ONLY):
                    continue
                for k, line in enumerate(read(rel).split('\n')):
                    if _WORKSPACE_LINK.search(line):
                        bad.append(f'{rel}:{k + 1}')
    return bad


def test_no_public_page_links_a_workspace_dossier_around_the_viewer_check():
    assert not _public_workspace_links(), _public_workspace_links()
    helper = _read('app/app/Custom/OpportunityPage.php')
    f = helper[helper.index('function contractHref('):helper.index('function addAlternativeHref(')]
    assert "return $signedIn && $inQueue" in f and "route('procurement.contract'" in f
    for v in (LIST, ENTRY):
        src = _read(v)
        assert "route('procurement.contract'" not in src, f'{v}: a contract link goes through contractHref'
        assert 'OpportunityPage::contractHref(' in src
    ctl = _read(CONTROLLER)
    assert "return (bool) $request->attributes->get('me');" in ctl, 'the viewer is the session the request loaded'


def test_the_workspace_link_scan_catches_a_public_one():
    fake = {LIST: "<a href=\"{{ route('review.opportunity', ['kind' => 'renewal', 'id' => $id]) }}\">x</a>"}
    assert _public_workspace_links(lambda r: fake.get(r) or _read(r)) == [f'{LIST}:1']


# ── every AI value carries its mark (site-wide) ─────────────────────────────────

# Views that print a candidate from a payload that holds REVIEWED rows only (routers/
# licenses.py reads tier 'curated' through assessmentunit.rendered_sql): the whole block
# is reviewed and says so in its heading, so no per-row mark is needed there.
REVIEWED_ONLY = {
    'app/resources/views/procurement/digital-reform-license-family.blade.php',
    'app/resources/views/procurement/partials/open-source-alternatives.blade.php',
}
_CANDIDATE = re.compile(r"\{\{\s*\$\w+\['candidate'\]\s*\}\}")


def _unmarked_candidates(read=_read):
    bad = []
    for base, _dirs, names in os.walk(VIEWS):
        for n in names:
            if not n.endswith('.blade.php'):
                continue
            rel = os.path.relpath(os.path.join(base, n), ROOT)
            if rel in REVIEWED_ONLY:
                continue
            lines = read(rel).split('\n')
            for k, line in enumerate(lines):
                if _CANDIDATE.search(line):
                    near = '\n'.join(lines[k:k + 3])
                    if not re.search(r"<x-db\.provenance-mark :tier=\"\(\$\w+\['provenance'\]", near):
                        bad.append(f'{rel}:{k + 1}')
    return bad


def test_every_view_that_prints_an_open_source_candidate_prints_its_mark_from_the_data():
    assert not _unmarked_candidates(), _unmarked_candidates()
    assert _CANDIDATE.search(_read(LIST)) and _CANDIDATE.search(_read(ENTRY)), 'non-vacuity'


def test_the_scan_catches_a_candidate_without_its_mark():
    fake = {LIST: "<div>{{ $c['candidate'] }}</div>\n<p></p>\n<p></p>"}
    assert _unmarked_candidates(lambda rel: fake.get(rel) or _read(rel)) == [f'{LIST}:1']


def test_the_brief_is_marked_ai_and_the_ai_coding_value_goes_through_the_partial():
    entry = _read(ENTRY)
    b = entry[entry.index('id="brief"'):entry.index('id="contributions"')]
    assert b.index('<x-db.provenance-mark tier="ai">') < b.index("$brief['summary']"), 'the brief renders unmarked'
    # The list has no AI-coding column since 2026-10-21; the entry renders it through the partial.
    assert "@include('procurement.partials.ai-coding-assessment'" in _read(ENTRY)
    for v in (LIST, ENTRY):
        assert "@include('sub.analysis-tag'" in _read(v)


def test_candidates_and_assessments_carry_their_provenance_from_their_tier():
    c = opp.shape_candidates([
        {"candidate": "QGIS", "candidate_kind": "oss-replacement", "confidence": "strong", "tier": "curated"},
        {"candidate": "GRASS", "candidate_kind": "oss-replacement", "confidence": "strong", "tier": "auto"}])
    assert [(x["candidate"], x["provenance"]) for x in c] == [("QGIS", "reviewed"), ("GRASS", "ai")]
    a = opp.shape_ai_coding({"unit": "line", "product_line": "X",
                             "assessment": {"verdict": "strong", "tier": "ai"}})
    r = opp.shape_ai_coding({"unit": "line", "product_line": "X",
                             "assessment": {"verdict": "strong", "tier": "curated"}})
    assert (a["provenance"], r["provenance"]) == ("ai", "reviewed")
    assert opp.shape_ai_coding({"assessment": None}) is None


# ── contributions: credit and roles ────────────────────────────────────────────

def test_context_is_labelled_by_role_never_by_name_and_agency_staff_are_unofficial():
    assert opp.ROLE_LABELS["agency"] == "agency staff (unofficial)"
    item = opp.context_item({"value": {"role": "agency"}, "body": "b", "credit": "Jane Doe",
                             "published_at": "2026-10-20", "reviewed_at": None})
    assert "credit" not in item and "Jane Doe" not in str(item) and item["role_label"].endswith("(unofficial)")
    ann = _read('api/modules/annotate.py')
    f = ann[ann.index('async def for_opportunity('):ann.index('async def for_solicitation(')]
    assert 'k not in ("credit", "trusted")' in f, 'context leaves the reader without a name'
    assert 'WHERE target_kind = \'opportunity\'' in f and 'annotation_submission' not in f, \
        'only the overlay (what a reviewer accepted) is read'


def test_a_contribution_carries_the_credit_the_person_chose():
    ev = opp.evidence_items({"notes": [{"body": "b", "credit": "a Databook User", "published_at": "2026-10-20",
                                        "reviewed_at": None, "trusted": True, "source_url": "https://x"}]})
    assert ev[0]["credit"] == "a Databook User" and ev[0]["reviewed_at"] is None and ev[0]["trusted"]
    router = _read('api/routers/opportunities.py')
    assert 'annotate.for_solicitation(conn, eid, acc)' in router and 'annotate.for_contracts(conn, [eid], acc)' in router
    entry = _read(ENTRY)
    assert "$n['credit']" in entry and "'published ' . ($c['published_at'] ?? '') . ' by a trusted contributor'" in entry


# ── the draft-ahead job ────────────────────────────────────────────────────────

def test_the_brief_job_is_a_dry_run_unless_apply_and_uses_the_workspaces_own_functions():
    src = _read('api/draft_opportunity_briefs.py')
    head, _, tail = src.partition('if not args.apply:')
    assert tail and 'draft_for(' not in head.split('async def main')[1] and '_ai_questions_for(' not in head.split('async def main')[1]
    assert 'sbr.draft_for(eid)' in tail and 'crv._ai_questions_for(data)' in tail
    assert 'MAX_FAILURES' in tail and 'return 0 if made' in tail
    sb = _read('api/routers/solicitation_briefs.py')
    assert 'return await draft_for(epin)' in sb, 'the Workspace POST and the job share one drafting function'
