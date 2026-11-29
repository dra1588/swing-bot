# Hypothesis 3: copy well-informed buyers (insider cluster purchases) (DRAFT v1, 25 Nov 2026)

Status: draft for approval. No H3 code written, no H3 data fetched. Charter: `docs/RESEARCH_AGENT_CHARTER.md`.

## 0. What "copy brokers doing well" can honestly mean
I cannot see anyone's broker account. What is public and free is what well-informed people file:
- **Corporate insiders (SEC Form 4):** open-market purchases, filed within two business days. Short lag, free.
- Fund managers (13F): filed up to 45 days after quarter-end, so mostly stale. Congress members: up to 45 days late and
  a small, noisy sample. Both are weaker than insiders. Social "top trader" lists are rejected (selection bias).
H3 therefore copies insiders, and only when several buy together.

## 1. Claim (fixed in advance)
After a cluster of insider open-market purchases, holding the stock for 60 trading days **earns more than the small-cap index
(IWM) over the same days, net of costs and a stated survivorship haircut, with a Sharpe ratio no worse than IWM's.**

## 2. Rules (no tuning)
- Source: SEC Insider Transactions Data Sets (Forms 3/4/5, free quarterly files). Field names must be read from the actual files
  first; an inspect-schema step precedes any rule code.
- Event: transaction code P (open-market purchase) by at least **3 distinct insiders** within a trailing 30 calendar days,
  cluster total value at least **$100,000**. Signal date = the filing date on which the third insider's purchase becomes
  public. Filings after the US close count for the next trading day.
- Universe filter (from Yahoo bars): price at least $5, 20-day average dollar volume at least $2 million.
- Entry at the next trading day's open. Hold **60 trading days**, exit at the open of day 61. No stop. One position per stock.
- Max 10 concurrent positions, 10% of equity each. If more signals than slots, higher cluster dollar value first.
- Cost **30 bps per side** (small caps), commission 0. Cash earns 0%.
- Benchmarks: IWM (primary), SPY (context).

## 3. Data problem, stated plainly
Free price data (Yahoo) has few delisted stocks. Insider buying clusters happen often before bankruptcies, so a backtest on today's
surviving tickers overstates results. Therefore: (a) backtest results are an **upper bound**; (b) gate 3 subtracts a **2.0
percentage-point per-trade survivorship haircut**, chosen in advance and arbitrary; (c) only forward paper trading is clean.

## 4. Windows (enforced in code, tests first, as in H2)
Development 2007-01-01..2016-12-31 (repeatable; code refuses later dates). Holdout 2017-01-01..2026-11-20, single use,
result file enforced. The 2017-2026 dates overlap results seen for earlier hypotheses; disclosed, mild.

## 5. Gates (all required on the holdout; no variants if one fails)
1. At least 150 completed trades.
2. Strategy Sharpe >= IWM Sharpe (monthly returns).
3. Mean 60-day excess return over IWM (same dates), **minus the 2.0 pp haircut**, is above zero with a 95% bootstrap lower bound above zero.
4. Block bootstrap of monthly returns: strategy Sharpe beats IWM in at least **90%** of resamples (charter: 1 - 0.30/3).
5. Robustness: cluster size 2 and 4, hold 40 and 80 days, and cost 60 bps each still satisfy gates 2 and 3.
6. No single trade above 10% of total profit and no single year above 40%.

## 6. After a pass
At least 6 months of forward paper trading, then a separate decision about live money with your written approval and the legal and
tax questions answered. Expected outcome stated now: small-cap insider buying has published evidence of an edge that has shrunk and
sits where trading costs are highest, so a clean failure is plausible.

## 7. Build order
1. Inspect-schema workflow on the real SEC files. 2. Window-enforcement and no-look-ahead tests. 3. Engine and gates.
4. Development run, your review. 5. One holdout run. 6. Forward paper book.

---
## v1.1 schema findings and clarifications (29 Nov 2026; written before any H3 data analysis or result)
Source: `sec-schema` run 46251453680 (commit 0ba3db2) reading `2015q1_form345.zip` from the SEC data-sets page. Table rows for 2015q1: SUBMISSION 73,143;
REPORTINGOWNER 77,142; NONDERIV_TRANS 108,960. Fields confirmed: SUBMISSION(ACCESSION_NUMBER, FILING_DATE, DOCUMENT_TYPE, ISSUERCIK, ISSUERNAME,
ISSUERTRADINGSYMBOL), REPORTINGOWNER(ACCESSION_NUMBER, RPTOWNERCIK, RPTOWNER_RELATIONSHIP, RPTOWNER_TITLE),
NONDERIV_TRANS(ACCESSION_NUMBER, TRANS_DATE, TRANS_CODE, TRANS_SHARES, TRANS_PRICEPERSHARE, TRANS_ACQUIRED_DISP_CD, EQUITY_SWAP_INVOLVED). Dates are `DD-MON-YYYY`.
Changes to section 2 (these tighten or clarify; none loosens a rule):
- **Signal timing.** FILING_DATE has no time of day, so every filing is treated as filed after the close: signal date = FILING_DATE, entry at the open of the next trading day.
- **Cluster value** = sum of TRANS_SHARES x TRANS_PRICEPERSHARE over the qualifying code-P rows. Rows with a missing price or share count are excluded, not imputed.
- **Distinct insiders** are counted by RPTOWNERCIK within one issuer (ISSUERCIK) over the trailing 30 calendar days. Joint filings count each owner once.
- **Open-market purchase** = TRANS_CODE 'P' with TRANS_ACQUIRED_DISP_CD 'A' and EQUITY_SWAP_INVOLVED not 1.
- **Known gap, disclosed:** older files carry no 10b5-1 (pre-planned trade) indicator, so pre-planned purchases cannot be excluded before the field was introduced.
- **Still to verify before any run:** the earliest quarter the SEC offers (the development window needs 2006q4 onward for the 30-day look-back) and the definitions in the
  readme and metadata files bundled in each zip. If 2007 coverage is missing, the development window is shortened by an appended note, not silently.

