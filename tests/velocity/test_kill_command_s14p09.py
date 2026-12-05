"""S14-P09: the operator's kill command (``scripts/velocity_kill.py``), Juno's S12-P05 round 3 P3s (R3-P3-1 to
R3-P3-4; R3-P3-4's case is in ``test_halts_s12p05.RELEASES``) and the FLATTEN race (review P3-8).

Acceptance: the tool reports NOT recorded and exits non-zero on Juno's probe file (a release the table refuses) and
on a failed write; it reports recorded only when a fresh read shows the record; the engine's next check binds a
recorded FLATTEN; a FLATTEN written between the cancels and the sales at one close never leaves a second exit beside
a resting one.

All account ids are obvious fakes. Nothing connects to anything, and no order is placed, changed or cancelled: the
halt files live in a temporary folder, and the executors are the simulator or fakes.
"""

from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import io
import json
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Callable

import pytest

from seam_scan import ROOT
from test_halts_s12p05 import (FlakyFile, Script, _append_release, _losing_book, backtest, bars_of, bracket, close,
                               file_book, observe, opening, sim_book, stop_order, verdicts)
from test_risk_engine import (AAA, BBB, BIG, CAL, DAY, PAPER_ACCOUNT, PAPER_LIMITS, SESSIONS, SID, WHY, Account, Fixed,
                              buy, clock_at, codes, flat, risk)
from test_risk_s12p07 import live
from velocity.engine.clock import timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.runner import run
from velocity.ledger import AppendLog
from velocity.ledger.halt_file import HALT_MODES, HaltFile, halt_path
from velocity.orchestrator.types import Action, Leg, Proposal, WorkingOrder
from velocity.risk.halts import CONNECTED_MODES, Halt, HaltBook, HaltStateError, Policy, Trigger

S = SESSIONS
AT = close(S[7]) + dt.timedelta(minutes=5)  # the operator's command, five minutes after S7's close

_spec = importlib.util.spec_from_file_location("velocity_kill", ROOT / "scripts" / "velocity_kill.py")
assert _spec is not None and _spec.loader is not None
vk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vk)
CONFIGURED_LEDGER = vk._ledger_path  # the tool's own lookup, before the fixture below replaces it


@pytest.fixture(autouse=True)
def _ledger_in_tmp(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The tool's ledger (S14-P09, P3-4) is the mode's ``persistence.ledger_path``; here it is always a file under
    ``tmp_path``, so no test writes a ledger in the real ``~/velocity-data``."""
    monkeypatch.setattr(vk, "_ledger_path", lambda mode: tmp_path / "ledger" / mode.lower())


def tool(folder: Path, *argv: str, at: dt.datetime = AT,
         confirm: Callable[[str], str | None] | None = None) -> tuple[int, str]:
    """The tool, run as the operator would: a release's halt id typed again on a terminal unless ``confirm`` says
    otherwise (Juno's S14-P09 review, P2-5)."""
    halt_id = argv[argv.index("release") + 1] if "release" in argv else None
    out = io.StringIO()
    code = vk.main(list(argv), folder=folder, now=lambda: at, out=out,
                   confirm=confirm or (lambda prompt: halt_id))
    return code, out.getvalue()


def losing(folder: Path) -> HaltBook:
    """The engine's LIVE book in the tool's file: S5 loses 15 (a daily halt) and ends 55 below the 300 peak (a total
    halt); S6 and S7 are observed after it (as ``_losing_book``)."""
    book = file_book(folder, "LIVE", halt_path("LIVE", folder).name)
    opening(book, S[0], "300")
    for day, equity in zip(S[1:8], ("290", "280", "270", "260", "245", "245", "245")):
        observe(book, day, equity)
    return book


def append(path: Path, **release: str) -> None:
    """A release appended by hand, as an older tool would (its time S7's close unless given)."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["releases"].append({"words": "by hand", "at": close(S[7]).isoformat(), **release})
    path.write_text(json.dumps(doc), encoding="utf-8")


def said_recorded(said: str) -> bool:
    return any(line.startswith("recorded") for line in said.splitlines())


def total_of(book: HaltBook) -> Halt:
    return next(h for h in book.halts() if h.trigger is Trigger.TOTAL_LOSS)


# --------------------------------------------------------------------------- the command tool (R2-P2-3)


def test_the_halt_file_is_one_per_connected_mode_at_a_path_fixed_in_code(tmp_path: Path) -> None:
    assert set(HALT_MODES) == CONNECTED_MODES
    assert {halt_path(m, tmp_path).name for m in HALT_MODES} == {"paper.json", "live_read_only.json", "live.json"}
    for mode in ("DEV", "BACKTEST", "live", ""):
        with pytest.raises(ValueError, match="keeps no halt file"):
            halt_path(mode, tmp_path)


def test_the_tool_says_not_recorded_on_junos_probe_file_and_writes_nothing(tmp_path: Path) -> None:
    """Juno's probe (R2-P2-3): an older tool appended a release of a daily halt, which the table refuses, so the file
    no longer reads back whole. The FLATTEN is NOT recorded, the exit is 1, the advice is the kill's (stop the engine,
    act in TWS by hand), the file is unchanged and the engine sees no kill."""
    engine = losing(tmp_path)
    path = halt_path("LIVE", tmp_path)
    append(path, halt_id=f"DAILY_LOSS-{S[5]}", after=str(S[7]), by="operator", words="an older tool")
    stray = path.read_text(encoding="utf-8")
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "FLATTEN", "--words", "the operator: flatten everything")
    assert code == 1 and said.startswith("NOT recorded") and not said_recorded(said)
    assert "does not allow" in said and "act in TWS by hand" in said and "KILL_COMMAND.md" in said
    assert path.read_text(encoding="utf-8") == stray
    assert Trigger.OPERATOR_KILL not in {h.trigger for h in engine.state(S[7]).halts}


@pytest.mark.parametrize("command", ["kill", "release"])
def test_the_tool_says_not_recorded_when_the_write_fails(tmp_path: Path, command: str) -> None:
    """A failed write (the lock cannot be taken: here its path is a folder) is NOT recorded, with the advice for the
    command: for a kill, act in TWS by hand; for a release, the halt still binds and the operator releases again after
    the repair (R3-P3-3), never the kill's advice. The file is unchanged."""
    engine = losing(tmp_path)
    path = halt_path("LIVE", tmp_path)
    good = path.read_text(encoding="utf-8")
    lock = path.with_name(path.name + ".lock")
    lock.unlink()
    lock.mkdir()
    argv = ["kill", "STOP_ENTRIES"] if command == "kill" else ["release", total_of(engine).halt_id]
    code, said = tool(tmp_path, "--mode", "LIVE", *argv, "--words", "the operator's words")
    assert code == 1 and said.startswith("NOT recorded") and not said_recorded(said)
    if command == "kill":
        assert "act in TWS by hand" in said
    else:
        assert "still binds" in said and "release again" in said and "TWS" not in said
    assert path.read_text(encoding="utf-8") == good
    assert not (tmp_path / "ledger").exists()  # NOT recorded in the file: nothing reaches the ledger (P3-4)


def test_the_tool_says_recorded_only_when_a_fresh_read_shows_the_record(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """A book that answers a kill without keeping it (a store that claims a write it never made) is caught by the
    fresh read of the file: NOT recorded, exit 1."""
    losing(tmp_path)
    claimed = Halt("OPERATOR_KILL-2026-09-11-9", Trigger.OPERATOR_KILL, Policy.FLATTEN, S[7], "the operator's kill",
                   AT, words="the operator: flatten")
    monkeypatch.setattr(vk.HaltBook, "kill", lambda self, policy, **kw: claimed)
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "FLATTEN", "--words", "the operator: flatten")
    assert code == 1 and "NOT recorded: a fresh read" in said and not said_recorded(said)


def test_a_recorded_flatten_binds_the_engines_next_check(tmp_path: Path) -> None:
    """PAPER: the engine's risk on the mode's halt file sells nothing before; the tool records the operator's
    FLATTEN (exit 0, after a fresh read); the engine's next check sells every share at the open, through risk's
    review, and vetoes a new entry."""
    book = HaltBook("PAPER", HaltFile(halt_path("PAPER", tmp_path)), sessions=CAL)
    held = flat("300000", holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),)})
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), halts=book,
             exposure=Fixed(held))
    assert r.kill_sales(DAY) == []
    code, said = tool(tmp_path, "--mode", "PAPER", "kill", "FLATTEN", "--words", "the operator: flatten",
                      at=close(DAY) + dt.timedelta(minutes=5))
    assert code == 0 and said.startswith("recorded:") and "this tool sends no order" in said and "is new" not in said
    [sale] = r.kill_sales(DAY)
    assert (sale.security_id, sale.action, sale.legs[0].quantity, sale.legs[0].kind) == (AAA, Action.EXIT, 12,
                                                                                          Kind.MARKET_ON_OPEN)
    assert {x.code for x in sale.reasons} == {"KILL_FLATTEN"}
    assert "HALT_OPERATOR_KILL" in codes(r.review(buy(BBB, qty=5, limit="50", stop="48")))


