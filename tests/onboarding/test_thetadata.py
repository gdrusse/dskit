"""libs/thetadata.py: ThetaData daily option chains through the connector contract.

No network and no waiting: the getter and sleeper are injected, so request
shaping, retry, the 570 split, merge, cursor and ordering all run for real
against a scripted terminal.
"""

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from dskit.assets.base import AssetError
from dskit.onboarding import OnboardingRoot, check_config, check_message, resolve_connector
from dskit.onboarding.libs.thetadata import (
    OPTION_EOD_STREAM,
    OPTION_QUOTE_AT_STREAM,
    OPTION_TRADE_QUOTE_STREAM,
    TRADE_QUOTE_FIELDS,
    OPTION_FIELDS,
    OPTION_KEY_FIELDS,
    UNDERLYING_STREAM,
    ThetaDataConnector,
    ThetaTradeQuoteExport,
    urllib_get,
)

BASE = "http://127.0.0.1:25503"
CONFIG = {"symbols": ["AAA"], "start": "2025-01-02", "end": "2025-01-07"}
# 2025-01-02 Thu, 03 Fri, 04 Sat, 05 Sun, 06 Mon; end is exclusive.
DATES_DESC = ["2025-01-06", "2025-01-03", "2025-01-02"]


def eod_row(expiration="2025-02-21", strike=100.0, right="CALL", **extra):
    row = {
        "symbol": "AAA", "expiration": expiration, "strike": strike,
        "right": right, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5,
        "volume": 10, "count": 3, "bid": 1.4, "ask": 1.6,
        "delta": 0.5, "implied_vol": 0.3, "underlying_price": 100.0,
    }
    row.update(extra)
    return row


def oi_row(expiration="2025-02-21", strike=100.0, right="CALL", oi=7):
    return {"symbol": "AAA", "expiration": expiration, "strike": strike,
            "right": right, "open_interest": oi}


class Terminal:
    """A scripted Theta Terminal: (path, date) -> rows, or a status."""

    def __init__(self):
        self.chain = {}      # (path, "YYYYMMDD") -> rows
        self.status = {}     # (path, "YYYYMMDD") -> list of statuses to serve first
        self.expirations = ["2025-02-21"]
        self.stock = {}
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, url, params, timeout):
        path = url[len(BASE):]
        with self.lock:
            self.calls.append((path, dict(params)))
        day = params.get("date") or params.get("start_date")
        queue = self.status.get((path, day))
        if queue:
            with self.lock:
                code = queue.pop(0)
            if code != 200:
                return code, {"Retry-After": "2"} if code == 429 else {}, b"x"
        if path == "/v3/option/list/expirations":
            return 200, {}, json.dumps(
                [{"symbol": "AAA", "expiration": e} for e in self.expirations]
            ).encode()
        if path == "/v3/stock/history/eod":
            return 200, {}, json.dumps(self.stock.get(params["symbol"], [])).encode()
        if path == "/v3/stock/list/symbols":
            return 200, {}, b'[{"symbol": "AAA"}]'
        rows = self.chain.get((path, day))
        if rows is None:
            return 472, {}, b"No data"
        if params.get("expiration") not in ("*", None):
            rows = [r for r in rows if r["expiration"] == params["expiration"]]
        return 200, {}, json.dumps(rows).encode()


EOD = "/v3/option/history/greeks/eod"
EOD_FREE = "/v3/option/history/eod"
OI = "/v3/option/history/open_interest"


def connector(terminal, sleeps=None):
    waits = [] if sleeps is None else sleeps
    return ThetaDataConnector(getter=terminal, sleeper=waits.append)


def pull(conn, config=CONFIG, streams=(OPTION_EOD_STREAM,), state=None):
    messages = list(conn.read(config, list(streams), state or {}, "backfill"))
    for message in messages:
        check_message(message)
    records = [m for m in messages if m["type"] == "RECORD"]
    final = [m for m in messages if m["type"] == "STATE"][-1]["state"]
    return records, final


def populated():
    t = Terminal()
    for day in ("20250106", "20250103"):
        t.chain[(EOD, day)] = [eod_row(), eod_row(strike=105.0, right="PUT")]
        t.chain[(OI, day)] = [oi_row(), oi_row(strike=105.0, right="PUT", oi=9),
                              oi_row(strike=110.0, oi=4)]
    return t


def test_spec_is_default_deny_and_registered():
    conn = ThetaDataConnector()
    check_config(conn, CONFIG)
    with pytest.raises(AssetError):
        check_config(conn, {**CONFIG, "surprise": 1})
    with pytest.raises(AssetError):
        check_config(conn, {"symbols": ["AAA"], "start": "2025-01-02"})
    assert resolve_connector("thetadata") is ThetaDataConnector
    assert not any(k.get("secret") for k in conn.spec()["params"].values())


@pytest.mark.parametrize("bad", [
    {"symbols": []},
    {"end": "2025-01-02"},
    {"concurrency": 9},
    {"concurrency": 0},
    {"batch_units": 0},
    {"greeks": "yes"},
])
def test_bad_knobs_refuse(bad):
    with pytest.raises(AssetError):
        ThetaDataConnector().resolve_knobs({**CONFIG, **bad})


def test_discover_names_streams_and_keys():
    found = {s["stream"]: s for s in ThetaDataConnector().discover(CONFIG)}
    assert set(found) == {OPTION_EOD_STREAM, UNDERLYING_STREAM, OPTION_QUOTE_AT_STREAM,
                          OPTION_TRADE_QUOTE_STREAM}
    assert found[OPTION_EOD_STREAM]["primary_key"] == list(OPTION_KEY_FIELDS)


