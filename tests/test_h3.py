"""H3 tests, written BEFORE the loader and engine (docs/PREREGISTRATION_H3.md v1.1/v1.2)."""
import io
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from swing_bot import data, h3, h3_data


# ---- helpers -----------------------------------------------------------------------------------
def make_zip(submissions, owners, trans):
    def tsv(rows, cols):
        return "\t".join(cols) + "\n" + "\n".join("\t".join(str(r.get(c, "")) for c in cols) for r in rows) + "\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("SUBMISSION.tsv", tsv(submissions, ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERTRADINGSYMBOL"]))
        z.writestr("REPORTINGOWNER.tsv", tsv(owners, ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP"]))
        z.writestr("NONDERIV_TRANS.tsv", tsv(trans, ["ACCESSION_NUMBER", "NONDERIV_TRANS_SK", "TRANS_DATE", "TRANS_CODE", "TRANS_SHARES",
                                                      "TRANS_PRICEPERSHARE", "TRANS_ACQUIRED_DISP_CD", "EQUITY_SWAP_INVOLVED"]))
    return buf.getvalue()


def sub(acc, date="05-MAR-2010", doc="4", cik="111", sym="AAA"):
    return {"ACCESSION_NUMBER": acc, "FILING_DATE": date, "DOCUMENT_TYPE": doc, "ISSUERCIK": cik, "ISSUERTRADINGSYMBOL": sym}


def own(acc, cik, rel="Officer"):
    return {"ACCESSION_NUMBER": acc, "RPTOWNERCIK": cik, "RPTOWNER_RELATIONSHIP": rel}


def trn(acc, sk, shares=1000, price=20.0, code="P", ad="A", swap="0"):
    return {"ACCESSION_NUMBER": acc, "NONDERIV_TRANS_SK": sk, "TRANS_DATE": "03-MAR-2010", "TRANS_CODE": code,
            "TRANS_SHARES": shares, "TRANS_PRICEPERSHARE": price, "TRANS_ACQUIRED_DISP_CD": ad, "EQUITY_SWAP_INVOLVED": swap}


def tx_row(acc, sk, date, cik="111", sym="AAA", value=50000.0):
    return {"accession": acc, "sk": sk, "filing_date": pd.Timestamp(date), "issuercik": cik, "symbol": sym,
            "trans_date": pd.Timestamp(date), "shares": 1.0, "price": value, "value": value}


# ---- extraction (preregistration v1.1 / v1.2) ---------------------------------------------------
def test_extract_keeps_only_original_form4_code_P_acquired_officer_or_director_with_price():
    blob = make_zip(
        [sub("A1"), sub("A2", doc="4/A"), sub("A3"), sub("A4"), sub("A5"), sub("A6"), sub("A7")],
        [own("A1", "9", "Officer"), own("A2", "9"), own("A3", "9", "TenPercentOwner"), own("A4", "9", "Director,TenPercentOwner"),
         own("A5", "9"), own("A6", "9"), own("A7", "9")],
        [trn("A1", 1), trn("A2", 2), trn("A3", 3), trn("A4", 4, shares=500, price=10),
         trn("A5", 5, code="S"), trn("A6", 6, ad="D"), trn("A7", 7, swap="1")])
    tx, owners = h3_data.extract_purchases(blob)
    assert sorted(tx["accession"]) == ["A1", "A4"]                      # 4/A, 10%-only, sales, disposals, swaps dropped
    assert tx.loc[tx.accession == "A4", "value"].iloc[0] == pytest.approx(5000.0)   # shares x price
    assert tx.loc[tx.accession == "A1", "filing_date"].iloc[0] == pd.Timestamp("2010-03-05")
    assert set(owners["accession"]) == {"A1", "A4"}


def test_extract_drops_rows_with_missing_price_or_shares_and_keeps_joint_filing_officer_only():
    blob = make_zip([sub("B1"), sub("B2")],
                    [own("B1", "1", "Officer"), own("B1", "2", "TenPercentOwner"), own("B2", "3")],
                    [trn("B1", 1), trn("B2", 2, price=""), trn("B2", 3, shares="")])
    tx, owners = h3_data.extract_purchases(blob)
    assert list(tx["accession"]) == ["B1"]
    assert list(owners["ownercik"]) == ["1"]                            # the pure 10% owner is not an insider


# ---- clusters ---------------------------------------------------------------------------------
P = h3.P3()


def owners_for(*pairs):
    return pd.DataFrame([{"accession": a, "ownercik": c} for a, c in pairs])


def test_signal_fires_on_the_filing_date_that_completes_three_distinct_insiders_and_100k():
    tx = pd.DataFrame([tx_row("a1", 1, "2010-03-01"), tx_row("a2", 1, "2010-03-05"), tx_row("a3", 1, "2010-03-12")])
    own_ = owners_for(("a1", "x"), ("a2", "y"), ("a3", "z"))
    sig = h3.find_signals(tx, own_, P, "2010-01-01", "2010-12-31")
    assert len(sig) == 1 and sig.iloc[0]["filing_date"] == pd.Timestamp("2010-03-12")
    assert sig.iloc[0]["n_insiders"] == 3 and sig.iloc[0]["value"] == pytest.approx(150000.0)


def test_two_insiders_or_too_little_money_or_outside_30_days_do_not_signal():
    own3 = owners_for(("a1", "x"), ("a2", "y"), ("a3", "z"))
    two = pd.DataFrame([tx_row("a1", 1, "2010-03-01"), tx_row("a2", 1, "2010-03-05")])
    assert h3.find_signals(two, own3, P, "2010-01-01", "2010-12-31").empty
    small = pd.DataFrame([tx_row(a, 1, d, value=10000.0) for a, d in (("a1", "2010-03-01"), ("a2", "2010-03-05"), ("a3", "2010-03-12"))])
    assert h3.find_signals(small, own3, P, "2010-01-01", "2010-12-31").empty
    spread = pd.DataFrame([tx_row("a1", 1, "2010-01-01"), tx_row("a2", 1, "2010-02-15"), tx_row("a3", 1, "2010-03-25")])
    assert h3.find_signals(spread, own3, P, "2010-01-01", "2010-12-31").empty


def test_same_insider_counted_once_and_joint_filing_value_not_double_counted():
    tx = pd.DataFrame([tx_row("a1", 1, "2010-03-01"), tx_row("a2", 1, "2010-03-05"), tx_row("a3", 1, "2010-03-12")])
    same = owners_for(("a1", "x"), ("a2", "x"), ("a3", "y"))
    assert h3.find_signals(tx, same, P, "2010-01-01", "2010-12-31").empty            # only two distinct people
    dup = pd.concat([tx, tx.iloc[[0]]])                                                # same (accession, sk) repeated per owner
    own3 = owners_for(("a1", "x"), ("a2", "y"), ("a3", "z"))
    sig = h3.find_signals(dup, own3, P, "2010-01-01", "2010-12-31")
    assert sig.iloc[0]["value"] == pytest.approx(150000.0)


def test_one_signal_per_episode_and_lookback_purchases_count_but_pre_start_signals_do_not():
    tx = pd.DataFrame([tx_row("a1", 1, "2010-03-01"), tx_row("a2", 1, "2010-03-05"), tx_row("a3", 1, "2010-03-12"),
                       tx_row("a4", 1, "2010-03-15")])
    own_ = owners_for(("a1", "x"), ("a2", "y"), ("a3", "z"), ("a4", "w"))
    assert len(h3.find_signals(tx, own_, P, "2010-01-01", "2010-12-31")) == 1          # a4 is the same episode
    # purchases filed before the window start still count toward the cluster, but no signal is created before the start
    early = h3.find_signals(tx, own_, P, "2010-03-10", "2010-12-31")
    assert len(early) == 1 and early.iloc[0]["filing_date"] == pd.Timestamp("2010-03-12")
    before = h3.find_signals(tx, own_, P, "2010-04-01", "2010-12-31")
    assert before.empty


def test_signals_are_blind_to_filings_after_the_window_end():
    tx = pd.DataFrame([tx_row("a1", 1, "2010-03-01"), tx_row("a2", 1, "2010-03-05"), tx_row("a3", 1, "2010-03-12")])
    own_ = owners_for(("a1", "x"), ("a2", "y"), ("a3", "z"))
    assert h3.find_signals(tx, own_, P, "2010-01-01", "2010-03-10").empty            # third filing is after the end


# ---- engine ------------------------------------------------------------------------------------
CAL = pd.bdate_range("2007-01-01", periods=260)


def frame(open_=10.0, close=10.0, vol=1e7, cal=CAL):
    n = len(cal)
    o = np.broadcast_to(np.asarray(open_, dtype=float), (n,)).copy()
    c = np.broadcast_to(np.asarray(close, dtype=float), (n,)).copy()
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.01, "low": np.minimum(o, c) - 0.01, "close": c,
                         "volume": np.full(n, float(vol))}, index=cal)


