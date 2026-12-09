"""The 16 boundary sets, ONE owner on the api side (owner, 2026-11-12; handoffs/MAP1-PARITY-2026-11.md).

Each is a GeoJSON file Databook serves itself (app/public/data/<code>.geojson; /map and /districts draw
them), read inside the network from nginx. This says, per set, which property is a shape's ID (the id a
district page and /map's ?focus= take, App\\Custom\\DistrictName and map.blade.php's districtId) and how a
reader names one shape. build_district_overlaps.py and routers/mapdata.py read it.
"""
from __future__ import annotations

import os
import re

import json

# The ONE definition (api/seed/district_types.json; the app holds a byte-identical copy).
_SEED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed", "district_types.json")
with open(_SEED, encoding="utf-8") as _fh:
    DEFS = json.load(_fh)["types"]

# code -> (plural label, id property, how one shape is named), in the map's order
TYPES = {code: (d["plural"], d["id"], d["name"]) for code, d in DEFS.items()}

# The borough file names counties; readers know boroughs.
COUNTY_BOROUGH = {"New York": "Manhattan", "Kings": "Brooklyn", "Richmond": "Staten Island",
                  "Bronx": "Bronx", "Queens": "Queens"}

_ID = re.compile(r"^[A-Za-z0-9 .'&()_/-]{1,80}$")


def base_url(env=None) -> str:
    env = os.environ if env is None else env
    return (env.get("BOUNDARY_GEOJSON_BASE") or "http://nginx/data").rstrip("/")


def file_url(code: str, base: str | None = None) -> str:
    assert code in TYPES, code
    return f"{base or base_url()}/{code}.geojson"


def shape_id(code: str, props: dict) -> str | None:
    v = props.get(TYPES[code][1])
    v = None if v is None else str(v).strip()
    return v or None


def cd_name(code) -> str | None:
    """A REAL community district's name with its borough ("Manhattan Community District 7" for 107; owner,
    2026-12-03), from district_types.json's `boroughs`; None for any other code (100, 213, a joint interest
    area), which keeps "Community District {code}". App\\Custom\\DistrictName::name is the app's twin."""
    c = str(code or "").strip()
    b = (DEFS.get("cd", {}).get("boroughs") or {}).get(c[:1])
    if not b or not re.fullmatch(r"[1-5]\d\d", c) or not 1 <= int(c[1:]) <= b[1]:
        return None
    return f"{b[0]} Community District {int(c[1:])}"


def label(code: str, props: dict) -> str:
    """One shape's name as a reader knows it ("Census tract 304 (Brooklyn)", "Police Precinct 75")."""
    if code == "cd" and cd_name((props or {}).get("nameCol")):
        return cd_name(props["nameCol"])
    p = {k: ("" if v is None else str(v).strip()) for k, v in props.items()}
    if code == "bb":
        p["borough"] = COUNTY_BOROUGH.get(p.get("nameCol", ""), p.get("nameCol", ""))
    p["nameCol"] = p.get("nameCol", "").replace("?", " ")
    if code == "ct":
        p.setdefault("tract", p.get("nameCol", ""))
        p.setdefault("borough", "")
    try:
        out = TYPES[code][2].format(**p)
    except KeyError:
        out = p.get("nameCol", "")
    return out.replace(" ()", "").replace("?", " ").strip()


def valid(code: str, sid: str) -> bool:
    """A type and id a request may ask for (they reach SQL as parameters, never text)."""
    return code in TYPES and bool(_ID.match(sid or ""))
