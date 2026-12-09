"""A request parameter read as a string goes through Request::textInput / textQuery (review 2026-11-14 L29).

`(string) $request->input('to')` on `?to[]=x` is "Array to string conversion", which Laravel turns
into a 500; so was `trim()`/`urlencode()` of one. The macros (AppServiceProvider) return the cast's
result for any scalar and the default for an array. app/tests/Feature/ArrayInputTest.php executes
them and the pages; this keeps the bare cast from coming back in a controller.

Proved by putting `(string) $request->query('to', '')` back in ProjectSite.php: the test fails.
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "app", "app")
BARE = re.compile(r"\(string\)\s*(\$request|request\(\))->(input|query|post)\(")


def _php():
    for dirpath, _, files in os.walk(ROOT):
        for name in files:
            if name.endswith(".php"):
                path = os.path.join(dirpath, name)
                with open(path, encoding="utf-8") as fh:
                    yield os.path.relpath(path, ROOT), fh.read()


def test_the_scanner_sees_the_old_form():
    assert BARE.search("$to = (string) $request->query('to', '');")
    assert BARE.search("$fy = (string) request()->input('fiscal_year');")
    assert not BARE.search("$to = $request->textQuery('to');")


def test_no_controller_casts_request_input_to_string():
    bad = [f"{rel}:{i}: {line.strip()[:120]}"
           for rel, src in _php() for i, line in enumerate(src.splitlines(), 1) if BARE.search(line)]
    assert not bad, "read a string parameter with $request->textInput()/textQuery():\n" + "\n".join(bad)


def test_the_macros_are_registered():
    with open(os.path.join(ROOT, "Providers", "AppServiceProvider.php"), encoding="utf-8") as fh:
        src = fh.read()
    assert "Request::macro('textInput'" in src and "Request::macro('textQuery'" in src
