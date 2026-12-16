# Data structures of correlation_arb

Every printout is real, read on 2026-12-16, and all describe one day: 15 June 2023, when the S&P 500 closed at
4,425.84. `D/` is `/home/russell/data/correlation_arb/`.

How the tables connect: a **contract** says what pays, **candles** say what it cost each minute, and **option
quotes** give a second opinion on the same outcome.

## 1. Kalshi contracts

- **Where:** `D/raw/kalshi-index-2022-2023/v20261216/ob/observations/kalshi-index-2022-2023/<pull>/markets.jsonl.gz`,
  the row under `data`
- **One row:** one yes-or-no contract on where the index closes on one day.

```json
{"ticker": "INXD-23JUN15-B4437", "event_ticker": "INXD-23JUN15", "strike_type": "between",
 "floor_strike": 4425.0, "cap_strike": 4449.99, "yes_sub_title": "4,425 to 4,449.99",
 "open_time": "2023-06-14T20:00:00Z", "close_time": "2023-06-15T20:00:00Z",
 "settlement_ts": "2023-06-16T01:01:00.351987Z", "result": "yes", "expiration_value": 4425.84,
 "volume": 66003.0, "last_price": 0.78, "yes_bid": 0.89, "yes_ask": 0.99}
```

| Field | Meaning | In the example |
|---|---|---|
| `event_ticker` | the day; its 8 to 15 contracts cover every possible close | 15 June 2023 |
| `strike_type`, `floor_strike`, `cap_strike` | which closes pay: `between` the two, `greater` than the floor, `less` than the cap | 4,425 to 4,449.99 |
| `yes_sub_title` | the same range as text | matches the fields |
| `result` | which side was paid $1 | `yes`: 4,425.84 is inside the range, by 84 cents |
| `settlement_ts` | when the result became known (UTC) | that evening in New York |

**Watch out for:** contracts before 21 December 2022 have no range fields, so the text is used.
`expiration_value` is usually empty. `last_price`, `yes_bid` and `yes_ask` are final values, known only after the
close: never use them to decide a trade.

## 2. Kalshi one-minute candles

- **Where:** the same store, `candles.jsonl.gz`
- **One row:** one contract during one minute.

```json
{"ticker": "INXD-23JUN15-B4437", "ts": 1686855600, "yes_bid_close": 0.66, "yes_ask_close": 0.69,
 "open": 0.67, "high": 0.69, "low": 0.67, "close": 0.69, "mean": 0.6825,
 "volume": 533.0, "open_interest": 14046.0}
```

**How to read it:** `ts` is the second the minute ends, here 15:00 New York. At that moment YES could be bought
for 69 cents or sold for 66, so the market put the chance of closing in the range at about 67%. Buying NO costs
1 minus the bid, 34 cents. `open` to `mean` are prices of trades that happened in the minute, `volume` the
contracts traded, `open_interest` the contracts then outstanding.

**Watch out for:** a minute with nothing to report has no row, so look for the exact minute and never carry an old
price forward. Candles do not say how many contracts were offered at the price. An `INXD` event can hold
contracts whose ticker starts with `INXW` or `INXM`; group by the contract's `event_ticker`, not by its name.

## 3. S&P 500 options expiring the same day

- **Where:** `D/derived/spxw-same-day-quotes/v20261216/quotes.parquet`, kept from the two SPXW stores under
  `index_options`
- **One row:** one option's best bid and ask at one half hour.

```text
date        time_of_day  strike   right  bid    ask    timestamp
2023-06-15  15:00:00     4425.0   call   13.80  14.30  2023-06-15T14:59:59.601
2023-06-15  15:00:00     4425.0   put     1.65   1.75  2023-06-15T14:59:59.931
2023-06-15  15:00:00     4450.0   call    1.55   1.65  2023-06-15T14:59:59.931
2023-06-15  15:00:00     4450.0   put    14.00  14.40  2023-06-15T14:59:59.373
```

**How to read it:** prices are in index points, times are New York. The call is worth 12.35 more than the put at
4,425, so the index stood near 4,437. `timestamp` is when that quote was last updated, here under a second before
15:00.

**From options to a probability:** the 4,425 call costs 14.05 and the 4,450 call 1.60 (midpoints), a drop of 12.45
over 25 points. The ratio, 0.50, is roughly the chance of closing above the middle of the range. Doing this
strike by strike gives the chance of each range, which is compared with Kalshi's price.
