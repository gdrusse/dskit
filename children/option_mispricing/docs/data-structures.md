# Data structures of option_mispricing

Every printout is real, read on 2026-12-16 from dates before 2024. Paths starting with `D/` are under
`/home/russell/data/index_options/`. Long numbers are rounded.

How the tables connect: **option rows** feed the **forecast**; the **cell test** says which groups of
contracts made money; the **scenarios** say which stocks move together.

## 1. Option rows (the modelling table)

- **Where:** `D/derived/ml-dataset-itm/v20261211/ob/raw/itm-dataset/<run>/payload/files/symbol=<S>/part-0.parquet`
- **One row:** one option contract as quoted at one day's close, plus how it ended.

```json
{"symbol": "NVDA", "quote_date": "2021-06-01", "expiry": "2021-06-11", "type": "put",
 "strike": 13.6875, "spot": 16.2645, "bid": 0.00525, "mid": 0.008875, "calendar_dte": 10,
 "zb": 2.75, "z": -2.9398, "itm": 0, "ST": 17.8253, "seller_loss": 0,
 "b76_iv": 0.5048, "p_flat": 0.02153, "p_smile": 0.02070, "in_cells_2022": true}
```

| Field | Meaning | In the example |
|---|---|---|
| `spot`, `strike` | stock price and strike, adjusted for later stock splits | a $13.69 put on a $16.26 stock (NVDA split later, so 2021 screens showed other numbers) |
| `bid`, `mid` | price per share; mid is halfway between bid and ask | a seller gets about half a cent a share |
| `calendar_dte` | days to expiry | 10 |
| `z`, `zb` | distance of strike from stock price in expected moves; `zb` is the middle of its half-wide bucket | about 2.9 moves below; bucket 2.5 to 3.0 |
| `ST`, `itm` | stock price at expiry; 1 if the option finished in the money | ended at $17.83, above the strike, so the put expired worthless (0) |
| `seller_loss` | 1 if the payoff exceeded what a seller got at the bid | 0, the seller kept the premium |
| `b76_iv` | yearly volatility implied by `mid` | 50% |
| `p_flat`, `p_smile` | the market's implied chance of finishing in the money, from this option alone or from all options of that expiry | about 2% |
| `in_cells_<Y>` | in a contract group admitted when scoring year `Y` | yes for 2022 |

**Watch out for:** `ST`, `itm` and `seller_loss` are only known at expiry, so they are never model inputs.
Rows with no usable volatility are null, never filled.

## 2. Forecasts

- **Where:** `D/runs/itm-forecast/v20261211/w<Y>/runs/<run>/artifacts/forecast/predictions.parquet`
- **One row:** the forecast for one option row of the scored year (696,096 rows for 2022).

```json
{"row": 159020, "quote_date": "2022-01-03", "expiry": "2022-01-14", "symbol": "AA", "type": "put",
 "db": "8-14", "in_cells_2022": 1, "itm": 0.0, "prediction": 0.03245,
 "p_flat": 0.03569, "p_smile": 0.03245}
```

**How to read it:** on 3 January 2022 the model gave this Alcoa put a 3.2% chance of finishing in the
money, and it did not (`itm` 0). For puts `prediction` is always the market's own `p_smile`; only calls get a
learned correction (locked rule, Path A0015). `db` is the days-to-expiry bucket. One row cannot show whether a forecast is good; compare
the average prediction with the average `itm` over many rows.

## 3. Cell tests

- **Where:** `/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json/w<Y>/` (`cell-tests.jsonl` all
  tests, `flagged-cells.jsonl` the ones that passed, `admitted-cells.jsonl` the ones with enough bets)
- **One row:** one stock, one contract group, one side (sell or buy), judged only on expiries before year `Y`.

```json
{"symbol": "AA", "cell": "call|8-14|2.75", "value_field": "sell", "n_stamps": 65, "exposure": 50.0,
 "mean": 0.0528, "se": 0.0129, "t": 4.10, "p_value": 0.0000208, "rejected_bh": true}
```

**How to read it:** `cell` is type, days to expiry, distance bucket. Selling Alcoa calls 8 to 14 days out
and about 2.75 expected moves away earned 0.0528 per unit of exposure over 65 weeks with a position, 4.1
standard errors above zero. `rejected_bh: true` means it still passes after allowing for the thousands of
cells tested (10% false discovery rate).

**Watch out for:** passing means "made money before year `Y`", not "will again". The flagged cells did not
beat cash when followed forward.

## 4. Joint scenarios

- **Where:** `D/runs/joint-scenarios/v20261211/w<Y>/run/final/<arm>/copula_draws.arrow`; arms `t`,
  `gaussian`, `independence`
- **One row:** one stock, with 10,000 simulated ranks. Position `k` is the same simulated day for every stock.

```text
coordinate  uniforms (first 5 of 10,000)
AAPL        [0.1404, 0.0805, 0.1408, 0.4298, 0.7219]
NVDA        [0.1213, 0.2300, 0.3112, 0.1645, 0.9659]
```

**How to read it:** a rank of 0.14 is a day worse than 86% of that stock's days. In the first simulated day
both stocks do badly, in the fifth both do well: that joint movement is what the file adds. A rank becomes a
price move only through a stock's own forecast distribution.
