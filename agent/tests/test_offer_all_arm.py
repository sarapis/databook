"""The routing baseline's "offer everything" arm (docs/ASK-TOOL-ROUTING-PLAN.md step 1):
a measurement switch only. It offers exactly the tools it is given, and no list it builds
from can carry a tool that writes or names one employee."""
import chat
import scope


def test_the_factory_offers_exactly_the_tools_given():
    make = chat.scoped_agent_factory("deepseek/deepseek-v4-flash", client=object(), provider="openrouter",
                                     enabled=scope.ALL_AREAS, tools={"get_city_revenue"})
    assert make().allow == frozenset({"get_city_revenue"})


def test_without_tools_the_factory_is_unchanged():
    make = chat.scoped_agent_factory("deepseek/deepseek-v4-flash", client=object(), provider="openrouter",
                                     enabled=scope.ALL_AREAS)
    assert make().allow == scope.chat_tools(scope.ALL_AREAS) == scope.every_group_tools()


def test_no_chat_allowlist_offers_a_tool_that_writes_or_names_a_person():
    every = frozenset().union(scope.chat_tools(scope.ALL_AREAS), *scope.AREA_TOOLS.values(),
                              *scope.SITE_TOOLS_BY_SITE.values())
    assert not (every & scope.NEVER_IN_CHAT)
