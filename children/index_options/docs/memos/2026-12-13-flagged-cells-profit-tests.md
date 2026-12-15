# What was tested on 12 and 13 December: can the flagged cells be traded for profit

Recorded 13 December 2026 by Claude Fable 5.2 (lead). Investigators: Claude Fable 5.2
(the raw-row probe), Claude Opus 5.5 and Claude Sonnet 5.5 (controlled tests), Claude
Sonnet 5.5 (capital screen). Written so the same work is not run twice. Read beside the
five research notes in `docs/research/itm-forecast-and-copula-concerns/` dated
2026-12-12 and 2026-12-13; they hold every table.

## TL;DR

Selling the flagged cells did not earn more than cash on the capital it ties up in
2020-2023, and none of the simple fixes tried (selection rules, put spreads, an index
hedge, an exit rule, a forecast filter on calls) changed that. The forecast and the
copula are not the weak point; the open question is whether being flagged says anything
about the following year. Largest caveat: these are scratch studies on years that have
all been looked at, with bid and ask taken at their quoted values and cash-secured
capital, so a result here is a lead or a dead end to record, not a final verdict.

## How the work was run (the contract)

- **Not pipeline runs.** Every study below was a scratch analysis on the registered
  data, read-only. No code, config or Path row changed. Nothing dated 2024 or later was
  read; every read carried its date bound. The 17 excluded stocks stayed out. The
  forecast was never compared with the market on 2023.
- **Rules first.** From the second study on, a research note fixed every rule, measure
  and pass bar and was pushed to `main` before any run (`*-prestatement.md`).
- **Two independent builds.** Each study was run by one agent and rebuilt from the note
  and the rows by a second with its own script. The lead then recomputed the headline
  numbers from the rows. Open Critical or Major finding at the end: none in any study.
- **Data:** dataset `ml-dataset-itm v20261211`; forecast predictions
  `runs/itm-forecast/v20261211`; copula runs `runs/joint-scenarios/v20261211` and
  `v20261212-trailing`; daily closes `v20261208`; cell tests `stage1-json/w<Y>`; SPY
  bars from the onboarded benchmark source.

## Common measures

- Sale at `bid * growth`, purchase at `ask = 2 * mid - bid`, held to expiry.
- Payoff over premium: `sum(payoff) / sum(bid * growth)`; below 1 is a profit.
- Rate on capital per quarter: `R = sum(profit) / sum(capital * days / 91.25)`, capital
  = strike for a sold put, spot for a sold call, the strike gap for a spread; cash is
  the same with `profit = capital * (growth - 1)`. One value per quarter, tested with
  `dskit.pipeline.stats.sign_flip_test` (exact, two-sided).

## 1. Raw-row probe (12 December; note `2026-12-12-raw-row-probe.md`)

Four investigators with no access to memos; exploratory, 2018-2023.

| Finding | Number |
|---|---|
| Forecast error is mostly one shift per quarter that follows the market | Mean put residual positive only in the five down quarters (2020Q1 +0.160) |
| The call gain sits in far out-of-the-money calls only | zb at or above 1.5: better in 12 of 12 quarters; other calls 5 of 12 |
| Realized correlation moves; the fitted one does not | 0.12 to 0.58 by quarter against 0.16 to 0.30 fitted |
| Nothing known beforehand predicts it at quarterly grain | r 0.1 to 0.25, n 24 |
| The copula's 99% level failed only in 2020Q1 | 8 count breaches of 663 snapshots, all 2020Q1; worst 513 against a maximum of 496 over 10,000 scenarios |
| Input probabilities run high | 29,752 realized against 36,998 expected |
| Selling every flagged row at the bid lost in 2020-2022 | Payoff over premium 1.18 (2,596,806 rows); 0.90 without 2020Q1; 0.96 at mid |

## 2. Controlled tests (13 December; notes `2026-12-12-controlled-tests-prestatement.md`, `2026-12-13-controlled-tests-results.md`)

Judged on the 12 quarters that did not produce the patterns (2018-2019, 2023); family
of five rules, Holm-adjusted, bar 0.10.

| Tested | Result |
|---|---|
| Sell puts only when market implied volatility is above its past median | Fail (p 0.15); it would have kept 99.5% of the days of 2020-2022 |
| Sell puts only on stocks with above-median 5-day volatility | Pass, thin (Holm p 0.076); small gain |
| Drop puts at zb 2.25 and beyond | Pass on paper (Holm p 0.076), not trusted: worse in 2020-2022, payoff over premium not better; the per-cent-of-spot measure rewards premium size in calm years |
| Drop puts after a 22-day run-up | Fail |
| Drop calls with a quote wider than the mid | Fail |
| Stricter cells (adjusted p at or below 0.001), 2023 only | Not better (-0.052) |
| Is the call gain a quote-width artefact | No under the stated bar: the forecast beats the bid-based probability (p 0.038), but by a third of the gain against the mid, and not in 2022 |
| Corporate-action defects in the final price | None found; the test cannot detect one, because spot and final price are the adjusted closes. DWDP's bid is unchecked |
| Worst-case level (every put in the money at 90th-percentile depth) on 2018-2019 | Holds: 0 breaches in 336 snapshots, largest 0.098. It is 22 to 38 times the premium |