def test_records_merge_eod_and_open_interest_newest_first():
    records, state = pull(connector(populated()))
    dates = [r["data"]["date"] for r in records]
    assert dates == sorted(dates, reverse=True)
    assert set(dates) == {"2025-01-06", "2025-01-03"}
    first = [r["data"] for r in records if r["data"]["date"] == "2025-01-06"]
    assert len(first) == 3                       # 2 traded + 1 open-interest-only
    call = next(d for d in first if d["strike"] == 100.0)
    assert call["open_interest"] == 7 and call["close"] == 1.5
    assert call["right"] == "call"
    only = next(d for d in first if d["strike"] == 110.0)
    assert only["open_interest"] == 4 and only["close"] is None
    assert set(OPTION_FIELDS) <= set(call)
    assert records[0]["effective_date"] == "2025-01-06"
    assert state[OPTION_EOD_STREAM]["AAA"]["oldest"] == "2025-01-02"


def test_vendor_extras_ride_through():
    t = populated()
    t.chain[(EOD, "20250106")] = [eod_row(brand_new_field=3)]
    records, _ = pull(connector(t))
    top = [r["data"] for r in records if r["data"]["date"] == "2025-01-06"]
    assert any(d.get("brand_new_field") == 3 for d in top)


def test_end_is_exclusive_and_weekends_skipped():
    t = populated()
    pull(connector(t))
    asked = {c[1].get("start_date") or c[1].get("date") for c in t.calls
             if c[0] in (EOD, OI)}
    assert asked == {"20250106", "20250103", "20250102"}


def test_resume_from_cursor_fetches_only_older_days():
    t = populated()
    t.chain[(EOD, "20250102")] = [eod_row()]
    state = {OPTION_EOD_STREAM: {"AAA": {"oldest": "2025-01-03"}}}
    records, new = pull(connector(t), state=state)
    assert {r["data"]["date"] for r in records} == {"2025-01-02"}
    assert new[OPTION_EOD_STREAM]["AAA"]["oldest"] == "2025-01-02"
    again, final = pull(connector(t), state=new)
    assert again == [] and final == new


def test_batch_units_bounds_one_pull():
    t = populated()
    records, state = pull(connector(t), {**CONFIG, "batch_units": 2})
    assert {r["data"]["date"] for r in records} == {"2025-01-06", "2025-01-03"}
    assert state[OPTION_EOD_STREAM]["AAA"]["oldest"] == "2025-01-03"


def test_symbols_run_in_declared_priority_order():
    t = populated()
    cfg = {**CONFIG, "symbols": ["ZZZ", "AAA"], "batch_units": 3}
    _, state = pull(connector(t), cfg)
    assert state[OPTION_EOD_STREAM]["ZZZ"]["oldest"] == "2025-01-02"
    assert "AAA" not in state[OPTION_EOD_STREAM]


def test_free_tier_uses_plain_eod_endpoint():
    t = Terminal()
    t.chain[(EOD_FREE, "20250106")] = [eod_row()]
    t.chain[(OI, "20250106")] = [oi_row()]
    cfg = {**CONFIG, "greeks": False, "open_interest": False, "end": "2025-01-07",
           "start": "2025-01-06"}
    records, _ = pull(connector(t), cfg)
    assert len(records) == 1
    assert all(c[0] == EOD_FREE for c in t.calls)


def test_429_honours_retry_after_and_5xx_retries():
    t = populated()
    t.status[(EOD, "20250106")] = [429, 503]
    sleeps = []
    records, _ = pull(connector(t, sleeps))
    assert len(records) > 0
    assert sleeps[0] == 2.0 and len(sleeps) == 2


def test_other_4xx_refuses_naming_status():
    t = populated()
    t.status[(EOD, "20250106")] = [403]
    with pytest.raises(AssetError) as err:
        pull(connector(t))
    assert "403" in str(err.value)


def test_unreachable_terminal_refuses_after_retries():
    def down(url, params, timeout):
        raise OSError("connection refused")
    sleeps = []
    with pytest.raises(AssetError) as err:
        pull(ThetaDataConnector(getter=down, sleeper=sleeps.append))
    assert "Theta Terminal" in str(err.value) and sleeps


def test_large_request_570_splits_by_expiration():
    t = Terminal()
    t.expirations = ["2025-02-21", "2025-03-21"]
    rows = [eod_row(), eod_row(expiration="2025-03-21")]
    t.chain[(EOD, "20250106")] = rows
    t.chain[(OI, "20250106")] = [oi_row(), oi_row(expiration="2025-03-21")]
    real = t.__call__

    def too_large_on_star(url, params, timeout):
        if params.get("expiration") == "*" and url.endswith(("greeks/eod",
                                                           "open_interest")):
            t.calls.append((url[len(BASE):], dict(params)))
            return 570, {}, b"LARGE_REQUEST"
        return real(url, params, timeout)

    cfg = {**CONFIG, "start": "2025-01-06", "end": "2025-01-07"}
    records, _ = pull(ThetaDataConnector(getter=too_large_on_star,
                                         sleeper=lambda s: None), cfg)
    assert {r["data"]["expiration"] for r in records} == {"2025-02-21", "2025-03-21"}


