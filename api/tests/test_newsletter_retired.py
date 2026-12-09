"""The api's newsletter routes are retired (owner, 2026-10-01).

`preview` and `validate` were unauthenticated, `/admin/` is not gated on
api.databook.nyc, and each GET ran a Gemini generation on a model shut down
2026-06-01. A retired route answers 410 so a caller the log window missed fails
loudly; it logs at WARNING because an anonymous caller can reach it.
"""
import os

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path", [
    ("GET", "/admin/newsletter/preview"),
    ("POST", "/admin/newsletter/send"),
    ("POST", "/admin/newsletter/send?test_email=x@example.org"),
    ("GET", "/admin/newsletter/validate"),
])
async def test_every_newsletter_route_answers_gone_without_credentials(client, method, path):
    r = await client.request(method, path)
    assert r.status_code == 410, (path, r.status_code, r.text[:200])
    assert r.json()["result"] == "Gone"


def test_nothing_can_run_a_newsletter_generation():
    for f in ("newsletter_generator.py", "newsletter_link_validator.py"):
        assert not os.path.exists(os.path.join(API, f)), f"{f} is back: it spends Gemini credit"
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    assert "newsletter_generator" not in main and "generate_newsletter" not in main
    gone = main[main.index("async def retired_newsletter("):]
    gone = gone[:gone.index("\n@app", 1) if "\n@app" in gone[1:] else len(gone)]
    assert ".error(" not in gone, "an anonymous caller can reach it: ERROR would spam Sentry"
