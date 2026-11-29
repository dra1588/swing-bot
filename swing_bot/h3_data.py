"""H3 data: SEC insider purchases (compact per-quarter extracts) and Yahoo prices for the signal symbols.

Rules follow docs/PREREGISTRATION_H3.md v1.1/v1.2: original Form 4 only, code P, acquired, no equity swap, officer/director
owners only, value = shares x price (rows missing either are dropped).
"""
import io
import time
import zipfile
from pathlib import Path

import pandas as pd
import requests

from . import sec_inspect
from .data import DataError, validate_bars

TX_COLS = ["accession", "sk", "filing_date", "issuercik", "symbol", "trans_date", "shares", "price", "value"]


def quarter_range(first: str, last: str) -> list:
    def idx(q):
        return int(q[:4]) * 4 + int(q[5]) - 1
    return [f"{i // 4}q{i % 4 + 1}" for i in range(idx(first), idx(last) + 1)]


def _read(z, name, usecols):
    with z.open(name) as f:
        return pd.read_csv(f, sep="\t", dtype=str, usecols=lambda c: c in usecols, low_memory=False)


def extract_purchases(blob: bytes):
    """Return (tx, owners): qualifying purchase rows and the officer/director owners of the accessions they sit in."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        sub = _read(z, "SUBMISSION.tsv", {"ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERTRADINGSYMBOL"})
        own = _read(z, "REPORTINGOWNER.tsv", {"ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP"})
        trn = _read(z, "NONDERIV_TRANS.tsv", {"ACCESSION_NUMBER", "NONDERIV_TRANS_SK", "TRANS_DATE", "TRANS_CODE", "TRANS_SHARES",
                                              "TRANS_PRICEPERSHARE", "TRANS_ACQUIRED_DISP_CD", "EQUITY_SWAP_INVOLVED"})
    sub = sub[sub["DOCUMENT_TYPE"].fillna("").str.strip() == "4"]
    own = own[own["RPTOWNER_RELATIONSHIP"].fillna("").str.upper().str.contains("OFFICER|DIRECTOR")]
    trn = trn[(trn["TRANS_CODE"].fillna("").str.strip() == "P") & (trn["TRANS_ACQUIRED_DISP_CD"].fillna("").str.strip() == "A")
              & (trn["EQUITY_SWAP_INVOLVED"].fillna("0").str.strip() != "1")].copy()
    trn["shares"] = pd.to_numeric(trn["TRANS_SHARES"], errors="coerce")
    trn["price"] = pd.to_numeric(trn["TRANS_PRICEPERSHARE"], errors="coerce")
    trn = trn[(trn["shares"] > 0) & (trn["price"] > 0)]
    keep = set(sub["ACCESSION_NUMBER"]) & set(own["ACCESSION_NUMBER"])
    trn = trn[trn["ACCESSION_NUMBER"].isin(keep)]
    tx = trn.merge(sub, on="ACCESSION_NUMBER", how="inner")
    tx["filing_date"] = pd.to_datetime(tx["FILING_DATE"], format="%d-%b-%Y", errors="coerce")
    tx["trans_date"] = pd.to_datetime(tx["TRANS_DATE"], format="%d-%b-%Y", errors="coerce")
    tx = tx.dropna(subset=["filing_date"])
    tx["value"] = tx["shares"] * tx["price"]
    tx = tx.rename(columns={"ACCESSION_NUMBER": "accession", "NONDERIV_TRANS_SK": "sk", "ISSUERCIK": "issuercik",
                            "ISSUERTRADINGSYMBOL": "symbol"})
    tx["symbol"] = tx["symbol"].fillna("").str.strip().str.upper().str.replace(".", "-", regex=False)
    tx = tx[tx["symbol"] != ""][TX_COLS].reset_index(drop=True)
    owners = (own[own["ACCESSION_NUMBER"].isin(set(tx["accession"]))].rename(columns={"ACCESSION_NUMBER": "accession", "RPTOWNERCIK": "ownercik"})
              [["accession", "ownercik"]].drop_duplicates().reset_index(drop=True))
    return tx, owners


def download_quarters(quarters, cache_dir="data_h3", session=None, sleep=1.0):
    """Download missing quarters (page once, then one zip each, politely spaced), cache compact extracts, return the union."""
    cache = Path(cache_dir); cache.mkdir(parents=True, exist_ok=True)
    todo = [q for q in quarters if not ((cache / f"tx_{q}.csv.gz").exists() and (cache / f"own_{q}.csv.gz").exists())]
    if todo:
        s = session or requests.Session()
        s.headers.update({"User-Agent": sec_inspect.user_agent(), "Accept-Encoding": "gzip, deflate"})
        page = s.get(sec_inspect.PAGE, timeout=60)
        if page.status_code != 200:
            raise DataError(f"SEC data-sets page HTTP {page.status_code}")
        for q in todo:
            url = sec_inspect.find_zip_url(page.text, q)
            if not url:
                raise DataError(f"no download link for {q}")
            r = s.get(url, timeout=300)
            if r.status_code != 200 or r.content[:2] != b"PK":
                raise DataError(f"download failed for {q}: HTTP {r.status_code}")
            tx, owners = extract_purchases(r.content)
            tx.to_csv(cache / f"tx_{q}.csv.gz", index=False)
            owners.to_csv(cache / f"own_{q}.csv.gz", index=False)
            print(f"{q}: {len(tx):,} purchase rows, {len(owners):,} owner rows")
            time.sleep(sleep)
    txs = [pd.read_csv(cache / f"tx_{q}.csv.gz", dtype={"accession": str, "sk": str, "issuercik": str, "symbol": str},
                       parse_dates=["filing_date", "trans_date"]) for q in quarters]
    owns = [pd.read_csv(cache / f"own_{q}.csv.gz", dtype=str) for q in quarters]
    return (pd.concat(txs, ignore_index=True).drop_duplicates(["accession", "sk"]),
            pd.concat(owns, ignore_index=True).drop_duplicates())


import json
import re

_VALID_SYMBOL = re.compile(r"^[A-Z]{1,5}(-[A-Z]{1,2})?$")
_OTC_SUFFIX = ("-OB", "-PK")


def clean_for_yahoo(symbols):
    """Split into (queryable, rejected). Junk like UNKNOWN, N/A, 'VIA, VIAB' and OTC -OB/-PK suffixes are never sent to Yahoo."""
    ok, bad = [], []
    for s in sorted(set(symbols)):
        (ok if _VALID_SYMBOL.match(s) and not s.endswith(_OTC_SUFFIX) and s not in {"UNKNOWN", "NONE", "NA"} else bad).append(s)
    return ok, bad


def _yahoo_batch(batch, start, end):
    """One Yahoo request for a batch. Returns (frames_by_symbol or None, errors_by_symbol)."""
    import yfinance as yf
    try:
        from yfinance import shared as yf_shared      # not exposed as yf.shared in current versions
        yf_shared._ERRORS.clear()
    except Exception:
        yf_shared = None
    raw = yf.download(batch, start=start, end=end, auto_adjust=True, progress=False, group_by="ticker", threads=False)
    errors = dict(getattr(yf_shared, "_ERRORS", {}) or {})
    out = {}
    for s in batch:
        try:
            df = raw[s].dropna(how="all")
            df.columns = [str(c).lower() for c in df.columns]
            out[s] = df
        except Exception:
            out[s] = None
    return out, errors


def _is_transient(msg: str) -> bool:
    m = str(msg).lower()
    return "ratelimit" in m or "too many requests" in m or "rate limit" in m or "429" in m


def fetch_prices(symbols, start, end, cache_dir="data_h3", chunk=25, pause=2.5, budget_s=5400, backoff=(30, 90, 240),
                 batch_fn=None, sleep=time.sleep, clock=time.monotonic):
    """Resumable Yahoo daily bars with volume (split/dividend adjusted).

    Per-symbol results are cached on disk. 'No data' and validation failures are recorded as permanent; rate limits are transient:
    back off, retry the batch, and if still limited stop and report what is pending. Returns (frames, failures, pending)."""
    batch_fn = batch_fn or _yahoo_batch
    prices = Path(cache_dir) / "prices"; prices.mkdir(parents=True, exist_ok=True)
    failed_path = prices / "_failed.json"
    failures = json.loads(failed_path.read_text()) if failed_path.exists() else {}
    symbols = sorted(set(symbols))
    frames = {}
    for sym in symbols:
        f = prices / f"{sym}.csv.gz"
        if f.exists():
            frames[sym] = pd.read_csv(f, index_col=0, parse_dates=True)
    todo = [s for s in symbols if s not in frames and s not in failures]
    t0, blocked = clock(), False
    for i in range(0, len(todo), chunk):
        if clock() - t0 > budget_s:
            break
        batch = todo[i:i + chunk]
        for attempt in range(len(backoff) + 1):
            got, errors = batch_fn(batch, start, end)
            limited = [s for s in batch if _is_transient(errors.get(s, ""))]
            if not limited:
                break
            if attempt == len(backoff):
                blocked = True
                break
            sleep(backoff[attempt])
        if blocked:
            break
        for s in batch:
            df = got.get(s)
            if df is None or df.empty:
                failures[s] = str(errors.get(s, "no data"))[:80]
                continue
            try:
                frames[s] = validate_bars(df, s, max_gap=10, keep_volume=True)
                frames[s].to_csv(prices / f"{s}.csv.gz")
            except Exception as exc:
                failures[s] = str(exc)[:80]
        failed_path.write_text(json.dumps(failures))
        print(f"prices: {len(frames)} cached/loaded, {len(failures)} permanent failures, {max(0, len(todo) - i - chunk)} not yet tried", flush=True)
        sleep(pause)
    pending = [s for s in symbols if s not in frames and s not in failures]
    return frames, failures, pending