def sigs(rows):
    return pd.DataFrame([{"issuercik": s, "symbol": s, "filing_date": CAL[i], "value": v, "n_insiders": 3} for s, i, v in rows])


def test_entry_at_next_open_exit_at_open_of_day_61_and_costs_applied_each_side():
    opens = np.full(len(CAL), 10.0); opens[86] = 12.0
    frames = {"IWM": frame(100.0, 100.0), "AAA": frame(opens, 10.0)}
    r = h3.run(frames, sigs([("AAA", 25, 200000.0)]), (CAL[0], CAL[-1]), P)
    assert len(r.trades) == 1
    t = r.trades[0]
    assert t["entry_date"] == CAL[26] and t["exit_date"] == CAL[86]                  # next open; 60 trading days later
    assert t["entry"] == pytest.approx(10.0 * 1.003) and t["exit"] == pytest.approx(12.0 * 0.997)
    assert t["ret"] == pytest.approx(12.0 * 0.997 / (10.0 * 1.003) - 1)


def test_signal_on_the_decision_day_close_cannot_fill_at_that_days_open():
    opens = np.full(len(CAL), 10.0); opens[25] = 5.0; opens[26] = 10.0              # a cheap open on the signal day itself
    r = h3.run({"IWM": frame(100.0, 100.0), "AAA": frame(opens, 10.0)}, sigs([("AAA", 25, 2e5)]), (CAL[0], CAL[-1]), P)
    assert r.trades[0]["entry"] == pytest.approx(10.0 * 1.003)


