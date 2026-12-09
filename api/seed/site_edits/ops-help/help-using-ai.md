# Using Databook with AI {#ai}

## Ask Databook {#chat}

**Ask Databook** ([databook.nyc/chat](https://databook.nyc/chat)) answers questions
from the City's records: it looks figures up with Databook's own tools, and before an
answer is shown, every figure in it is checked against what it looked up; a figure it
cannot back is removed. It is open to people an admin has given AI access: sign in,
open the chat, and use **Ask for AI access** to say what you would use it for.

Each project site also has a small **assistant** in its corner, open to everyone, that
answers from that site's pages.

## Your own AI assistant {#mcp}

Databook's **MCP server** lets Claude, ChatGPT and other AI tools look things up in
Databook directly. Setup for each tool is on [databook.nyc/mcp](https://databook.nyc/mcp).
It is open at 60 requests a minute; a personal key from
[your AI tools page](https://databook.nyc/my/ai-tools) raises that to 300. To answer
the way Databook's own chat does, load the MCP prompt `ask_databook`.

## For developers {#developers}

- The REST API: [api.databook.nyc/docs](https://api.databook.nyc/docs)
- A guide for AI agents: [databook.nyc/llms.txt](https://databook.nyc/llms.txt)
- The code: [github.com/sarapis/databook](https://github.com/sarapis/databook)

## How the chat is tested {#tested}

The chat is asked a fixed set of test questions every week, and the results are public:
[Testing the answers](https://databook.nyc/sites/ops/testing-the-answers).
