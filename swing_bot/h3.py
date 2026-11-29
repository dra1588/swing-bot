"""H3: copy well-informed buyers (insider cluster purchases). Rules and gates: docs/PREREGISTRATION_H3.md (v1.0-v1.2).

Signals use FILING_DATE only (no time of day, so every filing counts as after the close); orders fill at the next trading day's open.
Windows are enforced here, not left to callers.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from . import h2

DEV = ("2007-01-01", "2016-12-31")
HOLDOUT = ("2017-01-01", "2026-11-20")


class WindowViolation(RuntimeError):
    pass


@dataclass(frozen=True)
class P3:
    cluster_min: int = 3
    value_min: float = 100_000.0
    lookback_days: int = 30
    hold_days: int = 60
    cost_bps: float = 30.0
    max_pos: int = 10
    weight: float = 0.10
    min_price: float = 5.0
    min_dollar_vol: float = 2_000_000.0
    vol_window: int = 20
    start_capital: float = 1000.0
    haircut: float = 0.02          # per-trade survivorship haircut, chosen in advance (arbitrary, stated)
    boot_gate: float = 0.90        # charter: 1 - 0.30 / k with k = 3 hypotheses
    min_coverage: float = 0.75     # v1.3: share of eligible signals that must have price data, else the run is uninformative


@dataclass
class Result:
    equity: pd.Series
    trades: list = field(default_factory=list)
    counters: Counter = field(default_factory=Counter)


def find_signals(tx, owners, p, start, end) -> pd.DataFrame:
    """One row per episode: the filing date on which >= cluster_min distinct officers/directors and >= value_min are reached."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    tx = tx[tx["filing_date"] <= end]                                   # blind to the future
    by_acc = owners.groupby("accession")["ownercik"].apply(set).to_dict()
    rows = []
    for issuer, g in tx.groupby("issuercik"):
        g = g.drop_duplicates(["accession", "sk"]).sort_values("filing_date")
        last = None
        for d in pd.to_datetime(g["filing_date"].unique()):
            if d < start:
                continue                                                 # earlier filings still count inside the look-back
            w = g[(g["filing_date"] > d - pd.Timedelta(days=p.lookback_days)) & (g["filing_date"] <= d)]
            insiders = set()
            for acc in w["accession"].unique():
                insiders |= by_acc.get(acc, set())
            value = float(w["value"].sum())
            if len(insiders) >= p.cluster_min and value >= p.value_min and (last is None or (d - last).days >= p.lookback_days):
                rows.append({"issuercik": issuer, "symbol": w["symbol"].iloc[-1], "filing_date": d, "value": value,
                             "n_insiders": len(insiders)})
                last = d
    cols = ["issuercik", "symbol", "filing_date", "value", "n_insiders"]
    return pd.DataFrame(rows, columns=cols)


def _last_close(f, d):
    prev = f.loc[:d]
    return float(prev["close"].iloc[-1]) if len(prev) else None


def _open_or_proxy(f, d):
    """Open on day d; if the stock has no bar that day, its last close (a delisting or halt proxy), flagged."""
    if d in f.index:
        return float(f["open"].at[d]), False
    prev = f.loc[:d]
    return (float(prev["close"].iloc[-1]), True) if len(prev) else (None, True)


