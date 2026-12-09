"""The capital project page and the projects list show EVERY agency project the
Dashboard lists under one capital project id (defect 29; the api serves them since
#789), and get_recent_events cuts notice titles by the one rule (defect 37)."""
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_the_project_page_lists_every_agency_project_and_says_whose_history_it_is():
    v = _src("app", "resources", "views", "capitalproject.blade.php")
    assert "$agencyProjects = $sched['agency_projects'] ?? [];" in v
    assert "@foreach($agencyProjects['rows'] as $ap)" in v and 'id="agency-projects"' in v
    # The header names the count, never one agency project's phase as the project's.
    block = v.split("if ($severalAgencyProjects) {", 1)[1].split("}", 1)[0]
    assert "$phaseText = count($agencyProjects['rows'])" in block and "$slipLine = null;" in block
    # The single phase rows are hidden when there are several; history says whose.
    assert "@if(!$severalAgencyProjects)" in v
    assert v.count("$onlyPid") >= 3 and "for this project{{ $slipSubject }} has moved" in v
    assert "the forecast history below follows this one" in v


def test_no_blade_directive_is_glued_to_a_word_in_the_changed_views():
    for name in ("capitalproject.blade.php", "projects.blade.php"):
        code = re.sub(r"\{\{--.*?--\}\}", "", _src("app", "resources", "views", name), flags=re.S)
        code = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
        assert not re.search(r"[A-Za-z0-9_]@(if|endif|else|foreach|endforeach)\b", code), name


def test_the_projects_list_names_the_count_and_each_phase():
    v = _src("app", "resources", "views", "projects.blade.php")
    assert "@if(!empty($r['agency_projects']['several']) && !empty($r['agency_projects']['rows']))" in v
    assert "@foreach($r['agency_projects']['rows'] as $ap)" in v


def test_recent_events_titles_use_the_one_rule():
    src = _src("api", "mcp_server.py")
    body = src.split("async def get_recent_events", 1)[1].split("\n@mcp.tool", 1)[0]
    assert "crolnotice.title(r)" in body
    assert "[:100]" not in body and '"…"' not in body, "a second truncation rule"