def test_concurrency_preserves_order_and_content():
    serial, _ = pull(connector(populated()))
    parallel, _ = pull(connector(populated()), {**CONFIG, "concurrency": 3})
    assert parallel == serial


def test_underlying_stream_and_cursor():
    t = Terminal()
    t.stock["AAA"] = [
        {"created": "2025-01-03T17:15:00", "open": 9, "high": 11, "low": 8,
         "close": 10, "volume": 100, "count": 5, "bid": 9.9, "ask": 10.1},
        {"created": "2025-01-06T17:15:00", "open": 10, "high": 12, "low": 9,
         "close": 11, "volume": 120, "count": 6, "bid": 10.9, "ask": 11.1},
    ]
    records, state = pull(connector(t), streams=(UNDERLYING_STREAM,))
    assert [r["data"]["date"] for r in records] == ["2025-01-03", "2025-01-06"]
    assert records[0]["data"]["symbol"] == "AAA"
    again, _ = pull(connector(t), streams=(UNDERLYING_STREAM,), state=state)
    assert again == []


def test_live_mode_and_unknown_stream_refuse():
    conn = connector(populated())
    with pytest.raises(AssetError):
        list(conn.read(CONFIG, [OPTION_EOD_STREAM], {}, "live"))
    with pytest.raises(AssetError):
        list(conn.read(CONFIG, ["nope"], {}, "backfill"))


def test_check_probes_the_terminal():
    ThetaDataConnector(getter=Terminal(), sleeper=lambda s: None).check(CONFIG)

    def down(url, params, timeout):
        raise OSError("refused")
    with pytest.raises(AssetError):
        ThetaDataConnector(getter=down, sleeper=lambda s: None).check(CONFIG)


def test_urllib_getter_against_loopback_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            code = 472 if "empty" in self.path else 200
            self.send_response(code)
            self.end_headers()
            self.wfile.write(b'[{"symbol": "AAA"}]')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v3/x"
        assert urllib_get(url, {"a": "1"}, 5)[0] == 200
        assert urllib_get(url + "empty", {}, 5)[0] == 472
    finally:
        server.shutdown()


# ---- review round: silent-hole and wedge guards ----------------------------

def test_non_record_body_refuses_instead_of_reading_empty():
    def columnar(url, params, timeout):
        return 200, {}, b'{"header": {}, "strike": [100]}'
    with pytest.raises(AssetError):
        pull(ThetaDataConnector(getter=columnar, sleeper=lambda s: None))

    def scalars(url, params, timeout):
        return 200, {}, b"[1, 2]"
    with pytest.raises(AssetError):
        pull(ThetaDataConnector(getter=scalars, sleeper=lambda s: None))


def test_root_that_never_returns_a_chain_is_refused_not_marked_done():
    t = Terminal()                     # every day answers 472
    with pytest.raises(AssetError) as err:
        pull(connector(t), {**CONFIG, "empty_guard": 2})
    assert "AAA" in str(err.value)


def test_empty_days_after_real_data_are_fine():
    t = populated()                    # 01-02 is empty but older than real data
    records, state = pull(connector(t), {**CONFIG, "empty_guard": 1})
    assert records and state[OPTION_EOD_STREAM]["AAA"]["oldest"] == "2025-01-02"


def test_extending_end_refuses_rather_than_leave_a_gap():
    _, state = pull(connector(populated()))
    with pytest.raises(AssetError) as err:
        pull(connector(populated()), {**CONFIG, "end": "2025-01-09"}, state=state)
    assert "gap" in str(err.value)


def test_lowering_start_resumes_below_oldest():
    t = populated()
    _, state = pull(connector(t), {**CONFIG, "start": "2025-01-03"})
    t.chain[(EOD, "20250102")] = [eod_row()]
    records, _ = pull(connector(t), CONFIG, state=state)
    assert {r["data"]["date"] for r in records} == {"2025-01-02"}


def test_malformed_row_names_root_date_and_endpoint():
    t = populated()
    t.chain[(EOD, "20250106")] = [{"symbol": "AAA", "right": "CALL", "bid": 1.0}]
    with pytest.raises(AssetError) as err:
        pull(connector(t))
    assert "AAA" in str(err.value) and "2025-01-06" in str(err.value)


def test_expiration_spellings_merge_into_one_contract():
    t = Terminal()
    t.chain[(EOD, "20250106")] = [eod_row(expiration="2025-02-21")]
    t.chain[(OI, "20250106")] = [oi_row(expiration=20250221)]
    cfg = {**CONFIG, "start": "2025-01-06", "end": "2025-01-07"}
    records, _ = pull(connector(t), cfg)
    assert len(records) == 1
    assert records[0]["data"]["open_interest"] == 7
    assert records[0]["data"]["expiration"] == "2025-02-21"


def test_duplicate_contract_in_one_response_refuses():
    t = populated()
    t.chain[(EOD, "20250106")] = [eod_row(), eod_row()]
    with pytest.raises(AssetError) as err:
        pull(connector(t))
    assert "repeats" in str(err.value)


def test_mid_batch_failure_emits_no_state():
    t = populated()
    t.status[(EOD, "20250103")] = [403]
    seen = []
    with pytest.raises(AssetError):
        for message in connector(t).read(CONFIG, [OPTION_EOD_STREAM], {}, "backfill"):
            seen.append(message["type"])
    assert "RECORD" in seen and "STATE" not in seen