def test_the_tool_records_the_operators_release_and_refuses_what_the_table_does_not_allow(tmp_path: Path) -> None:
    """A daily halt is never released: refused, exit 2, nothing written. The total halt's release is recorded and
    binds the engine's next check: the session in progress still waits, the next one is free."""
    engine = losing(tmp_path)
    path = halt_path("LIVE", tmp_path)
    before = path.read_text(encoding="utf-8")
    code, said = tool(tmp_path, "--mode", "LIVE", "release", f"DAILY_LOSS-{S[5]}", "--words", "resume")
    assert code == 2 and said.startswith("NOT recorded: refused, nothing was written")
    assert path.read_text(encoding="utf-8") == before
    total = total_of(engine)
    code, said = tool(tmp_path, "--mode", "LIVE", "release", total.halt_id, "--words", "the operator: reviewed, resume")
    assert code == 0 and said.startswith("recorded:") and f"still binds decision session {S[7]}" in said
    assert engine.state(S[7]).problem is None and total in engine.state(S[7]).halts and engine.state(S[8]).halts == ()


@pytest.mark.parametrize("typed, why", [(None, "stdin is not one. An agent or a script runs only status"),
                                        ("TOTAL_LOSS-1999-01-01", "does not match"), ("", "does not match")])
def test_a_release_needs_the_halt_id_typed_again_on_a_terminal(tmp_path: Path, typed: str | None, why: str) -> None:
    """Juno's S14-P09 review, P2-5: a release loosens risk and is recorded as the operator's, so the tool asks for the
    halt id again. No terminal (a script, a pipe, an agent's session), a wrong id or nothing typed: refused, exit 2,
    the file byte for byte unchanged, and the total halt still binds the next session. The prompt names the halt."""
    engine = losing(tmp_path)
    path = halt_path("LIVE", tmp_path)
    before = path.read_text(encoding="utf-8")
    total = total_of(engine)
    asked: list[str] = []
    code, said = tool(tmp_path, "--mode", "LIVE", "release", total.halt_id, "--words", "the operator: resume",
                      confirm=lambda prompt: asked.append(prompt) or typed)
    assert code == 2 and said.startswith("NOT recorded: refused, nothing was written") and why in said
    assert not said_recorded(said) and path.read_text(encoding="utf-8") == before
    assert len(asked) == 1 and total.halt_id in asked[0] and "Type the halt id again" in asked[0]
    assert total in engine.state(S[8]).halts


