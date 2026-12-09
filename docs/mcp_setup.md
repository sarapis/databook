# DatabookNYC MCP Server

Connect any MCP client to New York City government data through Databook:
`https://api.databook.nyc/mcp`. Public. **53 tools**:
- **52 read-only data tools**: organizations, people, salaries and jobs, contracts, vendors
  and solicitations, capital projects, budgets, legislation, schools, facilities, City
  Record notices, and the Digital Services technology analysis.
- **`file_answer`**: files your tool's answer with its sources (below).

The page of record, with every tool listed, is **https://databook.nyc/mcp**. This file is
the short version for the repository.

## Connect

**Claude Code**

```bash
claude mcp add --transport http databook-nyc https://api.databook.nyc/mcp
```

The open-source catalogue that Databook's chat also uses is a separate public server:

```bash
claude mcp add --transport http govoss https://mcp.govoss.cat
```

**Claude Desktop / claude.ai**: add a custom connector with the URL
`https://api.databook.nyc/mcp` and leave the OAuth fields empty. Or, in
`claude_desktop_config.json`:

```json
{ "mcpServers": { "databook-nyc": { "url": "https://api.databook.nyc/mcp" } } }
```

Any other MCP client (Cursor, VS Code, the OpenAI / Gemini agent SDKs) takes the same URL.

## Limits and keys (2026-10-06)

- **No key is needed.** Fair use is **60 requests a minute per address** (nginx `mcp_anon`).
  An agent's question is a few requests. Faster bursts get HTTP 429.
- **A personal key** raises that to **300 a minute, per key** (nginx `mcp_key`). Signed-in
  Databook users create one, and can revoke it, at https://databook.nyc/my/ai-tools. Send it
  as `Authorization: Bearer dbk_...`:

  ```bash
  claude mcp add --transport http databook-nyc https://api.databook.nyc/mcp --header "Authorization: Bearer dbk_..."
  ```

  - The MCP server checks every key. An unknown or revoked one is refused (401), never
    served as anonymous.
  - Keys are stored only as hashes (`api/routers/mcp_keys.py`).
  - A claude.ai or Claude Desktop connector cannot send a key; it uses the open limit.
- The server's OAuth endpoints are a stub that claude.ai's connector handshake needs. They
  authenticate nothing; a token they issue is anonymous.

## Answer the way Ask Databook does

The server offers an MCP prompt, **`ask_databook`**, with the rules Databook's chat follows:
- its scope;
- the lookup budget;
- never compute a figure;
- committed money and authorized limits apart;
- running or ended stated;
- link the record.

In Claude Code: `/mcp__databook-nyc__ask_databook`. The rules are `agent/scope.py`'s, verbatim
where they apply (`api/tests/test_mcp_access.py` pins them).

## Filing an answer: `file_answer` (2026-10-07)

When your tool has answered, it can call `file_answer(question, answer, model)`. The
`ask_databook` prompt asks it to. Databook then does what it does for its own chat:
- **Checks every figure** (money, counts, percentages, dates, contract ids) against what
  Databook's tools returned **in that MCP session**. This is `agent/grounding.py`, the
  chat's own check; the MCP image carries a byte-identical copy at
  `api/modules/grounding.py`, pinned by `test_mcp_answers_api.py`. A sentence carrying a
  figure none returned is removed, and the tool is told which.
- **Keeps the City files** behind the tools used (`routers/answers.py`).
- **Returns a link**, `https://databook.nyc/answers/{id}`, private to the key's owner
  until they publish it.

Rules:
- **A personal key is required**: the record belongs to a person.
- **100 a day per person**, New York's day (`MCP_DAILY_ANSWERS`).
- **The evidence is the server's own record** of the session's tool results, never
  the client's account of them. It is kept in memory for six hours, keyed on the
  request's `mcp-session-id` (`remember_result`).
- **Figures from other servers cannot be checked**, so a sentence carrying one is removed.
- **The record is what the tool filed**, which may differ from what it showed the user.

The MCP server posts to the api's `POST /provenance/mcp-answers` with `MCP_RECORD_KEY`
(set the same value for `api` and `mcp`; unset = filing is unavailable).

What your own tool does **not** get, and Ask Databook on databook.nyc does:
- the check on every answer *before* the reader sees it (yours is checked only when filed);
- saved conversations;
- the tables panel and charts.

The Digital Services tools still return their rows as data
(`structuredContent.artifacts`) for a client that shows them.

## Self-hosting

`api/mcp_server.py` (the tools) and `api/serve_mcp.py` (the HTTP wrapper), image
`api/Dockerfile.mcp`, run as the `mcp` service in `docker-compose.yml`. It reads Postgres as
the read-only `databook_mcp` role, and the Digital Services tools read the api's
`/oce/...` endpoints (`DATABOOK_API_BASE`).
