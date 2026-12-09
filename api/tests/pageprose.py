"""What a reader can see in page code, for the wording and typed-figure guards.

The first wording guard read rendered Blade text only, so "ceilings" in a PHP string
(the Story's `$sbMaLine`) and "Ceiling running" / "Headroom" in chart JS shipped
(2026-10-20 audit, H3 and M7). This yields every place prose lives in a view:

  * HTML text between tags (Blade echoes, directives and tags removed);
  * string literals inside `@php … @endphp`, `@php(…)`, `{{ … }}` / `{!! … !!}`;
  * string literals inside `<script>` blocks and in `*-js.blade.php` partials;
  * string literals in a plain PHP file (`app/app/Custom/*.php`).

Comments of every kind (Blade, HTML, PHP, JS) are not prose and are dropped. A string
literal counts only when it reads as words (two words of two letters or more), so a
data key such as `'ceiling'` or `r.ceiling_total` is never prose.
"""
import re

_STR = re.compile(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`((?:[^`\\]|\\.)*)`")
_WORDS = re.compile(r'[A-Za-z]{2,}[\s,.;:—-]+[A-Za-z]{2,}')


def _blank(m):
    return re.sub(r'[^\n]', ' ', m.group(0))


def _line(src, pos):
    return src.count('\n', 0, pos) + 1


def _drop_code_comments(code):
    code = re.sub(r'/\*.*?\*/', _blank, code, flags=re.S)
    code = re.sub(r'(?m)^\s*(?://|#(?![\w{])|\*).*$', _blank, code)
    # a trailing // comment, not the // inside a URL or a string
    out = []
    for ln in code.split('\n'):
        q = None
        cut = len(ln)
        i = 0
        while i < len(ln):
            c = ln[i]
            if q:
                if c == '\\':
                    i += 2
                    continue
                if c == q:
                    q = None
            elif c in '\'"`':
                q = c
            elif ln.startswith('//', i) and (i == 0 or ln[i - 1] != ':'):
                cut = i
                break
            i += 1
        out.append(ln[:cut] + ' ' * (len(ln) - cut))
    return '\n'.join(out)


def code_strings(code, offset_src=None, offset=0):
    """(line, text) of every word-bearing string literal in a run of PHP or JS."""
    src = offset_src if offset_src is not None else code
    clean = _drop_code_comments(code)
    for m in _STR.finditer(clean):
        t = next(g for g in m.groups() if g is not None)
        t = re.sub(r'<[^>]*>', ' ', t)               # markup inside a composed sentence
        t = re.sub(r'[\w-]+\s*=\s*"[^"]*"?', ' ', t)  # attributes of a tag split across strings
        t = re.sub(r'\b[a-z-]+\s*:\s*-?[\d.]+(?:px|%|em|rem|vh|vw)', ' ', t)  # inline CSS
        if _WORDS.search(t):
            yield _line(src, offset + m.start()), t


def view_prose(src, js_only=False):
    """(line, text) for every piece of reader-facing prose in one Blade view."""
    s = re.sub(r'\{\{--.*?--\}\}', _blank, src, flags=re.S)
    s = re.sub(r'<!--.*?-->', _blank, s, flags=re.S)
    out = []
    if js_only:
        out.extend(code_strings(s))
        return out

    def take(m):
        out.extend(code_strings(m.group(0), src, m.start()))
        return _blank(m)
    s = re.sub(r'@php\b(?!\s*\().*?@endphp', take, s, flags=re.S)
    s = re.sub(r'@php\s*\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)', take, s)
    s = re.sub(r'<script\b.*?</script>', take, s, flags=re.S | re.I)
    s = re.sub(r'<style\b.*?</style>', _blank, s, flags=re.S | re.I)
    s = re.sub(r'\{\{.*?\}\}|\{!!.*?!!\}', take, s, flags=re.S)
    s = re.sub(r'@\w+\s*\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)', _blank, s)
    s = re.sub(r'<[^>]*>', _blank, s, flags=re.S)
    for n, line in enumerate(s.split('\n'), 1):
        if line.strip():
            out.append((n, line))
    return out


def file_prose(path, src):
    if path.endswith('-js.blade.php'):
        return view_prose(src, js_only=True)
    if path.endswith('.blade.php'):
        return view_prose(src)
    return list(code_strings(src))
