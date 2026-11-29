"""H3 gate report. `--dev` is repeatable (filings and prices only up to 2016-12-31). `--holdout` is single-use."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

from . import h3, h3_data

RESULT = Path("results/h3_holdout_result.json")


class HoldoutAlreadyRun(RuntimeError):
    pass


def _git_sha():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def table(res, load) -> str:
    c = res["counters"]
    lines = [f"window {res['window']}  signals {res['signals']}  trades {c.get('trades', 0)}",
             f"price data: {load['symbols_loaded']} loaded, {load['symbols_failed']} failed or missing of {load['symbols_wanted']} wanted",
             f"counters: {c}",
             f"{'':12}{'Sharpe':>8}{'MaxDD':>9}{'Final':>10}",
             f"{'strategy':12}{res['strategy']['sharpe']:8.3f}{res['strategy']['max_dd']:9.1%}{res['strategy']['final']:10.1f}",
             f"{'IWM':12}{res['iwm']['sharpe']:8.3f}{res['iwm']['max_dd']:9.1%}{res['iwm']['final']:10.1f}",
             f"mean 60d excess per trade vs IWM (before haircut): {res['mean_excess_per_trade']:.4f}",
             f"{'gate':28} {'result':6} value"]
    for k, v in res["gates"].items():
        lines.append(f"{k:28} {'PASS' if v['pass'] else 'FAIL':6} {v['value']}")
    cov = res["coverage"]
    lines.append(f"data coverage: {cov['share_of_signals_with_price_data']:.1%} of eligible signals have price data (need {cov['required']:.0%}) -> "
                 + ("informative" if cov["informative"] else "UNINFORMATIVE: do not read the gates; free price data is missing too many signals"))
    lines.append(f"{'ALL GATES':28} {'PASS' if res['ALL_GATES_PASS'] else 'FAIL'}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dev", action="store_true")
    mode.add_argument("--holdout", action="store_true")
    ap.add_argument("--i-approve-single-holdout-run", action="store_true")
    ap.add_argument("--cache", default="data_h3")
    a = ap.parse_args(argv)
    if a.holdout:
        if not a.i_approve_single_holdout_run:
            sys.exit("refusing: the holdout is single-use; pass --i-approve-single-holdout-run after approval")
        if RESULT.exists():
            raise HoldoutAlreadyRun(f"{RESULT} exists: the holdout run has already been used")
    window = h3.HOLDOUT if a.holdout else h3.DEV
    # dev downloads only quarters filed up to 2016q4 and prices only up to its window end: it never sees later data
    last_q = "2026q3" if a.holdout else "2016q4"
    tx, owners = h3_data.download_quarters(h3_data.quarter_range("2006q4", last_q), cache_dir=a.cache)
    p = h3.P3()
    wide = h3.find_signals(tx, owners, h3.P3(cluster_min=2), window[0], window[1])      # superset: covers every variant
    queryable, junk = h3_data.clean_for_yahoo(set(wide["symbol"]))
    wanted = sorted(set(queryable) | {"IWM", "SPY"})
    end_excl = (pd.Timestamp(window[1]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    frames, failures, pending = h3_data.fetch_prices(wanted, "2006-01-01", end_excl, cache_dir=a.cache)
    print(f"symbols: {len(wide['symbol'].unique())} in signals, {len(junk)} rejected as not queryable (e.g. {junk[:8]})")
    if pending:
        sys.exit(f"INCOMPLETE: {len(pending)} of {len(wanted)} symbols are still to fetch (Yahoo rate limit or time budget). "
                 f"Progress is cached; rerun this workflow to continue. No results are reported on partial data.")
    if "IWM" not in frames:
        sys.exit(f"cannot continue: IWM benchmark prices failed ({failures.get('IWM')})")
    load = {"symbols_wanted": len(wanted), "symbols_loaded": len(frames), "symbols_failed": len(failures)}
    res = h3.evaluate(tx, owners, frames, window, oos=a.holdout, p=p)
    out = table(res, load)
    print(out)
    print("sample of price failures:", list(failures.items())[:8])
    if a.holdout:
        RESULT.parent.mkdir(exist_ok=True)
        RESULT.write_text(json.dumps({"commit": _git_sha(), "load": load, "result": res, "table": out}, indent=2, default=str))
    return res


if __name__ == "__main__":
    main()
