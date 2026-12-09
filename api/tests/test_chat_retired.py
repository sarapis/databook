"""/api/chat is retired (owner, 2026-10-01): it was unauthenticated and spent
Gemini credit per POST, its widget was commented out, and nobody called it."""
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.mark.asyncio
async def test_the_chat_route_answers_gone_without_credentials(client):
    r = await client.post("/api/chat", json={"message": "hello", "history": []})
    assert r.status_code == 410, r.text[:200]
    assert r.json()["result"] == "Gone"


def test_nothing_can_run_a_chat_generation():
    for rel in (("api", "chatbot.py"), ("app", "resources", "views", "sub", "chat_widget.blade.php")):
        assert not os.path.exists(os.path.join(ROOT, *rel)), f"{'/'.join(rel)} is back"
    main = open(os.path.join(ROOT, "api", "main.py"), encoding="utf-8").read()
    assert "from chatbot import" not in main
    gone = main[main.index("async def retired_chat("):]
    gone = gone[:gone.index("\n@app", 1)]
    assert ".error(" not in gone, "an anonymous caller can reach it: ERROR would spam Sentry"
