"""Every DuckDB extension the code INSTALLs is baked into the api image.

Unbaked, `INSTALL httpfs` downloads from extensions.duckdb.org at first use after
each rebuild (measured 2026-10-01: the running api held only httpfs, fetched at
runtime), and a DuckDB upgrade needs every extension re-fetched for its version.
Baked at build time, the code's INSTALL is a local no-op. One list: the image's.
"""
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _baked():
    src = open(os.path.join(API, "Dockerfile"), encoding="utf-8").read()
    m = re.search(r"install_extension\(e\) for e in \(([^)]*)\)", src)
    assert m, "the Dockerfile no longer bakes DuckDB extensions"
    return set(re.findall(r"'([a-z_]+)'", m.group(1)))


def _installed_by_code():
    names, files = set(), 0
    for root, dirs, fs in os.walk(API):
        dirs[:] = [d for d in dirs if d not in ("tests", "__pycache__")]
        for f in fs:
            if f.endswith(".py"):
                t = open(os.path.join(root, f), encoding="utf-8", errors="ignore").read()
                found = re.findall(r"\bINSTALL\s+([a-z_]+)", t)
                files += bool(found)
                names.update(found)
    return names, files


def test_every_extension_the_code_installs_is_baked_into_the_image():
    code, files = _installed_by_code()
    assert files >= 5 and "httpfs" in code, f"the scan found {sorted(code)} in {files} files: it is broken"
    missing = code - _baked()
    assert not missing, f"INSTALLed in code but not baked into api/Dockerfile: {sorted(missing)}"


def test_the_bake_runs_after_duckdb_is_installed_and_before_the_code_is_copied():
    src = open(os.path.join(API, "Dockerfile"), encoding="utf-8").read()
    pip, bake, copy = src.index("uv pip install --system --no-cache --compile-bytecode -r dependencies"), src.index("install_extension"), src.index("COPY . .")
    assert pip < bake < copy, "bake after the install (needs duckdb) and before COPY (so a code change keeps the layer cached)"
