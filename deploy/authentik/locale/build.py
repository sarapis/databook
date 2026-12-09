"""Compile deploy/authentik/locale/en/django.po into django.mo (GNU gettext format).

Stdlib only, for the simple catalog there: single-line msgid/msgstr pairs plus
the header. Run after editing the .po; test_authentik_locale.py checks the two
agree."""
import ast
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))


def parse(path):
    entries, key, cur = {}, None, None
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("msgid "):
            key, cur = "id", ast.literal_eval(line[6:])
            msgid = cur
        elif line.startswith("msgstr "):
            key, cur = "str", ast.literal_eval(line[7:])
            entries[msgid] = cur
        elif line.startswith('"'):
            part = ast.literal_eval(line)
            if key == "id":
                msgid += part
            else:
                entries[msgid] += part
    return entries


def mo_bytes(entries):
    keys = sorted(entries)
    ids = [k.encode() for k in keys]
    strs = [entries[k].encode() for k in keys]
    n = len(keys)
    o_ids = 7 * 4
    o_strs = o_ids + n * 8
    data = o_strs + n * 8
    table_ids, table_strs, blob = [], [], b""
    for b in ids:
        table_ids.append((len(b), data + len(blob)))
        blob += b + b"\0"
    for b in strs:
        table_strs.append((len(b), data + len(blob)))
        blob += b + b"\0"
    out = struct.pack("<7I", 0x950412DE, 0, n, o_ids, o_strs, 0, data)
    out += b"".join(struct.pack("<2I", *t) for t in table_ids)
    out += b"".join(struct.pack("<2I", *t) for t in table_strs)
    return out + blob


if __name__ == "__main__":
    po = os.path.join(HERE, "en", "django.po")
    mo = os.path.join(HERE, "en", "django.mo")
    open(mo, "wb").write(mo_bytes(parse(po)))
    print("wrote", mo)