def test_570_skips_past_expirations_merges_open_interest_and_refuses_alone():
    t = Terminal()
    t.expirations = ["2024-12-20", "2025-02-21"]
    t.chain[(EOD, "20250106")] = [eod_row(), eod_row(expiration="2024-12-20")]
    t.chain[(OI, "20250106")] = [oi_row(), oi_row(expiration="2024-12-20")]
    real = t.__call__
    def too_large(url, params, timeout):
        if params.get("expiration") == "*" and url.endswith(("greeks/eod", "open_interest")):
            return 570, {}, b"LARGE_REQUEST"
        return real(url, params, timeout)
    cfg = {**CONFIG, "start": "2025-01-06", "end": "2025-01-07"}
    records, _ = pull(ThetaDataConnector(getter=too_large, sleeper=lambda s: None), cfg)
    assert [r["data"]["expiration"] for r in records] == ["2025-02-21"]
    assert records[0]["data"]["open_interest"] == 7

    def always_large(url, params, timeout):
        if url.endswith(("greeks/eod", "open_interest")):
            return 570, {}, b"LARGE_REQUEST"
        return real(url, params, timeout)
    with pytest.raises(AssetError):
        pull(ThetaDataConnector(getter=always_large, sleeper=lambda s: None), cfg)


def test_underlying_bounds_duplicates_and_missing_report_date():
    def stock(rows):
        t = Terminal()
        t.stock["AAA"] = rows
        return t

    inside = {"created": "2025-01-06T17:15:00", "close": 11}
    outside = [{"created": "2025-01-01T17:15:00", "close": 1},
               {"created": "2025-01-07T17:15:00", "close": 2}]
    records, _ = pull(connector(stock(outside + [inside])), streams=(UNDERLYING_STREAM,))
    assert [r["data"]["date"] for r in records] == ["2025-01-06"]
    for bad in ([inside, dict(inside)], [{"close": 3, "last_trade": "2025-01-06"}], []):
        with pytest.raises(AssetError):
            pull(connector(stock(bad)), streams=(UNDERLYING_STREAM,))


def test_concurrency_order_with_many_units_and_reversed_completion():
    import time
    t = populated()
    for day in range(2, 32):
        if day % 7 not in (0, 6):
            t.chain[(EOD, f"202501{day:02d}")] = [eod_row()]
    inner = t.__call__

    def slow_for_newest(url, params, timeout):
        day = int((params.get("date") or params.get("start_date"))[-2:])
        time.sleep(0.0004 * day)
        return inner(url, params, timeout)

    cfg = {"symbols": ["AAA"], "start": "2025-01-02", "end": "2025-02-01"}
    serial, s_state = pull(ThetaDataConnector(getter=slow_for_newest, sleeper=lambda s: None), cfg)
    parallel, p_state = pull(ThetaDataConnector(getter=slow_for_newest, sleeper=lambda s: None),
                             {**cfg, "concurrency": 4})
    assert len(serial) > 15 and parallel == serial and p_state == s_state


def test_ndjson_body_and_unknown_symbol_472():
    lines = "\n".join(json.dumps(eod_row(strike=k)) for k in (100.0, 105.0)).encode()

    def ndjson(url, params, timeout):
        assert params["format"] == "ndjson"
        return 200, {}, lines
    cfg = {**CONFIG, "start": "2025-01-06", "end": "2025-01-07", "open_interest": False}
    records, _ = pull(ThetaDataConnector(getter=ndjson, sleeper=lambda s: None), cfg)
    assert [r["data"]["strike"] for r in records] == [100.0, 105.0]

    def single(url, params, timeout):
        return 200, {}, json.dumps(eod_row()).encode()
    records, _ = pull(ThetaDataConnector(getter=single, sleeper=lambda s: None), cfg)
    assert len(records) == 1

    def unknown(url, params, timeout):
        return 472, {}, b"Unknown symbol: AAA. Use /v3/option/list/symbols"
    with pytest.raises(AssetError) as err:
        pull(ThetaDataConnector(getter=unknown, sleeper=lambda s: None), cfg)
    assert "Unknown symbol" in str(err.value)


# ---- at-time quotes and index underlyings ----------------------------------

AT_TIME = "/v3/option/at_time/quote"


def quote_row(strike=100.0, right="CALL", **extra):
    row = {"symbol": "AAA", "expiration": "2025-02-21", "strike": strike, "right": right,
           "bid": 1.0, "ask": 1.2, "bid_size": 5, "ask_size": 6,
           "timestamp": "2025-01-06T15:44:59.647"}
    row.update(extra)
    return row


def test_quote_at_stream_one_request_per_time_and_own_cursor():
    t = Terminal()
    seen = []

    def getter(url, params, timeout):
        path = url[len(BASE):]
        if path == AT_TIME:
            seen.append((params["time_of_day"], params["start_date"]))
            return 200, {}, json.dumps([quote_row(), quote_row(105.0, "PUT")]).encode()
        return t(url, params, timeout)

    cfg = {**CONFIG, "start": "2025-01-06", "end": "2025-01-07",
           "quote_times": ["09:45:00", "15:45:00"]}
    records, state = pull(ThetaDataConnector(getter=getter, sleeper=lambda s: None),
                          cfg, streams=("option_quote_at",))
    assert seen == [("09:45:00", "20250106"), ("15:45:00", "20250106")]
    assert [(r["data"]["time_of_day"], r["data"]["right"]) for r in records] == [
        ("09:45:00", "call"), ("09:45:00", "put"), ("15:45:00", "call"), ("15:45:00", "put")]
    assert records[0]["data"]["date"] == "2025-01-06" and records[0]["data"]["bid"] == 1.0
    assert state["option_quote_at"]["AAA"]["oldest"] == "2025-01-06"
    assert "option_eod" not in state


