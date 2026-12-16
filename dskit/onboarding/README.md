# dskit.onboarding

**Acquisition & Onboarding**: connectors pull data (backfill or live),
every pull lands as an immutable WORM snapshot with a Merkle manifest,
declarative JSON suites validate it, a certification records the
decision over the evidence, and publication writes a pointer manifest
into an outbox that `dskit.assets` scans and registers. Evidence lives
in a P2-local assets store governed by the built-in onboarding model —
the assets engine reused as a library, kinds as config.

Two axes ride on every record: `(effective_date, acquired_at)` — what
time the data *describes* vs when you *got* it — and **mode**
(`backfill` | `live`), a declared field with per-(source, stream, mode)
checkpoint cursors, never an inference from dates. `acquired_at` is the
pull's COMMIT instant — stamped after `read()` finishes (ADR-0079), so a
connector may date a live capture at its own clock, unfloored.

For sparse backfills over units × periods (tickers × days, stations ×
months) the **coverage ledger** (ADR-0030) is the finer primitive: a
SQLite done-set keyed `(source, stream, unit, period)` with
`fetched`/`no_data` statuses. `CoverageLedger.from_root(root)` opens it
at `state/coverage.sqlite`; `mark`/`missing`/`stale_units` drive the
backfill loop (expected periods are DECLARED by the caller — the ledger
never guesses a calendar), `audit`/`reconcile` keep it honest against
the store. Library-first: acquisition never consults it implicitly.

## The 60-second path

```bash
python -m dskit.onboarding init --root ./onboarding_root   # --backend sqlite/parquet for a tier-2 store
python -m dskit.onboarding register-source vendor --root ./onboarding_root \
    --catalog-source vendor-src --connector localfiles \
    --config '{"path": "./data", "effective_field": "date"}' --activate
python -m dskit.onboarding acquire --root ./onboarding_root \
    --source vendor --stream prices --mode backfill      # WORM snapshot + evidence
python -m dskit.onboarding watch --root ./onboarding_root \
    --source vendor --stream prices --mode live --every-seconds 60
python -m dskit.onboarding validate --root ./onboarding_root \
    --suite examples/onboarding/suite-basic.json --snapshot <vid>
python -m dskit.onboarding certify --root ./onboarding_root \
    --result <vid> --decision certified --by you
python -m dskit.onboarding publish --root ./onboarding_root \
    --dataset vendor-prices --certification <vid>        # into the outbox
python -m dskit.assets sync-published ./onboarding_root/published \
    --store ./asset_store                                # the P1 half
python -m dskit.onboarding verify --root ./onboarding_root   # tamper check
```

Exit codes: **0** ok · **3** `validate` gated `block` (a block is a
result) · **1** error (every problem listed, one per line).

## The flow, end to end

```
  register-source ---> source_config (ACTIVE)   the evidence store:
         |             read as a ref, never     every record REFS the
         v             rewritten by a pull      one before it
  +-------------+  stage -> Merkle manifest -> rename into raw/
  |   acquire   |  = THE COMMIT POINT   ---> acquisition_job, snapshot
  +-------------+  the cursor is saved LAST, after that evidence
         |
         |  empty pull: no snapshot, nothing registered — a STATE
         |  message still checkpoints, and is then the ONLY write
         v
  +-------------+  suite JSON -> failing counts -> thresholds
  |   validate  |  ---> validation_result   (ref: snapshot)
  +-------------+
         v
  +-------------+  reads the result's refs, carries the snapshot on
  |   certify   |  ---> certification   (refs: snapshot, result)
  +-------------+
         v
  +-------------+  pointer manifest: snapshot hashes, never data;
  |   publish   |  idempotent on the CERTIFICATION, not the hash
  +-------------+  ---> published_version   (ref: certification)
         v
  dskit.assets sync-published      files on disk are the only seam

  and the way OUT, for consumers of the rows themselves:
  observations/<source>/<acq_id>/<stream>.jsonl[.gz]
         `--> scan_stream(root, source, stream, key_fields=...)
              dedups bitemporally, holds the stream ONCE
