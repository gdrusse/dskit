# RE-ENTRY — correlation_arb

Updated: 2026-12-17 by Claude Fable 5.2 (both Kalshi S&P tests closed). Rewritten whole at every `/wrap`; the note
this replaced is at the top of `docs/archive/re-entry/correlation_arb.md` (dskit repo).

## Now

- The child landed on main 2026-10-09 (Stage-0 source configs on existing
  packs, survey, inventory, staged plan) with five additive dskit modules:
  `pipeline/binary_decisions.py` + `libs/binary_market_rows.py` (ADR-0256);
  `pipeline/digital_bounds.py`, `pipeline/binary_curve.py`,
  `libs/binary_coherence.py` (ADR-0257). No existing dskit code changed.
- Owner rulings 2026-10-09: a one-sided quote stays in its relations with fair
  value `None` and status `bad_quote`; projection `min_spread` is in [0.01, 1]
  and every projection is certified by a duality-gap bound, refused above 1e-2.
- Final candidate `93f81a31`: correctness lens 0 Critical / 0 Major / 2 Minor /
  3 Nit; tests lens 0 / 0 / 6 / 6. Child suite 67 passed, 9 skipped. Nothing is
  pulled beyond Stage 0.
- **Kalshi S&P kill test (2026-12-16): no lead, idea closed by its approved rules.** +3.3% a month per dollar paid
  over 20 months, p 0.63 against the 0.10 set beforehand; 358 trades, two independent programs agree. Light ML and
  the MIO were not run: they cannot rescue a failed simple rule. Low power: not proven, rather than proven zero.
  `docs/research/kalshi-index-kill-test/2026-12-16-results.md`.
- **Waiting-order test (2026-12-17): no lead, so the idea is closed for both ways of trading.** Offering a price instead
  of paying the ask made +2.2% a month, p 0.55 against 0.05; 836 trades, two programs identical. Orders fill mostly
  when we are wrong: 0.5 cents earned on filled orders, 12 cents missed on the rest.
  `docs/research/kalshi-index-maker-test/2026-12-17T180625Z-waiting-orders.md`.
- The data is held: Kalshi `INXD` markets and 1-minute candles and same-day SPXW half-hour quotes, both May 2022 to
  December 2023 (`docs/data-structures.md`).

## Next

Nothing is authorized. The owner picks the next idea; its rules are written and approved before data.

## Blocked / owner decisions

Open minors (full ledger in ADR-0257): the certificate rarely refuses a correct
solve (3 in 16k worlds with one-sided members) and a refused projection loses
the LP verdict; `FeeColumns` uses the newest schedule and treats a missing lag
as 0 (look-ahead-optimistic); inclusive end stamps read up to one stamp unit
ahead; `CurveSurvival` crashes on log-axis underflow; test gaps (relation index
after a skip, `by_status`, leg-order determinism).

## Read first

- `docs/plans/2026-10-07-implementation-plan.md`
- `README.md`
- ADR-0256 and ADR-0257 in `docs/architecture/decision-log.md`

## Do not

- Try a third Kalshi S&P rule on May 2022 to December 2023: two have failed on those months.
- No trading, no live orders; Stage 0 pulls only what its configs declare.
- Request, read or decode nothing dated 2024 or later: the three `source-kalshi-history-*index` configs list whole
  series and must not be run; name events instead (ADR-0345). No live quotes without the owner's approval.
