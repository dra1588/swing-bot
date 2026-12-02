# swing-bot

A small research framework for testing trading ideas honestly, with **paper money only**. Nothing here places live orders.
Every idea is preregistered (rules, windows and pass/fail gates written down before any data is run), tested on a development
window, and only then, if it survives, on a single-use holdout. Results so far are negative, which is a normal outcome.

## What has been tried

| Idea | Claim | Outcome (2026-11-29) |
|---|---|---|
| **H1** daily trend-following on 30 large US stocks | Beats SPY per unit of risk | **Dropped.** Failed development gates 2 and 5 (Sharpe 0.705 vs 0.922; every +-20% parameter variant failed). |
| **H2** monthly tactical allocation across 5 ETFs | Cuts worst drawdown to 0.75x of a 60/40 without a worse Sharpe | **Dropped.** Drawdown claim held (-15.7% vs -35.7%); Sharpe claim failed (0.427 vs 0.668). |
| **H3** copy insider cluster purchases (SEC Form 4) | Beats the small-cap index IWM after costs and a survivorship haircut | **Uninformative.** Free price data covered only 30.6% of signals (75% required), so the gates cannot be read. Holdout not run. Only a forward paper test can judge it, and none has been built. |

Details, including one disclosed mistake (H1's dev report briefly evaluated out-of-sample dates; fixed and tested), are in the
`docs/` files below. The trial log is `registry/trials.csv`.

## Read this before trusting anything

- Free price data (Yahoo) has no history for most delisted or acquired companies, so any backtest involving small or failed companies is biased or untestable.
- Results are paper and simulated, with a stated cost model. They are not advice, and not a forecast of profit.
- Whether automated trading of your own money needs a licence, and how profits are taxed, have not been checked here. Get proper advice before any live money.

## Documents

- `docs/PREREGISTRATION.md` (H1), `docs/PREREGISTRATION_H2.md`, `docs/PREREGISTRATION_H3.md`: rules, windows, gates, dated notes. Changes are appended as new dated versions, never edited in place.
- `docs/RESEARCH_AGENT_CHARTER.md`: how an automated research assistant may propose ideas without being allowed to place orders, run holdouts or tune rules. It also prices multiple testing: each extra idea raises the bar.

## Layout

- `swing_bot/` strategy, engines, metrics, data loaders and report scripts for H1, H2 and H3; `fills_ledger.py` is an append-only paper ledger (copied unchanged from the `runner-bot` repo).
- `tests/` 71 offline tests, including no-look-ahead checks and tests that development runs cannot see holdout dates.
- `registry/trials.csv` every idea and variant tried; `proposals/` is for hypothesis cards.

## Workflows (GitHub Actions, all manual except `tests`)

| Workflow | What it does | Safe to repeat? |
|---|---|---|
| `tests` | Runs the test suite on every push | yes |
| `swing-dev`, `h2-dev`, `h3-dev` | Development-window reports (H1 2010-2019; H2 2007-2016; H3 2007-2016, can only see data up to 2016) | yes |
| `sec-schema` | Reads the SEC insider-data page and prints its structure and documentation | yes (polite, few requests) |
| `swing-daily-retired` | Manual retirement notice; always fails, receives no secrets, and cannot place orders. The Python paper entrypoint also refuses H1 before credentials or network access. | yes (expected failure) |
| `swing-oos`, `h2-holdout`, `h3-holdout` | **Single use.** Each needs the typed confirmation, writes one result file, and a second run is refused by the code. None has been run, and none should be: all three ideas are dropped or uninformative. | **never** |

## Secrets and variables (names only; this repo holds no values)

- `SEC_USER_AGENT` (Actions variable or secret): the declared identity sent to the SEC. The workflows have a fallback; the SEC requires a declared User-Agent.
- Legacy `ALPACA_API_KEY`, `ALPACA_SECRET_KEY` names are retained in engine history only. The retired workflow receives neither; do not configure them to revive H1.
- `SWING_KILL` (optional variable): `1` halts order generation. A file named `KILL` in the repo root does the same.

## Run locally

```bash
pip install -r requirements.txt
python -m pytest tests -q
```

The build environment used for development cannot reach market-data hosts, so real-data reports run in GitHub Actions, where the logs are the record.
