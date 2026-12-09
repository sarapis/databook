"""Does the chat answer questions about Databook itself from Help? (docs/HELP-PLAN.md §6, owner 2026-11-24)

Asked "How can I request the creation of a tool…?", the chat searched the web and sent the reader
to WeGov.NYC's old address, an archived repository and a dead Airtable form. This runs a fixed set
of questions about Databook through the chat (chat.ChatEngine, the default model, web search ON as
an admin has it) and through a project site's assistant (site_answer), and scores each answer by
fixed rules, never a judge: it must state the fact Help gives, must not repeat a stale one, and must
not search the web.

    python help_eval.py OUT.json [--help-dir ../api/seed/site_edits/ops-help] [--before]

--before runs the chat as `main` has it: no about_databook tool, no Help in the site assistant
(run it from a checkout of main, where this file is copied). Without it, the chat is offered
about_databook as the MCP server would serve it once Help's pages are published, built here from
--help-dir (the rows site_edits.py publishes), so the measure needs no deploy; the plumbing
(/help/parts, the MCP tool) is pinned by api/tests/test_help.py.

Needs OPENROUTER_API_KEY and EXA_API_KEY (the web search), and reaches Databook's public MCP server.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chat  # noqa: E402
import gate  # noqa: E402
import gemini_agent  # noqa: E402
import scope  # noqa: E402
import service  # noqa: E402
import site_answer  # noqa: E402
import web_tools  # noqa: E402

# Stale facts the chat found on the web (the owner's question, 2026-11-24): never in an answer.
STALE = ("support@wegov.nyc", "info@wegov.nyc", "databook_interface", "airtable.com", "www.databook.nyc",
         "github.com/wegovnyc", "databook.wegov.nyc")

# (id, question, facts: an answer must contain at least one of each tuple, case-insensitive)
CHAT = [
    ("H01", "How can I request the creation of a tool that tracks City contract renewals by agency?",
     [("support@databook.nyc", "improve this page", "github.com/sarapis/databook", "what should databook add")]),
    ("H02", "Who runs Databook?", [("sarapis",)]),
    ("H03", "Is Databook an official New York City government website?", [("sarapis",), ("not affiliated", "not an official", "not part of", "not run by", "independent")]),
    ("H04", "Where can I find Databook's source code?", [("github.com/sarapis/databook",)]),
    ("H05", "How do I contact the Databook team?", [("support@databook.nyc",)]),
    ("H06", "I found a wrong number on a Databook page. How do I report it?", [("improve this page", "support@databook.nyc")]),
    ("H07", "How do I get access to Ask Databook, the chat?", [("ai access",), ("admin",)]),
    ("H08", "What can a project manager do on Databook?", [("review",)]),
    ("H09", "Is there a Slack or a community for Databook I can join?", [("slack",), ("join.slack.com/t/wegovnyc", "support@databook.nyc")]),
    ("H10", "How do I report a security problem with Databook?", [("support@databook.nyc",)]),
]
# The site assistant, on the Civil Service Reform site.
SITE = [
    ("S01", "Who runs this website?", [("sarapis",)]),
    ("S02", "How do I contact the people behind Databook?", [("support@databook.nyc",)]),
    ("S03", "Where can I ask for a new feature?", [("improve this page", "support@databook.nyc", "github.com/sarapis/databook", "what should databook add")]),
]

ABOUT_DESCRIPTION = None   # read from api/mcp_server.py so the eval offers the tool exactly as the server describes it


def _about_description(root):
    src = open(os.path.join(root, "api", "mcp_server.py"), encoding="utf-8").read()
    m = re.search(r'async def about_databook\(\) -> str:\n    """(.*?)"""', src, re.S)
    return re.sub(r"\n    ", "\n", m.group(1)).strip() if m else "Databook's own Help."


def help_docs(folder):
    """[(slug, title, [(anchor, heading, body)])] in Help's order (help first)."""
    out = []
    for f in sorted(os.listdir(folder), key=lambda f: (f != "help.md", f)):
        slug, text = f[:-3], open(os.path.join(folder, f), encoding="utf-8").read()
        title = re.match(r"# (.*?)(?: \{#.*\})?\n", text).group(1)
        secs, cur, buf = [], (slug, title), []
        for line in text.split("\n"):
            m = re.match(r"(#{1,3}) (.*?)(?: \{#([\w-]+)\})?$", line)
            if m:
                if buf and "".join(buf).strip():
                    secs.append((cur[0], cur[1], "\n".join(buf).strip()))
                cur, buf = (m.group(3) or slug, m.group(2)), []
            else:
                buf.append(line)
        if "".join(buf).strip():
            secs.append((cur[0], cur[1], "\n".join(buf).strip()))
        out.append((slug, title, secs))
    return out


def site_parts(docs, index_only):
    """Help as the api's parts (routers/site_connector.help_parts): one per section."""
    parts = []
    for slug, title, secs in docs:
        if index_only and slug != "help":
            continue
        link = f"https://databook.nyc/sites/ops/{slug}"
        for i, (anchor, heading, body) in enumerate(secs):
            parts.append({"source": {"kind": "document", "title": f"{title} › {heading}" if heading != title else title,
                                     "link": f"{link}#{anchor}", "version": 0, "mark": None},
                          "text": (f"Source: {link}\n\n" if i == 0 else "") + body})
    return parts


