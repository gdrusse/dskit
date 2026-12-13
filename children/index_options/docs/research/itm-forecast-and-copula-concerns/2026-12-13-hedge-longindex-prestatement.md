# Hedging with the stock, and index put-selling on 2008-2023: rules stated before the runs

## Question

Two questions from the owner on 2026-12-13. (1) Can the losses of the flagged put book
be hedged by trading the stock itself? (2) Does selling puts on SPY beat cash over a
history long enough to hold several crashes? Every rule, measure and bar is fixed here
before any run. Nothing may be changed after a result is seen; a change is a new note.

## What was already seen (disclosure)

- Every result of `2026-12-13-capital-angles-results.md` and
  `2026-12-13-fills-index-results.md`: a SPY hedge, spreads and an exit did not help
  the flagged puts; SPY puts on 2020-2023 were +0.004 a quarter over cash (p 0.80).
- Published figures: the Cboe PutWrite index since 2007 (7.1% a year), and papers
  finding the variance premium thin on single stocks (`2026-12-13-retail-practice.md`).
  So Part 1 is expected to fail and Part 2 to show a positive mean; the tests measure
  size, falls and significance on our own measure.
- Not seen: any hedge with the stock itself; any SPY option figure before 2018.

## Common definitions

- As in `2026-12-13-fills-index-prestatement.md` and the note it builds on: capital,
  rate per quarter by quote date, cash, excess, the sign-flip test, the fill
  (`mid - e * (mid - bid)`) and the fee. One setting is judged, the primary
  (`e = 0.75`, `fee = 0.0065`); the anchor (`e = 1`, no fee) is reported beside it.
- Nothing dated 2024 or later is read; the bound is at every read call.

## Part 1: the flagged puts hedged with their own stock

- Rows: B0, the flagged put snapshot rows, as before (413,088 rows in 2018-2023;
  238,028 judged entries in 2020-2023).
- Delta of a put: Black-76 with the row's `b76_iv`, forward `spot * growth`, and the
  day count of `dskit.pipeline.libs.option_probability` (the code that produced
  `b76_iv`). The seller holds `h = abs(delta)` shares short per put sold. A row
  without `b76_iv` is dropped and counted.
- **B4, static hedge.** Short `h` shares at the quote date's close (`spot`), bought
  back at expiry (`ST`). Hedge profit `-h * (ST - spot)`.
- **B5, daily hedge.** On every session from the quote date to the last session before
  expiry on which the stock has a close in the daily closes, set `h` to the Black-76
  absolute delta at that close, with the entry `b76_iv`, the days left, and growth
  scaled to the days left. Hedge profit is the sum over those sessions of
  `-h * (next close - this close)`, the last step ending at `ST`. The first close must
  equal `spot` within 0.1%, or the row is dropped and counted.
- No cost, borrow fee, dividend or interest on the short stock, and capital stays the
  strike. These choices favour the hedge.
- Judging, 16 quarters 2020Q1-2023Q4, Holm over B4 and B5 on each question. A book is
  a **lead** when its mean excess over cash is above 0 with adjusted p at or below
  0.10. It is an **improvement** when its rate minus B0's (same rows) is above 0 with
  adjusted p at or below 0.10. Reported for B0, B4, B5: the worst quarter, the standard
  deviation of the quarterly excess, the largest fall of the cumulated rate; 2018-2019
  as description.

## Part 2: selling puts on SPY, 2008-2023

- **Data.** SPY option quotes from `philippdubach-options`, files of 2008 to 2023 only,
  `date` and `expiration` before 2024-01-01 at the read. SPY prices from the same
  source's `underlying_prices.parquet`, bound the same way: `close` for strikes and
  payoffs, `adjusted_close` for the holding benchmark.
- **Cash.** The 3-month Treasury rate `dgs3mo` of the onboarded FRED source, in per
  cent a year: the value published for the entry date, or the latest one in the 7
  calendar days before it. `growth = 1 + rate / 100 * days / 365`. Lines dated 2024 or
  later are not parsed. An entry with no rate is dropped and counted. Check: on entries
  of 2018-2023 that also have a dataset `growth`, the largest difference is reported.
- **Admission of the data**, over 2008-2023 as a whole; all must hold or Part 2 stops
  and reports. Each figure is also shown per year.
  - SPY puts are quoted on at least 99% of the sessions of the price file.
  - Among all SPY put rows, `ask < bid` or `bid < 0` on under 0.1%.
  - On at least 98% of sessions, the spot implied by the nearest-to-the-money pair of
    the expiry nearest 30 days (`strike + call mid - put mid`) is within 1% of the
    close.
  - On sessions of 2016-2023, the source's close is within 0.1% of the benchmark bars'
    close on at least 99.9% of sessions.
- **Entries.** Start on the first session of 2008. Choose the expiry nearest 30
  calendar days ahead, within 23 to 37 days (ties: the earlier). Hold to expiry. The
  settlement close is that of the last session on or before the expiration date
  (monthly expirations before 2015 are dated on a Saturday). Enter again on the first
  session after the settlement session. A session with no expiry in the window is
  skipped and counted; the next session is tried. A chosen put with `bid <= 0` or
  `ask < bid` is dropped and counted, and the next entry is the first session after
  its settlement session. The schedule ends when the window would reach 2024.
- **P0, at the money.** Strike nearest the entry close (ties: the lower).
- **P1, 5% out of the money.** Strike nearest 0.95 times the entry close (ties: lower).
- Capital is the strike; `days` are calendar days from entry to the expiration date;
  payoff `max(strike - settlement close, 0)`; one put per entry.
- Judging, 64 quarters 2008Q1-2023Q4 by entry date, Holm over P0 and P1: a book is a
  **lead** when its mean excess over cash is above 0 with adjusted p at or below 0.10.
- Reported without a bar: each book's excess per quarter and per calendar year; the
  worst quarter and year; the largest fall of the cumulated rate; mean over standard
  deviation of the quarterly excess; the same for holding SPY (`adjusted_close`
  return per quarter minus cash); each book minus holding SPY; every trade in a csv.

## What follows from the result (stated now)

- B4 or B5 a lead: the hedged single-stock book goes forward to a pipeline build.
- P0 or P1 a lead: index put-selling becomes the candidate base strategy. Next would be
  a pipeline run through the existing put-write documents and one test on the sealed
  2024-2025, both for the owner to approve.
- Neither: option selling is closed on these data.

## Roles

One Claude Sonnet 5.5 lane runs each part and a second rebuilds it from the raw rows.
The lead (Claude Fable 5.2) recomputes the headline numbers before recording them.

## Sources

- `2026-12-13-fills-index-prestatement.md`, `2026-12-13-fills-index-results.md`,
  `2026-12-13-capital-angles-results.md`, `2026-12-13-retail-practice.md` (this folder).
- SPY: `/home/russell/data/index_options/ob/raw/philippdubach-options/20261002T160041Z-backfill-622bc2bd/payload/files/spy/`.
- Rates: `/home/russell/data/index_options/ob/raw/fred-market-features/` (`dgs3mo.jsonl`).
