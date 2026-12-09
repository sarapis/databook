"""The classifier's accuracy is stated once (modules/digitalscope.CLASSIFIER_ACCURACY).

The civic-AI test set asks how accurate the technology classification is (O09).
The answer lived only in the scope note's prose, so no tool could give it; now
the api carries the measurement in the overview's `scope` payload, the MCP
overview reads it from there, and the note must word the same figures.
"""
import importlib.util
import os
import re

HERE = os.path.dirname(__file__)
API = os.path.realpath(os.path.join(HERE, '..'))
ROOT = os.path.realpath(os.path.join(API, '..'))


def _digitalscope():
    # conftest replaces `modules` with a MagicMock: load the real file by path.
    import sys
    import types
    sys.modules.setdefault('modules.errfmt', types.SimpleNamespace(exc_str=str))
    spec = importlib.util.spec_from_file_location('ds_real', os.path.join(API, 'modules', 'digitalscope.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_scope_note_words_the_measured_figures():
    acc = _digitalscope().CLASSIFIER_ACCURACY
    note = open(os.path.join(ROOT, 'app', 'resources', 'views', 'sub', 'digital-scope-note.blade.php'),
                encoding='utf-8').read()
    note = re.sub(r'\s+', ' ', note)
    for needle in (f"{acc['is_technology_pct']}%", f"{acc['is_licence_pct']}%",
                   f"{acc['sample']}-contract sample", acc['measured'],
                   f"{acc['high_confidence_pct']:g}% on the rows it marked high-confidence"):
        assert needle in note, f'the scope note no longer says {needle!r}: change both together'


def test_the_overview_payload_carries_it_only_in_the_derived_scope():
    oce = open(os.path.join(API, 'routers', 'oce.py'), encoding='utf-8').read()
    assert '"accuracy": digitalscope.CLASSIFIER_ACCURACY if sc.mode == "derived" else None' in oce


def test_the_mcp_overview_reads_it_from_the_payload_and_types_no_figure():
    mcp = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    start = mcp.index('async def get_digital_services_overview(')
    src = mcp[start:mcp.index('\n@mcp.tool(', start)]
    assert '(d.get("scope") or {}).get("accuracy")' in src
    assert not re.search(r'9[57]\.[58]%', src), 'the tool must not type the measurement'
