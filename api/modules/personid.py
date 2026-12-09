"""A person page's id (`/people/{perm-id}-{slug}`): ONE scheme for every surface.

The api's search_people mints it and get_person resolves it (main.py); the MCP's
get_agency_leadership links Green Book entries with it. A perm-id is the table's prefix
plus a hash of four values exactly as search_people's SQL computes them, so a second
copy of the hash would mint links that 404 the day either side changed. Pure stdlib.
"""
from __future__ import annotations

import hashlib
import re

PREFIXES = {"civillist": "cl", "civillistactive": "cla", "nycgreenbook": "gb", "payrolldata": "pr"}


def perm_hash(fullname, date, org, tbl) -> str:
    """The numeric part of a person's perm-id."""
    key = f"{fullname}|{date}|{org}|{tbl}"
    return str(int(hashlib.md5(key.encode()).hexdigest()[:8], 16))


def slug(name: str) -> str:
    """The page's slug as the People search links it (script.js slug(): lower case,
    spaces to hyphens, anything but a word character or hyphen dropped)."""
    s = re.sub(r"\s+", " ", (name or "").lower())
    return re.sub(r"[^-\w]", "", re.sub(r"\s+", "-", s), flags=re.ASCII)


def greenbook_path(row: dict) -> str | None:
    """A Green Book row's person page, or None when search_people gives it no name
    (its `First Name || ' ' || Last Name` is NULL when either is)."""
    first, last = row.get("First Name"), row.get("Last Name")
    if first is None or last is None:
        return None
    full = f"{first} {last}".strip(" ")
    org = row.get("wegov-org-name") or ""
    return f"/people/gb{perm_hash(full, '', org, 'nycgreenbook')}-{slug(full)}"
