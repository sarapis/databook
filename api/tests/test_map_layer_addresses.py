"""A map layer's OWN address reads in normal case too (owner, 2026-12-04, Q6; after #1622).

#1622 cased a building's main address wherever a building is named (PlaceLabel, DBMapShell.ui.place). The maps
also print the address a layer's own record carries: a DOB job's, a school's, a City facility's, an evacuation
centre's, an SCA building's, a police station's, a bike route's street. Those go through DBMapShell.ui.address
(js/db-display-case.js, the one rule), for display only: the tiles, payloads and searches keep the City's text.
"""
import io
import os

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
VIEWS = os.path.join(ROOT, 'app', 'resources', 'views')


def _read(*p):
    return io.open(os.path.join(VIEWS, *p), encoding='utf-8').read()


# (view, what is shown, the cased call it must make)
SURFACES = [
    ('map.blade.php', "a police station's or firehouse's address", "li(UI.address(p.address + (p.borough ? ', ' + p.borough : '')))"),
    ('maps/capital-planning.blade.php', "an SCA building's address under its name", "UI.address(props.address), 'SCA building '"),
    ('maps/capital-planning.blade.php', "a school building's search result", "sub: [UI.address(p.address), 'SCA building '"),
    ('maps/capital-planning.blade.php', "a facility's Address fact", "['Address', UI.address([d.address, d.city, d.zipcode]"),
    ('maps/capital-planning.blade.php', "a DOB job's heading", "el('h2', UI.address(p.address) || ('Job ' + p.job)"),
    ('maps/capital-planning.blade.php', "a bike route's street", "[UI.address(p.street), BIKE["),
    ('maps/city-facilities.blade.php', "a facility's Address fact", "['Address', UI.address([d.address, d.city, d.zipcode]"),
    ('maps/city-facilities.blade.php', "a City lot's heading", "p.name || UI.address(p.address) || 'City lot'"),
    ('maps/city-facilities.blade.php', "a City lot without a BBL", ": UI.address(p.address)]]"),
    ('maps/city-facilities.blade.php', "a facility search result", "UI.address(x.address)].filter(Boolean)"),
    ('maps/housing-development.blade.php', "a DOB job's heading", "el('h2', UI.address(p.address || [p.num, p.street]"),
    ('maps/housing-development.blade.php', "an affordable-housing project's heading", "p.name || UI.address(p.address) || 'Affordable housing'"),
    ('maps/housing-development.blade.php', "a DOB permit's heading", "el('h2', UI.address(p.address) || ('DOB job ' + p.job)"),
    ('maps/schools.blade.php', "a school building's Address fact", "['Address', DBMapShell.ui.address(p.address)], ['How full'"),
    ('maps/schools.blade.php', "a school's Address fact", "['Grades', p.grades], ['Address', DBMapShell.ui.address(p.address)]"),
    ('maps/flood.blade.php', "the nearest evacuation centre's address", "DBMapShell.ui.address(best[1].address + (best[1].city ? ', ' + best[1].city : ''))"),
]

# How each of them printed the record's capitals before.
RAW = ["['Address', p.address]", "el('h2', p.address", "p.name || p.address", "props.address, 'SCA building",
       "[p.address, 'SCA building", "x.address].filter", "', ' + best[1].address", "li(p.address",
       "['Address', [d.address, d.city, d.zipcode]", ": p.address]]", "[p.street, BIKE"]


def test_every_layer_address_is_shown_through_the_one_rule():
    for view, what, call in SURFACES:
        assert call in _read(view), f'{view}: {what} must read through DBMapShell.ui.address'


def test_no_map_prints_a_layers_address_raw():
    bad = []
    for view in sorted({v for v, _, _ in SURFACES} | {'maps/public-safety.blade.php', 'maps/city-council.blade.php',
                                                       'maps/buildings-lots.blade.php'}):
        src = _read(view)
        bad += [f'{view}: {r}' for r in RAW if r in src]
    assert bad == [], bad


def test_the_maps_ui_offers_the_address_rule():
    js = io.open(os.path.join(ROOT, 'app', 'public', 'js', 'db-map-shell.js'), encoding='utf-8').read()
    assert 'address: function (s) { return displayCase.address(s); }' in js
