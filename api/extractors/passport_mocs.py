from __future__ import annotations

"""
PASSPort / MOCS Data Extractor — scrapes vendor, contract, and solicitation data.

Consolidated from Databook Pipeline's extract_passport_data.py with improvements:
- No hardcoded AWS keys
- Async run() entry point for the data scheduler
- Shared S3 upload utility
"""

import csv
import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import requests

from extractors import S3_BUCKET, S3_PREFIX, upload_to_s3
from modules.errfmt import exc_str

# A named User-Agent, as a courtesy. ⚠ It is NOT what decides the 403 from the
# prod box: PASSPort refuses the box's IPv4 address whatever the agent and answers
# its IPv6 one (measured 2026-10-04, after #596 assumed the agent). See SPOOL.
UA = "DatabookBot/1.0 (+https://databook.nyc; NYC open-data mirror)"

# PASSPort Public Data Sources
DATASETS = [
    {
        "name": "PASSPort Vendors",
        "url": "https://a0333-passportpublic.nyc.gov/vendor.html",
        "variable": "public_vend_data",
        "file_name": "vendor_data.csv",
        "script_pattern": r"vendorData\.js",
    },
    {
        "name": "PASSPort Contracts",
        "url": "https://a0333-passportpublic.nyc.gov/contracts.html",
        "variable": "public_ctr_data",
        "file_name": "contracts_data.csv",
        "script_pattern": r"contractData\.js",
    },
    {
        "name": "PASSPort Solicitations (RFx)",
        "url": "https://a0333-passportpublic.nyc.gov/rfx.html",
        "variable": "public_rfx_data",
        "file_name": "solicitations_data.csv",
        "script_pattern": r"rfxData\.js",
    },
]

# Column mappings verified against PASSPort data shape
HEADERS_MAPPING = {
    "PASSPort Vendors": [
        "PASSPort Supplier-ID", "Vendor Name", "PASSPort Vendor Status",
        "FMS Vendor Code", "DUNS Number", "OLD Certification Type",
        "Ethnicity", "Certification Type", "Business Category",
        "Corporate Structure", "Worker Coop check",
    ],
    "PASSPort Solicitations (RFx)": [
        "RFP-ID", "BPM-ID", "Program", "Industry", "EPIN",
        "Procurement Name", "Agency", "RFx Status", "Release Date",
        "Due Date", "Main Commodity", "Procurement Method",
    ],
    "PASSPort Contracts": [
        "CTR-ID", "EPIN", "Contract ID", "Contract Title", "Agency",
        "Vendor", "Program", "Procurement Method", "Contract Type", "Status",
        "Award Amount", "Current Contract Amount", "Total Encumbered Amount",
        "Total Paid Amount", "Contract Start Date", "Contract End Date",
        "Contract Registration Date", "Industry", "Unknown_18",
        "Certification Type", "Corporate Structure", "Ethnicity",
    ],
}


def _extract_json_from_text(text: str, variable_name: str):
    """Parse a JS variable assignment to extract JSON data."""
    pattern = re.compile(
        rf"(?:var|let|const)\s+{variable_name}\s*=\s*", re.IGNORECASE
    )
    match = pattern.search(text)
    if not match:
        return None

    start_index = match.end()
    current_index = start_index
    while current_index < len(text) and text[current_index].isspace():
        current_index += 1

    if current_index >= len(text):
        return None

    first_char = text[current_index]
    open_chars = {'{': '}', '[': ']'}
    if first_char not in open_chars:
        return None

    last_char_index = text.rfind(open_chars[first_char])
    if last_char_index <= current_index:
        return None

    json_str = text[current_index:last_char_index + 1]

    # Sanitize invalid escapes
    sanitize_pattern = r'\\(?![\\"/bfnrtu]|u[0-9a-fA-F]{4})'
    json_str_clean = re.sub(sanitize_pattern, r'\\\\', json_str)

    # Sanitize control chars inside strings
    string_regex = r'"([^"\\]*(?:\\.[^"\\]*)*)"'

    def sanitize_match(m):
        content = m.group(1)
        if '\n' in content or '\r' in content or '\t' in content:
            content = (content.replace('\n', '\\n')
                       .replace('\r', '\\r')
                       .replace('\t', '\\t'))
            return f'"{content}"'
        return m.group(0)

    json_str_clean = re.sub(string_regex, sanitize_match, json_str_clean)

    try:
        return json.loads(json_str_clean)
    except json.JSONDecodeError:
        try:
            import json5
            return json5.loads(json_str)
        except Exception:
            return None


