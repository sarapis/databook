"""Refresh `seed/price_indexes.csv`: three price indexes by City fiscal year (T10).

The Civil Service Reform site's answer on inflation (task T10): offer all three
indexes, so the differences between them show. The question named the NYC-area CPI
and "one OMB or IBO publishes". Neither OMB nor IBO publishes a deflator history as
data, so the three are the published series their work rests on:

- `nyc_cpi`: CPI-U, New York-Newark-Jersey City (BLS, FRED CUURA101SA0), the NYC-area
  CPI OMB forecasts in its financial plan.
- `us_cpi`: CPI-U, U.S. city average, not seasonally adjusted (BLS, FRED CPIAUCNS).
- `sl_deflator`: the implicit price deflator for state and local government
  consumption expenditures and gross investment (BEA, FRED A829RD3Q086SBEA), the
  index of what governments themselves buy.

A fiscal year is July to June (FY2026 = July 2025 to June 2026). Its value is the mean
of its 12 months (CPI) or 4 quarters (deflator); a year not yet complete is left out,
never averaged over part of itself. modules/priceindex.py reads the file.

Run by hand when a fiscal year closes (each August), then commit the file:
`python3 api/refresh_price_indexes.py` (prints the change; `--write` saves it).
"""
import argparse
import csv
import io
import os
import subprocess
import sys

SERIES = {
    "nyc_cpi": ("CUURA101SA0", "CPI-U, New York-Newark-Jersey City (BLS)", 12),
    "us_cpi": ("CPIAUCNS", "CPI-U, U.S. city average (BLS)", 12),
    "sl_deflator": ("A829RD3Q086SBEA", "State and local government price deflator (BEA)", 4),
}
URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={id}"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "price_indexes.csv")
FIRST_FY = 2010


def fetch(fred_id: str) -> list[tuple[str, float]]:
    # curl, not urllib: it carries the system's certificate store on every platform. FRED
    # drops a request with a custom User-Agent (HTTP/2 stream error, 2026-11-02).
    body = subprocess.run(["curl", "-sSL", URL.format(id=fred_id)],
                          capture_output=True, check=True).stdout.decode()
    rows = []
    for r in csv.DictReader(io.StringIO(body)):
        v = r.get(fred_id)
        if v and v != ".":
            rows.append((r["observation_date"], float(v)))
    if not rows:
        raise RuntimeError(f"{fred_id}: no observations")
    return rows


def fiscal_years(obs: list[tuple[str, float]], per_year: int) -> dict[int, float]:
    """{fiscal year: mean of its observations}, complete years only: the year's last
    period (June, or the April quarter) is published. A monthly series may miss ONE
    month: BLS published no October 2025 CPI (the federal shutdown), and that month
    will never exist, so FY2026 is the mean of its other 11."""
    by: dict[int, list[float]] = {}
    ended: set[int] = set()
    for d, v in obs:
        y, m = int(d[:4]), int(d[5:7])
        fy = y + 1 if m >= 7 else y
        by.setdefault(fy, []).append(v)
        if m in (4, 5, 6) and (per_year == 4 or m == 6):
            ended.add(fy)
    least = per_year - 1 if per_year == 12 else per_year
    return {fy: sum(vs) / len(vs) for fy, vs in by.items() if fy in ended and len(vs) >= least and fy >= FIRST_FY}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="save the file (default: print it)")
    args = ap.parse_args()
    lines = []
    for key, (fred_id, label, per_year) in SERIES.items():
        for fy, v in sorted(fiscal_years(fetch(fred_id), per_year).items()):
            lines.append({"series": key, "fiscal_year": fy, "value": round(v, 4), "source": f"FRED {fred_id}", "label": label})
    out = io.StringIO()
    out.write("# Three price indexes by City fiscal year (July-June), the budget explorer's inflation\n"
              "# options (T10). WRITTEN BY api/refresh_price_indexes.py from FRED: do not edit by hand.\n")
    w = csv.DictWriter(out, fieldnames=["series", "fiscal_year", "value", "source", "label"], lineterminator="\n")
    w.writeheader()
    w.writerows(lines)
    if args.write:
        with open(OUT, "w") as f:
            f.write(out.getvalue())
        print(f"wrote {len(lines)} rows to {OUT}")
    else:
        sys.stdout.write(out.getvalue())


if __name__ == "__main__":
    main()
