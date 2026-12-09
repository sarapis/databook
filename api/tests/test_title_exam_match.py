"""A title's Exams tab matches an exam window by its title code, or else by its exam title. A
window with NO exam title (the windows read from notices, 2026-11-15) must match only on its code:
an empty name is a prefix of every title, so all 11 showed on every title's tab (found 2026-11-17,
Community Coordinator listing exams of titles 20822, 91888, 60817, 71651, 12633 and 70410)."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_an_untitled_window_matches_only_on_its_code():
    src = open(os.path.join(ROOT, 'app/resources/views/titleexams.blade.php'), encoding='utf-8').read()
    body = src[src.index('var matched = allExams.filter'):]
    body = body[:body.index('});')]
    code = body.index("=== TITLE_CODE) return true;")
    guard = body.index('if (!stripped) return false;')
    name = body.index('clean.indexOf(stripped) === 0')
    assert code < guard < name, 'the empty-name guard must sit after the code match and before the name match'