def test_kill_and_status_ask_nothing(tmp_path: Path) -> None:
    """P2-5: only a release asks; a kill only tightens and speed matters, and status writes nothing."""
    def never(prompt: str) -> str:
        raise AssertionError("asked")

    losing(tmp_path)
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "STOP_ENTRIES", "--words", "pause", confirm=never)
    assert code == 0 and said_recorded(said)
    assert tool(tmp_path, "--mode", "LIVE", "status", confirm=never)[0] == 0


class Terminal(io.StringIO):
    """A terminal the operator types on (``isatty``), for the default prompt."""

    def isatty(self) -> bool:
        return True


def test_the_default_prompt_refuses_with_no_terminal_and_reads_one_line_on_a_terminal(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """P2-5, the real prompt (``_ask``): a halt id piped in (stdin not a terminal) or no stdin at all is refused
    without reading it, exit 2, nothing written. On a terminal the operator's line is read, so the release is
    recorded; an end of input there is nothing typed, refused."""
    engine = losing(tmp_path)
    path = halt_path("LIVE", tmp_path)
    before = path.read_text(encoding="utf-8")
    total = total_of(engine)
    argv = ["--mode", "LIVE", "release", total.halt_id, "--words", "the operator: resume"]
    for stdin in (io.StringIO(total.halt_id + "\n"), None, Terminal("")):
        monkeypatch.setattr(vk.sys, "stdin", stdin)
        out = io.StringIO()
        assert vk.main(argv, folder=tmp_path, now=lambda: AT, out=out) == 2, stdin
        assert "refused, nothing was written" in out.getvalue() and path.read_text(encoding="utf-8") == before
    monkeypatch.setattr(vk.sys, "stdin", Terminal(f"  {total.halt_id}  \n"))
    out = io.StringIO()
    assert vk.main(argv, folder=tmp_path, now=lambda: AT, out=out) == 0 and out.getvalue().startswith("recorded:")
    assert "Type the halt id again" in capsys.readouterr().err  # on the terminal even when stdout is piped
    assert total in engine.state(S[7]).halts and engine.state(S[8]).halts == ()


def test_the_release_prompt_and_its_refusal_pass_the_redaction_rule(tmp_path: Path) -> None:
    """Juno's probe F with the prompt: a halt id carrying a token is masked in the prompt and in every printed line
    (exit 2: no such halt)."""
    asked: list[str] = []
    code, said = tool(tmp_path, "--mode", "LIVE", "release", "token=abcdef123456", "--words", "resume",
                      confirm=lambda prompt: asked.append(prompt) or "token=abcdef123456")
    assert code == 2 and "no halt" in said and "abcdef123456" not in said + asked[0]


def test_the_tool_refuses_a_reduce_with_no_stock_and_writes_nothing(tmp_path: Path) -> None:
    code, said = tool(tmp_path, "--mode", "PAPER", "kill", "REDUCE", "--quantity", "3", "--words", "sell 3")
    assert code == 2 and "refused" in said and not halt_path("PAPER", tmp_path).exists()


@pytest.mark.parametrize("argv", [["kill", "FLATTEN", "--words", "no mode"], ["--mode", "BACKTEST", "status"],
                                  ["--mode", "DEV", "kill", "FLATTEN", "--words", "x"],
                                  ["--mode", "LIVE", "kill", "FLATTEN"], ["--mode", "LIVE", "release", "X-1"]])
def test_the_tool_needs_a_connected_mode_and_the_operators_words(tmp_path: Path, argv: list[str],
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """No default mode (ambiguity fails closed), no halt file for DEV or BACKTEST, and no command without words."""
    with pytest.raises(SystemExit) as stopped:
        vk.main(argv, folder=tmp_path, now=lambda: AT)
    assert stopped.value.code == 2 and list(tmp_path.iterdir()) == []


def test_the_operators_words_and_the_output_pass_the_redaction_rule(tmp_path: Path) -> None:
    """An account number or a token typed into the words is masked before it is recorded or printed (ADR-002 rule 7).
    The numbers are obvious fakes."""
    code, said = tool(tmp_path, "--mode", "PAPER", "kill", "STOP_ENTRIES", "--words",
                      "pause DU1234567 token=abcdef123456", at=close(DAY) + dt.timedelta(minutes=5))
    text = halt_path("PAPER", tmp_path).read_text(encoding="utf-8")
    assert code == 0 and "DU*****67" in text and "DU1234567" not in text and "abcdef123456" not in text
    assert "DU1234567" not in said and "abcdef123456" not in said
    assert "is new" in said  # no engine has written this file yet: the operator checks the machine and the mode


def test_status_lists_what_binds_and_names_a_problem(tmp_path: Path) -> None:
    """Status writes nothing. On the probe file it names the problem (exit 1) and still lists the halts that bind:
    a read drops only the refused release (R3-P3-1)."""
    engine = losing(tmp_path)
    path = halt_path("LIVE", tmp_path)
    total = total_of(engine)
    code, said = tool(tmp_path, "--mode", "LIVE", "status")
    assert code == 0 and total.halt_id in said and "PROBLEM" not in said
    append(path, halt_id=f"DAILY_LOSS-{S[5]}", after=str(S[7]), by="operator", words="an older tool")
    stray = path.read_text(encoding="utf-8")
    code, said = tool(tmp_path, "--mode", "LIVE", "status")
    assert code == 1 and "PROBLEM" in said and "does not allow" in said and total.halt_id in said
    assert path.read_text(encoding="utf-8") == stray
    assert tool(tmp_path / "none", "--mode", "LIVE", "status")[0] == 0 and not (tmp_path / "none").exists()


@pytest.mark.parametrize("security", ["AAPL", "nasdaq:aapl", "TSX:SHOP", "NASDAQ:"])
def test_the_tool_refuses_a_security_id_not_shaped_venue_ticker_on_a_us_venue(tmp_path: Path, security: str) -> None:
    """The shape only (Juno's S14-P09 review, P2-4: the old name claimed more): an id that is not VENUE:TICKER on a US
    venue is refused (exit 2), nothing written. Whether the engine holds the id is not checked here: see the next
    tests."""
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "FLATTEN", "--security", security, "--words", "sell it")
    assert code == 2 and "refused" in said and "not a US security id" in said
    assert not halt_path("LIVE", tmp_path).exists()


@pytest.mark.parametrize("policy, extra, check", [("FLATTEN", [], "KILL_FLATTEN sale of NYSE:AAPL"),
                                                  ("REDUCE", ["--quantity", "3"], "KILL_REDUCE sale of NYSE:AAPL"),
                                                  ("STOP_ENTRIES", [], "against the id Velocity's alerts")])
def test_every_per_stock_kill_says_the_tool_cannot_check_the_id(tmp_path: Path, policy: str, extra: list[str],
                                                                check: str) -> None:
    """Juno's S14-P09 review, P2-4, probe D: ``--security NYSE:AAPL`` when Velocity keys the stock ``NASDAQ:AAPL``.
    The tool reads no account, so it records the kill (exit 0) and says, never a bare "recorded", that it cannot
    check the id, how Velocity keys a stock, and how to check the engine's next close: a selling kill's sale in the
    journal, and risk's urgent alert. An account-wide kill has no id to check, so no such warning."""
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", policy, "--security", "NYSE:AAPL", *extra,
                      "--words", "the operator: AAPL")
    lines = said.splitlines()
    assert code == 0 and lines[0].startswith("recorded:") and "NYSE:AAPL" in lines[0]
    [warning] = [line for line in lines if line.startswith("warning: this tool reads no account")]
    assert "cannot check that Velocity holds NYSE:AAPL" in warning and "VENUE:TICKER" in warning and check in warning
    sells = policy != "STOP_ENTRIES"
    assert ("risk alerts the operator (urgent)" in warning) is sells
    assert ("(its decision id starts kill/OPERATOR_KILL-" in warning) is sells
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "FLATTEN", "--words", "the operator: flatten everything")
    assert code == 0 and said_recorded(said) and "cannot check" not in said


