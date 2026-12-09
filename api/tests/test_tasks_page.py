"""Tasks, /my/tasks (docs/TASKS-PLAN.md §3; owner, 2026-12-03).

Pinned: Tasks is a READER. No row reaches the page except through its source's own per-person read, which
owns who may see it, so the page holds no SQL, writes nothing, and calls only the reads it names. And the two
pages it replaced 301 to it through the one map, WorkspaceMoves.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


SRC = _read("app", "app", "Http", "Controllers", "MyTasks.php")
CODE = re.sub(r"/\*.*?\*/|//[^\n]*", "", SRC, flags=re.S)


def test_tasks_holds_no_sql_and_writes_nothing():
    for bad in ("DB::", "SELECT ", "->table(", "->insert", "->update(", "->delete(", "Cache::put"):
        assert bad not in CODE, bad
    assert "'post'" not in CODE and "'put'" not in CODE and "'delete'" not in CODE, "a reader only"


def test_every_row_comes_through_its_sources_own_read():
    reads = set(re.findall(r"adminReq\('([^']+)'", CODE))
    assert reads == {"/project-sites/_my/suggested-questions", "/project-sites/_my/referrals", "/project-sites/_tasks/mine",
                     "/project-sites/_tasks/closed?days=30", "/project-sites/_my/waiting-suggestions"}, reads
    # the queues and the projects: the menu's one model (WorkspaceNav over /review/queues), never read again here
    assert "WorkspaceNav::build($me)" in CODE and "/review/queues" not in CODE
    # join requests: their owner's read, a count, only for the project's Managers
    assert "WorkspaceProjects::manager($me, $slug) && ($n = count(ProjectMembership::requests($slug)))" in CODE


def test_my_projects_and_my_questions_301_to_tasks():
    moves = _read("app", "app", "Custom", "WorkspaceMoves.php")
    assert "'/my/projects'                 => ['my.tasks'" in moves and "'/my/questions'                => ['my.tasks'" in moves
    web = _read("app", "routes", "web.php")
    assert "Route::get('/my/projects', fn () => redirect(\\App\\Custom\\WorkspaceMoves::projects(), 301));" in web
    assert "Route::get('/my/questions', fn () => redirect(\\App\\Custom\\WorkspaceMoves::questions(), 301))" in web
    assert "WorkspaceHub::class, 'projects'" not in web and "MyQuestions::class" not in web


def test_held_suggestions_reach_only_the_projects_managers():
    """Owner, 2026-12-03: a project's Managers see its suggestions waiting for an OK or held, as counts; the api
    answers only for the projects this person manages, and the rows stay on Manage site › Questions."""
    api = _read("api", "routers", "site_questions.py")
    body = api[api.index("async def my_waiting_suggestions"):]
    body = body[:body.index("\n@router")]
    assert 'await gate(request, "person")' in body and "if person is None" in body
    assert 'ps.project_access(person, p)["manager"]' in body
    assert 'response.headers["Cache-Control"] = "no-store"' in body
    mod = _read("api", "modules", "siterecommend.py")
    fn = mod[mod.index("async def waiting_counts"):mod.index("# ── managers (the City queue, C4)")]
    assert "count(*)" in fn and "email" not in fn, "counts only, never an address"
    assert "#suggestions" in SRC and "'action' => 'Review'" in SRC


def test_the_tasks_count_is_the_pages_own_waiting_list():
    """Owner, 2026-12-04 (design review m1): "Tasks 5" in the Workspace row and "5 tasks waiting on you" on the Feed are
    the rows /my/tasks lists under Waiting on you: one computation (MyTasks::rows), one owner of the cached figure
    (TasksCount), and the page stores what it just listed so the two agree after a visit."""
    tc = _read("app", "app", "Custom", "TasksCount.php")
    assert "MyTasks::rows($me, WorkspaceNav::build($me), true)['waiting']" in tc
    assert "TasksCount::put($me, $built['waiting'])" in CODE
    assert "'waiting' => $known ? $waiting : null" in CODE, "a failed read is unknown, never a low count"
    row = _read("app", "resources", "views", "components", "db", "workspace-row.blade.php")
    shell = _read("app", "resources", "views", "components", "db", "workspace.blade.php")
    dash = _read("app", "app", "Http", "Controllers", "MyDashboard.php")
    assert ":tasks=\"\\App\\Custom\\TasksCount::waiting($wsMe)\"" in shell
    assert "'tasksWaiting' => \\App\\Custom\\TasksCount::waiting($me)" in dash
    # m10: Tasks is current on /my/tasks only; a project's pages sit under the app bar's Projects.
    assert "['tasks', 'Tasks', route('my.tasks'), $section === 'tasks'," in row and "isProject" not in row
