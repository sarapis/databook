# Civic-AI agent (plan step 4)

Answers questions about how NYC buys technology, from two MCP servers:
**Databook** (`https://api.databook.nyc/mcp`: procurement + the Digital Services
analysis) and **govoss.cat** (`https://mcp.govoss.cat`: the government open-source
catalogue, source of truth for alternatives, licences and adopters).

- `civic_agent.py` — Claude Sonnet 5.5 (`claude-sonnet-5-5`, effort `medium`) through the Anthropic SDK's tool
  runner; the loop runs locally so every tool result is available to check.
- `grounding.py` — keeps a sentence only if each figure in it (money, counts,
  percentages, dates, contract ids) appears in a tool result; removed sentences
  are listed, never silently rewritten. Tests: `pytest agent/tests`.
- `common.py` — what every arm shares (servers, system prompt, `Answer`); no model SDK.

**Ask Databook, the chat** (`docs/ASK-DATABOOK-PLAN.md`), container `databook-agent`:
- `service.py` — FastAPI: `POST /ask/run` streams one JSON event per line (start, steps,
  then ONE grounded answer or an error); `GET /health`. Gated by `gate.py`; still no
  port and no nginx route until PR 3 (`api/tests/test_ask_agent_deploy.py`).
- `chat.py` — one turn: timeout 60 s, a lookup budget (8 lookups or 40 s), follow-ups with no cap per conversation (the model is sent the last 20 turns; the api keeps the conversation), cost.
- `gate.py` — the sign-in gate: `X-Ask-Ticket` redeemed with the api before any model
  call (person + today's quota), settled after (a private answer record, or a refund).
  `ASK_GATE=off` is for laptop measurement only.
- `scope.py` — which tools the chat offers (the MCP server's tool groups, read from
  `resource://databook/tool-groups`, less `NEVER_IN_CHAT`), the scoped prompt, and `out_of_scope` (a fixed reply
  with a working databook.nyc link). `steps.py` — each tool call in plain English.
- `Dockerfile` + `service-dependencies` (every package pinned, same base as the api).

- `run_eval.py` — scores the agent on `api/seed/eval_test_set.csv` (72 questions: N01-N04 out
  of scope, F01-F02 follow-ups, chat modes only) with a judge model. **Dry run by default; `--yes` spends API credit.**
- `../docs/eval/tool_eval.py` — the tool-level harness (calls the MCP tools
  directly, no model): 54 of 66 correct on 2026-10-02.

```bash
pip install -r agent/requirements.txt
python3 agent/civic_agent.py "Which DCWP technology contracts expire before 2030?"
python3 agent/run_eval.py            # estimate only
python3 agent/run_eval.py --yes      # score
python3 agent/run_eval.py --agent gemini --scope ds --judge gemini-3.5-flash --yes
                                     # the chat, in-process: latency + cost per question, nothing filed
# the chat through its container (prod data):
docker build -t databook-agent agent/
docker run -d --name ask -p 127.0.0.1:8590:8090 -e GEMINI_API_KEY -e ASK_GATE=off -e DATABOOK_MCP_URL=https://api.databook.nyc/mcp databook-agent
python3 agent/run_eval.py --agent gemini --scope ds --via-service http://127.0.0.1:8590 --judge gemini-3.5-flash --yes
```

Credentials: `ANTHROPIC_API_KEY`, an `ant auth login` profile, or
`~/.config/anthropic/api_key`. On macOS python.org builds, set
`SSL_CERT_FILE=$(python3 -m certifi)` if HTTPS fails certificate checks.