## 3. Capital screen (13 December; notes `2026-12-13-capital-angles-prestatement.md`, `2026-12-13-capital-angles-results.md`)

Judged on 2020Q1-2023Q4 (calls to 2022Q4). A book is a lead when its mean rate above
cash is positive with adjusted p at or below 0.10.

| Book | Mean rate above cash per quarter | Quarters above cash | Result |
|---|---|---|---|
| Plain cash-secured puts | -0.0105 (p 0.21) | 8 of 16 | not a lead |
| Put spreads (buy the put 0.5 standard moves further out) | -0.2088 | 2 of 16 | worse than plain |
| Puts with a short SPY hedge of `p_flat * spot` | -0.0145 | 4 of 16 | not a lead |
| Puts bought back when the ask reaches 3 times the entry bid | -0.0145 | 5 of 16 | not a lead |
| Far calls, all | -0.0007 | 5 of 12 | not a lead |
| Far calls, forecast below the market | -0.0011 | 5 of 12 | worse than all, in 12 of 12 quarters |

Worked example, plain puts, 2020-2023: mean R = -0.0060 a quarter, mean cash = +0.0045,
excess = -0.0060 - 0.0045 = -0.0105; over 16 quarters t = -1.3, exact p = 0.21; the bar
needs a mean above 0, so it fails without the p. In 2018-2019, the years that chose the
cells, the same book is above cash in 8 of 8 quarters (mean excess +0.0061).

## What failed or was not done

- The probe's snapshot anchor (355,301 rows, premium 321,145) is approximate; the lanes
  get 355,339 and 320,984 (0.05% apart). Not explained.
- The probe's 2020 count of rows with a prediction was 2 too high (a join); corrected.
- The capital note says "per stock expiry"; all lanes used the copula's one calendar of
  sessions. The per-stock reading was also run and moves no sign.
- Guard refusals on Windows memory were met by freeing memory and retrying at the same
  declared peaks. No reserve was changed.
- Not tested: fills inside the quoted spread; margin in place of cash-secured capital;
  a mark-to-market measure; any hedge with options; cells chosen any other way.
- Not built: the capital-weighted baseline as pipeline pieces. An inventory found no
  margin rule, no quarter bucket in the aggregation nodes, no node that runs the
  sign-flip test on arbitrary per-quarter values, and no Cboe PutWrite data.

## 4. Later on 13 December: cell search, retail research, fills and the index

Added after the first version of this memo. Each has its own note in the same folder.

- **Wide search over cell selections** (`2026-12-13-cell-search-results.md`): 5,292
  selections. A picker that ranks on earlier years loses on the next (mean -1.319 a
  quarter on 2022-2023). The best of 2,326 usable selections has a family-wise p of
  0.849. Every tenth of cells by in-sample strength is below cash. No lead.
- **How individuals profit from options** (`2026-12-13-retail-practice.md`): most lose;
  the documented premium is in index options and is thin on single stocks; fills cost
  50% to 100% of the half-spread; margin scales gains and losses alike.
- **Realistic fills and SPY put-selling** (`2026-12-13-fills-index-results.md`): at 75%
  of the half-spread with fees the flagged puts are -0.0091 a quarter against cash and
  stay below cash even at the mid. The far calls are +0.0002. SPY puts on the same
  dates are +0.0041 (p 0.80) with a fall of 14.6% in 2020Q1. The flagged book is below
  the SPY book by 0.0132 a quarter (p 0.074). No lead. The two monthly SPY books are
  thin (39 trades) because of a flaw in the stated rule, and one data check is
  ambiguous; both are described in the note.

- **Hedging with the stock, and SPY puts on 2008-2023**
  (`2026-12-13-hedge-longindex-results.md`): a short position in each put's own stock
  cuts the swings by a third and leaves the book below cash (-0.0085 held, p 0.089;
  -0.0105 rebalanced daily, p 0.012), with hedge costs set to zero. Monthly SPY puts
  over 64 quarters earn +0.0097 a quarter at the money (p 0.23) and +0.0052 at 5% out
  (p 0.39); holding SPY earned +0.0250 (p 0.025) and beat both. No lead.

By the consequences stated before the last two runs, option selling is closed on these
data unless the owner decides otherwise.

