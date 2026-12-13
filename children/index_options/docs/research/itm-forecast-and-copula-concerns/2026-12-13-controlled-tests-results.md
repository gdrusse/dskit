# Controlled tests of the raw-row probe: results

## Question

Which patterns of `2026-12-12-raw-row-probe.md` hold under the rules fixed in
`2026-12-12-controlled-tests-prestatement.md`?

## Method

Four lanes, one per test: Claude Opus 5.5 ran each from the rows; a Claude Sonnet 5.5
skeptic rebuilt each from the note and the rows with its own script and read the run
lane's code. All four skeptics agree with the numbers and the verdicts; no Critical or
Major finding. The lead (Claude Fable 5.2) recomputed Test 1 (R2, R4, R5, C1 and the
Holm step) from the dataset and got the same values to four decimals.

## Finding

**Test 1, selection rules (12 unseen quarters: 2018Q1-2019Q4, 2023Q1-2023Q4; 2,099,081
flagged puts, 664,015 flagged calls).** Difference = kept rows' mean `v` minus all
flagged rows' mean `v`, per cent of spot.

| Rule | Kept share | Mean difference | p | Holm p | 2023 mean | 2020-2022 mean (description) | Result |
|---|---|---|---|---|---|---|---|
| R1 market volatility | 0.78 | +0.025 | 0.151 | 0.30 | +0.038 | -0.005 | fail |
| R2 stock volatility | 0.48 | +0.060 | 0.015 | 0.076 | +0.061 | +0.001 | pass |
| R4 no far tail | 0.63 | +0.116 | 0.019 | 0.076 | +0.063 | -0.102 | pass |
| R5 no run-up | 0.44 | +0.027 | 0.096 | 0.29 | -0.007 | -0.086 | fail |
| C1 no wide-quote calls | 0.76 | +0.023 | 0.60 | 0.60 | -0.103 | +0.076 | fail |
| R3 stricter cells (2023 only) | 0.46 | -0.052 | - | - | -0.052 | +0.130 | description |

- Payoff over premium, kept against all, unseen quarters: R2 0.339 against 0.368; R4
  0.389 against 0.368.
- Reading of the two passes (the lead's, after the result): both are thin (Holm 0.076
  against 0.10), and neither helped in 2020-2022, the years with the losses. R4 keeps
  the options with more premium per unit of spot, so it raises mean `v` in calm quarters
  and lowers it in falling ones (-0.102 in 2020-2022; 2023Q3 -0.226) and does not lower
  payoff over premium. The measure `v` rewards premium size in calm years; that is a
  weakness of the pre-stated measure, not evidence for R4. R2 is the only rule whose
  payoff over premium is also better in both periods (2020-2022: 1.129 against 1.185).
- R1, the rule built from the strongest pattern of the probe, is not confirmed. On
  2020-2022 it would have kept 99.5% of days, so it could not have avoided those losses.
- Stricter cells were not better in 2023.

**Test 2, the call gain (414,351 calls, zb at or above 1.5, 12 quarters 2020-2022).**
Forecast log loss minus the market's, mean per quarter: against the mid -0.00743
(p 0.0005, 12 of 12 quarters); against the bid -0.00229 (p 0.038, 8 of 12); against the
ask -0.01364; against the mid on tight quotes -0.00589 (p 0.0005, 12 of 12). Under the
stated bar the gain is real. Against the bid it is about a third of the gain against
the mid and is absent in 2022 (+0.0007 pooled). The stored `p_flat` was reproduced
exactly from the mid on 42,262,920 rows.

**Test 3, corporate actions (5,360,195 flagged rows 2018-2023).** No row is above the
0.02 bar (largest 0.0094). The test cannot detect a defect in this data: `spot` and `ST`
are the adjusted closes themselves. DWDP's strikes, spot and final price all sit on the
adjusted scale; whether its bid was rescaled the same way is not known and needs a check
against the raw chain. Found beside it: 151 rows in 14 stocks whose close is missing at
expiry (13 stopped trading before expiry: S, ETFC, ATVI, APC, ESRX, RTN, FIT, AET, CY,
GG, ATHN, LB, HZNP; ICPT has a one-day gap); their `ST` is the last close. Removing
them moves 2020-2022 payoff over premium from 1.1827 to 1.1826.

**Test 4, worst-case level (336 snapshots of 2018-2019).** No breach; the largest
realized over level is 0.098 (2018-11-30, expiry 2018-12-21). 2020-2023 from the same
script: one breach, 1.1316 (2020-02-14, expiry 2020-03-20); next largest 0.91. The
level holds, and it is loose: 22 to 38 times the premium per quarter (29.3 pooled
2018-2019, 27.9 pooled 2020-2023).

## Corrections to the probe note

- The 2020 count of flagged rows with a prediction is 1,358,830; the probe's 1,358,832
  came from two rows matched twice in a join. No headline number moves.

## Reading

No selection rule tested here rescues selling the flagged cells. Volatility timing and
stricter cells are not confirmed; picking high-volatility stocks helps a little. The
call correction is real but small. The worst-case level is safe and expensive: capital
set by it earns premium of about 1/28 of the capital per expiry at best. The open
question is unchanged and sharper: whether the flagged cells earn on capital at all
once a cap of this kind is applied.

## Sources

- Rules: `2026-12-12-controlled-tests-prestatement.md` (this folder), `main` at `77e98f32`.
- Dataset, predictions, closes, cell tests and copula runs as listed in the probe note.
- Scripts and per-quarter tables (scratch, not kept): session scratchpad `tests/t1..t4`.
