# Realistic fills and selling on the index: rules stated before the runs

## Question

Two questions the owner approved on 2026-12-13. (1) Does the plain book of flagged
cells beat cash once the fill is realistic instead of the bid? (2) Does selling puts on
the index (SPY) beat cash on the same measure, and does the single-stock book add
anything to it? Every rule, measure and bar is fixed here before any run. Nothing may
be changed after a result is seen; a change is a new note.

## What was already seen (disclosure)

- The plain book at the bid: mean excess over cash -0.0105 per quarter (p 0.21), and
  payoff over premium on all flagged rows of 2020-2022 of 1.18 at the bid and 0.96 at
  the mid (`2026-12-13-capital-angles-results.md`, `2026-12-12-raw-row-probe.md`). So
  the sign of the fill effect is known; the size on capital and its test are not.
- Published figures for the Cboe PutWrite index (`2026-12-13-retail-practice.md`),
  including calendar 2020 and 2022.
- Not seen: any figure from the SPY option data in this study.
- A survivor is a lead on years already looked at, to be built in the pipeline and
  tested once on the sealed 2024-2025.

## Common definitions

- As in "Common definitions" of `2026-12-13-capital-angles-prestatement.md`: snapshot
  entries, capital (put: strike; call: spot), rate per quarter by quote date, cash,
  excess, the judged quarters 2020Q1-2023Q4 with 2018-2019 beside them as description,
  the sign-flip test, and what is always reported. Entries use the global calendar of
  sessions, as the lanes of that note did.
- Nothing dated 2024 or later is read; the bound is at every read call.
- **Fill.** A sale is made at `mid - e * (mid - bid)`. `e` is the share of the quoted
  half-spread paid: 1 is the bid, 0 is the mid.
- **Fee.** `fee` dollars per share is taken from the premium at entry. Expiry and
  assignment carry no fee. Profit of a sold option held to expiry:
  `(mid - e * (mid - bid) - fee) * growth - payoff`.
- **Three settings**, the same for every book:
  - anchor: `e = 1`, `fee = 0` (the measure of every earlier note);
  - primary: `e = 0.75`, `fee = 0.0065` (0.65 dollars a contract of 100 shares);
  - generous: `e = 0.5`, `fee = 0.0065`.
- The value of `e` at which the mean excess over the 16 quarters is zero, with the fee
  on, is reported for every book (the excess is linear in `e`).

## Part 1: the flagged cells with realistic fills

- **B0**, plain puts, and **C0**, the calls book, exactly as defined in
  `2026-12-13-capital-angles-prestatement.md`, at the three settings. C0 keeps its own
  rows and quarters (quote dates to 2022, judged on the 12 quarters 2020Q1-2022Q4).
- Check before anything else: at the anchor setting B0 has 238,028 entries in
  2020-2023 and a mean excess of -0.01049.
- The cell search (`2026-12-13-cell-search-prestatement.md`) produced no selection that
  qualifies as a lead, so no third book is added.

## Part 2: selling puts on SPY

- **Data.** SPY option quotes from the onboarded source `philippdubach-options`
  (`payload/files/spy/options_<year>.parquet`, years 2018-2023 only, `date` and
  `expiration` before 2024-01-01 at the read). SPY closes from the onboarded benchmark
  bars, bound the same way. `mid = (bid + ask) / 2` from the source's own columns.
  `growth` for a quote date and expiry is taken from the dataset rows of that quote
  date and expiry (it does not depend on the stock; this is asserted). An entry with no
  such row is dropped and counted.
- **Admission of the data**, before any profit is computed. All three must hold, or
  Part 2 stops and reports:
  - SPY puts are quoted on at least 99% of the sessions of 2018-2023 in the bars;
  - on the rows used, `bid >= 0` and `ask >= bid`, with violations under 0.1%;
  - on at least 99% of sessions, the spot implied by the nearest-to-the-money pair of
    the expiry nearest 30 days (`strike + call mid - put mid`) is within 1% of the
    SPY close of that date.
- Capital is the strike. Payoff is `max(strike - close at expiry, 0)`. One put per
  entry. An entry whose chosen put has `bid <= 0` is dropped and counted; no other
  strike is substituted.
- **I0, put-write.** Start on the first session of 2018. Choose the expiry nearest 30
  calendar days ahead, within 7 days (ties: the earlier). Sell the put whose strike is
  nearest the SPY close of the entry date (ties: the lower). Hold to expiry. Enter
  again on the first session after that expiry.
- **I1, far put-write.** The same entry dates and expiries as I0. The strike is the
  one nearest 0.95 times the SPY close (ties: the lower).
- **I2, matched to the flagged book.** For every snapshot of B0 (a session and an
  expiry on which B0 has at least one entry), sell one SPY put of that expiry on that
  session, strike nearest 0.95 times the SPY close. A snapshot whose expiry SPY does
  not list is dropped and counted.
- Description only: the SPY price return per quarter minus cash, from the closes.

## Judging

- Family of five at the primary setting: B0, C0, I0, I1, I2, each on its excess over
  cash, Holm-adjusted. A book is a **lead** when its mean excess over the 16 quarters
  (12 for C0) is above 0 with Holm-adjusted p at or below 0.10.
- Single stocks against the index: B0 minus I2 per quarter at the primary setting,
  sign-flip test, unadjusted. The single-stock book **adds** when the mean difference
  is above 0 with p at or below 0.10. The correlation of the two series of quarterly
  excess and each book's worst quarter are reported.
- The anchor and generous settings are reported for all five books without a bar.

## What follows from the result (stated now)

- B0 or C0 a lead: build that book in the pipeline, design the optimizer, test once on
  the sealed years.
- Only an index book a lead: index selling becomes the base strategy; the optimizer is
  reduced to sizing and a worst-case cap.
- No lead: the selling program stops on these data and the research is kept as record.

## Roles

One Claude Sonnet 5.5 lane runs each part and a second rebuilds it from the raw rows.
The lead (Claude Fable 5.2) recomputes the headline numbers before recording them.

## Sources

- `2026-12-13-capital-angles-prestatement.md`, `2026-12-13-capital-angles-results.md`, `2026-12-13-retail-practice.md` (this folder).
- SPY options: `/home/russell/data/index_options/ob/raw/philippdubach-options/20261002T160041Z-backfill-622bc2bd/payload/files/spy/`.
- SPY bars: `/home/russell/data/index_options/ob/raw/benchmark-daily-bars/20261003T155710Z-backfill-c6aaf795/payload/files/spy/underlying_prices.parquet`.
