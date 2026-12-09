"""The site assistant's answers (app/public/js/site-assistant.js) link what they name.

2026-10-29: a Civil Service Reform answer printed the exam's official notice as a bare
address, which the chat showed as plain text: only a markdown link became one. The real
render() runs here in node (escaped first, then a few marks allowed), so a bare https
address is a link, a markdown link is not linked twice, the sentence's punctuation stays
outside, and nothing a model writes becomes markup.
"""
import json
import os
import shutil
import subprocess

import pytest

JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "app", "public", "js", "site-assistant.js")

RUN = """
const src = require('fs').readFileSync(process.argv[1], 'utf8');
eval(src.slice(src.indexOf('    function esc('), src.indexOf('    function el(')));
const cases = JSON.parse(process.argv[2]);
console.log(JSON.stringify(cases.map(([t, s]) => render(t, s || {}))));
"""


def _render(*cases):
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("node is needed to run the assistant's renderer")
        pytest.skip("node not installed")
    out = subprocess.run([node, "-e", RUN, JS, json.dumps([list(c) for c in cases])],
                         capture_output=True, text=True, timeout=20, check=True)
    return json.loads(out.stdout)


def test_a_bare_address_is_a_link_with_its_sentence_punctuation_outside():
    [html] = _render(("The notice: https://a856-exams.nyc.gov/OASysWeb/noe/20244044000.pdf.",))
    assert html == ('<p>The notice: <a href="https://a856-exams.nyc.gov/OASysWeb/noe/20244044000.pdf">'
                    'https://a856-exams.nyc.gov/OASysWeb/noe/20244044000.pdf</a>.</p>')


def test_a_markdown_link_and_a_citation_are_linked_once():
    [md, cite] = _render(("See [the notice](https://databook.nyc/t/1) and [https://databook.nyc/t/2](https://databook.nyc/t/2).",),
                         ("Its page (https://databook.nyc/t/3) lists it[^1].", {"1": {"link": "https://databook.nyc/t/3", "title": "T"}}))
    assert md.count("<a ") == 2 and '<a href="https://databook.nyc/t/1">the notice</a>' in md
    assert '(<a href="https://databook.nyc/t/3">https://databook.nyc/t/3</a>)' in cite
    assert 'class="ps-ask-cite" href="https://databook.nyc/t/3"' in cite


def test_nothing_a_model_writes_becomes_markup():
    [html] = _render(('<script>x</script> http://plain.example "https://databook.nyc/a?b=1&c=2" '
                      'https://x.example/"onmouseover="y',))
    assert "<script>" not in html and "onmouseover=\"" not in html
    assert "http://plain.example" in html and 'href="http://' not in html, "only https is linked"
    assert '&quot;<a href="https://databook.nyc/a?b=1&amp;c=2">' in html
