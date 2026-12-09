"""Every product-family link in the views goes through App\\Custom\\FamilyLink,
which renders text for a family with no slug (2026-10-05: route() with an empty
slug threw, and one unmapped family in the top 8 took down the Digital Services
Overview). The two views that build the URL in PHP guard it themselves."""
import glob
import os
import re

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "app")

# Each builds the URL inside a ternary on a non-empty slug.
GUARDED_IN_PHP = {
    "resources/views/procurement/digital-reform-licenses.blade.php": "!empty($f['slug'])",
}


def test_every_family_link_survives_a_family_without_a_slug():
    direct = []
    for path in glob.glob(os.path.join(APP, "resources/views/**/*.blade.php"), recursive=True):
        rel = os.path.relpath(path, APP)
        src = open(path).read()
        if "route('research.digital-reform.product-family'" not in src:
            continue
        guard = GUARDED_IN_PHP.get(rel)
        if guard and guard in src:
            continue
        direct.append(rel)
    assert direct == [], ("link a product family with \\App\\Custom\\FamilyLink::href(), "
                          f"which is null when there is no slug: {direct}")


def test_the_guard_itself_refuses_an_empty_slug():
    src = open(os.path.join(APP, "app/Custom/FamilyLink.php")).read()
    assert re.search(r"\$slug === '' \? null", src), "FamilyLink::href must return null for an empty slug"
