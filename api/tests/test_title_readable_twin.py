"""App\\Custom\\TitleName::readable is the app's twin of modules/follows._readable (owner, 2026-12-03: the Following
Find box offers a title as its follow will be named). Their word lists must not drift apart."""
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _follows():
    spec = importlib.util.spec_from_file_location("_fl_twin", os.path.join(ROOT, "api", "modules", "follows.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _php_list(src: str, const: str) -> set:
    body = src.split(f"public const {const} = [", 1)[1].split("];", 1)[0]
    return set(re.findall(r"'([^']+)'", body))


def test_the_apps_title_casing_keeps_the_apis_word_lists():
    fl = _follows()
    php = open(os.path.join(ROOT, "app", "app", "Custom", "TitleName.php"), encoding="utf-8").read()
    assert _php_list(php, "ACRONYMS") == set(fl.ACRONYMS), "an acronym added on one side only"
    assert _php_list(php, "SMALL") == set(fl._SMALL)
    assert fl._WORD.pattern == "[A-Za-z0-9][A-Za-z0-9']*" and "/[A-Za-z0-9][A-Za-z0-9']*/" in php, "the same words"
    assert fl._readable("POLICE OFFICER (RECURRING NIGHT SHIFT)") == "Police Officer (Recurring Night Shift)"