def test_quote_at_needs_times_and_validates_them():
    with pytest.raises(AssetError):
        pull(connector(Terminal()), CONFIG, streams=("option_quote_at",))
    for bad in (["9:45"], ["15:45:00", "15:45:00"], "15:45:00"):
        with pytest.raises(AssetError):
            ThetaDataConnector().resolve_knobs({**CONFIG, "quote_times": bad})


def test_quote_at_duplicate_contract_refuses():
    def getter(url, params, timeout):
        return 200, {}, json.dumps([quote_row(), quote_row()]).encode()
    cfg = {**CONFIG, "start": "2025-01-06", "end": "2025-01-07", "quote_times": ["15:45:00"]}
    with pytest.raises(AssetError):
        pull(ThetaDataConnector(getter=getter, sleeper=lambda s: None), cfg,
             streams=("option_quote_at",))


def test_index_underlying_uses_index_endpoint():
    paths = []

    def getter(url, params, timeout):
        paths.append(url[len(BASE):])
        return 200, {}, json.dumps([{"created": "2025-01-06T17:19:49", "close": 5900.0}]).encode()

    cfg = {**CONFIG, "symbols": ["SPX"], "underlying_kind": "index"}
    records, _ = pull(ThetaDataConnector(getter=getter, sleeper=lambda s: None), cfg,
                      streams=(UNDERLYING_STREAM,))
    assert paths == ["/v3/index/history/eod"] and records[0]["data"]["close"] == 5900.0
    with pytest.raises(AssetError):
        ThetaDataConnector().resolve_knobs({**CONFIG, "underlying_kind": "future"})


def test_open_interest_resent_through_the_morning_keeps_the_latest_report():
    t = Terminal()
    t.chain[(EOD, "20250106")] = [eod_row()]
    first = {**oi_row(oi=4), "timestamp": "2025-01-06T07:01:23.000"}
    later = {**oi_row(oi=5), "timestamp": "2025-01-06T09:11:47.000"}
    t.chain[(OI, "20250106")] = [later, first]          # arrival order must not matter
    cfg = {**CONFIG, "start": "2025-01-06", "end": "2025-01-07"}
    records, _ = pull(connector(t), cfg)
    assert len(records) == 1 and records[0]["data"]["open_interest"] == 5


def test_open_interest_window_one_request_per_window_same_rows():
    t = populated()
    for day in ("20250106", "20250103"):
        t.chain[(OI, day)] = [{**r, "timestamp": f"{day[:4]}-{day[4:6]}-{day[6:]}T07:01:23.000"}
                              for r in t.chain[(OI, day)]]
    calls = []
    inner = t.__call__

    def window_aware(url, params, timeout):
        path = url[len(BASE):]
        if path == OI and "start_date" in params:
            calls.append((params["start_date"], params["end_date"]))
            rows = []
            for day in sorted(d for (p, d) in t.chain if p == OI):
                if params["start_date"] <= day <= params["end_date"]:
                    rows.extend(t.chain[(OI, day)])
            return 200, {}, json.dumps(rows).encode()
        return inner(url, params, timeout)

    plain, _ = pull(connector(t))
    windowed, _ = pull(ThetaDataConnector(getter=window_aware, sleeper=lambda s: None),
                       {**CONFIG, "oi_window_days": 20})
    assert [r["data"] for r in windowed] == [r["data"] for r in plain]
    assert 1 <= len(calls) <= 2                      # 3 units, one or two aligned windows




def test_open_interest_window_too_large_falls_back_per_day():
    t = populated()
    for day in ("20250106", "20250103"):
        t.chain[(OI, day)] = [{**r, "timestamp": f"{day[:4]}-{day[4:6]}-{day[6:]}T07:01:23.000"}
                              for r in t.chain[(OI, day)]]
    inner = t.__call__

    def too_large_window(url, params, timeout):
        if url.endswith("open_interest") and "start_date" in params:
            return 570, {}, b"LARGE_REQUEST"
        return inner(url, params, timeout)

    windowed, _ = pull(ThetaDataConnector(getter=too_large_window, sleeper=lambda s: None),
                       {**CONFIG, "oi_window_days": 20})
    plain, _ = pull(connector(t))
    assert [r["data"] for r in windowed] == [r["data"] for r in plain]


def test_open_interest_window_validates():
    for bad in (0, 400, True, "20"):
        with pytest.raises(AssetError):
            ThetaDataConnector().resolve_knobs({**CONFIG, "oi_window_days": bad})


def test_scan_mode_does_not_refuse_a_delisted_root_and_logs_a_dead_one():
    t = Terminal()                      # AAA: data only on the oldest day; recent days empty (delisted)
    t.chain[(EOD, "20250102")] = [eod_row()]
    cfg = {**CONFIG, "empty_guard": 1, "empty_guard_action": "scan", "open_interest": False}
    with pytest.raises(AssetError):
        pull(connector(t), {**cfg, "empty_guard_action": "refuse"})
    conn = connector(t)
    messages = list(conn.read(cfg, [OPTION_EOD_STREAM], {}, "backfill"))
    assert [m["data"]["date"] for m in messages if m["type"] == "RECORD"] == ["2025-01-02"]
    assert not [m for m in messages if m["type"] == "LOG"]
    dead = {**cfg, "symbols": ["ZZZ"]}
    messages = list(connector(Terminal()).read(dead, [OPTION_EOD_STREAM], {}, "backfill"))
    logs = [m for m in messages if m["type"] == "LOG"]
    state = [m for m in messages if m["type"] == "STATE"][-1]["state"]
    assert len(logs) == 1 and "ZZZ" in logs[0]["message"]
    assert state[OPTION_EOD_STREAM]["ZZZ"]["no_chain"] is True
    with pytest.raises(AssetError):
        ThetaDataConnector().resolve_knobs({**CONFIG, "empty_guard_action": "ignore"})