```

- **the ACTIVE rule** — `find_active_source` (`acquire.py`) demands exactly
  one `active` config per alias; zero and two are both errors, never a
  guess. `register-source` is the only verb that writes one.
- **the commit point** — the rename inside `write_snapshot` (`snapshot.py`)
  makes a whole snapshot exist at once; a crash before it leaves no debris
  and re-pulls from the old cursor — at-least-once plus hash dedupe.
- **the read seam** — `scan_stream` / `stream_digest` (`observations.py`,
  re-exported from `dskit.onboarding`) is how consumers read rows back:
  bitemporal dedup, the stream held once, and a digest computed without
  ever building the whole-snapshot string. A hand-rolled glob over
  `observations/` is exactly what it replaces (ADR-0037).
- **the pin** — `OnboardingRoot.create` pins the store to `onboarding_model`
  (`default_model.py`) at init; `registry()` only reopens it, and its model
  must hash to that pin — the pin governs, not the accessor.

## Writing a validation suite

A suite is JSON — see
[`examples/onboarding/suite-basic.json`](../../examples/onboarding/suite-basic.json)
for a worked one. Each rule:
`{id, target, rule, kwargs, severity, error_if|warn_if, notes}` —
`target` is a stream; the rule produces a failing count; the threshold
(default `"!= 0"`) gates on it. Built-ins: `not_null`, `unique`,
`accepted_values`, `in_range`, `row_count`, `distinct_count`,
`bitemporal`. `distinct_count` (ADR-0084) is the cardinality rule:
`{"field": "strike", "group_by": "event", "min": 3, "max": 3}` fails one
per group whose distinct non-null `field` values fall outside the bounds
(`group_by` optional — a field name or a list — and ungrouped the whole
stream is the one group; nulls skipped). Tripped
`error` → gating `block`; tripped `warn` → `warn` (warn never blocks).
A `block` result cannot be certified — amend the suite (a new, auditable
hash) instead.

## Writing a connector

Subclass `Connector` (four verbs) and reference it as
`pkg.module:Class` in `register-source --connector` — import is
registration, no entry anywhere needed:

- `spec()` — declare config knobs default-deny; flag secrets (their
  values are env-var NAMES, resolved inside the connector — secret
  material never enters configs or hashes).
- `check(config)` — fail fast; move no data.
- `discover(config)` — `[{stream, schema, primary_key}]`.
- `read(config, streams, state, mode)` — yield plain-dict messages with
  `"protocol": 1`: `RECORD` (`stream`, ISO `effective_date`, `data`,
  optional `kind: "forecast"` to segregate declared forecasts), `STATE`
  (opaque checkpoint — "everything before this is durable"; persisted
  only after the snapshot is), `SCHEMA`, `LOG`, `ERROR`, and `FILE`
  (`stream`, POSIX-relative `relpath`, local `path` — a binary the
  platform COPIES into the snapshot at `payload/<stream>/<relpath>` as
  the message arrives, digested and verified like every payload byte;
  ADR-0082). Unknown types are skipped (forward-compat); unknown keys on
  known types are refused. Heavy imports go INSIDE `read()`.

`libs/localfiles.py` is the worked reference —
`tests/onboarding/test_localfiles.py` drives it through the whole
contract and is the conformance template for yours.

A corpus that already sits on disk as tables needs no connector code
either: the `localtables` kind (ADR-0076) reads a directory of
`parquet` / `ndjson[.gz]` / `jsonl[.gz]` files. `layout: "directory"`
makes each subdirectory a stream whose files are its shards (per-series
files become ONE stream; `stamp_stem_as` writes the series onto each
row), `layout: "file"` makes each file stem a stream; `effective_field`
+ `effective_unit` (`iso | ms | s`) name the row's instant, normalized
to UTC on the envelope and left untouched in `data`. pyarrow (the
`dskit[parquet]` extra) is imported only when a parquet shard is in
scope; `libs/localtables.py` is the knob reference.

Many APIs need no connector code at all: the `restapi` kind DECLARES a
JSON API in config — streams as endpoint paths, a dot-path to the
records, pagination (`none | cursor | page | offset`), one env-var
credential, optional server-side `since` filtering. See
[`examples/onboarding/source-restapi.json`](../../examples/onboarding/source-restapi.json)
for a worked config and `libs/restapi.py` for the knob reference.

Market-bar packs are registered as `alpaca`, `schwab` and `schwab_daily`. All emit
`bars` keyed by `(symbol, ts)` with provider-neutral OHLCV fields.
Alpaca adds trade count/VWAP; Schwab emits those fields as null and
re-requests a declared live overlap so bitemporal dedup retains the
latest evidence. Alpaca bounds the SDK's in-memory response with
`chunk_days` (default 31). Install `dskit[alpaca]` for Alpaca; Schwab
REST is stdlib-only. `schwab_positions` (ADR-0279) snapshots every linked
account's holdings as `positions` keyed by `(account, symbol, as_of)` (the
UTC day of the pull); `account` is Schwab's own `hashValue` from the
accountNumbers endpoint, so no account number is stored; the four position
numbers are required, never defaulted. The account type is not read (every
account is treated as taxable downstream) and an ETF or mutual fund's
`asset_type` is unverified until a real pull, so a consumer filtering
`EQUITY` should check it. `schwab_daily` (ADR-0279, research A0003) emits
the same `bars` stream from closed DAILY candles: `ts` is the session date
`YYYY-MM-DD` (the New York date of Schwab's 00:00 Central stamp; a stamp at or
after the 09:30 open refuses), knobs `symbols`, `start` (ISO date) and
`overlap_days` (live re-request, default 5); a session is closed only once the
pull's New York date has passed it, so today's candle is never emitted. Its
`check` reads a week of the first symbol the way `read` does (a body that is not
price history, or a malformed candle, refuses); the New York zone is built at
first use, so importing the pack needs no tz database.
`schwab_transactions` (ADR-0279, research A0004) pulls
every linked account's transactions from a REQUIRED `start` date in windows of
at most `window_days` (365, Schwab's one-year limit) as `trades` keyed by
`(account, transaction_id, symbol)`: one row per transfer item of a kept
`asset_types` (default `EQUITY`; ETFs may arrive as `COLLECTIVE_INVESTMENT`),
signed `quantity`, `price`, `amount` (the transaction's net cash, null when it
holds several kept items), dated by `trade_date` with Schwab's own `time` string
beside it (it orders a day's fills). `types` defaults to `TRADE`. Only `VALID`
transactions are trades: a PENDING or INVALID one refuses by index. Fee lines and
skipped asset types are counted in a LOG and the STATE's `last_pull`; a window at
the 3,000-transaction cap refuses as truncated; the cursor day is re-requested in
both modes, and a LOWER `start` than the last pull's (stored in the STATE) clears the
cursor and re-pulls from it. One `authorize` serves all four packs (one token
file). Transport refusals name the pack's request ("Schwab price history failed
for 'AAPL' (HTTP 404)", "Schwab daily history ...", "Schwab accounts ...",
"Schwab transactions ...").

The `polymarket` pack (ADR-0075) is keyless: Gamma `events` (one row per
market, settlement and fee fields; the cursor is recorded, never consulted —
every pull re-walks the `start`/`end` window and dedup keeps the latest,
so late resolutions land without a fresh `start`), derived
`fee_schedules`, CLOB `books`, and the pmxt `archive_hours` (needs
`huggingface_hub` + `pyarrow`; token ids declared or else resolved from the
same Gamma walk, rows keyed `(asset_id, ts, seq)` because several price-level
updates share a millisecond, and the mirror's own sync state telling a
permanent gap — skipped — from an hour not mirrored yet — retried);
`libs/polymarket.py` is the knob reference.

The `kalshi` kind (ADR-0075) pulls Kalshi's public trade API v2 for a
declared `series` basket — `markets` (the 14-field strike/status/result
row, keyed `ticker`, a deliberate full re-pull because settlement lands
after close), `candles` (`(ticker, ts)`), `fee_schedules` and `orderbooks`
(provider-shaped bids, never mirrored) — through one injectable getter with
pacing and 429/5xx retry; `libs/kalshi.py` is the knob reference.

The `kalshi_history` kind (ADR-0239) is a standalone sibling of `kalshi` for HISTORY: `markets` (adds
`expiration_value`, `settlement_ts`, `volume`), `candles` (per event, or in ticker batches; archived markets
one by one), `trades` (key `trade_id`, with `taker_side`) and `orderbooks` (adds `observed_at`). A market the
archive's own listing holds is the archive's (its live copy is dropped, whatever its settlement time); `trades`
split at the venue's `trades_created_ts`, read once per pull from `/historical/cutoff`.
`series` is required; `statuses` defaults to `settled, closed, open` (keep `closed`, or a cursor can skip a
market for good); optional `events` asks for named events only, never a series (`markets`, `candles`;
ADR-0345). A label exists only from `settlement_ts`: join on it, never on `effective_date`.
`libs/kalshi_history.py` is the knob reference.

The `cboe` kind (ADR-0182) pulls Cboe's public CDN with no credential for a
declared `symbols` list — `index_daily` (`(symbol, date)`: the daily
history CSV, `DATE,OPEN,HIGH,LOW,CLOSE` or a close-only `DATE,<SYMBOL>`,
dates emitted ISO and only after the cursor) and `option_chain`
(`(option, quote_time)`: the 15-minute-delayed chain, OCC symbols parsed
into root/expiry/right/strike, the New York `timestamp` converted to UTC,
optional `roots` allowlist and `max_dte`; current state, never
cursor-filtered) — through one injectable getter with pacing and 429/5xx
retry; `libs/cboe.py` is the knob reference.

The `optionshist` kind (ADR-0182 amendment) imports the MIT-licensed
`options-dataset-hist` end-of-day archive (SPY/QQQ/IWM, 2008-2025, yearly
Parquet) from a local copy into the SAME `option_chain` stream the `cboe`
kind records: OCC `contract_id` parsed by `cboe.parse_occ` (the archive's
expiration/type/strike columns cross-checked, never trusted), the daily
close from `underlying_prices.parquet`, `quote_time` the date's 16:00
New York close in UTC, `in_the_money` never read. `source_url`,
`source_commit` and a sha256 per file (`files`) pin the provenance; an
unpinned, missing or changed file refuses. The cursor is the last close
emitted and `max_days` bounds a pull, so repeated backfills walk the
archive in whole-day chunks; `libs/optionshist.py` is the knob reference.
Its second stream, `index_daily` (ADR-0187), is the same pinned
`underlying_prices.parquet` as one row per (symbol, date) in the `cboe`
kind's index fields plus `dividend_amount` and `split_coefficient` (None
where the archive is null); its cursor is the max date and `max_days` does
not apply.

The `predexon` kind (ADR-0075) pulls Predexon's Kalshi L2 order-book
history as one `l2_snapshots` record per sequenced snapshot, keyed
`(ticker, timestamp, sequence)`: ladders normalized to
`[[price_dollars, size], ...]` (YES bids descending, YES asks ascending),
the vendor's `best_*`/`*_depth` fields verbatim, a per-ticker
`{timestamp, sequence}` cursor, pacing and retry through injectable
seams, and the key named by `api_key_env` (default `PREDEXON_API_KEY`).
`libs/predexon.py` is the knob reference; `native_book` there projects a
record into Kalshi-native YES/NO bid ladders.

The `huggingface` kind (ADR-0082) acquires one Hugging Face hub repository
— a pretrained model, or a dataset — as a WORM snapshot: `repo_id` and
`revision` (branch, tag or commit; resolved to the commit sha at pull
time and downloaded AT that sha), optional `repo_type`, `allow_patterns`
/ `ignore_patterns`, and `token_env` (default `HF_TOKEN`; unset means
anonymous — the client is handed `token=False`, so its cached login is
never used). One stream, `snapshot`: per file a `FILE` message and an
inventory RECORD `{repo_id, repo_type, revision, commit_sha, relpath,
size, sha256}` dated at the commit. The cursor carries the whole
SELECTION — `{repo_id, commit_sha, revision, repo_type, allow_patterns,
ignore_patterns}` — so an unchanged sha is an empty pull only when the
repository and filters agree too, and a download matching NO file refuses rather than
cursoring past nothing. Cursors are per mode: pick one mode per
repository, or a `live` pull re-downloads what `backfill` already has.
Pipeline documents then pin the snapshot by its manifest hash (the
transformers pack's `transformers-encode` / `-classify` / `-forecast`,
ADR-0083) — weights enter content-addressed, never by hub name. Install
`dskit[huggingface]`; `libs/huggingface.py` is the knob reference.

The `localblobs` kind (ADR-0225) acquires files that already sit on this
machine — parquet, zip, sidecar JSON — as hashed binary artifacts instead of
rows, so a wide archive stays columnar. Knobs: `path`, a declared `as_of`
(every RECORD's `effective_date`; never read from file times, never in the
future), optional `stream` (default `files`), and `include` / `exclude` globs
over the POSIX relpath (`fnmatch`: `*` crosses `/`). Per file, in relpath order:
a `FILE` message (copied to `payload/<stream>/<relpath>`, sub-directories kept)
and an inventory RECORD `{relpath, size, sha256}`. The cursor fingerprints the
sorted `(relpath, size, sha256)` listing plus `as_of` and the selection, so an
unchanged pull is empty and a changed one re-emits EVERY file (each snapshot is
a complete inventory); an empty selection, an unreadable directory, a name the
envelope cannot carry, or a file that changes mid-pull refuses. Pick one mode
per source. Readers name the source and stream, never a directory:

```python
from dskit.onboarding import payload_files

