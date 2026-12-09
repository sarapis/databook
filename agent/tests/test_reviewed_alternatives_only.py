"""Ask Databook names an open-source alternative only from Databook's reviewed list
(owner, 2026-10-11; docs/PROJECT-SITES-PLAN.md decision 23).

govoss.cat stays the source of each entry's FACTS (licence, adopters), but its own
`find_replacements` returns the catalogue's matches, which nobody at Databook decided;
the chat must not be able to call it, and its instructions must say where alternatives
come from.
"""
import scope
import common


def test_the_catalogues_own_matches_are_not_a_tool_the_chat_can_call():
    assert "find_replacements" not in scope.GOVOSS_TOOLS
    assert {"search_entries", "get_entry"} <= scope.GOVOSS_TOOLS, "the catalogue's facts stay reachable"
    assert "get_open_source_alternatives" in scope.DATABOOK_TOOLS, "Databook's reviewed list stays reachable"


def test_the_instructions_send_alternatives_to_the_reviewed_list():
    text = " ".join(str(v) for k, v in vars(common).items() if isinstance(v, str))
    assert "only from get_open_source_alternatives" in text
