"""City names in normal case, for display only (modules/displaycase; design review 2026-12-03, M6).

The Feed, Following, the digest emails and the public follow readers printed the City's capitals
("ACCENTURE LLP … for DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS"). One rule recases them
where the api hands labels and sentences out; the stored text keeps the City's spelling.
"""
import ast
import datetime as dt
import importlib.util
import os

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DC = _load('_displaycase_test', 'modules/displaycase.py')
FL = _load('_follows_displaycase_test', 'modules/follows.py')

# The review's own examples (prod, 2026-12-03), before -> after.
SENTENCES = [
    ('City Record, Public Hearings and Meetings: NEW YORK CITY DEPARTMENT OF TRANSPORTATION (December 16, 2026).',
     'City Record, Public Hearings and Meetings: New York City Department of Transportation (December 16, 2026).'),
    ('City Record, Public Hearings and Meetings: DINING OUT NYC PUBLIC HEARINGS (December 17, 2026).',
     'City Record, Public Hearings and Meetings: Dining Out NYC Public Hearings (December 17, 2026).'),
    ('ACCENTURE LLP: Citywide IT Security Services - Class 2 (Accenture) for DEPARTMENT OF INFORMATION TECHNOLOGY AND '
     'TELECOMMUNICATIONS ends March 31, 2027, unless it is renewed or extended.',
     'Accenture LLP: Citywide IT Security Services - Class 2 (Accenture) for Department of Information Technology and '
     'Telecommunications ends March 31, 2027, unless it is renewed or extended.'),
    ('ACCENTURE LLP: 00224N0001-PASSPort Maintenance Services for OFFICE OF CONTRACT SERVICES ends April 27, 2027.',
     'Accenture LLP: 00224N0001-PASSPort Maintenance Services for Office of Contract Services ends April 27, 2027.'),
    ('RIVERSIDE PARK SOLDIERS & SAILORS MONUMENT moved to Construction.',
     'Riverside Park Soldiers & Sailors Monument moved to Construction.'),
    ('05624Z0002-NYPD POLICE OFFICER RECRUITMENT CAMPAIGN 2024 (CTA1-056-…) was registered.',
     '05624Z0002-NYPD Police Officer Recruitment Campaign 2024 (CTA1-056-…) was registered.'),
    ("WEST 79TH STREET/ AMTRAK (7 BIN#'S) is in design.", "West 79th Street/ Amtrak (7 BIN#'s) is in design."),
]
# Left exactly as they are: a lone acronym, ids, mixed case, a code run with no ordinary word.
UNCHANGED = [
    'Week of November 23, 2026 in Police Precinct 20: 0 NYPD complaints reported.',
    'Int 1200-2026 (Requiring bike share operator verification of rider age.) was referred on 11/19/2026.',
    'Department of Transportation: 84127P0003- TD/CSS for W 148th St Ped Bridge over Amtrak 30th St Branch is open.',
    "Supervisor's Helper (EMS): the eligible list from exam 6322 was established.",
    'Mixed Case Vendor LLC was paid.',
]


def test_the_reviews_sentences_read_in_normal_case_and_the_rest_is_untouched():
    for before, after in SENTENCES:
        assert DC.sentence(before) == after, before
    for s in UNCHANGED:
        assert DC.sentence(s) == s, s
    assert DC.sentence(None) is None and DC.sentence('') == ''


def test_a_name_keeps_acronyms_codes_and_ordinals_readable():
    cases = {'THE DAKOTA INC.': 'The Dakota Inc.', 'BENJAMIN DOLLER': 'Benjamin Doller', "O'BRIEN & SONS LLC": "O'Brien & Sons LLC",
             "SUPERVISOR'S HELPER (EMS)": "Supervisor's Helper (EMS)", 'NYC HOUSING AUTHORITY': 'NYC Housing Authority',
             'ST. JOHN AT&T': 'St. John AT&T', 'P.S. 087 WILLIAM SHERMAN': 'P.S. 087 William Sherman',
             'OFFICE OF THE MAYOR': 'Office of the Mayor', 'Already Mixed INC': 'Already Mixed INC', '12345': '12345'}
    for before, after in cases.items():
        assert DC.name(before) == after, before
    assert DC.name(None) is None


def test_the_feed_hands_out_cased_labels_and_sentences_and_keeps_the_stored_text():
    when = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
    follow = {'id': 1, 'kind': 'vendor', 'target': '123', 'label': 'ACCENTURE LLP', 'params': {}, 'options': {},
              'confirmed_at': when - dt.timedelta(days=1)}
    stored = SENTENCES[2][0]
    event = {'id': 9, 'event': 'vendor_contract_new', 'scope': sorted(FL.match_keys('vendor', '123', {})), 'facts': {},
             'sentence': stored, 'record_url': None, 'source_url': None, 'occurred_on': None, 'created_at': when}
    out = FL.updates_for([follow], [event])
    assert out and out[0]['label'] == 'Accenture LLP' and out[0]['sentence'] == SENTENCES[2][1]
    assert event['sentence'] == stored, "the stored row keeps the City's spelling"


def test_every_door_that_hands_out_a_stored_label_or_sentence_cases_it():
    """routers/follows.py: no returned dict copies a stored `sentence` or `label` raw, except inside due_items,
    which cases its follow's label and each event's sentence once where it reads them."""
    src = open(os.path.join(API, 'routers', 'follows.py'), encoding='utf-8').read()
    start = src[:src.index('def due_items')].count('\n') + 1
    end = start + src[src.index('def due_items'):src.index('async def _daily_retention')].count('\n')
    due = src[src.index('def due_items'):src.index('async def _daily_retention')]
    assert 'f["label"] = fl.shown(' in due and '"sentence": fl.shown(e["sentence"])' in due
    raw = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if isinstance(k, ast.Constant) and k.value in ('sentence', 'label') and isinstance(v, ast.Subscript) \
                        and isinstance(v.slice, ast.Constant) and v.slice.value in ('sentence', 'label') \
                        and not start <= v.lineno <= end:
                    raw.append(f'{k.value} at line {v.lineno}')
    assert raw == [], f'a stored label or sentence handed out without fl.shown: {raw}'
