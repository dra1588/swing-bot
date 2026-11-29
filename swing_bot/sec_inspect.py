"""Print the real structure of an SEC Insider Transactions (Forms 3/4/5) quarterly file. No trading logic here.

Respects SEC fair access: declared User-Agent (env SEC_USER_AGENT, a project name), at most a few requests.
"""
import io
import os
import sys
import zipfile

import pandas as pd
import requests

PAGE = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"


def find_zip_url(html: str, quarter: str, base: str = PAGE):
    """Find the download link for `quarter` (e.g. 2015q1) among the links on the official data-sets page."""
    import re
    from urllib.parse import urljoin
    links = re.findall(r'href=["\']([^"\']+\.zip)["\']', html, flags=re.I)
    for href in links:
        if quarter.lower() in href.lower() and "345" in href:
            return urljoin(base, href)
    return None


def fetch(quarter: str, session=None) -> bytes:
    """Two requests at most: the official page (to read the real link), then the zip."""
    ua = (os.environ.get("SEC_USER_AGENT") or "").strip()
    if not ua:
        # An unset GitHub variable arrives as "". Never call the SEC without a declared User-Agent: it answers 403
        # and repeated bad requests can get the IP limited.
        raise SystemExit("SEC_USER_AGENT is empty. Set it (project name + contact) as an Actions variable or secret; "
                         "no request was made to the SEC.")
    s = session or requests.Session()
    s.headers.update({"User-Agent": ua, "Accept-Encoding": "gzip, deflate"})
    page = s.get(PAGE, timeout=60)
    print(f"page {PAGE} -> HTTP {page.status_code}, {len(page.content):,} bytes")
    if page.status_code != 200:
        raise RuntimeError(f"could not read the data-sets page (HTTP {page.status_code})")
    url = find_zip_url(page.text, quarter)
    if not url:
        import re
        found = re.findall(r'href=["\']([^"\']+\.zip)["\']', page.text, flags=re.I)
        raise RuntimeError(f"no link for {quarter} on the page; zip links found: {len(found)}; first 10: {found[:10]}")
    r = s.get(url, timeout=180)
    if r.status_code == 200 and r.content[:2] == b"PK":
        print(f"downloaded {url} ({len(r.content):,} bytes)")
        return r.content
    raise RuntimeError(f"download failed: {url} -> HTTP {r.status_code}")


def describe(blob: bytes, sample_rows=3) -> dict:
    """Return {table_name: {'rows': n, 'columns': [...], 'sample': [...]}} for every tab-separated file in the zip."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for name in z.namelist():
            if not name.lower().endswith((".tsv", ".txt", ".csv")):
                out[name] = {"rows": None, "columns": [], "sample": []}
                continue
            with z.open(name) as f:
                df = pd.read_csv(f, sep="\t", dtype=str, low_memory=False, on_bad_lines="skip")
            out[name] = {"rows": len(df), "columns": list(df.columns), "sample": df.head(sample_rows).to_dict("records")}
    return out


def main(argv=None):
    quarter = (argv or sys.argv[1:] or ["2015q1"])[0]
    info = describe(fetch(quarter))
    for name, d in info.items():
        print(f"\n=== {name}: {d['rows']} rows")
        print("columns:", d["columns"])
        for row in d["sample"]:
            print("  ", {k: v for k, v in list(row.items())[:12]})
    return info


if __name__ == "__main__":
    main()