def paper(tmp_path: Path, exposure: Any, **kw: Any) -> Any:
    """A PAPER risk engine on ``exposure``, with its own persisted halt book and alert outbox (``risk``'s wiring)."""
    return risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), exposure=exposure, **kw)


def unheld(r: Any) -> dict[str, tuple[str, bool]]:
    """Risk's ``kill-unheld:`` alerts (P2-4) in its outbox, which keeps each alert once by its id: (text, urgent)."""
    return {a.alert_id: (a.text, a.urgent) for a in r.alerts.pending() if a.alert_id.startswith("kill-unheld:")}


def test_risk_alerts_once_urgent_when_a_selling_halt_names_a_stock_it_neither_holds_nor_has_an_order_in(
        tmp_path: Path) -> None:
    """P2-4, risk's half: PAPER holds 12 AAA (``NASDAQ:AAA``) with its stop. The operator's FLATTEN names
    ``NYSE:AAA``: no sale is proposed, and the operator is told, urgent, under one id per halt, naming the id risk
    does hold. A FLATTEN on the right id sells and raises no such alert. A REDUCE on a stock with only a working
    order in it is not "neither", and a whole-account FLATTEN names no id. The alert changes no sale (telemetry)."""
    wrong = "NYSE:" + AAA.partition(":")[2]
    r = paper(tmp_path, Fixed(flat("300000", holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),),
                                                                          BBB: (stop_order(BBB, 4, "40"),)})))
    halt = r.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=close(DAY), security_id=wrong)
    assert r.kill_sales(DAY) == [] and r.kill_sales(DAY) == []
    [(alert_id, (text, urgent))] = unheld(r).items()
    assert alert_id == f"kill-unheld:{halt.halt_id}" and urgent
    assert f"neither holds {wrong} nor has an order in it" in text and f"Risk holds or has an order in {AAA}." in text
    assert "send the kill command again on the right id" in text
    r.halts.kill(Policy.REDUCE, words="the operator: sell 2 BBB", at=close(DAY), security_id=BBB, quantity=2)
    right = r.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=close(DAY), security_id=AAA)
    sales = r.kill_sales(DAY)
    assert [(p.security_id, p.legs[0].quantity) for p in sales] == [(AAA, 12)]
    assert {x.code for x in sales[0].reasons} == {"KILL_FLATTEN"} and right.halt_id in sales[0].reasons[0].text
    assert list(unheld(r)) == [alert_id]
    whole = paper(tmp_path, Fixed(flat("300000")))
    whole.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=close(DAY))
    whole.halts.trip(Trigger.KNOWN_QTY_DIFF, text="held 14, expected 12", at=close(DAY), security_id=wrong, quantity=2)
    assert whole.kill_sales(DAY) == [] and unheld(whole) == {}  # reconciliation's REDUCE names IBKR's own id


def test_an_operator_reduce_on_a_wrong_id_alerts_too(tmp_path: Path) -> None:
    """Juno's S14-P09 round 2, R2-P3-3 (mutant K15: the alert limited to FLATTEN passed every test): the docstring and
    ARCHITECTURE promise the alert for the operator's REDUCE as well. PAPER holds 12 AAA; a REDUCE of 3 names
    ``NYSE:AAA``: nothing is sold and the operator is told, urgent, once."""
    wrong = "NYSE:" + AAA.partition(":")[2]
    r = paper(tmp_path, Fixed(flat("300000", holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),)})))
    halt = r.halts.kill(Policy.REDUCE, words="the operator: sell 3 AAA", at=close(DAY), security_id=wrong, quantity=3)
    assert r.kill_sales(DAY) == []
    [(alert_id, (text, urgent))] = unheld(r).items()
    assert alert_id == f"kill-unheld:{halt.halt_id}" and urgent and f"neither holds {wrong}" in text


