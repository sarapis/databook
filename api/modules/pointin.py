"""Which district of a set a point is in (the What's here map, owner 2026-11-19; docs/MAPS-DESIGN.md §6 row 1).

Dependency-free point-in-polygon over Databook's own boundary files (app/public/data/<code>.geojson, the files
the map tiles and the district pages are built from). A set is compiled ONCE into compact arrays: every ring a
flat `array('d')` of x, y pairs (8 bytes a coordinate; the 14 sets the map asks about hold about 1.5M), each
shape with its bounding box, id and reader's name, so a lookup tests a handful of boxes and one or two rings.

    shapes = compile_set(fc, shape_id=lambda p: …, label=lambda p: …)
    hit = locate(shapes, lng, lat)         # (id, name) or None
    hits = find(shapes, "park slope")      # [(id, name, bbox)] whose name holds every word
"""
from __future__ import annotations

from array import array


def _rings(geom: dict) -> list:
    """[[outer, hole, …], …]: each polygon's rings as flat x, y arrays."""
    t = (geom or {}).get("type")
    if t == "Polygon":
        polys = [geom.get("coordinates") or []]
    elif t == "MultiPolygon":
        polys = geom.get("coordinates") or []
    elif t == "GeometryCollection":
        return [p for g in geom.get("geometries") or [] for p in _rings(g)]
    else:
        return []
    out = []
    for poly in polys:
        rings = []
        for ring in poly or []:
            flat = array("d")
            for pt in ring or []:
                if len(pt) >= 2:
                    flat.append(float(pt[0]))
                    flat.append(float(pt[1]))
            if len(flat) >= 6:
                rings.append(flat)
        if rings:
            out.append(rings)
    return out


def _bbox(polys: list) -> tuple | None:
    xs = [r[i] for p in polys for r in p[:1] for i in range(0, len(r), 2)]
    ys = [r[i] for p in polys for r in p[:1] for i in range(1, len(r), 2)]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def compile_set(fc: dict, shape_id, label) -> list:
    """[(bbox, polygons, id, name)] for every shape with an id and an area. A shape the file repeats under one id
    (a district drawn in parts) keeps every part."""
    out = []
    for f in (fc or {}).get("features") or []:
        props = f.get("properties") or {}
        sid = shape_id(props)
        polys = _rings(f.get("geometry"))
        box = _bbox(polys)
        if sid and box:
            out.append((box, polys, str(sid), label(props)))
    return out


def _in_ring(r, x: float, y: float) -> bool:
    """Even-odd ray casting over one flat ring."""
    inside = False
    n = len(r) // 2
    j = n - 1
    for i in range(n):
        xi, yi, xj, yj = r[2 * i], r[2 * i + 1], r[2 * j], r[2 * j + 1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _in_polygon(rings: list, x: float, y: float) -> bool:
    return _in_ring(rings[0], x, y) and not any(_in_ring(h, x, y) for h in rings[1:])


def locate(shapes: list, x: float, y: float):
    """(id, name) of the shape holding the point, or None (water, or outside the city)."""
    for box, polys, sid, name in shapes:
        if box[0] <= x <= box[2] and box[1] <= y <= box[3] and any(_in_polygon(p, x, y) for p in polys):
            return sid, name
    return None


def find(shapes: list, q: str, limit: int = 8) -> list:
    """[(id, name, bbox)] whose name holds every word of q, names starting with q first; one row per id."""
    words = [w for w in (q or "").lower().split() if w]
    if not words:
        return []
    hits, seen = [], {}
    for box, _polys, sid, name in shapes:
        low = (name or "").lower()
        if not all(w in low for w in words):
            continue
        if sid in seen:                                     # a district in parts: one box around them all
            k = seen[sid]
            b = hits[k][2]
            hits[k] = (sid, name, (min(b[0], box[0]), min(b[1], box[1]), max(b[2], box[2]), max(b[3], box[3])))
            continue
        seen[sid] = len(hits)
        hits.append((sid, name, box))
    ql = " ".join(words)
    hits.sort(key=lambda h: (not h[1].lower().startswith(ql), h[1]))
    return hits[:limit]
