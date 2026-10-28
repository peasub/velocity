"""Fresh-report requests (S06-P02; RI-7): the hardened list (Juno's review, should-fix 6)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from velocity.research.requests import NoRequests, RequestList, read_requests

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 10, 12, 14, 0, tzinfo=UTC)
UNIVERSE = {"PACB", "AIRO", "TLX"}


class Clock:
    def __init__(self, at: dt.datetime) -> None:
        self.at = at

    def __call__(self) -> dt.datetime:
        return self.at


def lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


@pytest.fixture
def clock() -> Clock:
    return Clock(T0)


@pytest.fixture
def asks(tmp_path: Path, clock: Clock) -> RequestList:
    return RequestList(tmp_path / "requests.jsonl", universe=UNIVERSE, clock=clock)


# --------------------------------------------------------------------------- the list (should-fix 6)


def test_a_request_is_written_once_a_day_with_its_exact_fields(asks: RequestList, clock: Clock) -> None:
    first = asks.request_report(" pacb ", "report is 7 days old and price is near the entry zone")
    again = asks.request_report("PACB", "same")
    assert not first.repeated and again.repeated and again.request_id == first.request_id
    assert lines(asks.path) == [{"kind": "request", "request_id": "20261012T140000Z_PACB", "symbol": "PACB",
                                 "reason": "report is 7 days old and price is near the entry zone",
                                 "requested_at": "2026-10-12T14:00:00Z"}]  # M12: no status field to drift
    clock.at += dt.timedelta(hours=25)
    assert not asks.request_report("PACB", "still needed").repeated
    assert len(lines(asks.path)) == 2


def test_spellings_of_one_symbol_are_one_request(asks: RequestList) -> None:
    results = [asks.request_report(s, "x") for s in ("PACB", "pacb", " PACB", "PACB ")]
    assert [r.repeated for r in results] == [False, True, True, True] and len(lines(asks.path)) == 1


def test_a_symbol_outside_the_us_universe_is_refused(asks: RequestList) -> None:
    for symbol in ("SHOP.TO", "XYZ", "", None):
        with pytest.raises(ValueError):
            asks.request_report(symbol, "x")  # type: ignore[arg-type]
    assert not asks.path.exists()


@pytest.mark.parametrize("bad", [b'{"symbol": "PA', b"\n\n", b"[1, 2]\n", b'{"symbol": "PACB"}\n', b"\xff\xfe\n"])
def test_one_bad_line_never_stops_the_list(asks: RequestList, bad: bytes) -> None:
    asks.request_report("AIRO", "first")
    with asks.path.open("ab") as fh:
        fh.write(bad)
    later = asks.request_report("PACB", "second")  # used to raise on every later request
    assert not later.repeated
    found, problems = read_requests(asks.path)
    assert [q.symbol for q in found] == ["AIRO", "PACB"]
    assert len(problems) == (0 if bad.strip() == b"" else 1)


def test_lines_written_before_the_fix_are_still_read(tmp_path: Path) -> None:
    path = tmp_path / "requests.jsonl"
    path.write_text(json.dumps({"symbol": " pacb", "reason": "old", "requested_at": "2026-10-12T14:00:00Z",
                                "status": "OPEN"}) + "\n", encoding="utf-8")
    [q], problems = read_requests(path)
    assert (q.symbol, q.request_id, q.requested_at, problems) == ("PACB", "20261012T140000Z_PACB", T0, [])
    assert RequestList(path, universe=UNIVERSE, clock=lambda: T0 + dt.timedelta(hours=1)).request_report(
        "PACB", "x").repeated


def test_entries_after_the_readers_moment_are_ignored(asks: RequestList) -> None:
    asks.request_report("PACB", "x")
    assert read_requests(asks.path, as_of=T0 - dt.timedelta(seconds=1))[0] == []  # no look-ahead
    assert len(read_requests(asks.path, as_of=T0)[0]) == 1


def test_naive_and_replay_clocks_are_refused(tmp_path: Path, asks: RequestList) -> None:
    naive = RequestList(tmp_path / "other.jsonl", universe=UNIVERSE, clock=lambda: dt.datetime(2026, 10, 12, 14))
    with pytest.raises(ValueError):
        naive.request_report("PACB", "x")
    asks.request_report("PACB", "live")
    replay = RequestList(asks.path, universe=UNIVERSE, clock=lambda: dt.datetime(2026, 3, 2, tzinfo=UTC))
    with pytest.raises(ValueError, match="before the list's newest line"):
        replay.request_report("AIRO", "a replay must not write into the live list")
    assert len(lines(asks.path)) == 1


def test_dev_and_backtest_record_nothing(tmp_path: Path) -> None:
    assert NoRequests().request_report("PACB", "x") is None
    assert list(tmp_path.iterdir()) == []