def test_a_reviewed_sale_of_a_halt_whose_id_extends_this_ones_does_not_silence_the_alert(tmp_path: Path) -> None:
    """Juno's S14-P09 round 2, R2-P3-3 (mutant K12: ``startswith(own)`` for ``startswith(own + "/")`` passed every
    test): a halt ``...-1`` must not take the reviewed sale of halt ``...-10`` (``kill/...-10/<session>``) as its
    own. The wrong-id FLATTEN still alerts; its own reviewed sale (``kill/<id>/<session>``) still silences it."""
    wrong = "NYSE:" + AAA.partition(":")[2]
    r = paper(tmp_path, Fixed(flat("300000", holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),)})))
    halt = r.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=close(DAY), security_id=wrong)
    r._reviewed.add(f"kill/{halt.halt_id}0/{DAY.isoformat()}")  # type: ignore[attr-defined]  # a halt whose id extends it
    assert r.kill_sales(DAY) == [] and list(unheld(r)) == [f"kill-unheld:{halt.halt_id}"]
    other = paper(tmp_path, Fixed(flat("300000", holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),)})))
    own = other.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=close(DAY), security_id=wrong)
    other._reviewed.add(f"kill/{own.halt_id}/{DAY.isoformat()}")  # type: ignore[attr-defined]
    assert other.kill_sales(DAY) == [] and unheld(other) == {}


def test_a_flatten_whose_entry_it_cancelled_is_not_called_a_wrong_id(tmp_path: Path) -> None:
    """P2-4 (Kai's code review): a FLATTEN on BBB, where only a working entry rests, finds an order at DAY's close and
    cancels it; at the next close nothing is held or working, yet the id has proved right, so no alert. A process
    restarted after that has no such memory, and alerts (its text says "If Velocity held none of it ... nothing is
    wrong")."""
    entry = WorkingOrder("E-1", "d2", BBB, "entry", Side.BUY, Kind.LIMIT, 5, D("50"), None, None, TimeInForce.GTC)
    source = Fixed(flat("300000", working={BBB: (entry,)}))
    r = paper(tmp_path, source)
    kill = r.halts.kill(Policy.FLATTEN, words="the operator: sell BBB", at=close(DAY), security_id=BBB)
    assert [c.order_id for c in r.cancels()] == ["E-1"] and r.kill_sales(DAY) == [] and unheld(r) == {}
    after = S[S.index(DAY) + 1]
    source.value = flat("300000", day=after)
    assert r.kill_sales(after) == [] and unheld(r) == {}
    restarted = paper(tmp_path, source, halts=r.halts)
    assert restarted.kill_sales(after) == [] and list(unheld(restarted)) == [f"kill-unheld:{kill.halt_id}"]


def test_the_unheld_alert_never_stops_a_kill_sale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P2-4 (Kai's code review): the alert is telemetry. When its own work raises (here the reviewed ids cannot be
    read), the FLATTEN on the right id still sells every share at that close."""
    class Unreadable(set):  # type: ignore[type-arg]
        def __iter__(self) -> Any:
            raise RuntimeError("the reviewed ids cannot be read")

    r = paper(tmp_path, Fixed(flat("300000", holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),)})))
    monkeypatch.setattr(r, "_reviewed", Unreadable(r._reviewed))  # type: ignore[attr-defined]
    r.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=close(DAY), security_id="NYSE:AAA")
    r.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=close(DAY), security_id=AAA)
    assert [(p.security_id, p.legs[0].quantity) for p in r.kill_sales(DAY)] == [(AAA, 12)] and unheld(r) == {}


def test_no_unheld_alert_once_the_halts_own_sale_emptied_the_position(tmp_path: Path) -> None:
    """P2-4: the FLATTEN's sale of the 12 AAA is reviewed at DAY's close (in the ledger) and fills. At the next close
    nothing is held or working, which reads like a wrong id, but the halt's own sale was reviewed, so no alert; a risk
    engine restarted on the same ledger knows it too. Without a reviewed sale the same exposure alerts."""
    ledger = AppendLog.open(tmp_path / "ledger.jsonl")
    source = Fixed(flat("300000", holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),)}))
    r = paper(tmp_path, source, ledger=ledger)
    kill = r.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=close(DAY), security_id=AAA)
    [sale] = r.kill_sales(DAY)
    assert codes(r.review(sale)) == {"WITHIN_LIMITS"}
    after = S[S.index(DAY) + 1]
    source.value = flat("300240", day=after)  # the sale filled and nothing works: the next close finds it empty
    assert r.kill_sales(after) == [] and unheld(r) == {}
    again = paper(tmp_path, source, ledger=ledger, halts=r.halts)
    assert again.kill_sales(after) == [] and unheld(again) == {}
    fresh = paper(tmp_path, source, halts=r.halts)  # a ledger with no sale of it: the empty position reads as wrong
    assert fresh.kill_sales(after) == [] and list(unheld(fresh)) == [f"kill-unheld:{kill.halt_id}"]


def test_an_entry_approved_at_this_close_is_an_order_for_the_unheld_alert(tmp_path: Path) -> None:
    """P2-4: a BUY of BBB approved at DAY's close is not in the exposure until the loop submits it. A FLATTEN on BBB
    written after that review names a real order (FLATTEN cancels it), not a wrong id: no alert at that close."""
    r = paper(tmp_path, Fixed(flat("300000")))
    assert codes(r.review(buy(BBB, qty=5, limit="50", stop="48"))) == {"WITHIN_LIMITS"}
    r.halts.kill(Policy.FLATTEN, words="the operator: sell BBB", at=close(DAY), security_id=BBB)
    assert r.kill_sales(DAY) == [] and unheld(r) == {}


@pytest.mark.parametrize("command", ["kill", "release"])
def test_a_write_that_reports_an_error_after_the_file_is_in_place_is_read_again(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    """The store's folder sync can fail after the new file is already in place: the book raises NOT recorded, but the
    file holds the command and the engine adopts it. The tool reads the file again and says recorded, not "act in
    TWS by hand" or "release again"."""
    engine = losing(tmp_path)
    real = HaltFile.update

    def late_failure(self: HaltFile, change: Any) -> Any:
        real(self, change)
        raise OSError("the folder's fsync failed")

    monkeypatch.setattr(HaltFile, "update", late_failure)
    argv = ["kill", "STOP_ENTRIES"] if command == "kill" else ["release", total_of(engine).halt_id]
    code, said = tool(tmp_path, "--mode", "LIVE", *argv, "--words", "the operator's words")
    monkeypatch.setattr(HaltFile, "update", real)
    assert code == 0 and said_recorded(said) and "write reported an error" in said and "TWS" not in said
    state = engine.state(S[7])
    if command == "kill":
        assert Trigger.OPERATOR_KILL in {h.trigger for h in state.halts}
    else:
        assert total_of(engine) in state.halts and engine.state(S[8]).halts == ()