got = payload_files("./ob", "option-archive", "files", verify=True)
got["files"]["qqq/options_2012.parquet"]   # absolute Path in the snapshot
got["sha256"]["qqq/options_2012.parquet"]  # the manifest's digest
got["manifest_sha256"]                     # the snapshot's identity — record it
```

`payload_files` resolves the latest snapshot of the source that holds files for
the stream; `verify=True` re-hashes it first and lists every drift;
`verified_payload_dir` is the same read keyed by a pinned manifest hash.
`libs/localblobs.py` and `artifacts.py` are the references.

The `httpblobs` kind (ADR-0233) is the network twin: one HTTP GET per entity
(`url_template` with `{entity}`, entities inline, from `entities_file` +
`entities_key`, or `entities_dates` `{start, lag_days}`: the UTC days from `start`, which
`backfill` pulls through `as_of - lag_days` and `live` advances through today `- lag_days`
from its own checkpoint, retrying a refused day until it is older than `give_up_days`, then recording it `absent`; ADR-0266), each response a hashed `FILE` at `relpath_template` plus an
inventory RECORD `{entity, status, http_status, relpath, size, sha256,
raw_sha256, origin, reason}`. `throttle_s`, `timeout`, `max_retries` and static
`headers` are knobs; a 4xx or a failed `transform` is a recorded `refused` row,
exhausted retries abort with no cursor. `transform` (`pkg.module:Class`) reshapes
a response in your code, `raw_relpath_template` keeps the raw bytes, and
`cache_dir` re-derives from raw responses already on disk without the network.

The `restwindow` kind (ADR-0240) declares the time-window REST that `restapi` cannot: `pagination` is `window`
(one request per `step` seconds over `[start, end)`; `max_windows` refuses rather than truncates, `lag` keeps
forming rows out, `truncated_path` refuses a vendor-cut response) or `cursor` (a token read from each response
and sent back; a short `page_size` page ends the walk). `row_fields` names positional array rows, `epoch`
writes the ISO instant from an epoch number, and one `*` in `records_path` matches a key named after the thing
asked for. No credential. Worked configs:
[`candles`](../../examples/onboarding/source-restwindow-candles.json),
[`index-series`](../../examples/onboarding/source-restwindow-index-series.json) and
[`trades`](../../examples/onboarding/source-restwindow-trades.json); `libs/restwindow.py` is the knob reference.

`libs/zipcsv.py` (ADR-0242) is an `httpblobs` `transform`, named by import path
(`dskit.onboarding.libs.zipcsv:ZipCsvToParquet`): a vendor zip of one CSV becomes typed parquet under a
`transform_params` layout (`columns`: vendor name, `output` or null to drop, `kind` `float|int|text|ts`, a `ts`
`unit`; `header`, `unique_instants`, `instant`, `max_member_bytes`). Epochs are written in milliseconds; the
block takes no `notes` (it feeds the declaration digest). Nothing registers it.

## Parquet export of committed snapshots (ADR-0265 Amendment 2)

`libs/parquet_export.py` turns every COMMITTED snapshot (no leading dot, raw manifest and observations file both
present) into one immutable `<out>/<source>/<acq_id>.parquet`, then checks it and appends a line to
`<out>/verify.jsonl`. `python -m dskit.onboarding.libs.parquet_export --export-class pkg.mod:Class --root R
--source S --stream T --out DIR [--max-snapshots N] [--params F.json]` exits 0 clean, 3 when a check alarmed
(after recording that snapshot), 1 on an error or a refusal (schema drift, an unsafe cast, an existing file made
from other content); `... verify --out DIR [--root R --stream T]` re-counts the footers, re-checks every file for date-window overlaps, lists `raw_only` snapshots and summarises each source. A subclass supplies
`schema()` and `checks()`; `libs/thetadata.ThetaOptionEodExport` is the ThetaData one (`ThetaTradeQuoteExport` for
the trade prints). The store is only read.

## OAuth authorization

OAuth config stores environment-variable names only. For Schwab, export
`SCHWAB_APP_KEY`, `SCHWAB_APP_SECRET`, `SCHWAB_CALLBACK_URL`, and
`SCHWAB_TOKEN_PATH`, then run:

```bash
python -m dskit.onboarding authorize --connector schwab --config @source.json
python -m dskit.onboarding authorize --connector schwab --config @source.json \
    --code '<complete callback URL>'
