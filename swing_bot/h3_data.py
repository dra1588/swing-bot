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


def fetch_prices(symbols, start, end, chunk=40, pause=1.0):
    """Yahoo daily bars with volume, split/dividend adjusted. Symbols that fail validation are returned in `failures`."""
    import yfinance as yf
    frames, failures = {}, {}
    symbols = sorted(set(symbols))
    for i in range(0, len(symbols), chunk):
        batch = symbols[i:i + chunk]
        try:
            raw = yf.download(batch, start=start, end=end, auto_adjust=True, progress=False, group_by="ticker", threads=True)
        except Exception as exc:                                  # a whole batch failing is recorded, not hidden
            failures.update({s: f"batch error: {str(exc)[:60]}" for s in batch})
            continue
        for s in batch:
            try:
                df = raw[s].dropna(how="all")
                df.columns = [str(c).lower() for c in df.columns]
                frames[s] = validate_bars(df, s, max_gap=10, keep_volume=True)
            except Exception as exc:
                failures[s] = str(exc)[:80]
        time.sleep(pause)
    return frames, failures
