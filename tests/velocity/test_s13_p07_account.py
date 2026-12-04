"""S13-P07 task 4: the account and mode before every send (ARCHITECTURE §3.1 check 1; RK-5, ADR-002 rule 4, ADR-017
rule 7).

A fresh ``BrokerReader.account()`` read backs each send: a ``DU…`` account only in PAPER (on ``paper_allow_list`` when
it names any), a live ``U…`` account only on ``live_allow_list`` in LIVE_READ_ONLY and LIVE, an exact match; any other
prefix refuses; and the read is from this connection, fresh. One test per refusal (acceptance 2). All ids are obvious
fakes; nothing connects.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from pathlib import Path

import pytest

from test_risk_engine import LIVE_LIMITS, PAPER_LIMITS, Account, flat, Fixed, risk
from velocity.broker.link import LinkMonitor
from velocity.broker.types import AccountSnapshot
from velocity.risk.account import SEND_READ_MAX_AGE, account_at_send

UTC = dt.timezone.utc
UP = dt.datetime(2026, 10, 13, 12, 0, tzinfo=UTC)  # the link connected and had its fresh read
NOW = UP + dt.timedelta(hours=1)
PAPER_ID, OTHER_PAPER, LIVE_ID, OTHER_LIVE = "DU0000001", "DU0000002", "U0000001", "U0000002"


def snap(account_id: str = PAPER_ID, at: dt.datetime = NOW - dt.timedelta(seconds=5)) -> AccountSnapshot:
    return AccountSnapshot(account_id, "USD", D("1000"), D("1000"), D("1000"), at)


def link() -> LinkMonitor:
    return LinkMonitor.up(UP)


def check(mode: str, snapshot: object, allow: tuple[str, ...] = (), monitor: LinkMonitor | None = None) -> str | None:
    found = account_at_send(mode, snapshot, allow, now=NOW, link=(monitor or link()).status())
    return None if found is None else found.code


@pytest.mark.parametrize("mode, account_id, allow", [
    ("PAPER", PAPER_ID, ()),  # PAPER with no list names any paper account
    ("PAPER", PAPER_ID, (PAPER_ID, LIVE_ID)),
    ("LIVE", LIVE_ID, (LIVE_ID,)),
    ("LIVE_READ_ONLY", LIVE_ID, (LIVE_ID,)),
])
def test_the_right_account_for_the_mode_passes(mode: str, account_id: str, allow: tuple[str, ...]) -> None:
    assert check(mode, snap(account_id), allow) is None


@pytest.mark.parametrize("mode, account_id, allow", [
    ("PAPER", LIVE_ID, (LIVE_ID,)),  # a live account in PAPER, even on a list
    ("LIVE", PAPER_ID, (PAPER_ID,)),  # a paper account in LIVE, even on the list
    ("LIVE_READ_ONLY", PAPER_ID, (PAPER_ID,)),
])
def test_the_wrong_account_kind_refuses(mode: str, account_id: str, allow: tuple[str, ...]) -> None:
    assert check(mode, snap(account_id), allow) == "ACCOUNT_MODE_MISMATCH"


@pytest.mark.parametrize("mode, account_id, allow", [
    ("PAPER", OTHER_PAPER, (PAPER_ID,)),
    ("LIVE", OTHER_LIVE, (LIVE_ID,)),
    ("LIVE", LIVE_ID, ()),  # an empty live list matches nothing
    ("LIVE", LIVE_ID, ("U00000010",)),  # exact match on the full id, never a prefix
])
def test_an_id_not_on_the_allow_list_refuses(mode: str, account_id: str, allow: tuple[str, ...]) -> None:
    assert check(mode, snap(account_id), allow) == "ACCOUNT_NOT_ALLOWED"


@pytest.mark.parametrize("account_id", ["DF0000001", "F0000001", "XU0000001", "U", "DU", "u0000001", "DU0000001A"])
@pytest.mark.parametrize("mode", ["PAPER", "LIVE"])
def test_an_unknown_prefix_refuses(mode: str, account_id: str) -> None:
    assert check(mode, snap(account_id), (account_id,)) == "ACCOUNT_UNKNOWN"


@pytest.mark.parametrize("mode", ["DEV", "BACKTEST"])
def test_a_simulated_mode_never_sends_to_an_account(mode: str) -> None:
    assert check(mode, snap(), (PAPER_ID,)) == "ACCOUNT_IN_SIM_MODE"


def test_a_read_that_is_not_fresh_refuses() -> None:
    old = NOW - SEND_READ_MAX_AGE - dt.timedelta(seconds=1)
    assert check("PAPER", snap(at=old)) == "ACCOUNT_READ_STALE"
    assert check("PAPER", snap(at=NOW + dt.timedelta(seconds=1))) == "ACCOUNT_READ_STALE"  # from the future
    assert check("PAPER", snap(at=NOW - SEND_READ_MAX_AGE)) is None


def test_a_read_from_before_the_last_reconnect_is_not_from_this_connection() -> None:
    monitor = link()
    monitor.system(1100, NOW - dt.timedelta(minutes=1))  # lost, then back: reads only until a fresh read
    monitor.system(1102, NOW - dt.timedelta(seconds=50))
    assert check("PAPER", snap(at=NOW - dt.timedelta(seconds=55)), monitor=monitor) == "ACCOUNT_LINK_NOT_CONNECTED"
    monitor.fresh_read(lambda: None, NOW - dt.timedelta(seconds=40))
    assert check("PAPER", snap(at=NOW - dt.timedelta(seconds=55)), monitor=monitor) == "ACCOUNT_READ_BEFORE_RECONNECT"
    assert check("PAPER", snap(at=NOW - dt.timedelta(seconds=30)), monitor=monitor) is None


@pytest.mark.parametrize("event", ["lost", "down", "none"])
def test_no_send_without_a_connected_link(event: str) -> None:
    monitor = link()
    if event == "lost":
        monitor.system(1100, NOW - dt.timedelta(seconds=1))
    elif event == "down":
        monitor.disconnected(NOW - dt.timedelta(seconds=1))
    status = None if event == "none" else monitor.status()
    found = account_at_send("PAPER", snap(), (), now=NOW, link=status)
    assert found is not None and found.code == "ACCOUNT_LINK_NOT_CONNECTED"


def test_no_read_refuses_and_a_naive_clock_raises() -> None:
    assert check("PAPER", None) == "ACCOUNT_UNREADABLE"
    assert check("PAPER", PAPER_ID) == "ACCOUNT_UNREADABLE"  # an id is not a read
    with pytest.raises(ValueError, match="timezone-aware"):
        account_at_send("PAPER", snap(), (), now=NOW.replace(tzinfo=None), link=link().status())


def test_no_reason_ever_holds_the_account_id() -> None:
    """ADR-002 rule 7: the full id stays inside velocity.risk; no reason text names it."""
    cases = [("PAPER", snap(LIVE_ID), ()), ("LIVE", snap(OTHER_LIVE), (LIVE_ID,)), ("PAPER", snap("DF0000001"), ()),
             ("PAPER", snap(at=NOW - dt.timedelta(hours=1)), ())]
    for mode, s, allow in cases:
        found = account_at_send(mode, s, allow, now=NOW, link=link().status())
        assert found is not None and s.account_id not in found.text and "0000" not in found.text


def test_risk_checks_with_its_own_mode_and_allow_list(tmp_path: Path) -> None:
    """The executor hands risk the read and the link; the allow-list stays risk's (ARCHITECTURE §3.1, owner
    velocity.risk)."""
    paper = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ID), allow_list=(PAPER_ID,),
                 exposure=Fixed(flat("300000")))
    assert paper.check_account(snap(PAPER_ID), link=link().status(), now=NOW) is None
    assert paper.check_account(snap(OTHER_PAPER), link=link().status(), now=NOW).code == "ACCOUNT_NOT_ALLOWED"  # type: ignore[union-attr]
    live = risk(tmp_path, mode="LIVE", limits=LIVE_LIMITS, account=Account(LIVE_ID), allow_list=(LIVE_ID,),
                exposure=Fixed(flat("300")))
    assert live.check_account(snap(LIVE_ID), link=link().status(), now=NOW) is None
    assert live.check_account(snap(PAPER_ID), link=link().status(), now=NOW).code == "ACCOUNT_MODE_MISMATCH"  # type: ignore[union-attr]