def _extract_headers(html_content: str) -> list[str] | None:
    """Extract column headers from HTML <thead>."""
    thead_match = re.search(
        r'<thead[^>]*>(.*?)</thead>', html_content,
        re.IGNORECASE | re.DOTALL
    )
    if not thead_match:
        return None

    headers = re.findall(
        r'<th[^>]*>(.*?)</th>', thead_match.group(1),
        re.IGNORECASE | re.DOTALL
    )
    return [re.sub(r'<[^>]+>', '', h).strip() for h in headers]


def download(dataset: dict) -> dict | None:
    """Fetch one PASSPort dataset's exact bytes: the page, and the JS file it links
    to when the data is not inline. No parsing beyond finding that link.

    {"page": bytes, "page_url": str, "data": bytes|None, "data_url": str|None}, or
    None. Split from `parse` so the fetch can run where PASSPort answers (the
    host, over IPv6: see SPOOL) and the parse where the database is.
    """
    print(f"[passport] Processing {dataset['name']}...")
    try:
        page = requests.get(dataset['url'], timeout=60, headers={"User-Agent": UA})
        page.raise_for_status()
    except Exception as e:
        print(f"[passport] Failed to fetch {dataset['url']}: {exc_str(e)}")
        return None
    out = {"page": page.content, "page_url": dataset['url'], "data": None, "data_url": None}
    if _extract_json_from_text(page.text, dataset['variable']) is not None:
        return out
    for script_src in re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', page.text):
        if re.search(dataset.get('script_pattern', ''), script_src, re.IGNORECASE):
            target_url = urljoin(dataset['url'], script_src)
            try:
                script_resp = requests.get(target_url, timeout=120, headers={"User-Agent": UA})
                script_resp.raise_for_status()
                out["data"], out["data_url"] = script_resp.content, target_url
            except Exception as e:
                print(f"[passport] Script fetch error: {exc_str(e)}")
            break
    return out


def parse(dataset: dict, got: dict | None) -> dict | None:
    """`download`'s bytes -> {"header", "rows", "bytes", "url"}, or None.

    `bytes`/`url` are what provenance hashes and the raw archive keeps: the data
    lives in a JS file the page links to (or inline in the page), so THAT response
    is the City's file, not the HTML around it.
    """
    if not got:
        return None
    html_content = got["page"].decode("utf-8", errors="replace")
    data, body, url = _extract_json_from_text(html_content, dataset['variable']), got["page"], got["page_url"]
    if data is None and got.get("data") is not None:
        data = _extract_json_from_text(got["data"].decode("utf-8", errors="replace"), dataset['variable'])
        body, url = got["data"], got["data_url"]
    if not data or not isinstance(data, list):
        print(f"[passport] No data extracted for {dataset['name']}")
        return None
    headers = _extract_headers(html_content)
    if isinstance(data[0], dict):
        headers = headers or sorted(set().union(*(d.keys() for d in data)))
        rows = [[d.get(h, "") for h in headers] for d in data]
    else:
        headers = headers or list(HEADERS_MAPPING.get(dataset['name']) or [])
        rows = [list(r) for r in data]
        width = len(rows[0])
        if len(headers) < width:
            headers += [f"col_{i}" for i in range(len(headers), width)]
    print(f"[passport] Extracted {len(rows)} records")
    return {"header": headers, "rows": rows, "bytes": body, "url": url}


def fetch_records(dataset: dict) -> dict | None:
    """Fetch and parse in one step (local stacks and CI, where PASSPort answers)."""
    return parse(dataset, download(dataset))