def test_max_ten_positions_highest_cluster_value_first_and_one_position_per_symbol():
    names = [f"S{i:02d}" for i in range(12)]
    frames = {"IWM": frame(100.0, 100.0), **{n: frame() for n in names}}
    r = h3.run(frames, sigs([(n, 25, 1e6 - i * 1000) for i, n in enumerate(names)] + [("S00", 27, 9e9)]), (CAL[0], CAL[-1]), P)
    held = sorted(t["symbol"] for t in r.trades)
    assert held == names[:10] and r.counters["max_positions"] == 2 and r.counters["already_held"] == 1


def test_trades_whose_exit_would_fall_after_the_last_date_are_dropped_not_marked():
    r = h3.run({"IWM": frame(100.0, 100.0), "AAA": frame()}, sigs([("AAA", 250, 2e5)]), (CAL[0], CAL[-1]), P)
    assert r.trades == [] and r.counters["incomplete"] == 1


def test_price_and_liquidity_filters_and_missing_data():
    frames = {"IWM": frame(100.0, 100.0), "CHEAP": frame(3.0, 3.0), "THIN": frame(10.0, 10.0, vol=1000), "OK": frame()}
    r = h3.run(frames, sigs([("CHEAP", 25, 2e5), ("THIN", 25, 2e5), ("OK", 25, 2e5), ("GONE", 25, 2e5)]), (CAL[0], CAL[-1]), P)
    assert [t["symbol"] for t in r.trades] == ["OK"]
    assert r.counters["price_filter"] == 1 and r.counters["liquidity_filter"] == 1 and r.counters["no_price_data"] == 1


