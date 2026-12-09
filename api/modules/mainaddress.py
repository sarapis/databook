"""A building's MAIN ADDRESS, by its BIN: the one label every map pin, popup and list gives a building
(owner, 2026-11-30: addresses are not protected; the address leads, BIN and BBL follow as a small grey line).

The main address is the one the building page's title uses (routers/buildings.py `_profile`): PLUTO's
`address` for the lot the footprint stands on, its `mappluto_bbl` first (a condominium's billing lot) and
then its `base_bbl`. One address, never a range. Read from Databook's own copies (modules/buildingcopies),
so a map's tiles carry the same words as the page a click opens.

It is joined in WHEN THE MAP DATA IS BUILT (owner, 2026-11-30), never looked up on a click: the tile
builder (build_map_tiles.py) asks for the BINs of a page or a layer at a time. The join runs in DuckDB,
one in-memory table of (bin, address, bbl), so the 1.08M footprints are never a Python dict.

Without either copy there are no addresses, and every label falls back to "BIN n" or "Lot BBL", as before.
"""
from __future__ import annotations

import os
import re

_BIN = re.compile(r"^[1-5]\d{6}$")


def valid_bin(v) -> str | None:
    """A BIN as its 7 digits, or None: B000000 is a lot without a building, never a building."""
    m = re.match(r"^(\d+)(?:\.0*)?$", str(v or "").strip())
    if not m or not _BIN.match(m.group(1)) or m.group(1)[1:] == "000000":
        return None
    return m.group(1)


# The building page's order (routers/buildings.py `_profile`): the footprint's mappluto_bbl, then its base_bbl.
# The copies keep every value as TEXT, BBLs as 10 digits (buildingcopies.normalize).
SQL = """
    SELECT f.bin,
           -- the page takes the first lot PLUTO HAS (even with a blank address), never the next one's address
           nullif(trim(CASE WHEN p1.bbl IS NOT NULL THEN p1.address ELSE p2.address END), '') AS address,
           CASE WHEN p1.bbl IS NOT NULL THEN p1.bbl ELSE p2.bbl END AS bbl
    FROM read_parquet(?) f
    LEFT JOIN (SELECT bbl, address FROM read_parquet(?)) p1 ON p1.bbl = f.mappluto_bbl
    LEFT JOIN (SELECT bbl, address FROM read_parquet(?)) p2 ON p2.bbl = f.base_bbl
    WHERE f.bin IS NOT NULL
"""


def lookup_bins(bins, footprints: str, pluto: str) -> dict:
    """{bin: (address, bbl)} for a few thousand BINs at once, straight from the copies: for a PAYLOAD that is
    built once and cached (routers/mapdata.py facilities), never per click. Blocking: run it through
    duckpool.to_duckdb_thread. {} when a copy is missing. The footprints copy is sorted on its BIN, so the
    filter prunes to the row groups that hold them."""
    want = sorted({b for b in (valid_bin(x) for x in bins) if b})
    if not want or not (os.path.exists(footprints) and os.path.exists(pluto)):
        return {}
    import duckdb
    con = duckdb.connect()
    try:
        con.execute("SET threads=2; SET memory_limit='1GB';")
        rows = con.execute(f"SELECT bin, address, bbl FROM ({SQL}) WHERE address IS NOT NULL AND bin IN "
                           "(SELECT unnest(string_split(?, chr(10))))", [footprints, pluto, pluto, "\n".join(want)]).fetchall()
    finally:
        con.close()
    return {b: (a, l) for b, a, l in rows}


class MainAddresses:
    """{BIN: (address, bbl)} for the BINs asked, from the copies. `available` is False when either copy is
    missing: every lookup then answers {} and the labels fall back to the BIN."""

    def __init__(self, footprints: str, pluto: str):
        self.available = os.path.exists(footprints) and os.path.exists(pluto)
        self.con = None
        self.total = 0
        if not self.available:
            return
        import duckdb
        self.con = duckdb.connect()
        self.con.execute("SET threads=2")
        self.con.execute(f"CREATE TABLE addr AS SELECT bin, address, bbl FROM ({SQL}) WHERE address IS NOT NULL",
                         [footprints, pluto, pluto])
        self.total = self.con.execute("SELECT count(*) FROM addr").fetchone()[0]

    @classmethod
    def from_copies(cls, base: str | None = None) -> "MainAddresses":
        from modules import buildingcopies as bc
        return cls(bc.copy_file("footprints", base), bc.copy_file("pluto", base))

    def lookup(self, bins) -> dict:
        """{bin: (address, bbl)} for those of `bins` with a main address; one query for the lot."""
        want = sorted({b for b in (valid_bin(x) for x in bins) if b})
        if not self.con or not want:
            return {}
        rows = self.con.execute("SELECT bin, address, bbl FROM addr WHERE bin IN (SELECT unnest(string_split(?, chr(10))))",
                                ["\n".join(want)]).fetchall()
        return {b: (a, l) for b, a, l in rows}

    def close(self):
        if self.con is not None:
            self.con.close()
            self.con = None