def test_a_command_on_an_unreadable_file_is_not_recorded_never_called_refused(tmp_path: Path) -> None:
    """On a file that cannot be read the book knows no halt, so a release names "no halt": that is the file's fault,
    not the command's. NOT recorded (exit 1) with the repair advice, never exit 2's "resend it"."""
    path = halt_path("LIVE", tmp_path)
    path.write_text("{not json", encoding="utf-8")
    code, said = tool(tmp_path, "--mode", "LIVE", "release", "TOTAL_LOSS-2026-09-09", "--words", "resume")
    assert code == 1 and "cannot be read whole" in said and "release again" in said and "TWS" not in said
    assert path.read_text(encoding="utf-8") == "{not json"


@pytest.mark.parametrize("command", ["kill", "release", "status"])
def test_an_unexpected_failure_is_not_recorded_with_the_advice_of_its_command(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    """Fail closed on anything unexpected (here the calendar cannot be built), with each command's own advice: only a
    kill sends the operator to TWS."""
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the calendar could not be built")

    monkeypatch.setattr(vk, "MarketCalendar", broken)
    argv = {"kill": ["kill", "FLATTEN", "--words", "flatten"], "release": ["release", "X-1", "--words", "resume"],
            "status": ["status"]}[command]
    code, said = tool(tmp_path, "--mode", "LIVE", *argv)
    assert code == 1 and said.startswith("NOT recorded") and ("TWS" in said) is (command == "kill")


def test_the_tool_reaches_no_broker_and_names_no_order_call() -> None:
    """It never connects to IBKR and never places, changes or cancels an order itself (ADR-016): no broker, network
    or order import, and no ``place``, ``cancel`` or ``amend`` call."""
    tree = ast.parse((ROOT / "scripts" / "velocity_kill.py").read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    banned = ("velocity.broker", "velocity.engine", "ib_async", "ib_insync", "socket", "urllib", "http", "requests")
    assert not [m for m in imported if m.startswith(banned)]
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not calls & {"place", "cancel", "amend", "connect", "connectAsync"}


# --------------------------------------------------------------------------- Juno's S12-P05 round 3


def test_a_restart_on_a_file_with_one_refused_release_keeps_every_other_record_binding(tmp_path: Path) -> None:
    """R3-P3-1, Juno's probe C: the file holds an operator FLATTEN and the total halt, plus a hand-written release
    that R2-P3-1 refuses. A restarted engine drops only that release: the FLATTEN still sells and the total halt still
    binds, every entry waits (the problem), and a write never writes over the file."""
    book = _losing_book(tmp_path)
    total = total_of(book)
    kill = file_book(tmp_path).kill(Policy.FLATTEN, words="the operator: flatten", at=AT)
    _append_release(tmp_path, halt_id=total.halt_id, after=str(S[5]), by="operator",
                    at=(close(S[7]) + dt.timedelta(minutes=10)).isoformat())
    path = tmp_path / "halts.json"
    held = path.read_text(encoding="utf-8")
    restarted = file_book(tmp_path)
    state = restarted.state(S[7])
    assert state.problem and "does not allow" in state.problem
    assert {kill, total} <= set(state.halts) and state.flattens(SID) and kill in state.selling()
    assert "HALT_STATE_UNREADABLE" in {r.code for r in state.entry_vetoes(BBB)}
    observe(restarted, S[8], "245")  # the engine's next close: its write is refused, the evidence stays
    assert path.read_text(encoding="utf-8") == held and restarted.problem


def test_trip_of_the_operators_kill_says_not_recorded_like_kill(tmp_path: Path) -> None:
    """R3-P3-2: on Juno's round-2 probe file, the operator's kill through ``trip`` raises NOT recorded too."""
    _losing_book(tmp_path)
    _append_release(tmp_path, halt_id=f"DAILY_LOSS-{S[5]}", after=str(S[7]), by="operator", words="an older tool")
    path = tmp_path / "halts.json"
    stray = path.read_text(encoding="utf-8")
    with pytest.raises(HaltStateError, match="NOT recorded") as raised:
        file_book(tmp_path).trip(Trigger.OPERATOR_KILL, policy=Policy.FLATTEN, words="the operator: flatten",
                                 text="the operator's kill command", at=AT)
    assert "act in TWS by hand" in str(raised.value) and path.read_text(encoding="utf-8") == stray


def test_an_operator_release_not_kept_gives_release_advice_and_is_never_written_later(tmp_path: Path) -> None:
    """R3-P3-3: the release whose write failed raises with the release's advice (the halt still binds; repair, then
    release again), and the same process, still running, never writes it at its next whole read."""
    engine = _losing_book(tmp_path)
    total = total_of(engine)
    path = tmp_path / "halts.json"
    good = path.read_text(encoding="utf-8")
    book = HaltBook("LIVE", FlakyFile(path, fails=1), sessions=CAL)
    with pytest.raises(HaltStateError, match="NOT recorded") as raised:
        book.release(total.halt_id, by="operator", words="the operator: resume", at=AT)
    text = str(raised.value)
    assert "still binds" in text and "release again" in text and "TWS" not in text
    assert all(r.halt_id != total.halt_id for r in book.releases())
    assert total in book.state(S[8]).halts and book.problem is None  # the next read is whole, and writes nothing
    assert path.read_text(encoding="utf-8") == good and total in engine.state(S[8]).halts


# --------------------------------------------------------------------------- the FLATTEN race (Juno's review P3-8)


def resting(quantity: int) -> WorkingOrder:
    """A resting limit exit far above the market (it may never fill), so FLATTEN cancels it."""
    return WorkingOrder("X-far", "d1", AAA, "exit", Side.SELL, Kind.LIMIT, quantity, D("40"), None, None,
                        TimeInForce.GTC)


@pytest.mark.parametrize("when", ["written between the cancels and the sales", "its cancel not yet confirmed"])
def test_no_flatten_sale_beside_a_resting_exit_still_listed(tmp_path: Path, when: str) -> None:
    """P3-8. 12 AAA held with their stop, and a resting limit exit for 5. Written between the close's cancels and its
    kill sales, the FLATTEN finds that exit still working; seen by the close's cancels, the exit is named, and on the
    live path IBKR confirms a cancel later, so the exposure still lists it (``PendingCancel``). Either way nothing is
    sold beside it. Once the exit is gone, the next check sells every share."""
    with_exit = flat(holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"), resting(5))})
    without = flat(holdings={AAA: 12}, working={AAA: (stop_order(AAA, 12, "18"),)})
    book = sim_book()
    source = Fixed(with_exit)
    r = risk(tmp_path, exposure=source, halts=book)
    if when == "written between the cancels and the sales":
        assert r.cancels() == ()
        book.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY))  # another process, at that instant
    else:
        book.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY))
        assert [c.order_id for c in r.cancels()] == ["X-far"]  # asked; IBKR has not confirmed it, so it is listed
    assert r.kill_sales(DAY) == []
    source.value = without  # the cancel confirmed
    assert [(p.security_id, p.legs[0].quantity) for p in r.kill_sales(DAY)] == [(AAA, 12)]