```

The first command prints the browser URL. The second atomically saves a
mode-0600 token; acquisitions refresh it automatically and fail loudly
when manual authorization is required again.

## The root layout

```
onboarding_root/
├── store/                                    # P2 evidence store (onboarding model)
├── raw/<source>/<acq_id>/                    # WORM: payload/ + manifest.json
├── observations/<source>/<acq_id>/<stream>.jsonl[.gz]  # normalized bitemporal rows
├── forecasts/<source>/<acq_id>/<stream>.jsonl[.gz]     # declared forecasts, apart
├── state/<source>/<stream>-<mode>.json       # one cursor per mode
├── state/coverage.sqlite                     # coverage ledger (ADR-0030)
└── published/<dataset>/NNNNNNNN-<hash8>.json # the outbox dskit.assets scans
```

## Compressed storage (ADR-0036)

A source opts into gzip storage through a reserved `storage` block inside
its config object — the connector never sees it:

```jsonc
"config": {
  "storage": {"payload_codec": "gzip", "observations_codec": "gzip"},
  ...connector knobs...
}
```

Both codecs default `"none"`; the codec is declared by the file
EXTENSION (`.jsonl` vs `.jsonl.gz`), never a manifest field, so
manifests, `acq_id`s, and `verify` are untouched (digests cover the
stored bytes). gzip members are written deterministically (`mtime=0`,
no filename, pinned level). Flip `payload_codec` freely — nothing
external reads bronze bytes. Flipping `observations_codec` is a
CONSUMER-VISIBLE change — but consumers that read through the seam
below are codec-blind already.

## Reading observations back (ADR-0037)

Consumers never hand-roll a glob over `observations/`. The read seam:

```python
from dskit.onboarding import scan_stream, stream_digest

