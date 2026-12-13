# Four ways to trade the flagged cells, on capital: results

## Question

Under the rules of `2026-12-13-capital-angles-prestatement.md`, does any book earn more
than cash on its capital?

## Method

Four lanes, each run by Claude Sonnet 5.5 and rebuilt independently by a second Claude
Sonnet 5.5 skeptic from the note and the rows. All four skeptics agree with every
headline number; no Critical or Major finding. The lead (Claude Fable 5.2) rebuilt the
entry rows (413,088 put snapshot rows 2018-2023) and recomputed B0 and B2 per quarter;
the values match to the printed digits. A mean below zero cannot be a lead, so the Holm
step changes no verdict.

## Finding

Rate per quarter on capital, excess over cash, judged on 2020Q1-2023Q4 (calls
2020Q1-2022Q4).

| Book | Entries judged | Mean excess | p | Quarters above cash | Worst quarter | Against the plain book | Result |
|---|---|---|---|---|---|---|---|
| B0 plain puts | 238,028 | -0.0105 | 0.21 | 8 of 16 | 2020Q1 -0.086 | - | not a lead |
| B1 put spread | 158,785 | -0.2088 | 0.0007 | 2 of 16 | 2020Q1 -0.742 | -0.1973 (p 0.0003) | not a lead, worse |
| B2 index hedge | 238,028 | -0.0145 | 0.0037 | 4 of 16 | 2021Q4 -0.063 | -0.0040 (p 0.33) | not a lead |
| B3 exit at 3 times | 238,028 | -0.0145 | 0.016 | 5 of 16 | 2020Q1 -0.055 | -0.0040 (p 0.19) | not a lead |
| C0 far calls | 61,251 | -0.0007 | 0.52 | 5 of 12 | 2022Q4 -0.009 | - | not a lead |
| C4 far calls, forecast below market | 54,390 | -0.0011 | 0.28 | 5 of 12 | 2022Q4 -0.009 | -0.0004 (p 0.0005) | not a lead, worse |

- **B0.** Mean rate -0.0060 a quarter against cash +0.0045 (about -2.4% a year against
  +1.8%). Good quarters pay 0.3% to 2.7% of capital; the bad ones cost 2.2% to 8.3%
  (2020Q1, 2021Q4, 2022Q1 to Q3). In 2018-2019, the years that chose the cells, it is
  above cash in 8 of 8 quarters (mean excess +0.0061). In 2023 the rate is positive in
  all four quarters and below cash in three.
- **B1.** A third of the sold puts have no strike to buy (48% at zb 2.25, all at 2.75).
  Where one exists, 28% of spreads have a credit at or below zero at bid and ask. The
  bought wing costs more than the protection returns.
- **B2.** The hedge cut 2020Q1 (-0.083 to -0.058) and 2022Q2, and cost in most rising
  quarters. It did nothing for 2021Q4 (-0.061 to -0.063): that loss was in the flagged
  stocks, not in the index.
- **B3.** 29.8% of entries exit, on average three sessions after entry; 108,686 of
  118,700 exits would have expired worthless. With `ask = 2 * mid - bid` the trigger
  fires on wide quotes (mean exit ask 9.5 times the entry bid). The rule as written
  mostly turns kept premium into a loss.
- **Calls.** 85% of the far calls have the forecast below the market, so the filter
  removes little, and what it removes was profitable: C4 is below C0 in all 12 quarters.
  The forecast's log-loss gain on these calls does not turn into profit.
- Restricting to high-volatility stocks (description only) leaves every sign unchanged
  (B0 mean excess -0.0098).
- Deviation common to all lanes: the note says "per stock expiry"; the lanes used the
  copula's one calendar of sessions, which reproduces its snapshot counts (168, 171,
  168, 156). The per-stock reading was also run by three skeptics and one run lane and
  moves no sign (B0 excess -0.01052, p 0.209).
- The snapshot anchor from the earlier note (355,301 rows, premium 321,145) is
  approximate: the lanes get 355,339 rows and premium 320,984 (0.05% apart). The gap is
  not explained.

## Gate

No book is a lead. By the stated gate, an optimizer is not worth designing on this set
of cells; the next work is the choice of cells.

## Reading (the lead's, after the results)

Cells flagged on the years they were chosen from earn above cash in every quarter of
those years and in half the quarters afterwards. That pattern raises the question the
screen cannot answer: whether being flagged carries any information about the next
year, compared with admitted cells that were not flagged.

## Sources

- Rules: `2026-12-13-capital-angles-prestatement.md` (this folder), `main` at `7a849de1`.
- Dataset, predictions and SPY bars as listed there.
- Scripts and per-quarter tables (scratch, not kept): session scratchpad `tests/b01`,
  `b2`, `b3`, `c4`, and the lead's `tests/lead_b.py`.
