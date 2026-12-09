"""<x-db.alert> takes its colour from `tone` (components/db/alert.blade.php). An attribute
that is not a prop is passed through as HTML and ignored, so `type="danger"` rendered the
default info box: 23 alerts (18 `type=`, 5 `kind=`) showed errors and successes as plain
info until 2026-10-12."""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
VIEWS = os.path.join(ROOT, "app", "resources", "views")
# Plain HTML attributes the component passes through on purpose ($attributes->merge).
HTML = {"class", "id", "role", "style"}


def _props():
    src = open(os.path.join(VIEWS, "components", "db", "alert.blade.php"), encoding="utf-8").read()
    decl = re.search(r"@props\(\[(.*?)\]\)", src, re.S).group(1)
    return set(re.findall(r"'([\w-]+)'\s*=>", decl))


def test_every_alert_names_only_its_props():
    props = _props()
    assert {"tone", "dismissible", "icon"} <= props
    bad = []
    for f in glob.glob(os.path.join(VIEWS, "**", "*.blade.php"), recursive=True):
        src = open(f, encoding="utf-8").read()
        for m in re.finditer(r"<x-db\.alert\b([^>]*)>", src, re.S):
            for a in re.findall(r"(?<![\w-]):?([\w-]+)\s*=", m.group(1)):
                if a not in props and a not in HTML and not a.startswith(("aria-", "data-")):
                    bad.append(f"{os.path.relpath(f, ROOT)}:{src[:m.start()].count(chr(10)) + 1} {a}=")
    assert not bad, f"not an <x-db.alert> prop (the colour prop is tone=): {bad}"


def test_every_tone_is_one_the_component_styles():
    css = open(os.path.join(ROOT, "app", "public", "css", "databook-components.css"), encoding="utf-8").read()
    for f in glob.glob(os.path.join(VIEWS, "**", "*.blade.php"), recursive=True):
        if f.endswith(os.path.join("components", "db", "alert.blade.php")):
            continue                                     # its own usage comment lists every tone
        src = open(f, encoding="utf-8").read()
        for m in re.finditer(r'<x-db\.alert\b[^>]*\btone="([^"]+)"', src, re.S):
            assert f".db-alert-{m.group(1)}" in css, f"{os.path.relpath(f, ROOT)}: no style for tone {m.group(1)!r}"
