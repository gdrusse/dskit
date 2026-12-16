# Data structures of options_mio

Every printout is real, read on 2026-12-16 from dates before 2024. `IO` is `children/index_options`; `D/` is
`/home/russell/data/index_options/`. Tables 2 to 4 are from a past run whose method is not endorsed: they
show the shape, not a result to copy.

How the tables connect: **scenarios** go into the solver, it chooses **orders**, filled orders become
**trades**, and trades move the **daily account**.

## 1. Scenarios (input)

- **Where:** `D/runs/joint-scenarios/v20261211/w<Y>/run/final/<arm>/copula_draws.arrow`
- **One row:** one stock, with 10,000 simulated ranks. Position `k` is the same simulated day for every stock.

```text
coordinate  uniforms (first 5 of 10,000)
AAPL        [0.1404, 0.0805, 0.1408, 0.4298, 0.7219]
NVDA        [0.1213, 0.2300, 0.3112, 0.1645, 0.9659]
```

**How to read it:** a rank of 0.14 is a day worse than 86% of that stock's days. To value a position, each
rank is turned into a stock price with that stock's forecast, then into the option's payoff, giving one
profit per simulated day. The solver works on that list of profits.

## 2. Orders and fills (what the solver chose)

- **Where:** `IO/docs/reports/mio-2021q2-q4-walkforward-20261101/q2/orders-and-fills.csv`
- **One row:** one contract line of one chosen position.

```text
method                date        symbol  expiry      right  strike  side  selected  filled  fill_price  fill_date   rejection_reason
w1_003_shock10_lp     2021-04-01  DKS     2021-05-21  call   85.0    buy   5         5       2.6         2021-04-05
w1_003_shock10_lp     2021-04-01  PBR     2021-05-21  put    8.0     sell  8         0                   2021-04-05  missing_fill_quote
```

(`selected` and `filled` shorten `selected_quantity` and `filled_quantity`.)

**How to read it:** decided on 1 April, traded at the next session's quotes on 5 April. The first line bought
5 calls at $2.60 a share, $1,300 in all. The second was chosen but never traded because no quote existed.

**Watch out for:** a chosen order is not a trade. Count only `filled_quantity`.

## 3. Trades (what happened)

- **Where:** the same folder, `trades.csv`
- **One row:** one filled position, held to expiry.

```text
decision_date 2021-04-26   fill_date 2021-04-27   close_date 2021-04-30   symbol C   status filled
legs          [{"right": "put", "strike": 71.0, "sign": 1, "quantity": 1, "price": 0.5, "fill_price": 0.25}]
premium -25.00   fees 0.65   max_loss 25.65   pnl -25.65
```

**How to read it:** `sign` 1 is bought, -1 is sold. One Citigroup $71 put cost $0.25 a share, times 100
shares, plus a $0.65 fee. It expired worthless, so the loss is the full $25.65. `price` is what the solver
saw when deciding and `fill_price` what was paid a day later.

## 4. Daily account

- **Where:** the same folder, `daily-account.csv`
- **One row:** one method's account at the end of one day.

```text
date        cash      equity   reserve  realized  drawdown   open_ids
2021-04-01  10000.00  10000.00 0        0.0        0.0       []
2021-04-05   8696.75   9934.25 1303.25  0.0       -0.00657   ["2021-04-01:DKS:2021-05-21"]
```

**How to read it:** the DKS purchase took $1,300 plus $3.25 of fees out of cash. `equity` counts the open
position at its current price, so the account is down $65.75 (0.66%) although nothing is `realized` yet.

**Watch out for:** `contributions` grows when money is added (to $16,000 in that quarter). Judge profit against
it, not against the first day's $10,000.
