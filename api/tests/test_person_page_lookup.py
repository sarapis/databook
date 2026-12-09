"""A Civil List person page finds its row when the name has punctuation (2026-11-03).

The page's slug drops hyphens and apostrophes ("L J BAILEY-SMITH" → l-j-bailey-smith), and
the lookup used to search for the words joined by spaces, so the page 404'd.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402
from main import _civillist_name_regex, _person_name_pattern  # noqa: E402


def _civil(slug: str, name: str) -> bool:
    """Postgres ~* (POSIX, case-insensitive) for the patterns built here."""
    return re.search(_civillist_name_regex(slug), name, re.I) is not None


def test_a_hyphenated_or_apostrophe_name_finds_its_civil_list_row():
    assert _civil('l-j-bailey-smith', 'L J BAILEY-SMITH')
    assert _civil('o-brien', "O'BRIEN")
    assert _civil('m-e-belmonte-smith', 'M E BELMONTE SMITH ')


def test_the_civil_list_match_is_the_whole_name_so_a_common_one_cannot_crowd_it_out():
    assert not _civil('j-smith', 'A J SMITH')
    assert not _civil('j-smith', 'J SMITHERS')
    assert not _civil('smith-bailey', 'L J BAILEY-SMITH')
    assert _civillist_name_regex('') == '.'


def test_the_civil_list_query_uses_the_anchored_match_and_room_for_every_year():
    src = open(main.__file__).read()
    q = src[src.index("'cl': \"\"\""):src.index("'cla': \"\"\"")]
    assert '"EMPLOYEE NAME" ~* $1' in q and 'LIMIT 2000' in q


def test_the_other_tables_keep_the_words_in_order():
    assert _person_name_pattern('o-brien') == '%o%brien%'
    assert _person_name_pattern('a_b%c') == '%a%b%c%'
    assert _person_name_pattern('') == '%'
