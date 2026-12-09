"""Review 2026-11-20 L31: a one-line "... not found" reply echoes the caller's argument
UNQUOTED ("Organization with ID 987654321 not found"), and was stored as evidence, so a
caller could plant the number file_answer then "checked" (the M14 hole by another door).
Executes mcp_server.without_echoes on the replies the tools return."""
import os
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server as ms  # noqa: E402


@pytest.mark.parametrize("reply,kwargs", [
    ("Organization with ID 987654321 not found", {"org_id": 987654321}),          # get_organization_profile
    ("Job posting 987654 not found on the City's central careers portal.", {"job_id": "987654"}),  # get_job_details
])
def test_a_one_line_not_found_reply_is_not_evidence(reply, kwargs):
    assert ms.without_echoes(reply, (), kwargs) == ""


def test_a_reply_with_data_that_mentions_not_found_stays_evidence():
    t = "Committed: $7,180.8M across 1,158 contracts.\nOne contract's vendor was not found in PASSPort."
    assert ms.without_echoes(t, (), {}) == t
