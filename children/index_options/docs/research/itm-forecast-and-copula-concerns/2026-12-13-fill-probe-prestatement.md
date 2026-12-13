# Where real sales of the flagged calls fill: rules stated before the pull

## Question

The flagged calls book (C0) beats cash when sold at the mid (+0.0035 a quarter, p 0.008)
and breaks even at e = 0.788, where the fill is `mid - e * (mid - bid)` with the fee
(`2026-12-13-fills-index-results.md`). Every book so far was filled from one end-of-day
quote. Owner, 2026-12-13: pull trades with their quotes from ThetaData (ADR-0343) and
measure where real trades on these contracts filled. All rules below are fixed before
any trade is read; a change is a new note.

## What was already seen (disclosure)

- C0's results at every fill setting, and its 2018-2019 quarters (below cash in all 8 at
  e 1 and 0.75).
- One live request (AAPL, 2018-01-05, expiry 2018-01-19, 5,954 call trades) and the byte
  counts of 30 random units, used for sizing only; no fill was computed from them.
- **Lag check, not pre-stated, lead only.** The tests impose no lag: the flag comes from
  earlier years and the sale is at the snapshot day's closing bid. Selling one session
  later instead (349,559 of 413,088 flagged put rows quoted on both days) gives -0.0118
  a quarter against -0.0097 same day, 2020-2023 (difference -0.0020, p 0.020, later
  better in 5 of 16); 2018-2019 +0.0077 against +0.0067. Lag does not change any
  conclusion. The dataset's quotes are the vendor's end-of-day report (option_eod).

## Data

- Units: every (stock, entry date, expiry) of C0, calls with `zb` at or above 1.5 on
  their snapshot entries, 2018-01-01 to 2022-12-30: 34,628 units, 336 stocks, 84,982
  flagged rows (61,252 in 2020-2022). Source config
  `configs/source-theta-trade-quote-calls.json`. Units the vendor answers 472 under the
  dataset's name are re-requested under the old ticker (FB, MYL and any others found);
  units still empty are reported.
- Nothing dated 2023 or later is requested. The 17 doubtful stocks are not in the units.

## Matching

- The dataset's strikes and prices are split-adjusted; the vendor's are as traded. For
  each stock and date, `f` = the vendor's `underlying_price` in the landed end-of-day
  chain divided by the dataset's `spot`; `f` within 2% of 1 is taken as 1. A trade
  matches a flagged row when expiry and right agree and its strike is within 0.5% of
  `strike * f`. A stock-date without a landed `underlying_price` is reported, not
  imputed.
- A trade is **usable** when its attached quote has `bid > 0` and `ask > bid` and its
  price is within [bid, ask]. Every condition code is kept; the share of each code is
  reported.

## Measure

- Per usable trade, `e = |mid - price| / (mid - bid)` with `mid = (bid + ask) / 2` of
  the attached quote: the share of the half-spread paid (0 at the mid, 1 at the bid or
  ask). Direction is not inferred.
- Per flagged row with at least one usable trade, `e_row` = the size-weighted mean of
  its trades' `e`. Headline `E` = mean of `e_row` over the 2020-2022 rows; also by year,
  2018-2019, by days-to-expiry range, by the row's end-of-day spread over mid (tertiles).
- Coverage: share of flagged rows with a usable trade, by year.

## Rules

1. **Close.** If `E` is above 0.788, sales on these contracts fill worse than the
   break-even and the selling program is closed on this evidence.
2. **Lead test.** Otherwise rerun C0 exactly as defined
   (`2026-12-13-capital-angles-prestatement.md`) with `e = E` and the primary fee, on
   all its 2020-2022 rows. C0 is a **lead** when its mean excess over cash per quarter
   is above 0 with sign-flip p at or below 0.10 over the 12 quarters. Description only:
   the same on the rows that traded, each at its own `e_row`; 2018-2019 at `e = E`.
3. A lead means: build the book in the pipeline, design the optimizer, one test on the
   sealed 2024-2025 with the owner's approval. No lead: the program is closed.

## Process

One Sonnet lane computes, a second rebuilds independently from the raw rows; the lead
recomputes `E` and the C0 rerun. No result before both agree.

## Sources

ADR-0343; `2026-12-13-fills-index-prestatement.md`, `2026-12-13-fills-index-results.md`,
`2026-12-13-capital-angles-prestatement.md`; ThetaData v3
`/v3/option/history/trade_quote`.
