"""The compiler's conformance fixture, read by Databook's host layer.

project-site/conformance is pinned from sarapis/collab-template (project-site/SOURCE.md):
a sample project, compiled, with the expected manifest, fragments and digest
(HOST-CONTRACT.md there). The JavaScript side checks the compiler reproduces them
byte for byte (project-site/conformance/conformance.test.js). This side checks that
Databook's own rules agree with them: the digest a stored version is identified by,
and that a non-member's view never carries members-only question text.
"""
import importlib.util
import json
import os

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
CONF = os.path.realpath(os.path.join(ROOT, '..', 'project-site', 'conformance'))
_spec = importlib.util.spec_from_file_location('projectsites', os.path.join(ROOT, 'modules', 'projectsites.py'))
ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ps)

SENTINEL = 'MEMBERS-ONLY-SENTINEL'


def _fixture():
    expected = os.path.join(CONF, 'expected')
    with open(os.path.join(expected, 'manifest.json'), encoding='utf-8') as f:
        manifest = json.load(f)
    fragments = {}
    base = os.path.join(expected, 'fragments')
    for d, _, names in os.walk(base):
        for n in names:
            if n.endswith('.html'):
                p = os.path.join(d, n)
                with open(p, encoding='utf-8') as f:
                    fragments[os.path.relpath(p, base)[:-5].replace(os.sep, '/')] = f.read()
    sources = {}
    for doc in manifest['docs']:
        rel = 'README.md' if doc['source'] == 'README.md' else os.path.join('content', doc['source'])
        with open(os.path.join(CONF, 'sample', rel), encoding='utf-8') as f:
            sources[doc['slug']] = f.read()
    with open(os.path.join(expected, 'digest.json'), encoding='utf-8') as f:
        digest = json.load(f)['sha256']
    return manifest, fragments, sources, digest


def test_databooks_digest_is_the_contracts_digest():
    manifest, fragments, sources, digest = _fixture()
    assert ps.digest(manifest, fragments, sources) == digest


def test_the_digest_sees_one_changed_byte():
    manifest, fragments, sources, digest = _fixture()
    fragments['guide'] += ' '
    assert ps.digest(manifest, fragments, sources) != digest


def test_the_fixture_carries_members_text_for_the_host_to_remove():
    # The check on the check: without the sentinel in the compiled output, the
    # non-member tests below would pass by examining nothing.
    manifest, fragments, sources, _ = _fixture()
    assert SENTINEL in fragments['guide']
    assert SENTINEL in sources['guide']
    assert any(SENTINEL in q['body'] for q in manifest['questions'])


def test_a_non_member_never_sees_members_text():
    manifest, fragments, sources, _ = _fixture()
    view = ps.for_viewer('conformance', manifest, fragments, member=False)
    assert SENTINEL not in json.dumps(view, ensure_ascii=False)
    assert SENTINEL not in ps.strip_members_markdown(sources['guide'])
    assert view['manifest']['counts']['questions'] == sum(
        1 for q in manifest['questions'] if q['audience'] == 'public')


def test_a_member_sees_it():
    manifest, fragments, _, _ = _fixture()
    view = ps.for_viewer('conformance', manifest, fragments, member=True)
    assert SENTINEL in view['fragments']['guide']


def test_databook_would_store_the_fixture_as_a_version():
    manifest, fragments, sources, _ = _fixture()
    assert ps.validate('conformance', manifest, fragments, sources) == []
