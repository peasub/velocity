import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from velocity.data.sources.ibkr_history import Pacer, checksum, fetch, to_bars

UTC = dt.timezone.utc
D = dt.date


class Closes:
    def close_utc(self, session: dt.date) -> dt.datetime:
        return dt.datetime.combine(session, dt.time(20, 0), tzinfo=UTC)


def raw(day, close=236.97):
    return SimpleNamespace(date=day, open=235.37, high=238.0, low=234.1, close=close, volume=1234567.0)


def test_floats_become_exact_decimals_and_a_partial_session_is_dropped() -> None:
    fetched = dt.datetime(2026, 10, 9, 19, 0, tzinfo=UTC)  # before Friday's close
    bars = to_bars([raw(D(2026, 10, 8), 213.0388), raw(D(2026, 10, 9))], "NYSE:LHX", "LHX", fetched, Closes())
    assert [b.session for b in bars] == [D(2026, 10, 8)]
    assert bars[0].close == Decimal("213.0388") and bars[0].volume == 123456700 and bars[0].known_at == fetched


def test_checksum_is_stable_and_changes_with_the_data() -> None:
    fetched = dt.datetime(2026, 10, 10, tzinfo=UTC)
    a = to_bars([raw(D(2026, 10, 9))], "NYSE:LHX", "LHX", fetched, Closes())
    b = to_bars([raw(D(2026, 10, 9))], "NYSE:LHX", "LHX", fetched, Closes())
    c = to_bars([raw(D(2026, 10, 9), 237.0)], "NYSE:LHX", "LHX", fetched, Closes())
    assert checksum(a) == checksum(b) != checksum(c)


def test_pacer_waits_when_the_window_is_full() -> None:
    now = [0.0]
    slept: list[float] = []
    pacer = Pacer(max_requests=2, window_s=10, clock=lambda: now[0], sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
    pacer.wait(); pacer.wait()
    assert slept == []
    pacer.wait()
    assert slept and slept[0] > 9


def test_fetch_records_a_checksummed_batch_with_one_read_only_call() -> None:
    calls = []

    class FakeIB:
        def reqHistoricalData(self, contract, **kw):
            calls.append(kw)
            return [raw(D(2026, 10, 8)), raw(D(2026, 10, 9))]

        def placeOrder(self, *a):
            raise AssertionError("never")

    contract = SimpleNamespace(symbol="LHX")
    batch = fetch(FakeIB(), contract, "NYSE:LHX", 20, Closes(), Pacer(clock=lambda: 0.0, sleep=lambda s: None),
                  now=lambda: dt.datetime(2026, 10, 12, 4, tzinfo=UTC))
    assert len(batch.bars) == 2 and batch.sha256 == checksum(list(batch.bars)) and calls[0]["whatToShow"] == "TRADES"
    assert calls[0]["durationStr"] == "20 Y" and calls[0]["useRTH"] is True


def test_fetch_keeps_the_contract_id_on_every_bar() -> None:
    """Juno's S05-P09 review, N5: removing the con_id plumbing in fetch failed no test."""

    class FakeIB:
        def reqHistoricalData(self, contract, **kw):
            return [raw(D(2026, 10, 8)), raw(D(2026, 10, 9))]

    pacer = Pacer(clock=lambda: 0.0, sleep=lambda s: None)
    when = lambda: dt.datetime(2026, 10, 12, 4, tzinfo=UTC)  # noqa: E731
    batch = fetch(FakeIB(), SimpleNamespace(symbol="LHX", conId=202225), "NYSE:LHX", 1, Closes(), pacer, now=when)
    assert [b.con_id for b in batch.bars] == [202225, 202225]
    unqualified = fetch(FakeIB(), SimpleNamespace(symbol="LHX", conId=0), "NYSE:LHX", 1, Closes(), pacer, now=when)
    assert {b.con_id for b in unqualified.bars} == {None}  # ib_async's unqualified 0 is not an id


def test_volume_is_stored_in_shares() -> None:
    """S08-P10: IBKR's round lots of 100 become shares (DATA_CONTRACTS §1); a Gateway sending shares sets the lot to 1."""
    fetched = dt.datetime(2026, 10, 10, 1, 0, tzinfo=UTC)
    [bar] = to_bars([raw(D(2026, 10, 9))], "NYSE:LHX", "LHX", fetched, Closes())
    assert bar.volume == 123456700
    [same] = to_bars([raw(D(2026, 10, 9))], "NYSE:LHX", "LHX", fetched, Closes(), volume_lot=1)
    assert same.volume == 1234567



def test_a_pull_about_100_times_off_the_stored_volume_stops_the_load() -> None:
    """S08-P10 review, F3: a Gateway whose lots setting changed sends volume 100 times off; the load refuses it."""
    from velocity.data.sources.ibkr_history import volume_scale_error
    fetched = dt.datetime(2026, 10, 20, 1, 0, tzinfo=UTC)
    days = [D(2026, 10, d) for d in (12, 13, 14, 15, 16)]
    bars = to_bars([raw(d) for d in days], "NYSE:LHX", "LHX", fetched, Closes())  # 123,456,700 shares each
    assert volume_scale_error(bars, {d: 123_456_700 for d in days}) is None
    assert "lots setting" in volume_scale_error(bars, {d: 1_234_567 for d in days})
    assert "lots setting" in volume_scale_error(bars, {d: 12_345_670_000 for d in days})
    assert volume_scale_error(bars, {}) is None  # nothing stored yet: nothing to compare
