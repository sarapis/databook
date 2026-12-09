"""Two pages read fields PR #1268 adds (review 2026-11-14 L27, L34): the Data Health banner says
alerts are UNKNOWN when the normalizer did not answer (total_alerts null), and the building page
never calls a capped "load all" list "all"."""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "app", "resources", "views")


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def test_data_health_says_unknown_when_alerts_could_not_be_read():
    src = _read("admin", "data_health.blade.php")
    i = src.index("@elseif(($summary['alerts_status'] ?? null) === 'unknown')")
    assert src.index("normalizer alerts require attention") < i < src.index("could not be read", i)


def test_a_capped_load_all_is_never_called_all():
    src = _read("building.blade.php")
    i = src.index("btn.parentElement.textContent = d.capped")
    assert "'Showing the first '" in src[i:i + 300] and "'Showing all '" in src[i:i + 400]
