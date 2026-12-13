# Realistic fills and selling on the index: results

## Question

(1) Does the plain book of flagged cells beat cash once the fill is realistic? (2) Does
selling puts on SPY beat cash on the same measure, and does the single-stock book add
to it? Rules: `2026-12-13-fills-index-prestatement.md`, fixed before the runs.

## Method

One Claude Sonnet 5.5 lane ran each part and a second rebuilt it from the raw rows with
its own code; both verifiers agree, with no Critical or Major finding. The lead (Claude
Fable 5.2) rebuilt B0, C0, I2 and the comparison from the raw rows and got the same
figures, and completed the Holm step.

Unit: excess over cash per quarter, as a fraction of cash-secured capital. Settings:
anchor = the bid, no fee; primary = 75% of the half-spread paid, fee 0.65 dollars a
contract; generous = 50% of the half-spread, same fee.

## Finding

**No book is a lead. The pre-stated consequence is the third one: the selling program
stops on these data.**

| Book | Entries 2020-2023 | Anchor | Primary | p (primary) | Holm p | Quarters above cash | Worst quarter | Verdict |
|---|---|---|---|---|---|---|---|---|
| B0 flagged puts | 238,028 | -0.0105 | -0.0091 | 0.277 | 1.0 | 8 of 16 | 2020Q1 -0.083 | not a lead |
| C0 far calls (to 2022) | 61,252 | -0.0007 | +0.0002 | 0.877 | 1.0 | 7 of 12 | 2022Q4 -0.008 | not a lead |
| I0 SPY at-the-money put-write | 27 | -0.0076 | -0.0076 | 0.839 | 1.0 | 9 of 16 | 2020Q1 -0.345 | not a lead |
| I1 SPY 5% out-of-the-money | 27 | +0.0038 | +0.0038 | 0.954 | 1.0 | 12 of 16 | 2020Q1 -0.256 | not a lead |
| I2 SPY, matched to B0's snapshots | 663 | +0.0042 | +0.0041 | 0.796 | 1.0 | 10 of 16 | 2020Q1 -0.146 | not a lead |

**Fills do not rescue the flagged puts.** With the fee on, B0 is -0.0107 at the bid,
-0.0075 at the generous setting and -0.0043 at the mid (p 0.60). The fill at which it
would equal cash is beyond the mid (e = -0.68). The earlier per-share figure (payoff
over premium 1.18 at the bid, 0.96 at the mid) overstated the effect, because premium
is small against the capital tied up.

**The far calls turn positive only with good fills, and by very little.** C0 equals
cash at e = 0.79. At the mid with the fee it earns +0.0035 a quarter (p 0.008, 11 of
12); at the primary setting +0.0002. In 2018-2019 it is below cash in all 8 quarters
at the anchor and primary settings.

**Single stocks do worse than the index on the same dates.** B0 minus I2 at the
primary setting: mean -0.0132 a quarter (p 0.074), B0 ahead in 2 of 16 quarters. The
two series move together (correlation 0.79) and share their worst quarter. The
single-stock book does not add; the pre-stated bar asked for a difference above zero.

**The index books are not a lead either.** I2 is above cash by 0.4% a quarter with a
fall of 14.6% in 2020Q1; its test is nowhere near the bar. Fill settings barely move
the SPY books (spreads are narrow against the strike).

Description only: holding SPY (price return) earned +0.0257 a quarter over cash in
2020-2023 and +0.0217 in 2018-2019. In 2018-2019 every selling book was above cash at
the primary setting (B0 +0.0069, I0 +0.0138, I1 +0.0084, I2 +0.0027).

## Limits of this test

- **I0 and I1 are thin, by a flaw in the stated rule.** Growth was to come from dataset
  rows of the same quote date and expiry; 29 of 68 scheduled entries had none and were
  dropped as written. Each keeps 39 trades, 1 to 3 a quarter. Their tests have little
  power and they are not a fair rendering of a monthly put-write. I2 lost no entry.
- **Admission check 2 is ambiguous as written.** On all SPY put rows, `ask < bid` on
  0.023% (passes). On the entries chosen, 3 of 1,077 (0.279%, all in I2, 2021-09-17)
  exceed the 0.1% bar. Read strictly, Part 2 should have stopped. The lanes ran it and
  reported both readings. Without the three entries I2 is +0.0041 (p 0.797). No verdict
  depends on the reading; Part 2 is best held as description.
- The SPY test uses one vendor's daily quotes, not the SPX export of the existing
  put-write pipeline, which is no longer at its configured path.
- Cash-secured capital, no margin, no dividends on the SPY description line.
- Sixteen quarters with one crash: a book that earns 1% a quarter and loses 10% once
  cannot be told from zero here. This is a limit of the sample, not evidence of an edge.

## What it means

- Three independent checks now agree on the flagged single-stock book: no selection of
  cells, no simple hedge or exit, and no realistic fill puts it above cash on capital.
- The index is the better place to sell options, as the literature says, but on
  2020-2023 it is not distinguishable from cash and was beaten by holding the index.
- Whether to stop, or to give the index route one proper test (the existing pipeline,
  the SPX data restored, the full history from 2008 that the SPY source holds), is the
  owner's decision.

## Sources

- `2026-12-13-fills-index-prestatement.md`, `2026-12-13-capital-angles-results.md`,
  `2026-12-13-cell-search-results.md`, `2026-12-13-retail-practice.md` (this folder).
- SPY options: `/home/russell/data/index_options/ob/raw/philippdubach-options/20261002T160041Z-backfill-622bc2bd/payload/files/spy/`.
- Scratch tables and scripts are in the session scratchpad and are not kept.