# ---- trades with their quotes, per declared unit (ADR-0343) ----------------

TRADE_QUOTE = "/v3/option/history/trade_quote"
UNITS = [
    {"root": "AAA", "date": "2025-01-06", "expiration": "2025-02-21", "right": "call"},
    {"root": "BBB", "date": "2025-01-03", "expiration": "2025-01-17", "right": "put"},
    {"root": "AAA", "date": "2025-01-02", "expiration": "2025-02-21", "right": "put"},
]
TQ_CONFIG = {**CONFIG, "units": UNITS}


def trade_row(strike=100.0, right="CALL", expiration="2025-02-21", **extra):
    row = {"symbol": "AAA", "expiration": expiration, "strike": strike, "right": right,
           "trade_timestamp": "2025-01-06T09:30:01.250", "quote_timestamp": "2025-01-06T09:30:01.249",
           "sequence": 1234, "size": 3, "price": 1.45, "condition": 18, "exchange": 9,
           "bid": 1.4, "bid_size": 10, "bid_exchange": 9, "bid_condition": 50,
           "ask": 1.5, "ask_size": 12, "ask_exchange": 42, "ask_condition": 50,
           "ext_condition1": 255, "ext_condition2": 255, "ext_condition3": 255,
           "ext_condition4": 255}
    row.update(extra)
    return row


class TradeTerminal:
    """Scripted trade_quote endpoint: (root, date, expiration, right) -> rows or a status."""

    def __init__(self, rows=None, status=None):
        self.rows = rows or {}
        self.status = status or {}
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, url, params, timeout):
        assert url[len(BASE):] == TRADE_QUOTE
        with self.lock:
            self.calls.append(dict(params))
        key = (params["symbol"], params["date"], params["expiration"], params["right"])
        if key in self.status:
            return self.status[key], {}, b"x"
        rows = self.rows.get(key)
        if rows is None:
            return 472, {}, b"No data for the specified timeframe"
        return 200, {}, "\n".join(json.dumps(r) for r in rows).encode()


def tq_terminal():
    return TradeTerminal({
        ("AAA", "20250106", "20250221", "call"): [trade_row(), trade_row(105.0, sequence=1240)],
        ("BBB", "20250103", "20250117", "put"): [
            trade_row(50.0, "PUT", "2025-01-17", symbol="BBB",
                      trade_timestamp="2025-01-03T10:00:00.000")],
        ("AAA", "20250102", "20250221", "put"): [
            trade_row(95.0, "PUT", trade_timestamp="2025-01-02T15:59:59.999")],
    })


def tq_pull(getter, config=TQ_CONFIG, state=None):
    return pull(ThetaDataConnector(getter=getter, sleeper=lambda s: None), config,
                streams=(OPTION_TRADE_QUOTE_STREAM,), state=state)


def test_trade_quote_one_request_per_unit_in_declared_order():
    t = tq_terminal()
    records, state = tq_pull(t)
    assert t.calls == [
        {"symbol": "AAA", "expiration": "20250221", "strike": "*", "right": "call",
         "date": "20250106", "format": "ndjson"},
        {"symbol": "BBB", "expiration": "20250117", "strike": "*", "right": "put",
         "date": "20250103", "format": "ndjson"},
        {"symbol": "AAA", "expiration": "20250221", "strike": "*", "right": "put",
         "date": "20250102", "format": "ndjson"},
    ]
    assert [(r["data"]["symbol"], r["data"]["date"], r["data"]["strike"]) for r in records] == [
        ("AAA", "2025-01-06", 100.0), ("AAA", "2025-01-06", 105.0),
        ("BBB", "2025-01-03", 50.0), ("AAA", "2025-01-02", 95.0)]
    assert records[0]["effective_date"] == "2025-01-06"
    assert state[OPTION_TRADE_QUOTE_STREAM]["units"]["done"] == 3


def test_trade_quote_fields_pass_through_with_date_and_fixed_columns():
    t = TradeTerminal({("AAA", "20250106", "20250221", "call"): [
        {k: v for k, v in trade_row(brand_new=7).items() if k != "ext_condition4"}]})
    cfg = {**CONFIG, "units": UNITS[:1]}
    records, _ = tq_pull(t, cfg)
    data = records[0]["data"]
    assert tuple(data)[:len(TRADE_QUOTE_FIELDS)] == TRADE_QUOTE_FIELDS
    assert data["date"] == "2025-01-06" and data["right"] == "call"
    assert data["expiration"] == "2025-02-21" and data["strike"] == 100.0
    assert data["price"] == 1.45 and data["sequence"] == 1234 and data["size"] == 3
    assert data["trade_timestamp"] == "2025-01-06T09:30:01.250"
    assert data["ext_condition4"] is None and data["brand_new"] == 7
    assert "date" in TRADE_QUOTE_FIELDS and "ext_condition1" in TRADE_QUOTE_FIELDS


