"""The figure check stays fast on a long conversation's evidence, and never holds the event loop
(design study 2026-11-20, step 2). Its overlap test was quadratic in the figures: 145 KB of
evidence took 1.3 s, and 1.4 MB had not finished after 2 minutes. Fictional rows throughout."""
import asyncio
import importlib.util
import os
import random
import sys
import time

AGENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
API_COPY = os.path.join(AGENT, "..", "api", "modules", "grounding.py")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m      # dataclasses resolve their module through sys.modules
    spec.loader.exec_module(m)
    return m


def _evidence(kb: int) -> list:
    """About 54 figures a KB, as the study's rows: ids, money, percentages, dates, counts."""
    rnd, out, size, i = random.Random(7), [], 0, 0
    while size < kb * 1024:
        row = (f"- CT1-{rnd.randint(100, 999)}-{rnd.randint(10**10, 10**11 - 1)} Example Vendor {i} LLC: "
               f"${rnd.randint(1, 9999)}.{rnd.randint(0, 9)}M committed, {rnd.randint(10, 99)}.{rnd.randint(0, 9)}% paid, "
               f"ends {rnd.randint(1, 12):02d}/{rnd.randint(1, 28):02d}/20{rnd.randint(26, 31)}, "
               f"{rnd.randint(10, 5000):,} invoices\n")
        out.append(row)
        size, i = size + len(row), i + 1
    return ["".join(out[j:j + 40]) for j in range(0, len(out), 40)]


ANSWER = "Example Vendor 3 LLC holds $812.4M across 1,204 invoices; 44.1% is paid, ending 06/30/2029."


def _best_of(fn, n=3) -> float:
    best = float("inf")
    for _ in range(n):
        t = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t)
    return best


def test_150_kb_of_evidence_is_checked_in_under_a_fifth_of_a_second_in_both_copies():
    ev = _evidence(150)
    for name, path in (("grounding_agent_speed", os.path.join(AGENT, "grounding.py")),
                       ("grounding_api_speed", API_COPY)):
        g = _load(name, path)
        took = _best_of(lambda: g.ground(ANSWER, ev))
        assert took < 0.2, f"{path}: {took:.3f}s for 150 KB"


def test_the_two_copies_are_the_same_file():
    """The MCP's file_answer check (api/modules) and the chat's (agent/) must not drift."""
    assert open(os.path.join(AGENT, "grounding.py")).read() == open(API_COPY).read()


def test_the_figure_check_runs_off_the_event_loop(monkeypatch):
    """While a slow check runs, another reader's coroutine still moves."""
    sys.path.insert(0, AGENT)
    import gemini_agent

    real = gemini_agent.ground

    def slow_ground(raw, evidence):
        time.sleep(0.3)
        return real(raw, [])

    monkeypatch.setattr(gemini_agent, "ground", slow_ground)
    agent = gemini_agent.GeminiAgent(model="m", client=object())
    ticks = []

    async def other_reader():
        for _ in range(20):
            ticks.append(time.perf_counter())
            await asyncio.sleep(0.01)

    async def both():
        start = time.perf_counter()
        await asyncio.gather(agent._ground("An answer.", []), other_reader())
        return start
    start = asyncio.run(both())
    assert sum(1 for t in ticks if t - start < 0.3) >= 10, "the loop was held while the check ran"