def run(frames, signals, window, p) -> Result:
    start, end = pd.Timestamp(window[0]), pd.Timestamp(window[1])
    iwm = frames["IWM"]
    cal = iwm.index[(iwm.index >= start) & (iwm.index <= end)]
    n, last_i = len(cal), len(cal) - 1
    cnt = Counter()
    by_entry = defaultdict(list)
    for sg in signals.itertuples():
        cnt["signals"] += 1
        i = int(cal.searchsorted(sg.filing_date))                        # first trading day on/after the filing date
        e = i + 1                                                        # fill at the NEXT open
        if i >= n or e + p.hold_days > last_i:
            cnt["incomplete"] += 1                                       # decided from the calendar only, never from prices
            continue
        f = frames.get(sg.symbol)
        if f is None:
            cnt["no_price_data"] += 1
            continue
        hist = f.loc[:cal[i]]
        if hist.empty or (cal[i] - hist.index[-1]).days > 5:
            cnt["no_price_data"] += 1
            continue
        if float(hist["close"].iloc[-1]) < p.min_price:
            cnt["price_filter"] += 1
            continue
        if len(hist) < p.vol_window or float((hist["close"] * hist["volume"]).iloc[-p.vol_window:].mean()) < p.min_dollar_vol:
            cnt["liquidity_filter"] += 1
            continue
        by_entry[e].append((-float(sg.value), sg.symbol, sg))
    cash, positions, equity, trades = p.start_capital, {}, {}, []
    c = p.cost_bps / 1e4
    for k, d in enumerate(cal):
        for sym, pos in list(positions.items()):                         # exits at today's open
            if pos["exit_idx"] != k:
                continue
            px, proxy = _open_or_proxy(frames[sym], d)
            fill = px * (1 - c)
            cash += pos["qty"] * fill
            i0, i1 = float(iwm["open"].at[pos["entry_date"]]), float(iwm["open"].at[d])
            ret = fill / pos["entry"] - 1
            trades.append({"symbol": sym, "entry_date": pos["entry_date"], "exit_date": d, "entry": pos["entry"], "exit": fill,
                           "qty": pos["qty"], "ret": ret, "pnl": pos["qty"] * (fill - pos["entry"]), "iwm_ret": i1 / i0 - 1,
                           "excess": ret - (i1 / i0 - 1), "proxy": proxy, "cluster_value": pos["value"], "n_insiders": pos["n"]})
            del positions[sym]
        if k in by_entry:                                                # entries at today's open
            eq_prev = equity[cal[k - 1]] if k > 0 else p.start_capital
            for _, sym, sg in sorted(by_entry[k], key=lambda t: (t[0], t[1])):
                if sym in positions:
                    cnt["already_held"] += 1
                    continue
                if len(positions) >= p.max_pos:
                    cnt["max_positions"] += 1
                    continue
                f = frames[sym]
                if d not in f.index:
                    cnt["no_open_on_entry"] += 1
                    continue
                amount = p.weight * eq_prev
                if amount > cash + 1e-9:
                    cnt["no_cash"] += 1
                    continue
                fill = float(f["open"].at[d]) * (1 + c)
                positions[sym] = {"qty": amount / fill, "entry": fill, "entry_date": d, "exit_idx": k + p.hold_days,
                                  "value": float(sg.value), "n": int(sg.n_insiders)}
                cash -= amount
        equity[d] = cash + sum(pos["qty"] * (_last_close(frames[s], d) or pos["entry"]) for s, pos in positions.items())
    cnt["trades"] = len(trades)
    cnt["delisted_proxy_exits"] = sum(1 for t in trades if t["proxy"])
    return Result(pd.Series(equity, dtype=float), trades, cnt)


# ---- metrics and gates ---------------------------------------------------------------------------------
def bootstrap_mean_ci(values, n=10000, seed=12345):
    v = np.asarray(values, dtype=float)
    if len(v) < 2:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    means = np.empty(n)
    for lo in range(0, n, 500):                                          # chunked to keep memory small
        hi = min(lo + 500, n)
        means[lo:hi] = rng.choice(v, size=(hi - lo, len(v)), replace=True).mean(axis=1)
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def excess_gate(excess, p) -> dict:
    """Mean excess over IWM minus the survivorship haircut must be > 0 with a bootstrap lower bound > 0."""
    ex = np.asarray(excess, dtype=float)
    if len(ex) < 2:
        return {"value": (float("nan"),) * 3, "pass": False}
    lo, hi = bootstrap_mean_ci(ex)
    adj = float(ex.mean()) - p.haircut
    return {"value": (adj, lo - p.haircut, hi - p.haircut), "pass": bool(adj > 0 and lo - p.haircut > 0)}


def concentration(trades) -> dict:
    pnl = np.array([t["pnl"] for t in trades], dtype=float)
    total = float(pnl.sum()) if len(pnl) else 0.0
    if total <= 0:
        return {"top_trade_share": float("inf"), "top_year_share": float("inf")}
    years = pd.Series(pnl, index=[pd.Timestamp(t["exit_date"]).year for t in trades]).groupby(level=0).sum()
    return {"top_trade_share": float(pnl.max() / total), "top_year_share": float(years.max() / total)}


