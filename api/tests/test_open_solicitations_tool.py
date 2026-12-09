"""get_open_solicitations reads the ONE definition of upcoming (modules/solicitationscope),
2026-10-09. It filtered "RFx Status" on '%open%' / '%active%', which PASSPort never uses
(Released, Planned, Responses Received, Selections Made, Closed), so it always answered
"none" while 118 released solicitations were due ahead; and it sorted M/D/YYYY text."""
import os
import re

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _tool():
    src = open(os.path.join(API, "mcp_server.py"), encoding="utf-8").read()
    return src.split("async def get_open_solicitations", 1)[1].split("\n@mcp.tool", 1)[0]


def test_the_tool_reads_the_shared_upcoming_definition_and_its_parsed_dates():
    body = _tool()
    assert "solicitationscope.UPCOMING_SQL" in body
    assert "x.due_date ASC" in body, "sort on the parsed date, never the text"
    assert "(x.status = 'Released') DESC" in body, "open ones lead; a planned due date is only a plan"
    assert 'ZoneInfo("America/New_York")' in body, "today is New York's"


def test_no_tool_guesses_a_status_passport_does_not_use():
    src = open(os.path.join(API, "mcp_server.py"), encoding="utf-8").read()
    assert not re.search(r'"RFx Status"\s+ILIKE\s+\'%(open|active)%\'', src, re.I)
