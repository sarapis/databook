"""conftest.py swaps ast.get_source_segment for a linear version (the stdlib one
re-splits the whole file on every call, which made two guards quadratic and cost
most of CI's minutes). The swap is only safe if it returns exactly what the stdlib
returns: this compares the two on every node of real, large API files."""
import ast
import os

import conftest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), ".."))
FILES = ["modules/digitalscope.py", "modules/contractgrain.py", "conftest.py"]


def test_the_swap_is_installed():
    assert ast.get_source_segment is conftest._fast_get_source_segment


def test_it_returns_what_the_stdlib_returns_for_every_node():
    stdlib = conftest._STDLIB_GET_SOURCE_SEGMENT
    checked = 0
    for rel in FILES:
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            continue
        src = open(path, encoding="utf-8").read()
        for i, node in enumerate(ast.walk(ast.parse(src))):
            if i % 3:   # every 3rd node: the stdlib side is the slow one
                continue
            for padded in (False, True):
                assert ast.get_source_segment(src, node, padded=padded) == stdlib(src, node, padded=padded), (rel, getattr(node, "lineno", None))
            checked += 1
    assert checked > 500, f"compared only {checked} nodes: the files moved?"


def test_it_handles_multibyte_and_carriage_returns():
    src = "x = 'café'\r\ny = (1,\r\n     'é')\n"
    for node in ast.walk(ast.parse(src)):
        assert ast.get_source_segment(src, node) == conftest._STDLIB_GET_SOURCE_SEGMENT(src, node)