def test_delisted_stock_exits_at_its_last_close_and_is_flagged_not_dropped():
    cal_short = CAL[:40]                                                              # data stops long before day 61
    f = frame(10.0, 10.0).copy()
    short = f.loc[cal_short]
    short.loc[short.index[-1], ["open", "close"]] = 2.0                              # last bar: collapsed price
    r = h3.run({"IWM": frame(100.0, 100.0), "AAA": short}, sigs([("AAA", 25, 2e5)]), (CAL[0], CAL[-1]), P)
    t = r.trades[0]
    assert t["proxy"] is True and t["exit"] == pytest.approx(2.0 * 0.997) and t["ret"] < -0.7


def test_equity_marks_and_costs_reduce_with_higher_cost():
    opens = np.full(len(CAL), 10.0); opens[86:] = 12.0
    frames = {"IWM": frame(100.0, 100.0), "AAA": frame(opens, opens)}
    lo = h3.run(frames, sigs([("AAA", 25, 2e5)]), (CAL[0], CAL[-1]), h3.P3(cost_bps=0))
    hi = h3.run(frames, sigs([("AAA", 25, 2e5)]), (CAL[0], CAL[-1]), h3.P3(cost_bps=100))
    assert hi.equity.iloc[-1] < lo.equity.iloc[-1] and lo.equity.iloc[0] == pytest.approx(1000.0)


# ---- windows: dev is blind to everything after 2016 -----------------------------------------------
def synth_world(end="2019-12-31"):
    cal = pd.bdate_range("2006-10-02", end)
    rng = np.random.default_rng(7)
    frames = {"IWM": frame(np.cumprod(1 + rng.normal(0.0003, 0.01, len(cal))) * 100, None, cal=cal) if False else None}
    base = np.cumprod(1 + rng.normal(0.0003, 0.01, len(cal))) * 100
    frames = {"IWM": frame(base, base, cal=cal)}
    rows, own_ = [], []
    for k, sym in enumerate(["AAA", "BBB", "CCC", "DDD"]):
        path = np.cumprod(1 + rng.normal(0.0005, 0.02, len(cal))) * 20
        frames[sym] = frame(path, path, cal=cal)
        for yr in (2008, 2011, 2014, 2018):
            for j, off in enumerate((0, 3, 9)):
                d = pd.Timestamp(f"{yr}-0{k + 2}-10") + pd.Timedelta(days=off)
                acc = f"{sym}{yr}{j}"
                rows.append(tx_row(acc, 1, d, cik=str(k), sym=sym, value=60000.0))
                own_.append((acc, f"{sym}{j}"))
    return pd.DataFrame(rows), owners_for(*own_), frames


def test_dev_evaluation_is_blind_to_every_date_after_2016():
    tx, owners, frames = synth_world()
    clean = h3.evaluate(tx, owners, frames, h3.DEV)
    pf = {s: f.copy() for s, f in frames.items()}
    for f in pf.values():
        f.loc[f.index > pd.Timestamp(h3.DEV[1]), ["open", "high", "low", "close"]] *= 41
    ptx = tx.copy(); ptx.loc[ptx.filing_date > pd.Timestamp(h3.DEV[1]), "value"] *= 100
    again = h3.evaluate(ptx, owners, pf, h3.DEV)
    assert json.dumps(clean, default=str, sort_keys=True) == json.dumps(again, default=str, sort_keys=True)


def test_dev_mode_refuses_the_holdout_window():
    tx, owners, frames = synth_world()
    with pytest.raises(h3.WindowViolation):
        h3.evaluate(tx, owners, frames, h3.HOLDOUT, oos=False)


