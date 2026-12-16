# Data structures of yourproject

> Template: replace every section with this child's own tables. One section per table or file the child
> reads or writes, each with the same four parts: where it is, what one row is, an actual printout, how to
> read it. Print real rows from dates the child may read; mark a made-up row "synthetic".

## Samples

- **Where:** `ob/observations/mysource/`, written by `acquire` with `configs/source-sample.json`.
- **One row:** one reading on one day.

Printout (synthetic, from `SampleConnector`'s shape):

```json
{"id": "sample-0000", "day": "2026-01-01", "value": 10.0}
```

| Field | Meaning | How to read the example |
|---|---|---|
| `id` | the reading's unique name | the first sample |
| `day` | the day it was measured | 1 January 2026 |
| `value` | the reading, in the source's unit | 10.0 |

**Watch out for:** missing values, units, adjusted prices, and when the value became known.
