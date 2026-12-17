## Question

Does offering a price and waiting on Kalshi's daily S&P 500 contracts, instead of paying the asking price,
profit after fees, on May 2022 to December 2023?

Status: **rules fixed on 2026-12-17, committed before any fill or profit of this rule was computed.** The owner
approved the idea, the one file and finishing the work ("Sure. Let's finish this all and wrap").

## Finding

**No lead. By the rules below, the Kalshi S&P idea closes for both ways of trading.**

| Measure | Result | Needed |
|---|---|---|
| Mean monthly net return per dollar paid | +2.2% | above 0 |
| Two-sided sign-flip p, 20 months | 0.55 | 0.05 or less |
| Trades; paid; net | 836; $395.23; +$3.77 | |
| Months above 0 | 13 of 20 | |

- **Why it fails: the fills come when we are wrong.** Filled orders earned 0.5 cents a contract. The 613 orders that
  never filled would have earned 12 cents. Filled orders won 47.7% of the time at an average price of 47.3 cents,
  where the options said 51.5%.
- **Year:** 2022 +$2.64 on 356 trades; 2023 +$1.13 on 480.
- **Side:** YES +$2.92 on 393 trades; NO +$0.85 on 443.
- **Description only, none a lead:** maker fee 0.0175 +0.9% a month (p 0.84); no margin +1.3% (p 0.66); 4-cent margin
  +7.3% (p 0.30); trades exactly at our price counted +2.4% (p 0.54).
- **Light ML and the MIO were not run:** the rules allow them only after a pass.
- **Checks:** a second program, written from the rules alone, gives the same 836 trades in minute, side, price and
  result. It placed one order fewer, never filled, because it needs both quotes a minute later. Three fills were
  traced to the raw rows.
- **Limits:** only a gain of roughly 8% a month or more could have been shown, so this is "not proven", not "proven
  zero". Our orders are assumed not to change anyone's behavior. The probability is up to 30 minutes old at the fill.
- **Fee history found on the way:** Kalshi announced half fees for S&P contracts from 22 September 2022
  (https://news.kalshi.com/p/were-halving-the-fees, read as a search extract). The first test charged the full fee
  throughout; its half-fee variant also failed (p 0.86).
- **Evidence:** `/home/russell/data/correlation_arb/runs/kalshi-index-maker-test/v20261217/`.

## Seen before the rules

This is a **second try on the same 20 months**. Known from `../kalshi-index-kill-test/2026-12-16-results.md`: paying
the ask made +3.3% a month, p 0.63; 2022 gained and 2023 did not; options and Kalshi differ by 2.6 cents on average.
So the bar is p 0.05, not 0.10. No waiting order has been simulated.

## Rules

Everything not named here is as in `../kalshi-index-kill-test/2026-12-16-prestatement-draft.md`: events, dropped
days, option curve, probability, contract shapes, payoff, months.

- **Decision:** each half hour from 10:00 to 15:30, on the Kalshi candle ending that minute, which needs both a bid
  and an ask strictly between 0 and 1, the bid below the ask.
- **Our price, YES side:** one cent above the best bid; if that would reach the ask, the best bid itself. **NO side:**
  offer to sell YES one cent below the ask, or at the ask if that would reach the bid.
- **Order:** placed if the probability beats our price by more than the fee plus 2 cents. If both sides
  qualify, the larger edge; on a tie, YES. One contract, at most one position per contract a day, held to settlement.
- **Placed one minute later:** the candle ending then must exist, with the opposite quote present and still beyond
  our price. Otherwise no order at that half hour.
- **Life:** the candles ending 2 to 30 minutes after the decision. Then it is cancelled and the next half hour decides.
- **Fill:** only when a candle with volume shows a trade strictly beyond our price: `low` below it for YES, `high`
  above it for NO. The fill is at our price, never better. A trade exactly at our price does not count.
- **Fee:** 0 for waiting orders. The Kalshi paper below describes its fees before 2025 as charged to takers and not to makers.
- **Lead:** mean monthly net profit per dollar paid above 0, two-sided sign-flip p at or below 0.05 over 20 months.
  A month without fills counts as 0.
- **Light ML and MIO:** only if the simple rule passes, under the first test's terms.
- **Description only:** a maker fee of 0.0175 x P x (1 - P) rounded up to the cent; margins of 0 and 4 cents; trades
  exactly at our price counted as fills; by year and side; the payoff of orders that never filled.
- **If not a lead:** the Kalshi S&P idea closes for both ways of trading, with no third rule on these months.

## Sources

The notes above; Bürgi, Deng, Whelan, https://www2.gwu.edu/~forcpgm/2026-001.pdf (fees before 2025).