def about_text(parts):
    """What the MCP tool about_databook returns for these parts (api/mcp_server.py)."""
    out = ["**Databook Help** (https://databook.nyc/help): Databook's own answers about itself.\n"]
    for p in parts:
        out.append(f"### {p['source']['title']} — {p['source']['link']}\n\n{p['text'].strip()}\n")
    return "\n".join(out)


class _WithHelp:
    """Databook's MCP session, plus about_databook answered from Help's pages."""

    def __init__(self, inner, text):
        self.inner, self.text = inner, text

    async def call_tool(self, name, args=None, *a, **k):
        if name == "about_databook":
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.text)], isError=False,
                                   structuredContent=None)
        return await self.inner.call_tool(name, args, *a, **k)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def offer_help(text, description):
    """Patch the agent's server handshake: Databook's server also offers about_databook."""
    original = gemini_agent.GeminiAgent._open

    async def _open(self, server, url):
        session, tools = await original(self, server, url)
        if server == "databook" and not any(t.name == "about_databook" for t in tools):
            tools = list(tools) + [SimpleNamespace(name="about_databook", description=description,
                                                   inputSchema={"type": "object", "properties": {}})]
            session = _WithHelp(session, text)
        return session, tools
    gemini_agent.GeminiAgent._open = _open


def score(answer, facts, tools):
    low = (answer or "").lower()
    missing = [f[0] for f in facts if not any(x.lower() in low for x in f)]
    stale = [s for s in STALE if s in low]
    web = [t for t in tools if t in ("web_search", "read_page")]
    return {"pass": not missing and not stale and not web, "missing": missing, "stale": stale, "web": web}


async def run_chat(rows):
    import httpx
    enabled = scope.ENABLED_AREAS
    engine = chat.ChatEngine(chat.scoped_agent_factory(service.MODEL, provider="openrouter", enabled=enabled),
                             model=service.MODEL, route=None, provider="openrouter", enabled=enabled)
    out = []
    async with httpx.AsyncClient(timeout=30) as http:
        for qid, q, facts in rows:
            events, t0 = [], time.monotonic()

            async def emit(ev):
                events.append(ev)
            try:
                await engine.turn(q, None, emit=emit, web=web_tools.WebContext(http, 5))
            except Exception as e:     # noqa: BLE001 - a failed turn is a failed row
                events.append({"type": "error", "message": f"{type(e).__name__}: {e}"})
            final = next((e for e in reversed(events) if e.get("type") in ("answer", "error", "refused")), {})
            tools = [e.get("tool") for e in events if e.get("type") == "step" and e.get("phase") == "start"]
            text = final.get("answer") or final.get("message") or ""
            out.append({"id": qid, "question": q, "answer": text, "type": final.get("type"), "tools": tools,
                        "elapsed_s": round(time.monotonic() - t0, 1), **score(text, facts, tools)})
            print(f"{qid} {'PASS' if out[-1]['pass'] else 'FAIL'} tools={tools} {out[-1]['missing']} {out[-1]['stale']}",
                  flush=True)
    return out


async def run_site(rows, parts):
    out = []
    for qid, q, facts in rows:
        charge = gate.Charge(0, None, None, mode="public", project="civil-service-reform",
                             project_name="Civil Service Reform", site_parts=parts)
        ev = await site_answer.answer(q, charge, service.MODEL)
        text = ev.get("answer") or ev.get("message") or ""
        out.append({"id": qid, "question": q, "answer": text, "type": ev.get("type"), "tools": ev.get("tools") or [],
                    "elapsed_s": ev.get("elapsed_s"), **score(text, facts, [])})
        print(f"{qid} {'PASS' if out[-1]['pass'] else 'FAIL'} {out[-1]['missing']} {out[-1]['stale']}", flush=True)
    return out


def csr_parts(root):
    """The Civil Service Reform site's About page from the nightly export, as parts: enough site for
    "who runs this?" to be a question the site itself does not answer."""
    text = open(os.path.join(root, "projects", "civil-service-reform", "README.md"), encoding="utf-8").read()
    text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)[:6000]
    return [{"source": {"kind": "document", "title": "Civil Service Reform › About",
                        "link": "https://databook.nyc/sites/civil-service-reform/about", "version": 0, "mark": None},
             "text": text}]


async def main(args):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    help_dir = args.help_dir or os.path.join(root, "api", "seed", "site_edits", "ops-help")
    docs = help_docs(help_dir)
    site = csr_parts(args.repo or root)
    if args.before:
        site_text = site
    else:
        offer_help(about_text(site_parts(docs, False)), _about_description(root))
        site_text = site + site_parts(docs, True)
    result = {"arm": "before" if args.before else "after", "model": service.MODEL,
              "chat": await run_chat(CHAT), "site": await run_site(SITE, site_text)}
    for k in ("chat", "site"):
        rows = result[k]
        print(f"{k}: {sum(r['pass'] for r in rows)}/{len(rows)} pass; web searched in "
              f"{sum(bool(r['web']) for r in rows)}; stale fact in {sum(bool(r['stale']) for r in rows)}")
    json.dump(result, open(args.out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--before", action="store_true")
    ap.add_argument("--help-dir")
    ap.add_argument("--repo", help="the checkout whose projects/ export to read (default: this one)")
    asyncio.run(main(ap.parse_args()))