records = scan_stream(root, "mysource", "bars",
                      key_fields=("symbol", "ts"),  # the dedup key
                      ts_field="ts",                # -> asof_ms, in place
                      shared_fields=("symbol",))    # heavy-repeat values
digest = stream_digest(records)                     # frozen dump recipe
```

`scan_stream` resolves either codec spelling per acquisition dir,
dedups bitemporally (latest `acquired_at` instant wins; a differing
tie at the winning instant refuses), holds the stream ONCE (the
records are the winning `data` dicts), and is loud on every corrupt or
tamper-shaped store. `stream_digest` fingerprints without ever
building the whole-snapshot string, byte-identical to
`sha256(json.dumps(records, sort_keys=True))`.

`iter_stream(root, source, stream, key_fields, fields, ...)` is the lazy sibling for a stream too large to hold: the same winner rule and intake gates, two passes, one compact entry per KEY (not per record), yields only the winners cut to `fields` (unsorted; `members=` pins the acquisitions read). Pipeline wrapper: `dskit.pipeline.libs.observations:ObservationStreamRows` (by import path).
`iter_stream_units(root, source, stream, unit_fields, fields, ...)` (ADR-0265) is for a stream whose ROW count cannot afford even a key per row: members are walked newest first, rows are never deduplicated, and a whole UNIT (`unit_fields`, e.g. a root and a date) already read from a newer member is skipped and counted, so the latest-acquired copy of each unit wins (the store's rule at unit granularity). An older copy with a different row count (a split unit) is counted as `unit_row_mismatch`. One pass, memory O(units); the returned `StreamUnits` is re-iterable and reports `members`, `rows`, `units`, `skipped_rows`, `skipped_units`, `unit_row_mismatch`. Pipeline wrapper: `dskit.pipeline.libs.observations:ObservationUnitRows`.

An acquired FILE tree (a model, ADR-0082) is read back by CONTENT:

```python
from dskit.onboarding import verified_payload_dir

