"""What every civic-AI agent arm shares: the two MCP servers, the system prompt,
and the Answer record. No model SDK is imported here, so the chat service
(Gemini only) does not need the Anthropic SDK to read the prompt.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

# Inside Databook's Docker network the chat service reaches MCP directly
# (http://mcp:8082/mcp): no Cloudflare, no UA filter, no public rate limit.
SERVERS = {
    "databook": os.environ.get("DATABOOK_MCP_URL", "https://api.databook.nyc/mcp"),
    "govoss": "https://mcp.govoss.cat",
}
UA = {"User-Agent": "databook-civic-ai-agent/1 (+https://databook.nyc)"}


def headers_for(server: str) -> dict:
    """The headers for one MCP server. A personal Databook key (DATABOOK_MCP_KEY,
    `dbk_...`, from the Workspace's "Your own AI tool" page) lifts the public MCP's
    per-address limit for a laptop eval run; it is sent to DATABOOK's server ONLY,
    never to govoss.cat or anyone else. The chat on prod reaches MCP inside the
    Docker network, past nginx and its limits, and needs none."""
    key = os.environ.get("DATABOOK_MCP_KEY", "").strip()
    if server == "databook" and key:
        return {**UA, "Authorization": f"Bearer {key}"}
    return dict(UA)

SYSTEM = """You answer questions about how New York City buys and runs technology, for \
journalists, agency staff, Council staff and residents. You have two sets of tools:

- Databook: NYC procurement records and Databook's Digital Services analysis. For any \
question about technology spending, use the Digital Services tools \
(get_digital_services_overview, get_renewal_queue, search_technology_contracts, \
get_agency_digital_profile, get_product_families, get_master_agreements, \
get_data_purchases, get_technology_vendors, get_web_estate_host, get_call_center_lens). \
search_contracts and get_contract_stats cover every City contract, not only technology.
- govoss.cat: the government open-source catalogue. It is the source of truth for an \
open-source product's licence and its government adopters. Name an open-source \
ALTERNATIVE to a City purchase only from get_open_source_alternatives: those are the \
ones Databook's reviewers decided. Databook supplies the City's side: which contracts, \
how much, and when they end. An entry's adopters and licence come from get_entry: \
search_entries returns compact records without adopters, and its catalogue_count is how \
many government catalogues list the entry, never how many governments use it.

Answer only from what the tools return, and quote figures as the tools give them. Each \
Databook result ends with a source page: name it, so a reader can check. If the tools \
do not hold the answer, say so plainly rather than estimating.

Some figures look alike and are not. A master agreement's registered amount is the most \
that may be bought under it, not money spent or committed: never add it to committed \
value. A contract still in approval has no contract id and is not committed. An agency \
may be published under an older name (DoITT is the Office of Technology and Innovation).

Review flags are prompts to investigate, not findings, and Databook makes no \
judgement of waste or overpayment; neither should you. The security posture of City \
websites is deliberately not published: do not speculate about it."""



@dataclass
class Answer:
    question: str
    raw: str
    grounded: str
    removed: list
    tool_calls: list = field(default_factory=list)   # [(name, input)]
    tool_results: list = field(default_factory=list)  # [text]
    stop_reason: str | None = None
    usage: dict = field(default_factory=dict)
    history: list = field(default_factory=list)       # the model conversation, for a follow-up
    artifacts: list = field(default_factory=list)     # data tables from the Databook tools (artifacts.py)
    limited: bool = False                             # the lookup budget stopped a lookup (gemini_agent)
    cost_usd: float | None = None                     # the provider's own figure (openrouter_agent); None = price it
    timings: dict = field(default_factory=dict)       # where the turn's time went, content-free (ms_since)


def ms_since(clock, start) -> int:
    """Milliseconds on `clock` (seconds) since `start`. A turn's timings (Answer.timings,
    stored on its ticket by api/routers/ask.py) hold only numbers, tool names and server
    names: never a question, an argument or a reply."""
    return max(0, int(round((clock() - start) * 1000)))




# A lookup the model already made (same tool, same arguments): answered with this note
# instead of running again, and it does not spend the lookup budget (W0, 2026-10-26: one
# answer searched contracts, solicitations and notices twice each and ran out before it
# read the contract the question was about). `agent.done_calls` may be seeded for a whole
# conversation (project_tools: the site's overview is read once per chat).
REPEATED = ("not run again: you already made this exact lookup, and its result is above. "
            "Use that result; do not repeat a lookup.")


def side_group(agent, name: str):
    """(group, limit) when this tool has a lookup budget of its own, beside the City lookups
    (web search: web_tools.attach sets agent.side_budgets); None when it spends the turn's.
    A tool past its own budget is answered SIDE_SPENT and the turn goes on: the City
    lookups are still the model's to use."""
    return (getattr(agent, "side_budgets", None) or {}).get(name)


def side_left(agent, used: dict) -> bool:
    """A budget of its own still has lookups left: a turn whose City lookups are spent keeps
    its tools on for it (measured 2026-10-27: the Cognyte question spent its City lookups
    first, and the engine switched every tool off with five web lookups unused)."""
    limits = {g: n for g, n in (getattr(agent, "side_budgets", None) or {}).values()}
    return any(used.get(g, 0) < n for g, n in limits.items())


CITY_SPENT = ("not run: this question has used its Databook lookups. Answer from what they returned, "
              "and say plainly what you could not check; a web lookup is still possible if the question needs one.")


SIDE_SPENT = ("not run: this question has used its web lookups. Use what the earlier web results "
              "returned, and Databook's tools for City records.")


def call_key(name: str, args) -> str:
    """One lookup's identity: the tool and its arguments, in a stable order."""
    import json
    return name + ":" + json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str)
