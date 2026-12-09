"""php-fpm's pool is 30 workers (performance, 2026-11-18; the reasoning is in app/Dockerfile).

The image's www.conf ships `pm.max_children = 5` etc.; the Dockerfile rewrites those lines with
sed, and a sed that no longer matches changes nothing silently. So the pins are on both the
sed patterns and the values.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _dockerfile():
    return io.open(os.path.join(ROOT, 'app', 'Dockerfile'), encoding='utf-8').read()


def test_the_pool_is_thirty_workers_with_proportionate_spares():
    df = _dockerfile()
    want = {'max_children': 30, 'start_servers': 8, 'min_spare_servers': 4, 'max_spare_servers': 12}
    for key, val in want.items():
        assert re.search(rf"s/pm\.{key} = \d+/pm\.{key} = {val}/", df), f'pm.{key} is not set to {val}'
    # php-fpm refuses to start unless min_spare <= start <= max_spare <= max_children.
    assert want['min_spare_servers'] <= want['start_servers'] <= want['max_spare_servers'] <= want['max_children']


def test_each_sed_matches_the_images_stock_value():
    # The stock www.conf of php:*-fpm: max_children 5, start 2, min spare 1, max spare 3.
    df = _dockerfile()
    for key, stock in (('max_children', 5), ('start_servers', 2), ('min_spare_servers', 1), ('max_spare_servers', 3)):
        assert f"s/pm.{key} = {stock}/" in df, f'the pm.{key} sed no longer names the stock value {stock}'