def _iwm_equity(iwm, window, p):
    c = iwm["close"].loc[pd.Timestamp(window[0]):pd.Timestamp(window[1])]
    return c / float(c.iloc[0]) * p.start_capital


def _g2(eq, iwm_eq):
    ss, sb = h2.sharpe_monthly(h2.monthly_returns(eq)), h2.sharpe_monthly(h2.monthly_returns(iwm_eq))
    return {"value": (ss, sb), "pass": bool(ss == ss and sb == sb and ss >= sb)}


def _check_window(window, oos):
    if not oos and str(window[1]) > DEV[1]:
        raise WindowViolation(f"development run touches dates after {DEV[1]}: {window[1]}")


def evaluate(tx, owners, frames, window, oos=False, p=P3()) -> dict:
    _check_window(window, oos)
    end = pd.Timestamp(window[1])
    frames = {s: f.loc[:end] for s, f in frames.items()}                 # blind to everything after the window
    tx = tx[tx["filing_date"] <= end]

    def one(pp):
        sg = find_signals(tx, owners, pp, window[0], window[1])
        return sg, run(frames, sg, window, pp)

    sg, res = one(p)
    iwm_eq = _iwm_equity(frames["IWM"], window, p)
    rs, rb = h2.monthly_returns(res.equity), h2.monthly_returns(iwm_eq)
    g2, g3 = _g2(res.equity, iwm_eq), excess_gate([t["excess"] for t in res.trades], p)
    win = h2.bootstrap_sharpe_win_rate(rs, rb) if len(rs) == len(rb) and len(rs) > 6 else 0.0
    conc = concentration(res.trades)
    detail = {}
    for name, pp in (("cluster_min=2", replace(p, cluster_min=2)), ("cluster_min=4", replace(p, cluster_min=4)),
                     ("hold_days=40", replace(p, hold_days=40)), ("hold_days=80", replace(p, hold_days=80)),
                     ("cost_bps=60", replace(p, cost_bps=60.0))):
        _, rr = one(pp)
        a, b = _g2(rr.equity, iwm_eq) if len(rr.equity) else {"pass": False, "value": None}, excess_gate([t["excess"] for t in rr.trades], pp)
        detail[name] = {"pass": bool(a["pass"] and b["pass"]), "trades": len(rr.trades), "g2": a["value"], "g3": b["value"]}
    g = {
        "g1_trades_150": {"value": len(res.trades), "pass": len(res.trades) >= 150},
        "g2_sharpe_ge_iwm": g2,
        "g3_excess_after_haircut": g3,
        "g4_bootstrap_90pct": {"value": win, "pass": win >= p.boot_gate},
        "g5_robustness": {"value": {k: v["pass"] for k, v in detail.items()}, "pass": all(v["pass"] for v in detail.values())},
        "g6_concentration": {"value": conc, "pass": bool(conc["top_trade_share"] <= 0.10 and conc["top_year_share"] <= 0.40)},
    }
    elig = max(1, res.counters["signals"] - res.counters["incomplete"])
    coverage = 1.0 - res.counters["no_price_data"] / elig
    informative = bool(coverage >= p.min_coverage)
    return {"window": window, "signals": int(len(sg)), "counters": dict(res.counters),
            "coverage": {"share_of_signals_with_price_data": coverage, "required": p.min_coverage, "informative": informative},
            "strategy": {"sharpe": h2.sharpe_monthly(rs), "max_dd": h2.max_drawdown(res.equity), "final": float(res.equity.iloc[-1])},
            "iwm": {"sharpe": h2.sharpe_monthly(rb), "max_dd": h2.max_drawdown(iwm_eq), "final": float(iwm_eq.iloc[-1])},
            "mean_excess_per_trade": float(np.mean([t["excess"] for t in res.trades])) if res.trades else float("nan"),
            "gates": g, "gate5_detail": detail, "ALL_GATES_PASS": bool(informative and all(v["pass"] for v in g.values()))}