# ⚠ THE SPOOL. PASSPort's CDN refuses the prod box's IPv4 address (403 to every
# User-Agent, measured 2026-10-04) and answers its IPv6 one; the api container has
# no IPv6 route. So on prod a host-network one-off container (`passport-fetch` in
# docker-compose.yml, scripts/passport-fetch.sh) downloads the bytes into
# PASSPORT_SPOOL, and the scheduler parses them from there. The files are the
# exact bytes PASSPort served, so the hash recorded at import is the City's.
SPOOL_MAX_AGE_HOURS = 30   # a daily fetch, plus a deploy-shifted scheduler cycle


def _key(dataset: dict) -> str:
    return re.sub(r"[^a-z0-9]+", "-", dataset["name"].lower()).strip("-")


def spool_write(spool_dir: str, dataset: dict, got: dict) -> dict:
    """Write `download`'s result atomically: the bytes, then the manifest that
    names them (a reader never sees a manifest whose files are not complete)."""
    os.makedirs(spool_dir, exist_ok=True)
    key = _key(dataset)
    manifest = {"name": dataset["name"], "fetched_at": datetime.now(timezone.utc).isoformat()}
    for part in ("page", "data"):
        if got.get(part) is None:
            continue
        path = os.path.join(spool_dir, f"{key}.{part}")
        with open(path + ".tmp", "wb") as f:
            f.write(got[part])
        os.replace(path + ".tmp", path)
        manifest[part] = {"url": got[f"{part}_url"], "sha256": hashlib.sha256(got[part]).hexdigest(),
                          "bytes": len(got[part])}
    mpath = os.path.join(spool_dir, f"{key}.json")
    with open(mpath + ".tmp", "w", encoding="utf-8") as f:
        json.dump(manifest, f)
    os.replace(mpath + ".tmp", mpath)
    return manifest


def spool_fetched_at(spool_dir: str, dataset: dict):
    """When the spooled file was fetched (its manifest only, no bytes read), or None."""
    try:
        with open(os.path.join(spool_dir, f"{_key(dataset)}.json"), encoding="utf-8") as f:
            return datetime.fromisoformat(json.load(f)["fetched_at"])
    except (FileNotFoundError, KeyError, ValueError, json.JSONDecodeError):
        return None


