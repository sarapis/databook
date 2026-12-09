# Ask Databook: the chat service (docs/ASK-DATABOOK-PLAN.md).
# Same base as the api and mcp images; every package pinned (service-dependencies).
# Only the modules the service runs are copied: no eval runner, no Claude arm, no tests.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app
COPY service-dependencies .
# uv installs the same pinned set as pip, ~7x faster (14.7s -> 2.2s for
# `dependencies`, identical `pip freeze`; measured 2026-10-09). The binary is
# copied from its pinned image; --compile-bytecode keeps pip's .pyc behaviour.
COPY --from=ghcr.io/astral-sh/uv:0.12.19 /uv /usr/local/bin/uv
RUN uv pip install --system --no-cache --compile-bytecode -r service-dependencies

COPY common.py grounding.py gemini_agent.py openrouter_agent.py scope.py steps.py chat.py gate.py service.py artifacts.py router.py project_tools.py citations.py web_tools.py site_answer.py artview.py artifact_chat.py artifact_doc.py topic.py helpers.py helper_run.py ./
COPY helper_prompts ./helper_prompts

RUN useradd --system --uid 10001 ask
USER ask

EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8090/health', timeout=4)" || exit 1

CMD ["uvicorn", "service:app", "--host", "0.0.0.0", "--port", "8090", "--workers", "1", "--no-access-log"]