def test_trade_quote_batch_units_and_cursor_resume():
    t = tq_terminal()
    first, state = tq_pull(t, {**TQ_CONFIG, "batch_units": 2})
    assert {r["data"]["date"] for r in first} == {"2025-01-06", "2025-01-03"}
    assert state[OPTION_TRADE_QUOTE_STREAM]["units"]["done"] == 2
    rest, state = tq_pull(t, TQ_CONFIG, state=state)
    assert [r["data"]["date"] for r in rest] == ["2025-01-02"]
    assert len(t.calls) == 3
    again, final = tq_pull(t, TQ_CONFIG, state=state)
    assert again == [] and final == state and len(t.calls) == 3


def test_trade_quote_appended_units_resume_but_edited_ones_refuse():
    t = tq_terminal()
    _, state = tq_pull(t, {**CONFIG, "units": UNITS[:2]})
    records, _ = tq_pull(t, TQ_CONFIG, state=state)
    assert [r["data"]["date"] for r in records] == ["2025-01-02"]
    with pytest.raises(AssetError) as err:
        tq_pull(t, {**CONFIG, "units": [UNITS[1], UNITS[0], UNITS[2]]}, state=state)
    assert "units" in str(err.value)


def test_trade_quote_concurrency_preserves_order():
    serial, s_state = tq_pull(tq_terminal())
    parallel, p_state = tq_pull(tq_terminal(), {**TQ_CONFIG, "concurrency": 3})
    assert parallel == serial and p_state == s_state


def test_trade_quote_472_is_an_empty_unit_counted():
    t = tq_terminal()
    del t.rows[("BBB", "20250103", "20250117", "put")]
    records, state = tq_pull(t)
    assert [r["data"]["date"] for r in records] == ["2025-01-06", "2025-01-06", "2025-01-02"]
    cursor = state[OPTION_TRADE_QUOTE_STREAM]["units"]
    assert cursor["done"] == 3 and cursor["empty"] == 1


def test_trade_quote_logs_each_empty_unit_naming_it():
    t = tq_terminal()
    del t.rows[("BBB", "20250103", "20250117", "put")]
    conn = ThetaDataConnector(getter=t, sleeper=lambda s: None)
    messages = list(conn.read(TQ_CONFIG, [OPTION_TRADE_QUOTE_STREAM], {}, "backfill"))
    logs = [m for m in messages if m["type"] == "LOG"]
    assert len(logs) == 1
    for part in ("BBB", "2025-01-03", "2025-01-17", "put"):
        assert part in logs[0]["message"]
    assert json.loads(logs[0]["message"].split(" ", 2)[2])["root"] == "BBB"


def test_trade_quote_empty_guard_refuses_when_nothing_ever_returns():
    with pytest.raises(AssetError):
        tq_pull(TradeTerminal(), {**TQ_CONFIG, "empty_guard": 2})
    records, state = tq_pull(TradeTerminal(), {**TQ_CONFIG, "empty_guard": 2,
                                              "empty_guard_action": "scan"})
    assert records == [] and state[OPTION_TRADE_QUOTE_STREAM]["units"]["empty"] == 3


def test_trade_quote_refuses_without_units():
    with pytest.raises(AssetError) as err:
        tq_pull(tq_terminal(), CONFIG)
    assert "units" in str(err.value)


def test_trade_quote_unit_on_or_after_end_refuses():
    late = {**UNITS[0], "date": "2025-01-07"}           # end is 2025-01-07, exclusive
    with pytest.raises(AssetError) as err:
        ThetaDataConnector().resolve_knobs({**CONFIG, "units": [late]})
    assert "end" in str(err.value)


@pytest.mark.parametrize("bad", [
    "AAA",
    [UNITS[0], UNITS[0]],
    [{**UNITS[0], "right": "CALL"}],
    [{**UNITS[0], "right": "c"}],
    [{**UNITS[0], "date": "20250106"}],
    [{**UNITS[0], "expiration": "2025-02-30"}],
    [{**UNITS[0], "expiration": "2025-01-03"}],          # expires before it trades
    [{**UNITS[0], "root": ""}],
    [{k: v for k, v in UNITS[0].items() if k != "right"}],
    [{**UNITS[0], "strike": 100}],
    ["AAA"],
])
def test_trade_quote_malformed_units_refuse(bad):
    with pytest.raises(AssetError):
        ThetaDataConnector().resolve_knobs({**CONFIG, "units": bad})


def test_trade_quote_570_refuses_and_retry_policy_holds():
    key = ("AAA", "20250106", "20250221", "call")
    with pytest.raises(AssetError) as err:
        tq_pull(TradeTerminal(status={key: 570}))
    assert "too large" in str(err.value)
    with pytest.raises(AssetError) as err:
        tq_pull(TradeTerminal(status={key: 403}))
    assert "403" in str(err.value)


def test_trade_quote_row_for_another_contract_refuses():
    t = TradeTerminal({("AAA", "20250106", "20250221", "call"): [trade_row(right="PUT")]})
    with pytest.raises(AssetError):
        tq_pull(t, {**CONFIG, "units": UNITS[:1]})


def test_trade_quote_stream_discovered_and_spec_allows_units():
    found = {s["stream"]: s for s in ThetaDataConnector().discover(CONFIG)}
    assert found[OPTION_TRADE_QUOTE_STREAM]["schema"]["fields"] == list(TRADE_QUOTE_FIELDS)
    check_config(ThetaDataConnector(), TQ_CONFIG)


