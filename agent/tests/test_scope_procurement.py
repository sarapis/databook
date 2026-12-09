"""What the chat answers (plan P3/P4, 2026-10-09; every area since #1617, 2026-12-05, when
ASK_SCOPE was retired). The full chat (scope.ALL_AREAS, the eval arm "procurement") answers every
area its tools cover; the "ds" arm keeps the Digital-Services-only chat, byte for byte, to compare.
The prompt, the out_of_scope tool and its fixed reply follow the areas, so they never disagree."""
import re

import pytest

import chat
import scope

DS, BOTH = scope.EVAL_ARMS["ds"], scope.EVAL_ARMS["procurement"]


def test_every_chat_runs_every_area_and_the_ds_arm_is_kept_to_compare():
    assert scope.ENABLED_AREAS == BOTH == scope.ALL_AREAS
    assert DS == ("digital_services",)
    assert not hasattr(scope, "enabled_areas")


def test_the_default_scope_is_byte_for_byte_the_chat_as_it_was():
    # the pre-P3 strings, verbatim: a reader of the ds chat sees no change
    assert scope.system_for(DS) is scope.SYSTEM_DS
    assert scope.out_of_scope_reply("schools", DS) == (
        "I can only answer questions about how New York City buys and runs technology, "
        "and about open-source alternatives. Databook's schools pages cover this question: "
        "https://databook.nyc/schools")
    assert scope.out_of_scope_tool(DS).description == scope.OUT_OF_SCOPE.description == (
        "Call this, and nothing else, when the question is not about how New York City buys or "
        "runs technology, nor about open-source alternatives. The person is shown a fixed reply "
        "that points to the part of databook.nyc that covers the topic.")
    agent = chat.scoped_agent_factory("m", client=object(), enabled=DS)()
    assert agent.system == scope.SYSTEM_DS and agent.allow == scope.TOOLS


def test_the_full_prompt_answers_every_area_and_names_only_tools_it_offers():
    p = scope.system_for(BOTH)
    assert "contracts that are not technology" not in p and "Scope: you answer about New York City government" in p
    every = scope.chat_tools(BOTH)
    named = set(re.findall(r"\b(?:get|search|find|list)_[a-z_]+\b", p))
    assert named and named <= every, named - every
    for rule in ("call out_of_scope", "Never compute a figure yourself", "never use more than six",
                 "never add a contract's amendment rows", "never $0", "July 1 to June 30",
                 "\"March 31, 2030\"", "two suppliers share", "matched on the vendor's name"):
        assert rule in p, rule
    # every other paragraph of the ds rules is kept, word for word
    for para in scope.SCOPE.strip().split("\n\n")[1:]:
        assert para in p


def test_every_area_is_in_scope_and_only_nycha_is_redirected():
    enum = set(scope.out_of_scope_tool(BOTH).parameters_json_schema["properties"]["topic"]["enum"])
    assert enum == {"nycha", "other"}
    reply = scope.out_of_scope_reply("nycha", BOTH)
    assert reply.startswith("I can only answer questions about New York City government")
    assert scope.out_of_scope_reply("capital_projects", BOTH).endswith("https://databook.nyc/search")
    assert reply.endswith("https://databook.nyc/o/170020034-new-york-city-housing-authority")
    # a topic the scope no longer redirects falls back to search, never to a contracts page
    assert scope.out_of_scope_reply("contracts_and_spending", BOTH).endswith("https://databook.nyc/search")


def test_the_agent_and_the_engine_take_the_enabled_areas_together():
    agent = chat.scoped_agent_factory("m", client=object(), enabled=BOTH)()
    assert agent.system == scope.system_for(BOTH) and agent.system.startswith(scope.SYSTEM_ALL)
    assert agent.allow == scope.every_group_tools()
    civil_only = chat.scoped_agent_factory("m", client=object(), enabled=("digital_services", "civil_service"))()
    assert civil_only.system == scope.SYSTEM_DS
    procurement_only = chat.scoped_agent_factory("m", client=object(), enabled=("digital_services", "procurement"))()
    assert procurement_only.system == scope.SYSTEM_PROCUREMENT
    assert list(agent.stop_tools) == ["out_of_scope"]
    assert "contracts_and_spending" not in agent.stop_tools["out_of_scope"].parameters_json_schema["properties"]["topic"]["enum"]
