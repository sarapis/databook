"""No Python file in the repo has an invalid escape sequence (stage 3 PR 6, 2026-10-01).

Since 3.12 `"\\."` in a plain string is a SyntaxWarning, printed on every import of
the module (it was noise in every job's output: csvdataset.py, asyncmodel.py, reqs.py),
and a future Python makes it a SyntaxError, which would fail at import. The fix is a
raw string (regexes) or a doubled backslash (prose). Compiled with SyntaxWarning as an
error, so a new one fails here first.
"""
import os
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKIP = {".git", "node_modules", "vendor", ".claude", "__pycache__"}


def _files():
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(root, f)


def test_no_python_file_has_an_invalid_escape_sequence():
    bad, n = [], 0
    for p in _files():
        n += 1
        src = open(p, encoding="utf-8", errors="replace").read()
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            try:
                compile(src, p, "exec")
            except SyntaxError as e:  # a SyntaxWarning raised as an error arrives as SyntaxError
                bad.append(f"{os.path.relpath(p, ROOT)}:{e.lineno}: {e.msg}")
    assert n > 300, f"scanned only {n} files: the walk is broken"
    assert not bad, "invalid escapes (use r'' for regexes, \\\\ in prose):\n" + "\n".join(bad)
