"""Every tool the chat can call has a plain-English step (steps.py): an unlabelled one shows
the reader "Looking something up…", which says nothing. Seven procurement tools and the
four project-site reads had none until W0 (2026-10-26); the two web tools are offered from W1."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import project_tools  # noqa: E402
import scope  # noqa: E402
import steps  # noqa: E402
import web_tools  # noqa: E402


def test_every_tool_the_chat_can_call_has_a_label():
    callable_ = (frozenset().union(scope.chat_tools(scope.ALL_AREAS), *scope.SITE_TOOLS_BY_SITE.values())
                 | set(project_tools.NAMES) | set(web_tools.NAMES))
    missing = sorted(t for t in callable_ if t not in steps.LABELS)
    assert missing == [], f"label these in steps.LABELS: {missing}"


def test_no_label_is_left_for_a_tool_nobody_offers():
    callable_ = (frozenset().union(scope.chat_tools(scope.ALL_AREAS), *scope.SITE_TOOLS_BY_SITE.values())
                 | set(project_tools.NAMES) | set(web_tools.NAMES))
    assert sorted(set(steps.LABELS) - callable_) == []


def test_an_agency_slot_takes_a_plain_name_and_falls_back_without_one():
    assert steps.label("get_agency_procurement", {"agency": "NYPD"}) == "Opening NYPD's Procurement tab…"
    assert steps.label("get_agency_procurement", {}) == "Opening the agency's Procurement tab…"