def test_no_lookahead_future_prices_cannot_change_past_trades():
    tx, owners, frames = synth_world()
    sg = h3.find_signals(tx, owners, P, "2007-01-01", "2016-12-31")
    base = h3.run({s: f.loc[:"2016-12-31"] for s, f in frames.items()}, sg, ("2007-01-01", "2016-12-31"), P)
    pf = {s: f.loc[:"2016-12-31"].copy() for s, f in frames.items()}
    cut = pd.Timestamp("2012-06-01")
    for f in pf.values():
        f.loc[f.index > cut, ["open", "high", "low", "close"]] *= 50
    pois = h3.run(pf, sg, ("2007-01-01", "2016-12-31"), P)
    early = lambda r: [(t["symbol"], t["entry_date"], round(t["entry"], 8)) for t in r.trades if t["entry_date"] <= cut]
    assert len(early(base)) >= 2 and early(base) == early(pois)


# ---- gates -------------------------------------------------------------------------------------
def test_gate5_has_exactly_the_preregistered_variants():
    tx, owners, frames = synth_world()
    out = h3.evaluate(tx, owners, frames, h3.DEV)
    assert set(out["gate5_detail"]) == {"cluster_min=2", "cluster_min=4", "hold_days=40", "hold_days=80", "cost_bps=60"}
    assert set(out["gates"]) == {"g1_trades_150", "g2_sharpe_ge_iwm", "g3_excess_after_haircut", "g4_bootstrap_90pct",
                                 "g5_robustness", "g6_concentration"}
    assert out["gates"]["g1_trades_150"]["pass"] is False                              # a tiny sample must not pass gate 1


def test_concentration_helpers():
    trades = [{"pnl": 10.0, "exit_date": pd.Timestamp("2010-06-01")}] * 9 + [{"pnl": 100.0, "exit_date": pd.Timestamp("2011-06-01")}]
    c = h3.concentration(trades)
    assert c["top_trade_share"] == pytest.approx(100 / 190) and c["top_year_share"] == pytest.approx(100 / 190)
    assert np.isinf(h3.concentration([{"pnl": -5.0, "exit_date": pd.Timestamp("2010-01-01")}])["top_trade_share"])


def test_excess_gate_subtracts_the_survivorship_haircut():
    ex = np.full(200, 0.015)                                                           # +1.5% mean excess, no noise
    assert h3.excess_gate(ex, h3.P3(haircut=0.02))["pass"] is False                   # 1.5% < 2.0% haircut
    assert h3.excess_gate(ex + 0.01, h3.P3(haircut=0.02))["pass"] is True


# ---- data validation (volume kept, wider gap tolerance for small caps) -------------------------------
def test_validate_bars_keeps_volume_and_honours_a_wider_gap_limit():
    idx = pd.bdate_range("2010-01-04", periods=60)
    df = frame(10.0, 10.0, cal=idx)
    out = data.validate_bars(df, "X", keep_volume=True)
    assert "volume" in out.columns and "volume" not in data.validate_bars(df, "X").columns
    gapped = pd.concat([df.iloc[:20], df.iloc[28:]])                                  # an 8-business-day gap
    with pytest.raises(data.DataError):
        data.validate_bars(gapped, "X")
    data.validate_bars(gapped, "X", max_gap=10)


# ---- holdout is single use ------------------------------------------------------------------------
def test_holdout_is_single_use_and_needs_approval(tmp_path, monkeypatch):
    from swing_bot import h3_report
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        h3_report.main(["--holdout"])
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "h3_holdout_result.json").write_text("{}")
    with pytest.raises(h3_report.HoldoutAlreadyRun):
        h3_report.main(["--holdout", "--i-approve-single-holdout-run"])


# ---- resumable price loader ---------------------------------------------------------------------------
def test_clean_for_yahoo_rejects_junk_and_otc_symbols():
    ok, bad = h3_data.clean_for_yahoo(["AAPL", "BRK-B", "UNKNOWN", "N/A", "VIA, VIAB", "TBNC-OB", "VLCY-PK", "[RODM]", "Z AND ZG", "TRY/TRYB", "T"])
    assert ok == ["AAPL", "BRK-B", "T"] and "UNKNOWN" in bad and "TBNC-OB" in bad and "N/A" in bad