---
## v1.2 data-definition clarifications (29 Nov 2026; written before any H3 data analysis or result)
Source: `sec-schema` docs-mode run 46251917111 (commit 07bc49b): SEC coverage list, bundled readme (sections 1-6) and metadata.
- **Coverage confirmed:** 83 quarterly files, 2006q1 to 2026q3, no missing quarters. The development window (2007-2016, with a 2006q4 look-back) is fully covered.
- **Timing:** a quarterly file contains filings up to 5:30pm ET on that quarter's last business day (SEC readme). Signals use FILING_DATE, never the file's quarter, so
  there is no look-ahead.
- **Code P is broader than "open market".** The SEC defines P as "Open market or private purchase of non-derivative or derivative security". The data cannot separate the two,
  so private purchases are included. Disclosed as a known weakness of the signal; the claim in section 1 is read as "insider purchases (code P)".
- **Document types:** only original Form 4 (DOCUMENT_TYPE = "4") is used. 4/A, 3 and 5 are ignored. The readme says the data is as-filed, with amendments and redundancies,
  and counting amendments would double-count buys.
- **Who counts as an insider:** only reporting owners whose RPTOWNER_RELATIONSHIP includes OFFICER or DIRECTOR. Owners who are only TENPERCENTOWNER or OTHER do not count toward the
  3-insider cluster, since a 10% owner can be a fund rather than a company insider. (Values are comma-joined, e.g. "Director,TenPercentOwner".)
- **Cluster value** stays shares x price from NONDERIV_TRANS, which has no total-value column (confirmed; only DERIV_TRANS does). Missing price or shares: row excluded.
- **Incomplete trades:** any trade whose day-61 exit open would fall after the last price date (2026-11-20 for the holdout) is dropped, not marked to market.
- **Unchanged and still disclosed:** Yahoo-based price history is survivorship-biased (delisted stocks missing) and no 10b5-1 flag exists in older files.

---
## v1.3 data-coverage precondition (29 Nov 2026; added BEFORE any H3 outcome had been computed, after seeing price-loader logs)
What triggered it: the second `h3-dev` run (46253733240) tried its first price batch and 14 of 25 symbols returned no Yahoo data ("possibly delisted"),
e.g. acquired or delisted companies. No gate, trade or return had been computed; the run crashed on a code bug right after. That is far more
missing data than section 3 assumed when it set a 2-point haircut.
Rule: a run is **informative** only if at least **75%** of eligible signals (those whose 60-day exit falls inside the window) have usable price data.
Below that the report prints "UNINFORMATIVE", `ALL_GATES_PASS` is forced to false, and the gates must not be read as evidence for or against H3.
In that case the only valid test is forward paper trading with data captured at signal time (section 6). The haircut in gate 3 is unchanged.

---
## v1.4 development result (29 Nov 2026): UNINFORMATIVE; H3 moves to forward-only testing
Source: GitHub Actions run 46254150763 (`h3-dev`, commit f1da05c), window 2007-01-01..2016-12-31. The v1.3 coverage precondition was declared before this result.
- **Coverage:** price data for **30.6%** of eligible signals (required 75%). 7,938 signals; 5,409 had no usable Yahoo price data; 146 incomplete; 847 failed the
  liquidity filter; 561 the price filter. Of 4,629 symbols requested, 1,448 loaded and 3,181 returned no data (mostly acquired or delisted companies).
- **Result of the 344 trades that could be simulated, for the record only (survivors, NOT evidence):** strategy Sharpe 0.326 vs IWM 0.446, max drawdown -54.2% vs -58.6%,
  mean 60-day excess +0.34% per trade before the haircut, all six gates FAIL. The run is UNINFORMATIVE, so these numbers must not be cited for or against H3.
- **Decision:** the free-data backtest cannot test this hypothesis. The holdout will NOT be run (it would hit the same data gap and consume the single use for nothing).
  H3 can be judged only by forward paper trading with prices and filings captured at signal time (section 6), which needs its own preregistration.
- **Infrastructure note, no rule changed:** 210 signal symbols were rejected as not queryable because the SEC field held formatting such as `"WM"`, `( EPG )`, `(AIG)`.
  Cleaning those would add at most about 5% of symbols and cannot lift coverage to 75%, so it was not pursued for this result.
