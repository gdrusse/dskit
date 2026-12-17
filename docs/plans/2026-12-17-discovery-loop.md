# Discovery loop: limits and first ten ideas

**Status: approved by the owner on 2026-12-17 ("Yes").** An agent proposes, tests and discards
investment ideas on its own inside these limits. It asks only when a limit stops it.

## Data

- **Discovery: 2017-01-01 to 2023-12-31 only** (owner, 2026-12-17). Every read carries both dates.
- **Kept for later:** 2016 and earlier, and 2024-2025. Only the owner opens them. 2026 stays sealed.
- **Not all of it is fresh.** 2018-2023 has been used heavily. The SPY put test read 2008-2016, and the
  stock lanes read parts of 2024-2025. Each candidate's report says what was seen before.
- Earlier standing rules hold: the 17 doubtful stocks and alarmed batches stay out, nothing is imputed, locked
  forecasts are not retuned, closed tests are not rerun.

## One round

1. **Propose.** State who pays us and why they keep doing it. No payer, no test. Check it was not tried before.
2. **Look.** Pattern finding is free inside the discovery years, but every variant scored for profit is logged.
3. **Fix the rule.** Write one rule, its costs and its benchmark, and commit them before scoring that rule.
4. **Score.** Monthly returns after costs, 84 months. Simple rule first. Light ML or the MIO is tried only if the
   simple rule passes, or if the idea cannot exist without it (idea 10).
5. **Record.** One entry in the batch log, pass or fail.

## What makes a candidate

All of these; a candidate is a reason to look at fresh data, not proof of profit.

- **Average:** above its benchmark after costs. Market-neutral ideas are compared with Treasury bills; ideas that hold the
  market are compared with holding SPY at the same volatility.
- **Luck:** p of 0.10 or less on its own. The owner removed the correction for the number of ideas on 2026-12-17
  ("Correcting for the number of ideas tried is not necessary"). It applied to batches 1 and 2 as first reported. Every report
  now gives the number of passes that luck alone would produce beside the number found.
- **Kept by the owner the same day**, whatever their p: R01 (QQQ against SPY), R05 (10-year Treasury trend) and S09 (volume surge).
- **Robust:** still positive at twice the assumed cost, in at least 5 of 7 years, and without its best 3 months.
- **Rebuilt:** a second agent writes the program from the rule alone and gets the same trades.

**Later test:** at most three candidates, rules frozen, one look at fresh data, Holm-corrected p of 0.05 or less. Then
paper trading. Each step needs the owner's yes.

## Limits

- **Never:** orders, paid data, live quotes, deletions, Path rows, sealed dates, other sessions' work.
- **Downloads allowed:** announcement dates only, for 2017-2023, from the Federal Reserve and the SEC. Nothing else.
- **Compute:** through `storage_guard`, at most 1 GiB of new files a batch; stop when C: is under 7 GiB free.
- **Agents:** at most two at once, Opus or cheaper, Sonnet for review.
- **Files:** one log, `docs/plans/2026-12-17-discovery-batch-1.md`, with rules and results. Programs and trades go under
  `/home/russell/data`. No dskit code without an approved decision entry.
- **Stop:** after ten scored ideas (raised by the owner on 2026-12-17 to 100 more, then 500 more), or on any data doubt or refused guard. Then one short report. A new batch
  needs a yes.

## First ten ideas

| | Idea | Who pays, and why | Data held |
|---|---|---|---|
| 1 | **Lend through S&P option boxes:** four options that pay a fixed sum, held to expiry | Traders borrowing cheaply through options, above Treasury-bill rates | SPX chains |
| 2 | Hold SPY, QQQ or IWM overnight only | Dealers and day traders who will not carry risk overnight | Daily open and close; IWM to check |
| 3 | Trade stocks around month end, by how far they beat or trailed bonds | Funds that must rebalance on a date | Index and Treasury yields |
| 4 | Hold the market into Federal Reserve decisions | Investors who cut risk before the news | Index; dates to download |
| 5 | Follow large price moves after earnings, hedged with the market | Investors who react slowly | 598 stocks; dates to download |
| 6 | Buy sharp drops that had no earnings news, short sharp rises, hedged | Sellers in a hurry | As idea 5 |
| 7 | Cut market exposure when short-term fear exceeds long-term fear (VIX above VIX3M) | Not a payment: avoids risk that is poorly paid | VIX, VIX3M |
| 8 | Trade stocks drawn to heavily held strikes in expiration week | Option dealers forced to hedge | Option open interest, about 230 names |
| 9 | Hold a broad stock basket without the names whose far calls look most overpriced | Buyers of lottery-like stocks | Option and stock panel |
| 10 | **Light ML with MIO:** rank stocks monthly from held features, then choose whole positions under cost, sector and loss limits | A blend of the above; needs the optimizer | As 5, 8 and 9 |

- **Order:** 1 first, because its payoff is nearly fixed and it needs no forecast; then 2, 3, 7, 4, 5, 6, 8, 9, 10.
- **Known weak points:** 1 earns little and is a better cash account, not a strategy; 2 trades every day, so cost may
  erase it; 4 has only about 56 events; 8 and 9 are near stock rankings that already failed.
- The agent may replace an idea with a better one it finds, with the reason logged. Ten is the limit either way.
- The earlier earnings-date files are registered but not at their listed path, so idea 5 needs the dates again.