def spool_read(spool_dir: str, dataset: dict, now: datetime | None = None) -> tuple:
    """(download-shaped dict, fetched_at) from the spool, or (None, reason).

    Refuses a stale spool and bytes whose hash differs from the manifest: either
    would load something other than what PASSPort served at the recorded time."""
    key = _key(dataset)
    try:
        with open(os.path.join(spool_dir, f"{key}.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        fetched_at = datetime.fromisoformat(manifest["fetched_at"])
        age = (now or datetime.now(timezone.utc)) - fetched_at
        if age > timedelta(hours=SPOOL_MAX_AGE_HOURS):
            return None, f"spool is stale: fetched {manifest['fetched_at']} ({age.total_seconds() / 3600:.0f}h ago)"
        got = {"page": None, "page_url": None, "data": None, "data_url": None}
        for part in ("page", "data"):
            if part not in manifest:
                continue
            with open(os.path.join(spool_dir, f"{key}.{part}"), "rb") as f:
                body = f.read()
            if hashlib.sha256(body).hexdigest() != manifest[part]["sha256"]:
                return None, f"spool {key}.{part} does not match its manifest hash"
            got[part], got[f"{part}_url"] = body, manifest[part]["url"]
        if got["page"] is None:
            return None, f"spool manifest {key}.json names no page"
        return got, fetched_at
    except FileNotFoundError:
        return None, f"nothing spooled for {dataset['name']} in {spool_dir}"
    except Exception as e:  # noqa: BLE001
        return None, f"spool unreadable for {dataset['name']}: {exc_str(e)}"


def fetch_to_spool(spool_dir: str) -> int:
    """Download every dataset into the spool. Returns the number that failed."""
    failed = 0
    for ds in DATASETS:
        got = download(ds)
        if not got or parse(ds, got) is None:       # parse = proof the bytes hold data
            failed += 1
            continue
        m = spool_write(spool_dir, ds, got)
        part = m.get("data") or m["page"]
        print(f"[passport] spooled {ds['name']}: {part['bytes']:,} bytes sha256 {part['sha256'][:12]}")
    return failed


def fetch_dataset(dataset: dict, dry_run: bool = False) -> tuple[str | None, int]:
    """
    Fetch and extract a single PASSPort dataset.

    Tries inline JS first, then looks for external script files.
    """
    print(f"[passport] Processing {dataset['name']}...")

    try:
        response = requests.get(dataset['url'], timeout=60, headers={"User-Agent": UA})
        response.raise_for_status()
        html_content = response.text
    except Exception as e:
        print(f"[passport] Failed to fetch {dataset['url']}: {exc_str(e)}")
        return None, 0

    # Try extracting data from inline JS
    data = _extract_json_from_text(html_content, dataset['variable'])

    if data is None:
        # Look for external script
        soup_scripts = re.findall(
            r'<script[^>]+src=["\']([^"\']+)["\']', html_content
        )
        target_url = None
        for script_src in soup_scripts:
            if re.search(dataset.get('script_pattern', ''),
                         script_src, re.IGNORECASE):
                target_url = urljoin(dataset['url'], script_src)
                break

        if target_url:
            print(f"[passport] Fetching script: {target_url}")
            try:
                script_resp = requests.get(target_url, timeout=120, headers={"User-Agent": UA})
                script_resp.raise_for_status()
                data = _extract_json_from_text(
                    script_resp.text, dataset['variable']
                )
            except Exception as e:
                print(f"[passport] Script fetch error: {exc_str(e)}")

    if not data or not isinstance(data, list):
        print(f"[passport] No data extracted for {dataset['name']}")
        return None, 0

    print(f"[passport] Extracted {len(data)} records")

    if dry_run:
        return None, len(data)

    # Write to CSV
    output_file = f"/tmp/{dataset['file_name']}"

    if not data:
        return None, 0

    first_item = data[0]

    with open(output_file, 'w', newline='', encoding='utf-8') as f:
        if isinstance(first_item, dict):
            headers = _extract_headers(html_content)
            if not headers:
                headers = sorted(set().union(*(d.keys() for d in data)))
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()
            writer.writerows(data)
        elif isinstance(first_item, list):
            writer = csv.writer(f)
            headers = _extract_headers(html_content)
            if not headers:
                headers = HEADERS_MAPPING.get(dataset['name'])
            if headers:
                # Pad/trim to match data width
                data_width = len(first_item)
                if len(headers) < data_width:
                    headers += [f"col_{i}" for i in range(len(headers), data_width)]
                elif len(headers) > data_width:
                    headers = headers[:data_width]
                writer.writerow(headers)
            else:
                writer.writerow([f"col_{i}" for i in range(len(first_item))])
            writer.writerows(data)

    return output_file, len(data)


async def run(dry_run: bool = False) -> dict:
    """
    Entry point for the data scheduler.

    Downloads all PASSPort datasets, uploads to S3.
    """
    results = {}

    for ds in DATASETS:
        csv_path, count = fetch_dataset(ds, dry_run=dry_run)

        if csv_path and count > 0:
            url = upload_to_s3(csv_path, ds['file_name'])
            if os.path.exists(csv_path):
                os.remove(csv_path)
            results[ds['name']] = {
                "status": "success", "rows": count, "s3_url": url
            }
        elif count > 0 and dry_run:
            results[ds['name']] = {
                "status": "success", "rows": count, "dry_run": True
            }
        else:
            results[ds['name']] = {
                "status": "fail", "rows": 0, "error": "No data extracted"
            }

    total = sum(r.get('rows', 0) for r in results.values())
    all_ok = all(r['status'] == 'success' for r in results.values())

    return {
        "status": "success" if all_ok else "partial",
        "rows": total,
        "datasets": results,
    }


if __name__ == "__main__":
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(
        description="Extract PASSPort/MOCS Data"
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--spool", metavar="DIR",
                        help="only download the exact bytes into DIR (the host-side fetch)")
    args = parser.parse_args()

    if args.spool:
        raise SystemExit(1 if fetch_to_spool(args.spool) else 0)
    asyncio.run(run(dry_run=args.dry_run))
