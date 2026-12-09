"""S0's topic check (agent/topic.py; docs/ONE-CHAT-PLAN.md §7.3): one cheap call, one word,
and anything short of a clear SAME is a new topic. Stub model calls: no network, no spend."""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import openrouter_agent  # noqa: E402
import topic  # noqa: E402

CHECK = {"title": "DCAS technology contracts", "question": "Which DCAS contracts end soonest?",
         "answer": "Three DCAS contracts end in 2026. " + "More detail. " * 200}


class Stub(openrouter_agent.OpenRouterAgent):
    def __init__(self, reply=None, raises=None, hang=False):
        super().__init__(model="deepseek/deepseek-v4-flash", client=object(), api_key="sk-or-v1-x")
        self.reply, self.raises, self.hang, self.bodies = reply, raises, hang, []

    async def _complete(self, body):
        self.bodies.append(body)
        if self.hang:
            await asyncio.sleep(60)
        if self.raises:
            raise self.raises
        return {"choices": [{"message": {"content": self.reply}}], "usage": {"cost": 0.00002, "prompt_tokens": 300}}


def _decide(agent, question="What about their budget?"):
    return asyncio.run(topic.decide(question, CHECK, "deepseek/deepseek-v4-flash", agent=agent))


@pytest.mark.parametrize("reply,same", [("SAME", True), ("same.", True), ("NEW", False), (" New\n", False)])
def test_one_word_decides(reply, same):
    v = _decide(Stub(reply))
    assert v.same is same and v.error is None and v.cost_usd == 0.00002
    assert v.label == ("check_same" if same else "check_new")


@pytest.mark.parametrize("stub", [Stub("Yes, it continues"), Stub(""), Stub(None),
                                  Stub(raises=openrouter_agent.OpenRouterError("OpenRouter 503"))])
def test_anything_but_a_clear_answer_is_a_new_topic(stub):
    v = _decide(stub)
    assert v.same is False and v.error and v.label == "check_failed"


def test_a_slow_check_is_a_new_topic_on_time(monkeypatch):
    monkeypatch.setattr(topic, "TIMEOUT_S", 0.05)
    v = _decide(Stub(hang=True))
    assert v.same is False and v.error == "timeout" and v.elapsed_s < 2


def test_it_sends_one_short_call_with_reasoning_off_and_only_the_topics_last_exchange():
    stub = Stub("NEW")
    _decide(stub, "Who runs the Parks Department?")
    (body,) = stub.bodies
    assert body["max_tokens"] == topic.MAX_TOKENS and body["reasoning"] == {"enabled": False}
    assert "tools" not in body and body["temperature"] == 0
    assert body["provider"]["data_collection"] == "deny", "the chat's own privacy setting rides along"
    user = body["messages"][1]["content"]
    assert "Who runs the Parks Department?" in user and "DCAS technology contracts" in user
    assert len(user) < 1400, "the earlier answer is cut, never sent whole"


def test_a_verdicts_label_is_content_free():
    assert set(topic.LABELS) == {topic.Verdict(True).label, topic.Verdict(False).label,
                                 topic.Verdict(False, error="x").label}
