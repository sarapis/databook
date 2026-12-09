"""Reminders: "N questions are still waiting on you" (decision 48; modules/sitereminders.py,
routers/project_sites.py `/_reminders`). Pins who is due, and that nobody is emailed cold."""
import importlib.util
import os
import re
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("sitereminders_t", os.path.join(ROOT, "api/modules/sitereminders.py"))
sr = importlib.util.module_from_spec(spec)
sys.modules["sitereminders_t"] = sr
spec.loader.exec_module(sr)
ROUTER = open(os.path.join(ROOT, "api/routers/site_reminders.py")).read()
MAIN = open(os.path.join(ROOT, "api/main.py")).read()
NOW = datetime(2026, 10, 19, 14, tzinfo=timezone.utc)


def test_the_first_reminder_is_due_when_anything_waits():
    assert sr.due(["a"], None, NOW)
    assert not sr.due([], None, NOW), "nothing waiting, nothing sent"


def test_a_new_question_is_news_at_once():
    assert sr.due(["a", "b"], {"questions": ["a"], "sent_at": NOW - timedelta(hours=2)}, NOW)


def test_the_same_backlog_is_repeated_only_weekly():
    last = {"questions": ["a", "b"], "sent_at": NOW - timedelta(days=6, hours=23)}
    assert not sr.due(["a"], last, NOW), "a subset of what was named, within the week"
    assert sr.due(["a"], {**last, "sent_at": NOW - timedelta(days=7)}, NOW)


def test_the_email_lists_five_with_plain_text_and_their_links():
    m = {"questions": [{"slug": f"q{n}", "number": n, "body": f"<p>Is <em>{n}</em> right?</p>"} for n in range(1, 8)]}
    out = sr.listed(m, [f"q{n}" for n in range(1, 8)], "https://databook.nyc", "undata")
    assert len(out) == 5
    assert out[0] == {"number": 1, "slug": "q1", "text": "Is 1 right?", "short": "Is 1 right?",
                      "url": "https://databook.nyc/sites/undata/questions#q1"}
    long = {"questions": [{"slug": "q", "number": 9, "body": "<p>" + "Administration " * 30 + "</p>"}]}
    text = sr.listed(long, ["q"], "https://databook.nyc", "undata")[0]["text"]
    assert text.endswith("Administration…") and len(text) <= 201, "cut at a word, never mid-word (2026-11-03)"


def _handler(name):
    return re.search(r"\nasync def %s\(.*?(?=\n@router|\n# ──|\Z)" % name, ROUTER, re.S).group(0)


def test_nobody_is_emailed_cold_or_after_stopping():
    due = _handler("reminders_due")
    assert "if email in stopped or (email not in people and email not in invited):" in due
    assert "member=False" in due, "only what a non-member may see is ever named in an email"


def test_every_reminder_endpoint_needs_the_apps_machine_credential():
    for name in ("reminders_due", "reminders_sent", "reminders_stop", "reminders_stopped"):
        assert "await require_editor(request)" in _handler(name), name
    # Included before project_sites, whose /{project} would otherwise take "_reminders".
    assert MAIN.index("app.include_router(site_reminders_router)") < MAIN.index("app.include_router(project_sites_router)")


def test_the_tables_store_lowercase_addresses():
    assert sr.DDL.count("CHECK (email = lower(email))") == 2
