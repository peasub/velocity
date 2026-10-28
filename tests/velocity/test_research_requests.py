"""Fresh-report requests (S06-P02; RI-7, D19): the hardened list (Juno's review, should-fix 6), delivery to the
operator through a notifier (fakes only, no network), and who started each report (operator, 2026-10-16)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from test_botdata import airo, arrive
from velocity.reporting.notify import NotifyError
from velocity.research import requests as rq
from velocity.research.provider import FileResearchProvider
from velocity.research.requests import NoRequests, RequestList, deliver, read_requests, started_by

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 10, 12, 14, 0, tzinfo=UTC)
UNIVERSE = {"PACB", "AIRO", "TLX"}


class Clock:
    def __init__(self, at: dt.datetime) -> None:
        self.at = at

    def __call__(self) -> dt.datetime:
        return self.at


class FakeNotifier:
    channel = "fake"

    def __init__(self, fail_on: set[int] | None = None) -> None:
        self.sent: list[str] = []
        self.fail_on = fail_on or set()
        self.calls = 0

    def send(self, text: str) -> None:
        self.calls += 1
        if self.calls in self.fail_on:
            raise NotifyError("the fake channel is down")
        self.sent.append(text)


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


def test_entries_after_the_readers_moment_are_ignored(asks: RequestList, clock: Clock) -> None:
    asks.request_report("PACB", "x")
    clock.at += dt.timedelta(hours=1)
    deliver(asks, FakeNotifier())
    assert read_requests(asks.path, as_of=T0 - dt.timedelta(seconds=1))[0] == []  # no look-ahead
    [before_delivery] = read_requests(asks.path, as_of=T0)[0]
    [after_delivery] = read_requests(asks.path, as_of=clock.at)[0]
    assert before_delivery.delivered_at is None and after_delivery.delivered_at == clock.at


def test_naive_clocks_and_clocks_behind_the_newest_line_are_refused(tmp_path: Path, asks: RequestList) -> None:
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


# --------------------------------------------------------------------------- delivery (D19)


def test_pending_requests_are_sent_once_and_marked_after_the_send(asks: RequestList, clock: Clock) -> None:
    asks.request_report("PACB", "report is 7 days old")
    asks.request_report("AIRO", "no report yet")
    clock.at += dt.timedelta(minutes=5)
    fake = FakeNotifier()
    result = deliver(asks, fake)
    assert result.sent == ("20261012T140000Z_AIRO", "20261012T140000Z_PACB") and result.pending == ()
    assert len(fake.sent) == 1 and "comes from Velocity, not from you" in fake.sent[0]
    assert "- PACB: report is 7 days old (asked 2026-10-12 14:00 UTC)" in fake.sent[0]
    assert '"requested by Velocity"' in fake.sent[0] and '"run by you"' in fake.sent[0]
    marks = [x for x in lines(asks.path) if x["kind"] == "delivered"]
    assert {m["request_id"] for m in marks} == set(result.sent) and {m["channel"] for m in marks} == {"fake"}
    assert asks.pending() == [] and deliver(asks, fake).sent == () and len(fake.sent) == 1


def test_a_failed_send_loses_no_request(asks: RequestList, clock: Clock) -> None:
    asks.request_report("PACB", "x")
    down = FakeNotifier(fail_on={1})
    result = deliver(asks, down)
    assert result.sent == () and result.pending == ("20261012T140000Z_PACB",) and "down" in (result.error or "")
    assert all(x["kind"] == "request" for x in lines(asks.path))  # nothing marked
    clock.at += dt.timedelta(hours=1)
    assert deliver(asks, FakeNotifier()).sent == ("20261012T140000Z_PACB",)


def test_requests_go_out_in_batches_and_a_failed_batch_stays_pending(tmp_path: Path, clock: Clock) -> None:
    symbols = [f"S{n:02d}" for n in range(25)]
    asks = RequestList(tmp_path / "requests.jsonl", universe=symbols, clock=clock)
    for symbol in symbols:
        asks.request_report(symbol, "x")
    flaky = FakeNotifier(fail_on={2})
    result = deliver(asks, flaky)
    assert len(result.sent) == rq.MESSAGE_BATCH and len(result.pending) == 25 - rq.MESSAGE_BATCH
    assert [q.symbol for q in asks.pending()] == symbols[rq.MESSAGE_BATCH:]
    again = FakeNotifier()
    assert len(deliver(asks, again).sent) == 15 and len(again.sent) == 2


def test_nothing_is_sent_while_the_list_cannot_take_the_mark(asks: RequestList, clock: Clock) -> None:
    asks.request_report("PACB", "x")
    clock.at += dt.timedelta(hours=2)
    asks.request_report("AIRO", "y")
    clock.at -= dt.timedelta(hours=1)  # PACB is pending, but the clock stands before the list's newest line (AIRO)
    fake = FakeNotifier()
    result = deliver(asks, fake)
    assert fake.calls == 0 and result.sent == () and result.pending == ("20261012T140000Z_PACB",)
    assert "before the list's newest line" in (result.error or "")


def test_a_mark_that_cannot_be_written_is_reported_and_sent_again_later(asks: RequestList, clock: Clock,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    from velocity.research import jsonl
    asks.request_report("PACB", "x")
    monkeypatch.setattr(jsonl, "LOCK_WAIT_SECONDS", 0.1)
    fake = FakeNotifier()
    with jsonl.locked(asks.path):  # another writer holds the list's lock
        result = deliver(asks, fake)
    assert fake.calls == 1 and result.sent == () and result.pending == ("20261012T140000Z_PACB",)
    assert "sent, but not marked delivered" in (result.error or "")
    assert deliver(asks, fake).sent == ("20261012T140000Z_PACB",) and fake.calls == 2  # at least once, never zero


def test_a_notifier_bug_is_raised_and_marks_nothing(asks: RequestList) -> None:
    asks.request_report("PACB", "x")

    class Broken(FakeNotifier):
        def send(self, text: str) -> None:
            raise TypeError("a bug, not a delivery failure")

    with pytest.raises(TypeError):
        deliver(asks, Broken())
    assert len(asks.pending()) == 1


# --------------------------------------------------------------------------- who started a report


@pytest.mark.parametrize("ticker, after, expected", [
    ("PACB", dt.timedelta(days=1), rq.REQUESTED_BY_VELOCITY),
    ("PACB", dt.timedelta(days=rq.REQUEST_ANSWER_DAYS), rq.REQUESTED_BY_VELOCITY),
    ("PACB", dt.timedelta(days=rq.REQUEST_ANSWER_DAYS, seconds=1), rq.RUN_BY_OPERATOR),  # too long after
    ("PACB", dt.timedelta(seconds=0), rq.REQUESTED_BY_VELOCITY),
    ("PACB", -dt.timedelta(hours=1), rq.RUN_BY_OPERATOR),  # generated before Velocity asked
    ("AIRO", dt.timedelta(days=1), rq.RUN_BY_OPERATOR),    # Velocity asked about another stock
])
def test_started_by_needs_a_velocity_request_shortly_before(asks: RequestList, ticker: str,
                                                            after: dt.timedelta, expected: str) -> None:
    asks.request_report("PACB", "x")
    assert started_by(ticker, T0 + after, read_requests(asks.path)[0]) == expected


def test_whether_the_message_got_through_never_changes_a_candidate(asks: RequestList, clock: Clock) -> None:
    """Telemetry has no side effects on decision state (AGENTS.md): started_by reads the request, not its delivery."""
    asks.request_report("PACB", "x")
    undelivered = started_by("PACB", T0 + dt.timedelta(days=1), read_requests(asks.path)[0])
    clock.at += dt.timedelta(minutes=1)
    deliver(asks, FakeNotifier())
    delivered = started_by("PACB", T0 + dt.timedelta(days=1), read_requests(asks.path)[0])
    assert undelivered == delivered == rq.REQUESTED_BY_VELOCITY


def _pacb_run(folder: Path, generated: dt.datetime) -> None:
    data = airo()
    stamp = generated.strftime("%Y%m%dT%H%M%SZ")
    data["run"].update(run_id=f"{stamp}_PACB_S2601", generated_at_utc=generated.isoformat(), source_cutoff_utc=None)
    data["instrument"].update(ticker="PACB", isin=None, company_name="Pacific Biosciences")
    (folder / f"BOT_DATA_PACB_S2601_v1.4.2_{stamp}.json").write_text(json.dumps(data), encoding="utf-8")


def test_each_candidate_says_who_started_its_report(tmp_path: Path, clock: Clock) -> None:
    archive, asked = tmp_path / "archive", tmp_path / "state" / "requests.jsonl"
    archive.mkdir(), asked.parent.mkdir()
    RequestList(asked, universe=UNIVERSE, clock=clock).request_report("PACB", "report is 7 days old")
    generated = T0 + dt.timedelta(hours=3)
    _pacb_run(archive, generated)
    arrive(archive, generated + dt.timedelta(minutes=10))
    now = generated + dt.timedelta(hours=1)
    [velocity] = FileResearchProvider(archive, requests=asked).candidates(now)
    assert velocity.started_by == rq.REQUESTED_BY_VELOCITY
    [unknown] = FileResearchProvider(archive).candidates(now)  # no request list (DEV, BACKTEST): the operator's
    assert unknown.started_by == rq.RUN_BY_OPERATOR


def test_a_bad_request_line_never_stops_the_research_feed(tmp_path: Path) -> None:
    archive, asked = tmp_path / "archive", tmp_path / "requests.jsonl"
    archive.mkdir()
    asked.write_bytes(b"{torn")
    _pacb_run(archive, T0)
    arrive(archive, T0 + dt.timedelta(minutes=10))
    provider = FileResearchProvider(archive, requests=asked)
    assert [c.started_by for c in provider.candidates(T0 + dt.timedelta(hours=1))] == [rq.RUN_BY_OPERATOR]
    assert len(provider.problems) == 1 and "requests.jsonl line 1" in provider.problems[0]
