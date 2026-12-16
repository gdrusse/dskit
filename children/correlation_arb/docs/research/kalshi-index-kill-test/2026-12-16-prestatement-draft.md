## Question

Do Kalshi's daily S&P 500 range contracts trade far enough from the probability implied by
same-day SPXW options to profit after fees, on May 2022 to December 2023?

Status: **draft, awaiting the owner's approval.** No Kalshi pull and no test has run.

## Finding

**The test can run on history inside the allowed period; no live quote and no 2024+ data is
needed.** This replaces the forward paper test proposed on 2026-12-15, which said Kalshi's
liquid history is mostly 2024 on. That was wrong for the daily series (then `INXD`).

Checked 2026-12-16 with small requests that each named one event dated 2022 or 2023:

- Sampled mid-month days: no event from January to April 2022; events from May 2022 on, 8 to 15
  contracts each, 62,000 to 270,000 contracts traded a day. 17 of 20 sampled days from May 2022
  have an event (15 July 2022, 16 January 2023, a market holiday, and 15 September 2023 do not); August 2023 has 19 of 23
  weekdays.
- Last hour of three 2023 days: the contracts near the index have a two-sided quote in most
  minutes, median spread 1 to 5 cents. Far contracts have almost no quotes.
- The SPXW half-hour quotes already held (`index_options:raw:theta-spxw-noise-band:v20261215`,
  and the gamma store for 15:30 and 16:00) include the same-day expiry.

**Seen before the rules:** volumes, quote counts and spreads above. No result, settlement value
or profit was looked at. The October screens of this child used 2026 data and reached no
verdict on profit. The landscape survey cites a student project that found a signal in 2022,
fading by 2024.

## Rules (proposed)

- **Events:** every `INXD` event closing 2022-05-01 to 2023-12-29, 20 months. Early closes and
  days without same-day SPXW quotes are dropped and counted.
- **Probability:** from same-day SPXW bid and ask at each half hour from 10:00 to 15:30, with the
  existing `OptionPriceCDF` and `CurveBinaryFairValue`. No bracketing strikes: no trade.
- **Kalshi price:** the 1-minute candle that ended by that time decides; the fill is the quote in
  the candle one minute later, at the ask to buy YES and at 1 minus the bid to buy NO.
- **Simple rule (judged):** buy when the probability beats the price by more than the fee plus 2
  cents. One contract, at most one position per contract a day, the first time it qualifies,
  held to settlement.
- **Fee:** 0.07 x P x (1 - P) per contract, rounded up to the cent. The fee in force in
  2022-2023 is unverified; this is the current general rate.
- **Lead:** mean monthly net profit per dollar paid above 0, with two-sided sign-flip p at or
  below 0.10 over the 20 months. A month without trades counts as 0.
- **Light ML:** a logistic correction of the probability, refitted monthly on earlier months only,
  scored from month 7. **MIO:** whole contracts across the day's ranges under a capital limit and
  a worst-case loss cap. Each replaces the simple rule only if its paired monthly gain over it is
  above 0 with p at or below 0.10 on the same months. Neither can rescue a failed simple rule.
- **Description only:** Brier score against the Kalshi mid; margins of 0 and 4 cents; by hour;
  by year; fills at the same candle.
- **If a lead:** a forward paper test on live quotes from 2027-01-04, with the owner's approval.
  **If not:** the Kalshi S&P lane closes.

## Limits

Candles carry no depth, so the result is per contract and says nothing about size. Power was not
computed. The margin and the fee rounding are choices made before any outcome was seen.

## Needed before a run

1. The owner's approval of these rules and of one small Kalshi pull.
2. A date bound on the `kalshi_history` connector's market listing: today it lists a whole
   series, 2024 onward included, which the seal forbids (`close_window` bounds trades only).
   A decision-log entry first.

## Sources

`docs/plans/2026-10-07-implementation-plan.md`, `docs/research/landscape/2026-10-07-correlation-arbitrage-survey.md`,
the two memos of 2026-10-19; Kalshi trade API v2 `/historical/markets` and
`/historical/markets/{ticker}/candlesticks`. Probe scripts not kept.