files_dir = verified_payload_dir(root, manifest_hash, "snapshot")
# the snapshot is located by its manifest hash, re-hashed, and refused by
# name on any drift; load from files_dir with local_files_only=True
```

## Contents

```
dskit/onboarding/
├── __init__.py        public surface: OnboardingRoot, Connector, run_acquisition, ...
├── base.py            reuse from assets (hash, errors) + fsync durability + parse_utc
├── default_model.py   the ratified P2 model as data (hash-pinned to the ADR doc)
├── layout.py          OnboardingRoot: every path in the estate; content_token / files_token (memo keys, ADR-0236 amendment)
├── connector.py       Connector ABC, message envelope, check_config, resolve_connector
├── state.py           checkpoint cursors keyed (source, stream, mode)
├── coverage.py        CoverageLedger: the (source, stream, unit, period) done-set
├── leads.py           LeadGrid: capture instants at declared fractions of an expiring life (ADR-0075)
├── codec.py           extension-declared codecs: deterministic gzip, loud decode (ADR-0036)
├── observations.py    the read seam: deduplicated snapshots + content digest (ADR-0037); verified_payload_dir for FILE trees (ADR-0083); stream_members, the member inventory a memoized scan keys on (ADR-0187)
├── oauth.py           OAuth2 manual exchange + atomic owner-only refresh tokens
├── snapshot.py        Merkle manifests, WORM commits, verify, find-by-hash
├── acquire.py         run_acquisition: pull -> snapshot -> evidence -> checkpoint
├── artifacts.py       PinnedPayloadSource (explicit snapshot/file pins); payload_files: source + stream -> the latest snapshot's acquired files and digests (ADR-0225)
├── validate.py        ValidationSuite / Rule, the rule engine, run_suite
├── certify.py         certify: the decision over one result (block gate enforced)
├── publish.py         publish_version: pointer manifest into the outbox
├── libs/
│   ├── alpaca.py      Alpaca stock bars, option fetch + activity ranking feeds, pinned option archives
│   ├── alpaca_quotes.py  Alpaca NBBO quotes folded to one bid/ask per minute (stdlib HTTP)
│   ├── cboe.py        Cboe daily index history CSVs + delayed option chains, OCC-parsed (stdlib urllib, ADR-0182)
│   ├── huggingface.py one hub repository at a pinned commit: FILE + inventory RECORD per file (hub client inside the verbs, ADR-0082)
│   ├── kalshi.py      Kalshi trade-API v2 markets/candles/fee_schedules/orderbooks (stdlib urllib, ADR-0075)
│   ├── kalshi_history.py Kalshi history: /historical routing, event-level candles, trades, settlement fields, per-book observed_at; standalone (stdlib urllib, ADR-0239)
│   ├── httpblobs.py   one HTTP GET per entity as hashed FILEs + inventory RECORD; throttle, retry, 404 refusal, transform hook, read-through cache, advancing `entities_dates` (stdlib, ADR-0233/0266)
│   ├── localblobs.py  local files as hashed binary artifacts: FILE + inventory RECORD per file, fingerprint cursor (stdlib, ADR-0225)
│   ├── localfiles.py  reference connector: CSV/JSONL directories (stdlib)
│   ├── localtables.py parquet / newline-JSON table directories (pyarrow inside verbs, ADR-0076)
│   ├── optionshist.py options-dataset-hist EOD SPY/QQQ/IWM chain archive -> option_chain + index_daily (closes with dividends/splits, ADR-0187), sha256-pinned (pyarrow inside verbs, ADR-0182)
│   ├── parquet_export.py SnapshotParquetExport: one immutable Parquet file per committed snapshot, quality hooks, verify.jsonl, `verify` (pyarrow inside verbs, ADR-0265 Amendment 2)
│   ├── polymarket.py  Polymarket Gamma events/fee_schedules, CLOB books, pmxt hour archive (hub + pyarrow inside read, ADR-0075)
│   ├── predexon.py    Predexon Kalshi L2 order-book snapshots: paced, retried, cursored per ticker (ADR-0075)
│   ├── restapi.py     declarative REST/JSON connector (stdlib urllib, ADR-0017)
│   ├── restwindow.py  declarative time-window REST: window / cursor pagination, positional rows, epoch instants, a dynamic record key; standalone (stdlib urllib, ADR-0240)
│   ├── yahoo.py       Pinned chart arrays; YahooSplitInventory validates present/unknown split evidence
│   ├── zipcsv.py      httpblobs transform: a vendor zip of one CSV -> typed parquet under a JSON layout (pyarrow inside transform, ADR-0242)
│   ├── schwab.py      Schwab closed-minute REST bars, closed daily bars keyed by session date (`schwab_daily`) + point-in-time account positions (`schwab_positions`, ADR-0279) + account transactions as `trades` (`schwab_transactions`, ADR-0279) + OAuth refresh
│   └── thetadata.py   ThetaData daily option chains + underlying bars from a local Theta Terminal: per-root newest-first cursor, batch_units, ordered concurrency (stdlib urllib, ADR-0263); option_trade_quote: trades with their quotes for declared (root, date, expiration, right) units (ADR-0343); ThetaOptionEodExport and ThetaTradeQuoteExport (Parquet schema + quality checks)
├── watch.py           repeated finite acquisitions; first error stops
├── __main__.py        the CLI: python -m dskit.onboarding
├── README.md          this file
└── CLAUDE.md          agent orientation
```

Tests: `python -m pytest tests/onboarding -q` (purity gate, model-hash
parity with the architecture doc, connector conformance, CLI e2e through
`sync-published`). The ADR-0239/0240/0242 packs have their own suites:
`tests/onboarding/test_kalshi_history.py`, `test_restwindow.py`, `test_zipcsv.py`, with boundary pins in
`test_{kalshi_history,restwindow}_pins.py` and `test_zipcsv_golden.py` (the former child's output, frozen in `golden/`).

ADR-0213: AlpacaOptionArchiveConnector and YahooChartArchiveConnector read
SHA-256-pinned local files through PinnedArchiveConnector. No provider access.
Contracts, daily trade bars and indicative snapshots remain separate streams.
See children/stock_options/docs/plans/README.md for the tested JSON workflow.


ADR-0249: YahooSplitInventory preserves unknown versus present-empty inventory,
validates positive finite factors and unique local effective dates, and can
require one emitted bar per action. YahooChartArchiveConnector uses it before
yielding observations. A completeness declaration remains a caller assertion;
neither this validator nor the archive connector protects mixed-year JSON reads.

## Opaque JSON projection (ADR-0250)

JsonSQLProjection in libs/localtables.py runs trusted SQL over bound opaque JSON
in a fresh in-memory SQLite engine. Its JSON specification carries query, optional
parameters and optional checks (each must return one integer 1). The document
binding is reserved. Invalid/duplicate JSON, failed checks, write/attach/extension
operations and invalid output refuse. No provider or extra dependency is needed.

The recipe must explicitly project permitted fields and constrain dates inside
SQL before records enter Python. This helper does not infer a cutoff or certify
a recipe. The engine may parse excluded values internally; legacy readers are
unchanged. Use existing localblobs/localtables onboarding to publish protected
derived inputs, retaining source hashes, recipe and acquisition provenance.

~~~python
from dskit.onboarding.libs.localtables import JsonSQLProjection

reader = JsonSQLProjection({
    "query": "SELECT json_extract(:document, '$.value') AS value "
             "WHERE json_extract(:document, '$.date') < :cutoff",
    "parameters": {"cutoff": "2026-01-01"},
    "checks": ["SELECT json_type(:document, '$.date') = 'text'"]})
rows = reader.rows(b'{"date":"2025-12-01","value":2}')
# -> [{"value": 2}]
~~~

The example assumes canonical ISO dates; a production recipe must validate its
source schema/date grammar and all parallel-array identities before use.