def test_a_flatten_written_between_the_cancels_and_the_sales_never_leaves_a_second_exit(tmp_path: Path,
                                                                                         monkeypatch: pytest.MonkeyPatch
                                                                                         ) -> None:
    """P3-8 through the engine loop (the backtest refuses a second exit with SeamError): 12 SID bought at S1's open,
    a GTC limit exit for all 12 resting far above the market from S1's close. The operator's FLATTEN is written at
    S2's close after the cancels and before the kill sales. Nothing is sold beside the resting exit at S2; S3's open
    cancels it; S3's close sells every share once, filled at S4's open; flat afterwards, the stop gone with it."""
    prices = {d: "100" for d in S[:6]}
    clock, view, executor, r = backtest(tmp_path, bars_of(prices), BIG)
    far = Proposal(f"{S[1]}:{SID}:exit", S[1], SID, Action.EXIT, WHY,
                   legs=(Leg("exit", Side.SELL, Kind.LIMIT, 12, limit=D("150"), tif=TimeInForce.GTC),))
    script = Script({S[0]: lambda c: [bracket(S[0], SID, 12, "100.50", "90")], S[1]: lambda c: [far]})
    sales = r.kill_sales

    def between(session: dt.date) -> Any:
        if session == S[2]:
            r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=clock.now())
        return sales(session)

    monkeypatch.setattr(r, "kill_sales", between)
    journal = run(timeline(CAL, S[0], S[5]), clock, view, script, executor, r)
    kills = {k: v for k, v in verdicts(journal).items() if k.startswith("kill/")}
    assert list(kills.values()) == [("APPROVED", {"WITHIN_LIMITS"})] and all(f"/{S[3]}/" in k for k in kills)
    assert [(f.session, f.quantity) for f in executor.fills if f.side is Side.SELL] == [(S[4], 12)]
    assert executor.portfolio.held(SID) == 0 and executor.working_orders() == {}



# --------------------------------------------------------------------------- the ledger's halt_event (P3-4)

LEDGER = Path("ledger") / "live"  # under tmp_path (the autouse fixture above)


def halt_events(tmp_path: Path) -> list[dict[str, Any]]:
    with AppendLog.open(tmp_path / LEDGER, mode="LIVE") as log:
        return list(log.records("halt_event"))


def test_the_tools_ledger_is_the_one_the_modes_settings_name() -> None:
    """``persistence.ledger_path`` of ``config/<mode>.toml``, the file the engine opens (one ledger per mode)."""
    for mode in HALT_MODES:
        assert CONFIGURED_LEDGER(mode) == Path.home() / "velocity-data" / "ledger" / mode.lower()


def test_a_recorded_kill_and_release_are_halt_events_in_the_ledger_too(tmp_path: Path) -> None:
    """Juno's S12-P05 review P3-4: once the file holds the command, the ledger gets its ``halt_event``: the
    operator's (``by``), in the operator's words with the fake account id masked, at the command's time, written by
    the tool. The release follows the same way; the last line says so."""
    total = total_of(losing(tmp_path))
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "STOP_ENTRIES", "--words", "stop, account DU0000077")
    assert code == 0 and said.startswith("recorded:") and said.splitlines()[-1].startswith("the ledger ")
    code, said = tool(tmp_path, "--mode", "LIVE", "release", total.halt_id, "--words", "the operator: resume")
    assert code == 0 and "records it too (halt_event)" in said
    kill, release = halt_events(tmp_path)
    assert (kill["event"], kill["trigger"], kill["policy"], kill["by"], kill["recorded_by"]) == (
        "HALT", "OPERATOR_KILL", "STOP_ENTRIES", "operator", "scripts/velocity_kill.py")
    assert kill["words"] == "stop, account DU*****77" and kill["known_at"] == AT.isoformat()
    assert (release["event"], release["halt_id"], release["by"], release["words"]) == (
        "RELEASE", total.halt_id, "operator", "the operator: resume")
    # Juno's S14-P09 round 4, P2-1: the release names the facts of the halt it ends, so it ends exactly that one
    assert (release["trigger"], release["policy"], release["security_id"], release["since"]) == (
        "TOTAL_LOSS", "STOP_ENTRIES", None, total.session.isoformat())