def _bars(n=60):
    idx = pd.bdate_range("2010-01-04", periods=n)
    return frame(10.0, 10.0, cal=idx)


def test_fetch_prices_caches_records_permanent_failures_and_resumes(tmp_path):
    calls = []

    def fake(batch, start, end):
        calls.append(list(batch))
        return {s: (None if s == "GONE" else _bars()) for s in batch}, {"GONE": "possibly delisted; no data found"}

    sleeps = []
    frames, failures, pending = h3_data.fetch_prices(["AAA", "BBB", "GONE"], "2010-01-01", "2010-06-01", cache_dir=tmp_path,
                                                     chunk=2, batch_fn=fake, sleep=sleeps.append)
    assert set(frames) == {"AAA", "BBB"} and "GONE" in failures and pending == [] and len(calls) == 2
    calls.clear()
    frames2, failures2, pending2 = h3_data.fetch_prices(["AAA", "BBB", "GONE"], "2010-01-01", "2010-06-01", cache_dir=tmp_path,
                                                        chunk=2, batch_fn=fake, sleep=sleeps.append)
    assert calls == [] and set(frames2) == {"AAA", "BBB"} and "GONE" in failures2     # nothing refetched, nothing retried


def test_rate_limit_backs_off_then_stops_and_reports_pending_without_recording_failures(tmp_path):
    def limited(batch, start, end):
        return {s: None for s in batch}, {s: "YFRateLimitError('Too Many Requests. Rate limited.')" for s in batch}

    sleeps = []
    frames, failures, pending = h3_data.fetch_prices(["AAA", "BBB", "CCC"], "2010-01-01", "2010-06-01", cache_dir=tmp_path, chunk=2,
                                                     batch_fn=limited, sleep=sleeps.append, backoff=(5, 10))
    assert frames == {} and failures == {} and pending == ["AAA", "BBB", "CCC"]       # rate limits are NOT permanent failures
    assert sleeps == [5, 10]                                                           # backed off, retried, then stopped hammering


def test_rate_limit_then_recovery_continues(tmp_path):
    state = {"n": 0}

    def flaky(batch, start, end):
        state["n"] += 1
        if state["n"] == 1:
            return {s: None for s in batch}, {s: "Too Many Requests" for s in batch}
        return {s: _bars() for s in batch}, {}

    frames, failures, pending = h3_data.fetch_prices(["AAA", "BBB"], "2010-01-01", "2010-06-01", cache_dir=tmp_path, chunk=2,
                                                     batch_fn=flaky, sleep=lambda s: None, backoff=(1, 2))
    assert set(frames) == {"AAA", "BBB"} and pending == []


def test_time_budget_stops_the_run_and_leaves_the_rest_pending(tmp_path):
    ticks = iter(range(0, 10_000, 100))

    def ok(batch, start, end):
        return {s: _bars() for s in batch}, {}

    frames, failures, pending = h3_data.fetch_prices([f"S{i}" for i in "ABCDEF"], "2010-01-01", "2010-06-01", cache_dir=tmp_path,
                                                     chunk=2, batch_fn=ok, sleep=lambda s: None, budget_s=150, clock=lambda: next(ticks))
    assert 0 < len(frames) < 6 and len(pending) == 6 - len(frames)


def test_data_coverage_precondition_marks_a_survivor_only_run_uninformative():
    tx, owners, frames = synth_world()
    full = h3.evaluate(tx, owners, frames, h3.DEV)
    assert full["coverage"]["informative"] is True and full["coverage"]["share_of_signals_with_price_data"] == pytest.approx(1.0)
    partial = {s: f for s, f in frames.items() if s in ("IWM", "AAA")}                 # 3 of 4 signal symbols have no data
    thin = h3.evaluate(tx, owners, partial, h3.DEV)
    assert thin["coverage"]["share_of_signals_with_price_data"] < 0.75 and thin["coverage"]["informative"] is False
    assert thin["ALL_GATES_PASS"] is False                                               # an uninformative run can never pass
