"""_import_from_url streams a CSV in 64 KB chunks without corrupting it (Alix's review
2026-11-10, M5).

Each chunk used to be decoded on its own (a multibyte character cut by the boundary
became U+FFFD) and rows were split at the chunk's last newline (a newline inside a
quoted cell made two rows, which conform_row padded and truncated silently). These
feed the real function bytes where exactly that happens at the 65,536-byte boundary.
"""
import asyncio
import csv
import io

import data_scheduler as s

CHUNK = 64 * 1024


class _Content:
    def __init__(self, body):
        self.body, self.sizes = body, []

    async def iter_chunked(self, n):
        for i in range(0, len(self.body), n):
            self.sizes.append(n)
            yield self.body[i:i + n]


class _Resp:
    status = 200

    def __init__(self, body):
        self.content = _Content(body)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    def __init__(self, body):
        self.resp = _Resp(body)

    def get(self, url, timeout=None):
        return self.resp


class _Conn:
    def __init__(self):
        self.rows, self.columns, self.sql = [], None, []

    async def execute(self, sql, *a):
        self.sql.append(sql)

    async def fetchval(self, sql, *a):
        return 0

    async def copy_records_to_table(self, table, records, columns):
        self.columns = columns
        self.rows.extend(records)

    def transaction(self):
        class _T:
            async def __aenter__(self):
                return None

            async def __aexit__(self, *a):
                return False
        return _T()


async def _not_refused(*a, **k):
    return None


def _run(monkeypatch, body):
    monkeypatch.setattr(s, "_refuse_if_enrichment_lost", _not_refused)
    conn, session = _Conn(), _Session(body)
    result = asyncio.run(s._import_from_url(conn, "t", "https://example.test/t.csv", session))
    assert set(session.resp.content.sizes) == {CHUNK}, "the import reads 64 KB chunks"
    return result, conn


def _pad_rows(n_bytes):
    """Plain rows filling exactly n_bytes (each row is ASCII, ends in \\n)."""
    out, size, i = [], 0, 0
    while size < n_bytes:
        left = n_bytes - size
        row = f"{i},filler,x\n"
        if left < len(row) + 8:                  # last row: pad its note to fit exactly
            row = f"{i},f," + "x" * (left - len(f"{i},f,") - 1) + "\n"
        out.append(row)
        size += len(row.encode())
        i += 1
    text = "".join(out)
    assert len(text.encode()) == n_bytes
    return text, i


HEADER = "id,name,note\n"


def test_a_multibyte_character_cut_by_the_chunk_boundary_survives(monkeypatch):
    # "€" is 3 bytes; put its first byte at 65,535 so the boundary falls inside it.
    lead = f"999999,caf"
    filler, n = _pad_rows(CHUNK - 1 - len(HEADER) - len(lead))
    body = (HEADER + filler + lead).encode() + "€ café,ok\n".encode() + b"1000000,tail,end\n"
    assert body[CHUNK - 1:CHUNK + 2] == "€".encode(), "the boundary must split the character"
    result, conn = _run(monkeypatch, body)
    assert result == {"status": "success", "rows": n + 2}
    cut = next(r for r in conn.rows if r[0] == "999999")
    assert cut[1] == "caf€ café" and "�" not in cut[1]
    assert not any("�" in c for r in conn.rows for c in r)


def test_a_quoted_newline_cut_by_the_chunk_boundary_stays_one_cell(monkeypatch):
    # The quoted cell opens in chunk 1, its newline is chunk 1's LAST newline, and it
    # closes in chunk 2: the old rfind("\n") cut the record there.
    lead = '999999,"line one\r\nline'
    filler, n = _pad_rows(CHUNK - len(HEADER) - len(lead))
    body = (HEADER + filler + lead + ' two, with a comma",note\n1000000,tail,end\n').encode()
    assert body[:CHUNK].endswith(b'"line one\r\nline'), "the boundary falls inside the quoted cell"
    result, conn = _run(monkeypatch, body)
    assert result == {"status": "success", "rows": n + 2}, result
    cut = next(r for r in conn.rows if r[0] == "999999")
    assert tuple(cut) == ("999999", "line one\r\nline two, with a comma", "note")
    assert tuple(conn.rows[-1]) == ("1000000", "tail", "end")
    assert not any(r[0].startswith("line") for r in conn.rows), "the cell was split into a second row"


def test_the_stream_parses_what_one_csv_reader_parses_at_every_split():
    """_CsvTextStream fed in any pieces yields exactly csv.reader over the whole text."""
    text = ('a,b,c\r\n1,"x\ny ""q"" z",3\n\n2,"",4\n3,"multi\n\nline",5\n4,"€",6\n5,last,7')
    want = list(csv.reader(io.StringIO(text, newline="")))
    for size in range(1, len(text) + 1):
        stream, got = s._CsvTextStream(), []
        for i in range(0, len(text), size):
            got.extend(stream.feed(text[i:i + size]))
        got.extend(stream.close())
        assert got == want, size


def test_a_header_with_repeated_names_is_deduped_and_rows_are_conformed(monkeypatch):
    body = b"id,name,name\n1,a,b\n2,short\n3,x,y,extra\n"
    result, conn = _run(monkeypatch, body)
    assert result == {"status": "success", "rows": 3}
    assert conn.columns == s.dedupe_columns(["id", "name", "name"])
    assert [tuple(r) for r in conn.rows] == [("1", "a", "b"), ("2", "short", ""), ("3", "x", "y")]


def test_an_empty_body_is_still_an_empty_csv(monkeypatch):
    result, _ = _run(monkeypatch, b"id,name\n")
    assert result == {"status": "fail", "error": "Empty CSV"}
