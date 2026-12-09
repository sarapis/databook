"""AI helpers, the chat service's half of the registry (docs/AI-HELPERS-PLAN.md §2).

The api's half (api/modules/helpers.py) says who may use a helper and its caps; this half says
what runs: its prompt (a versioned file whose hash is stored on each run), its tools (the only
ones the model is offered: OpenRouterAgent(allow=...)), its lookup cap and its output.
api/tests/test_helpers.py pins that both halves name the same helpers with the same limits.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
REQUEST_CHARS = 500


@dataclass(frozen=True)
class Helper:
    key: str
    purpose: str
    prompt: str                      # a file under agent/helper_prompts/
    tools: tuple
    max_lookups: int = 4
    max_refinements: int = 3
    max_suggestions: int = 8
    cards: str = "title"
    refusal: str = ""
    eval_suite: str | None = None
    actions: tuple = field(default_factory=tuple)

    def prompt_text(self) -> str:
        with open(os.path.join(HERE, "helper_prompts", self.prompt), encoding="utf-8") as f:
            return f.read()

    def prompt_sha(self) -> str:
        return hashlib.sha256(self.prompt_text().encode("utf-8")).hexdigest()


HELPERS = {
    "job-finder": Helper(
        key="job-finder",
        purpose="Suggest civil service titles and jobs for the work a person describes",
        prompt="job_finder.md",
        tools=("find_titles", "search_jobs", "get_title_profile"),
        max_lookups=4, max_refinements=3, max_suggestions=8, cards="title",
        refusal="This box only suggests City job titles and postings for the work you describe.",
        eval_suite="job-finder",
        actions=("add_wanted_title", "follow_title", "follow_job_search"),
    ),
}


def get(key: str | None) -> Helper | None:
    return HELPERS.get(key) if isinstance(key, str) else None
