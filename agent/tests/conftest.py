"""Agent tests never file answers with prod Databook, whatever key the laptop holds."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scope  # noqa: E402
import server_map  # noqa: E402

# The chat's areas are the MCP server's tool groups (scope.py), read from the server at run time.
# Every test runs on the server's real map, built from api/mcp_server.py, and never re-read.
scope.load_groups(server_map.payload())


@pytest.fixture(autouse=True)
def _never_file_answers(monkeypatch):
    import answer_record
    monkeypatch.setattr(answer_record, "file_answer", lambda *a, **k: None)
