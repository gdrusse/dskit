# Where real sales of the flagged calls fill: results

## Question

Rules: `2026-12-13-fill-probe-prestatement.md` (fixed before any trade was read). Do real
sales of the C0 calls fill worse than the break-even e = 0.788, and if not, is C0 a lead
at the measured fill?

## Finding

**Rule 1 does not close (E = 0.683); rule 2 gives no lead (+0.0005 a quarter, p 0.66).
No lead: the selling program is closed (rule 3).**

| | Lane A | Lane B (independent rebuild) |
|---|---|---|
| C0 rows (2020-2022) | 84,982 (61,252) | 84,982 (61,252) |
| Stock-dates without f | 12 (30 rows; BKNG, BHC, ET, 2018) | the same 12 |
| Trades read / matched / usable | 21,261,654 / 685,686 / 664,397 | 21,264,550 / 676,758 / 655,718 |
| Rows with a usable trade, 2020-2022 | 34,051 (55.6%) | 33,660 (55.0%) |
| **E**, 2020-2022 | **0.6829** | **0.6827** |
| C0 at e = E, fee 0.0065, 2020Q1-2022Q4 | +0.00046, p 0.658, 8 of 12 | +0.00046, p 0.658, 8 of 12 |

The lead recomputed E (0.6829) from lane A's rows, five rows from the raw trades (one
across AAPL's 4-for-1 split; all equal), and the C0 rerun (same 12 values:
-0.0018, -0.0007, +0.0010, +0.0001, +0.0040, +0.0006, +0.0030, +0.0030, +0.0035, +0.0025,
-0.0020, -0.0078). Reference check reproduced in all three: mid+fee +0.0035, p 0.008,
break-even 0.788.

- E by year: 2018 0.584, 2019 0.674, 2020 0.632, 2021 0.672, 2022 0.719. By days range:
  8-14 0.710, 15-21 0.664, 22-35 0.628, 36-60 0.689. By spread/mid tertile: low 0.777,
  mid 0.705, high 0.563. Coverage: 2018 37%, 2019 45%, 2020-2022 54-57%.
- Median e_row 0.818; a third of rows fill at the bid. Weighted by trade size, e is 0.884,
  above the break-even (lane B; description, not the rule).
- Condition codes of usable trades: 18 57%, 125 11%, 95 9%, 130 8%, 131 5%.
- Description only: traded rows at their own e_row +0.0016 (p 0.15, 9 of 12); 2018-2019 at
  e = E -0.0018, 0 of 8 positive.

## Differences between the lanes

- Lane A dropped vendor `META` before 2022-06-09 (an ETF near 15 dollars, not Facebook;
  Facebook is `FB` then): 2,896 trades. Lane B took medians across sources. This explains
  the small gap in matched trades; E differs by 0.0002.
- Both apply the 0.5% strike band literally: 12,265 trades serve two rows. Nearest strike
  only (lane B): E 0.688, rerun +0.00044, p 0.669.

## Sources

ADR-0343 data `/home/russell/data/index_options/raw/theta-trade-quote-calls/v20261213/`;
f from the landed option_eod exports (survivorship s1-s4, next94, next100, recon, recon2
on D:; `thetadata/parquet-v2*` on C:). Nothing dated 2023 or later was read. Scratch
scripts (lanes `fillA`, `fillB`, lead `fillL`) are not kept.