def test_trade_quote_export_schema():
    pa = pytest.importorskip("pyarrow")
    export = ThetaTradeQuoteExport.__new__(ThetaTradeQuoteExport)
    schema = export.schema()
    assert tuple(schema) == TRADE_QUOTE_FIELDS
    assert schema["date"] == pa.date32() and schema["expiration"] == pa.date32()
    assert schema["trade_timestamp"] == pa.timestamp("ms")
    assert schema["quote_timestamp"] == pa.timestamp("ms")
    assert schema["price"] == pa.float64() and schema["strike"] == pa.float64()
    assert schema["sequence"] == pa.int64() and schema["size"] == pa.int32()
    assert schema["ext_condition1"] == pa.int16() and schema["right"] == pa.string()
    assert set(export.key_fields()) <= set(TRADE_QUOTE_FIELDS)


def test_trade_quote_row_dated_off_the_unit_refuses():
    t = TradeTerminal({("AAA", "20250106", "20250221", "call"): [
        trade_row(trade_timestamp="2025-01-03T09:30:01.250")]})
    with pytest.raises(AssetError) as err:
        tq_pull(t, {**CONFIG, "units": UNITS[:1]})
    assert "2025-01-06" in str(err.value)
    t = TradeTerminal({("AAA", "20250106", "20250221", "call"): [trade_row(trade_timestamp=None)]})
    with pytest.raises(AssetError):
        tq_pull(t, {**CONFIG, "units": UNITS[:1]})


# ---- the trade-quote Parquet export, through real snapshots -----------------

def tq_rows(root="AAA", day="2018-01-05", expiration="2018-01-19", right="call", n=3):
    rows = []
    for i in range(n):
        row = {name: None for name in TRADE_QUOTE_FIELDS}
        row.update(trade_row(100.0 + i, right.upper(), expiration))
        row.update(symbol=root, right=right, date=day, sequence=3_000_000_000 + i,
                   trade_timestamp=f"{day}T09:33:13.574", quote_timestamp=f"{day}T09:33:13.570",
                   ext_condition4=None)
        rows.append(row)
    return rows


def tq_export(tmp_path):
    from tests.onboarding.test_parquet_export import land
    root = OnboardingRoot.create(str(tmp_path / "ob"))
    export = ThetaTradeQuoteExport(root.root, "theta-tq", OPTION_TRADE_QUOTE_STREAM,
                                   str(tmp_path / "parquet"))
    return root, export, (lambda rows: land(root, rows, source="theta-tq",
                                            stream=OPTION_TRADE_QUOTE_STREAM))


def verify_lines(export):
    with open(f"{export.out_dir}/verify.jsonl") as fh:
        return [json.loads(line) for line in fh]


def test_trade_quote_export_converts_a_real_snapshot(tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    import datetime
    _root, export, land = tq_export(tmp_path)
    acq = land(tq_rows())
    assert export.run(out=io.StringIO()) == 0
    table = pq.read_table(export.parquet_path(acq))
    assert table.column_names[:len(TRADE_QUOTE_FIELDS)] == list(TRADE_QUOTE_FIELDS)
    first = table.slice(0, 1).to_pylist()[0]
    assert first["trade_timestamp"] == datetime.datetime(2018, 1, 5, 9, 33, 13, 574000)
    assert first["sequence"] == 3_000_000_000 and first["ext_condition4"] is None
    assert first["date"] == datetime.date(2018, 1, 5) and first["right"] == "call"
    assert verify_lines(export)[0]["alarms"] == []


def test_trade_quote_export_refuses_an_unknown_vendor_field(tmp_path):
    pytest.importorskip("pyarrow")
    _root, export, land = tq_export(tmp_path)
    land([{**row, "brand_new": 1} for row in tq_rows()])
    with pytest.raises(AssetError) as err:
        export.run(out=io.StringIO())
    assert "brand_new" in str(err.value)


def test_trade_quote_export_alarms_on_duplicate_keys(tmp_path):
    pytest.importorskip("pyarrow")
    _root, export, land = tq_export(tmp_path)
    rows = tq_rows()
    land(rows + [dict(rows[0])])
    assert export.run(out=io.StringIO()) == 3
    line = verify_lines(export)[0]
    assert "duplicate_keys" in line["alarms"] and line["quality"]["duplicate_keys"] == 1


def test_trade_quote_export_alarms_when_a_unit_lands_twice(tmp_path):
    pytest.importorskip("pyarrow")
    _root, export, land = tq_export(tmp_path)
    land(tq_rows() + tq_rows(right="put"))
    land(tq_rows(day="2018-01-08") + tq_rows(expiration="2018-01-26"))
    assert export.run(out=io.StringIO()) == 0
    assert [line["alarms"] for line in verify_lines(export)] == [[], []]
    land(tq_rows(right="put"))                          # a re-pull of an exported unit
    assert export.run(out=io.StringIO()) == 3
    last = verify_lines(export)[-1]
    assert last["alarms"] == ["repeated_unit"] and last["quality"]["repeated_units"] == 1
    assert "AAA" in last["detail"]["repeated_unit"]


def test_trade_quote_export_reprocessing_its_own_snapshot_is_not_a_repeat(tmp_path):
    pytest.importorskip("pyarrow")
    _root, export, land = tq_export(tmp_path)
    acq = land(tq_rows())
    export._load_state()
    export.process(acq, {})          # state saved; a crash before the verify line is appended
    line = export.process(acq, {})
    assert line["alarms"] == []
