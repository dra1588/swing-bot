# Swing research readiness — 2 December 2026 UTC

Inspected baseline: `a99cc94ab1a168135c709ce2185fe75b483b16c0` on repository default branch
`claude/hopeful-pascal-cwcrza`. Repository is maintained, but its README and append-only
trial registry identify no accepted strategy ready for automated execution.

| Component | Classification | Evidence / consequence |
| --- | --- | --- |
| H1 daily trend hypothesis | ARCHIVED | T001: failed development gates 2 and 5. No new holdout or paper run justified. |
| H2 tactical allocation | ARCHIVED | T002: failed gates 3–6 despite lower drawdown. |
| H3 insider cluster hypothesis | BLOCKED | T003: only 30.6% of signals had Yahoo prices versus 75% minimum. Uninformative; no forward implementation or qualified edge. |
| Historical strategy and accounting regression suite | TESTED | 71 existing offline tests reproduced, 7.27 seconds pytest time. |
| H1 accidental execution paths | FIXED | CLI refuses before credentials/network; broker submit refuses direct calls; manual workflow receives no secrets and has read-only contents permission. |
| Safety regression suite | TESTED | Full suite 75 passed in 7.75 seconds, including four added retirement tests. |
| Hosting / ARM64 / fresh data / Telegram / actual portfolio reconciliation | NOT VERIFIED | No deployment, account access, data request or notification made by this repair. |

Six warnings were emitted: five existing H2 divide warnings on synthetic flat returns
and one environment anyio/pytest deprecation warning. No tests failed.

Resource measurement of the 71-test offline workload using Python
`resource.getrusage(RUSAGE_CHILDREN)`: peak RSS 125,540 KiB (122.6 MiB), wall
7.670 seconds, user CPU 8.282 seconds, system CPU 0.214 seconds. This is a test
workload only, not a scan or production worker benchmark; no comparable production
before/after measurement exists and no 50% reduction is claimed.

## Infrastructure disposition

Do not allocate an always-on Swing H1/H2 worker. Their retirement makes its cost
and consumption unjustified. Retain the historical engines, ledger, data provenance,
preregistrations and trial registry. A new H3 forward evaluation requires a separately
approved protocol, separate evaluation cohort/book, point-in-time publication lags,
fresh-data and liquidity screening, independently reconciled shadow accounting and
an execution-disabled collector before paper execution can be considered.

No strategy parameters, historical trial results, holdout files, or historical fills
were changed. No orders, infrastructure, deployment or merge was performed.