## 5. Trade prints for the far calls (ADR-0343), 13 December

The one book near break-even is the far calls (C0): +0.0035 a quarter at the mid,
breaking even at 78.8% of the half-spread. The owner asked whether pulling more
ThetaData data would help, then approved the decision-log entry and asked for a build
and a pull.

- **Lag (asked first):** the tests impose none. The flag comes from earlier years, and
  the sale is at the snapshot day's closing bid. All our data are end-of-day reports
  (`option_eod`). Selling one session later on the flagged puts gives -0.0118 against
  -0.0097 same day (difference -0.0020, p 0.020). Lag changes no conclusion.
- **Built:** a new `option_trade_quote` stream on `ThetaDataConnector` and
  `ThetaTradeQuoteExport` (commit `b58bc94b`), written by an Opus 5.5 subagent with
  tests first.
  - Sonnet 5.5 skeptic review found one Major: a re-pull after a crash would double
    trades. It was fixed with a repeated-unit alarm and re-reviewed.
  - No Critical or Major is open; `tests/onboarding` 2,422 passed.
  - Open Minors: the export check holds a snapshot's key columns in memory; connector
    memory per unit is unbounded; the empty guard counts per batch.
- **Pulled:** trades with their quotes for every C0 unit (stock, entry date, expiry,
  calls, all strikes), 2018-01-05 to 2022-12-30. That is 34,628 units over 336 stocks,
  under `/home/russell/data/index_options/raw/theta-trade-quote-calls/v20261213/`
  (1.6 GB; storage catalog asset `index_options:raw:theta-trade-quote-calls:v20261213`).
  - Main source: 19,809,470 trades in 70 snapshots (`parquet/`).
  - 772 units that were empty under today's ticker came back under the old one (FB,
    MYL, GPS, BBT): 1,455,080 trades (`parquet-old-tickers/`).
  - 229 units have no trades (0.7%).
  - No alarm, and verify is OK. 98.2% of trades lie inside a positive quote. The
    dataset's BRK-B is the vendor's BRKB.
- **Duplicate-key check off for this export:** the vendor gives several prints the same
  (timestamp, sequence). In the first snapshot, 2,629 keys cover 5,719 rows, and within
  them size differs in 1,591 groups and price in 402. These are split prints, not
  copies. `configs/export-theta-trade-quote-calls.json` therefore sets the limit out of
  reach. The repeated-unit check stays on. The first export, which raised the alarm, is
  kept in `attempt1-dupkey-alarm/`. The first acquire store, which refused on BRK-B
  before landing anything, is kept in `onboarding-attempt1-unknown-root/`.
- **Fill probe (owner's go, 13 December; note `2026-12-13-fill-probe-results.md`):**
  real sales gave up E = 0.683 of the half-spread on 2020-2022 (below the 0.788
  break-even; median 0.818, a third at the bid; 55% of rows traded). C0 at e = E with the
  fee: +0.00046 a quarter, p 0.658, 8 of 12 quarters. **Not a lead; by rule 3 the selling
  program is closed.** Two Sonnet lanes (one an independent rebuild) agree to 0.0002 on
  E and exactly on the rerun; the lead recomputed both.

## 6. Index momentum when dealer gamma is negative, 14-15 December

- Rules fixed and approved before the pull: `2026-12-14-gamma-momentum-prestatement.md`.
  Pulled through onboarding: SPX/SPXW `option_eod` with greeks and open interest and
  SPXW `option_quote_at` at 15:30 and 16:00, 2016-2023 (`7c4b77ba` splits the quote
  pull around 2019-05-14, which the vendor cannot serve).
- **Result (`2026-12-15-gamma-momentum-results.md`): no lead.** -0.00097 a quarter net of
  1 bp, sign-flip p 0.51, 2 of 12 quarters positive, 120 trades. Two Sonnet lanes (one
  from the raw payloads) and the lead's recompute agree to six decimals.
- Vendor gaps: no greeks in 2016 (the four 2016 quarters have no trades) or from 2020-08
  to 2021-12 (four alarmed batches excluded).

## Reproducibility and handoff

- The rules and results are durable in the research notes named above, all on `main`.
- The scripts and intermediate tables are scratch only (session scratchpad `probe/` and
  `tests/`) and are not kept; a rerun rebuilds them from the notes, which state every
  definition.
- Standing limits are unchanged except one, by the owner's instruction of 13 December:
  cell selection may be searched on 2020-2023. Path A0012 is unchanged. Any survivor is
  a lead for one test on the sealed 2024-2025, which stays sealed.
- The fill probe ran on 13 December: no lead, the selling program is closed by its
  rule 3. The gamma momentum test of 14-15 December gave no lead either. What to pursue
  next is the owner's decision (see the lane note).
