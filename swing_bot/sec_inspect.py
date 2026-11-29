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


def user_agent() -> str:
    ua = (os.environ.get("SEC_USER_AGENT") or "").strip()
    if not ua:
        # An unset GitHub variable arrives as "". Never call the SEC without a declared User-Agent: it answers 403
        # and repeated bad requests can get the IP limited.
        raise SystemExit("SEC_USER_AGENT is empty. Set it (project name + contact) as an Actions variable or secret; "
                         "no request was made to the SEC.")
    return ua


def fetch(quarter: str, session=None) -> bytes:
    return fetch_with_page(quarter, session)[0]


def fetch_with_page(quarter: str, session=None):
    """Two requests at most: the official page (to read the real link), then the zip. Returns (zip bytes, page html)."""
    ua = user_agent()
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
        return r.content, page.text
    raise RuntimeError(f"download failed: {url} -> HTTP {r.status_code}")


def list_quarters(html: str) -> list:
    import re
    return sorted({m.group(1).lower() for m in re.finditer(r"(\d{4}q[1-4])_form345\.zip", html, flags=re.I)})


def coverage(quarters: list) -> dict:
    """First/last quarter, count, and any missing quarters between them."""
    if not quarters:
        return {"count": 0, "first": None, "last": None, "missing": []}
    def idx(q):
        return int(q[:4]) * 4 + int(q[5]) - 1
    have = {idx(q) for q in quarters}
    lo, hi = min(have), max(have)
    missing = [f"{i // 4}q{i % 4 + 1}" for i in range(lo, hi + 1) if i not in have]
    return {"count": len(quarters), "first": quarters[0], "last": quarters[-1], "missing": missing}


def collapse_wrap(text: str, width: int = 220) -> str:
    """Join the readme's one-token-per-line table cells into wrapped lines so a long document stays short in a log."""
    import textwrap
    return "\n".join(textwrap.wrap(" ".join(text.split()), width=width))


def doc_text(blob: bytes, max_chars: int = 14000) -> dict:
    """Plain text of the readme and the raw metadata JSON bundled in a quarterly zip."""
    import html as htmllib
    import re
    out = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for name in z.namelist():
            low = name.lower()
            if low.endswith(("readme.htm", "readme.html")):
                raw = z.read(name).decode("utf-8", "replace")
                raw = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw)
                text = htmllib.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))
                out[name] = re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()[:max_chars]
            elif low.endswith("metadata.json"):
                out[name] = z.read(name).decode("utf-8", "replace")[:max_chars]
    return out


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
    args = argv if argv is not None else sys.argv[1:]
    quarter = args[0] if args else "2015q1"
    mode = args[1] if len(args) > 1 else "schema"
    blob, page_html = fetch_with_page(quarter)
    if mode == "docs":
        cov = coverage(list_quarters(page_html))
        print("COVERAGE:", cov)
        for name, text in doc_text(blob, max_chars=200000).items():
            if name.lower().endswith(".json"):
                print(f"\n=== {name} (first 1500 chars) ===\n{text[:1500]}")
            else:
                print(f"\n=== {name} (collapsed, {len(text):,} chars) ===\n{collapse_wrap(text)}")
        return cov
    info = describe(blob)
    for name, d in info.items():
        print(f"\n=== {name}: {d['rows']} rows")
        print("columns:", d["columns"])
        for row in d["sample"]:
            print("  ", {k: v for k, v in list(row.items())[:12]})
    return info


if __name__ == "__main__":
    main()
