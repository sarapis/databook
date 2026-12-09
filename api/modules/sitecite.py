"""A project document cut into the parts a project chat can cite (docs/SITE-SHELL-AND-CHAT-PLAN.md
§8 F2): the text before its first heading, then one part per heading, each with the anchor id
the site gives that heading, so a citation links to the very section it rests on.

⚠ The ids are the compiler's (project-site/compile, packages/compile/src/headings.js, pinned
from sarapis/collab-template): an explicit `{#id}` wins, else the heading's text slugified,
and a repeated id gets -2, -3 ... in document order. Restated here, not imported (the
compiler is JavaScript); test_project_chat_citations.py pins the rule against that file.

⚠ The parts are contiguous: joined, they are the text exactly, so the connector's own
answer is unchanged by the cut.

No database, no network: pure functions over the markdown.
"""
from __future__ import annotations

import re

_EXPLICIT = re.compile(r"\s*\{#([A-Za-z][\w-]*)\}\s*$", re.A)
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_FRONT = re.compile(r"\A---\n.*?\n---\n", re.S)


def slugify(text: str) -> str:
    """headings.js slugify: lower case, drop what is not a word character, a space or a
    hyphen, spaces to hyphens, hyphens collapsed and trimmed; 'section' when nothing is left.
    JavaScript's \\w is ASCII, hence re.A."""
    s = re.sub(r"[^\w\s-]", "", text.lower().strip(), flags=re.A)
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s or "section"


def heading_title(raw: str) -> str:
    """A heading's words as a reader sees them: no `{#id}`, no emphasis or code marks."""
    t = _EXPLICIT.sub("", raw)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    return re.sub(r"[*_`]", "", t).strip()


def sections(markdown: str) -> list:
    """[(id or None, title or None, text)]: the part before the first heading (id None),
    then one per heading, its text running to the next heading. Front matter and fenced
    code never start a section (a setext heading is not cut either: the documents use #).
    Joined, the texts are `markdown` exactly."""
    text = markdown or ""
    front = _FRONT.match(text)
    start = front.end() if front else 0
    lines = text[start:].splitlines(keepends=True)
    out, seen = [], set()
    cur_id, cur_title, buf = None, None, [text[:start]]
    fence = None
    for line in lines:
        f = _FENCE.match(line)
        if fence:
            if f and f.group(1)[0] == fence[0] and len(f.group(1)) >= len(fence):
                fence = None
            buf.append(line)
            continue
        if f:
            fence = f.group(1)
            buf.append(line)
            continue
        h = _HEADING.match(line.rstrip("\n"))
        if h is None:
            buf.append(line)
            continue
        raw = h.group(2)
        m = _EXPLICIT.search(raw)
        base = m.group(1) if m else slugify(_EXPLICIT.sub("", raw))
        unique, n = base, 2
        while unique in seen:
            unique, n = f"{base}-{n}", n + 1
        seen.add(unique)
        out.append((cur_id, cur_title, "".join(buf)))
        cur_id, cur_title, buf = unique, heading_title(raw), [line]
    out.append((cur_id, cur_title, "".join(buf)))
    return [s for s in out if s[0] is not None or s[2]]