def test_a_kill_the_tool_records_while_the_engine_is_stopped_binds_after_the_file_is_lost(tmp_path: Path) -> None:
    """Juno's S14-P09 round 4, P2-4 (her tool-only probe): the engine is stopped, so no review names the kill; the tool
    records it in the file and in the ledger. The halt file is then deleted. The restarted engine knows the kill from
    its ``halt_event`` alone, and vetoes every entry (``HALT_STATE_UNREADABLE``, naming the kill and its policy)."""
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "CANCEL_PENDING_ENTRIES", "--words", "the operator: pause")
    assert code == 0 and "records it too (halt_event)" in said
    path = halt_path("LIVE", tmp_path)
    kill = next(h for h in HaltBook("LIVE", HaltFile(path), sessions=CAL).halts() if h.trigger is Trigger.OPERATOR_KILL)
    assert [e["halt_id"] for e in halt_events(tmp_path)] == [kill.halt_id]
    path.unlink()
    with AppendLog.open(tmp_path / LEDGER, mode="LIVE") as log:
        assert list(log.records("risk_review")) == []  # no review ever named it
        engine = live(tmp_path, clock=clock_at(S[7]), ledger=log, exposure=Fixed(flat("300", day=S[7])),
                      halts=HaltBook("LIVE", HaltFile(path), sessions=CAL))
        verdict = engine.review(buy(BBB, qty=1, limit="50", stop="49.50", session=S[7]))
    assert codes(verdict) == {"HALT_STATE_UNREADABLE"}
    assert f"{kill.halt_id} (OPERATOR_KILL, CANCEL_PENDING_ENTRIES on the whole account" in verdict.reasons[0].text


def test_the_halt_file_is_written_before_the_ledger(tmp_path: Path) -> None:
    """The ledger never holds a command the file does not: the tool asks for the ledger only once a fresh read of the
    file shows the kill."""
    losing(tmp_path)
    asked: list[bool] = []

    def ledger_after_the_file(mode: str) -> Path:
        book = HaltBook(mode, HaltFile(halt_path(mode, tmp_path)), sessions=CAL)
        asked.append(any(h.trigger is Trigger.OPERATOR_KILL for h in book.halts()))
        return tmp_path / LEDGER

    out = io.StringIO()
    argv = ["--mode", "LIVE", "kill", "FLATTEN", "--words", "the operator: flatten"]
    assert vk.main(argv, folder=tmp_path, now=lambda: AT, out=out, ledger=ledger_after_the_file) == 0
    assert asked == [True] and [e["policy"] for e in halt_events(tmp_path)] == ["FLATTEN"]


def test_a_ledger_the_running_engine_holds_never_blocks_the_kill_and_the_engine_records_it(tmp_path: Path) -> None:
    """One writer per ledger: while the engine runs it holds the ledger, so the tool cannot add to it. The kill is
    still recorded in the file (exit 0) with a note, and the engine's risk records it in its own ledger at its next
    read of the halt state."""
    losing(tmp_path)
    with AppendLog.open(tmp_path / LEDGER, mode="LIVE") as engine_ledger:
        code, said = tool(tmp_path, "--mode", "LIVE", "kill", "STOP_ENTRIES", "--words", "the operator: stop")
        assert code == 0 and said.startswith("recorded:") and "did not record it as well (LedgerRefused" in said
        assert "records it there at its next check" in said and list(engine_ledger.records("halt_event")) == []
        kill = next(h for h in HaltBook("LIVE", HaltFile(halt_path("LIVE", tmp_path)), sessions=CAL).halts()
                    if h.trigger is Trigger.OPERATOR_KILL)
        engine = live(tmp_path, clock=clock_at(S[7]), ledger=engine_ledger, exposure=Fixed(flat("245", day=S[7])),
                      halts=HaltBook("LIVE", HaltFile(halt_path("LIVE", tmp_path)), sessions=CAL))
        engine.halt_state(S[7])
        recorded = [e for e in engine_ledger.records("halt_event") if e["halt_id"] == kill.halt_id]
        assert [(e["event"], e["by"], e["recorded_by"]) for e in recorded] == [("HALT", "operator", "velocity.risk")]


def test_a_ledger_of_another_mode_at_the_path_is_a_note_and_never_a_refusal(tmp_path: Path) -> None:
    losing(tmp_path)
    with AppendLog.open(tmp_path / LEDGER, mode="PAPER") as other:  # a wrong ledger_path: the PAPER ledger
        other.append("config_loaded", {"mode": "PAPER", "config_hash": "c" * 64, "git_commit": "0" * 40})
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "STOP_ENTRIES", "--words", "the operator: stop")
    assert code == 0 and said.startswith("recorded:") and "holds PAPER records" in said
    with AppendLog.open(tmp_path / LEDGER, mode="PAPER") as other:
        assert list(other.records("halt_event")) == []


def test_a_refused_command_reaches_neither_the_file_nor_the_ledger(tmp_path: Path) -> None:
    losing(tmp_path)
    code, said = tool(tmp_path, "--mode", "LIVE", "kill", "REDUCE", "--words", "the operator: sell some")
    assert code == 2 and said.startswith("NOT recorded: refused") and not (tmp_path / "ledger").exists()
