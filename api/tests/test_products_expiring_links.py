"""Every "expiring" figure on the Products pages opens the Renewal Review Queue
on the same set (Products gap #2, closed 2026-09-25).

The queue already takes `expiring_license=1` (licence contracts only) and
`expiring_product=<family>`. Measured on prod 2026-09-25 before this guard:
the page tile's 215 contracts / $544.3M equal the queue's `expiring_license=1`
view, and the top 12 families' expiring counts equal their queue links 12/12.
What was missing was the tile's link; this pins all three entry points.
"""

import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views', 'procurement')


def _read(name):
    return open(os.path.join(VIEWS, name), encoding='utf-8').read()


def test_the_products_tile_opens_the_licence_only_queue():
    page = _read('digital-reform-licenses.blade.php')
    tile = page.split('Expiring before 2030', 1)[1].split('</div>\n            </div>', 1)[0]
    # The queue is in the Workspace (2026-10-07): linked through the one helper, which
    # gives no link to a visitor who is not signed in.
    assert "RenewalQueue::href(['expiring_license' => 1], 'expiring-contracts')" in tile, tile[:400]
    assert "$expOn = \\App\\Custom\\RenewalQueue::available();" in page


def test_each_family_expiring_cell_opens_that_family_in_the_queue():
    page = _read('digital-reform-licenses.blade.php')
    assert ("RenewalQueue::href(['expiring_license' => 1, 'expiring_product' => $f['key']], "
            "'expiring-contracts')") in page


def test_the_family_page_tile_opens_that_family_in_the_queue():
    page = _read('digital-reform-license-family.blade.php')
    assert ("RenewalQueue::href(['expiring_license' => 1, 'expiring_product' => $fam['family'] ?? ''], "
            "'expiring-contracts')") in page
    assert '@if($expLink) &middot; <a href="{{ $expLink }}">' in page


def test_the_family_tile_never_adds_a_ceiling_to_committed_money():
    """The family tile said "$X up for renewal" over expiring_value, which adds
    master-agreement CEILINGS to committed money. Measured locally 2026-09-25: 4 of
    the 60 largest expiring families carry an expiring master — Microsoft's one
    expiring contract is a $57.0M master (0 committed), LexisNexis $2.7M committed
    + $23.1M of ceiling on 2 masters — each equal to the queue's own split."""
    page = _read('digital-reform-license-family.blade.php')
    tile = page.split('Expiring before 2030', 1)[1].split('Contracts in force, per year', 1)[0]
    assert 'up for renewal' not in re.sub(r'\{\{--.*?--\}\}', '', tile, flags=re.S)
    # Worded by App\Custom\AuthorizedLimit, the one owner (a clause with nothing
    # behind it is removed, never "$0" — AuthorizedLimitTest pins that).
    assert "\\App\\Custom\\AuthorizedLimit::phrase($fmtM, $sum)" in tile
    assert not re.search(r'[A-Za-z]@(if|endif)\b', tile), 'a directive glued to a word is not compiled'
    src = open(os.path.join(ROOT, 'api', 'routers', 'licenses.py'), encoding='utf-8').read()
    fam = src[src.index('async def family('):]
    fam = fam[:fam.index('\n@router', 10)]
    assert '**_expiring_split(rows),' in fam, \
        'the split must come from _expiring_split (modules/contractkind, the one owner)'
