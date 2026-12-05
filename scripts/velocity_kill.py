#!/usr/bin/env python3
"""The operator's kill command (S14-P09; RK-3, ARCHITECTURE §3.2; Juno's S12-P05 review round 2, R2-P2-3).

    .venv/bin/python scripts/velocity_kill.py --mode LIVE kill FLATTEN --words "flatten everything now"
    .venv/bin/python scripts/velocity_kill.py --mode PAPER kill STOP_ENTRIES --words "pause new trades"
    .venv/bin/python scripts/velocity_kill.py --mode LIVE kill FLATTEN --security NASDAQ:AAPL --words "sell AAPL"
    .venv/bin/python scripts/velocity_kill.py --mode LIVE kill REDUCE --security NYSE:IBM --quantity 3 --words "..."
    .venv/bin/python scripts/velocity_kill.py --mode LIVE release OPERATOR_KILL-2026-11-27-4-20261128T013205.123456Z \
        --words "resume"
    .venv/bin/python scripts/velocity_kill.py --mode LIVE status

It records the operator's command, in the operator's own words, in the mode's halt file
(``velocity.ledger.halt_file.halt_path``: the file the engine reads), through ``HaltBook.kill`` or
``HaltBook.release(by="operator")``. The four policies: STOP_ENTRIES (no new entries), CANCEL_PENDING_ENTRIES (and
working entries cancelled), REDUCE (sell a named number of one stock's shares), FLATTEN (sell every share in scope at
each close until flat). It never connects to IBKR, and never places, changes or cancels an order itself: the
engine's next check reads the file and acts, through risk (ADR-016).

It says "recorded" only after a fresh read of the file shows the record, and "NOT recorded" otherwise:
- exit 0: recorded (``status``: the file read whole);
- exit 1: NOT recorded, the halt file did not keep it or a fresh read does not show it (``status``: the file has a
  problem). For a kill: stop the engine and act in TWS by hand. For a release: the halt still binds; repair the file,
  then release again. Runbook: ``docs/runbooks/KILL_COMMAND.md``;
- exit 2: NOT recorded, the command was refused and nothing was written (a daily halt cannot be released, a REDUCE
  names its stock, a wrong halt id, a release not confirmed on a terminal), or the command line is wrong.

**Only the operator runs ``kill`` and ``release``. An agent (any AI session) or a script runs only ``status``**
(Juno's S14-P09 review, P2-5): a release loosens risk, the one way to do so from outside the engine, and the file
records it as the operator's (AGENTS.md: risk is independent and final; no decision without the operator's words).
So ``release`` asks the operator to type the halt id again on a terminal, and is refused (exit 2, nothing read or
written) when stdin is not a terminal or the id typed does not match. That prompt stops a piped or scripted release
with no terminal; a pseudo-terminal passes it, so it is not a login, and the rule above is what binds an agent.
``kill`` asks nothing: it only tightens, and speed matters.

A per-stock kill (``--security VENUE:TICKER``) is checked for its shape only: the tool reads no account, so it cannot
tell that Velocity holds that id, and an id on the wrong venue (``NYSE:AAPL`` for the ``NASDAQ:AAPL`` Velocity holds)
would be recorded and sell nothing. It says so on every per-stock kill, with how to check the engine's next close;
risk alerts the operator, urgent, when the operator's FLATTEN or REDUCE names a security it neither holds nor has an
order in (P2-4).

Run it on the machine the engine runs on: the file is local, and DEV and BACKTEST have none. There is no default mode.
Free text (the operator's words, every line printed) passes ``velocity.reporting.redact``: no secret, token or account
number in clear is recorded or printed.

**The ledger too** (S14-P09; Juno's S12-P05 review P3-4): once the file holds the command, the tool also appends it to
the mode's ledger (``persistence.ledger_path`` in ``config/<mode>.toml``) as a ``halt_event``, so the hash-chained
ledger keeps the halt history a deleted or older halt file loses, and a restarted engine checks the file against it
(``velocity.risk.halt_history``). A release's record names the facts of the halt it ends, so it ends exactly that one
(Juno's S14-P09 review round 4, P2-1). The file comes first: a ledger that cannot be written (the running engine holds
it, one writer per file; it then records the command itself at its next check) prints a note and changes neither the
file nor the exit code.

A halt id names its trigger, its first session, a count and the time it was made (``velocity.risk.halts.halt_stamp``),
so a kill sent after an older copy of the file was put back never takes a lost kill's id. Copy it from ``status``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import tomllib
from pathlib import Path
from typing import Callable, TextIO

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.config.loader import CONFIG_DIR  # noqa: E402
from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.data.universe import ticker_of  # noqa: E402
from velocity.ledger import AppendLog  # noqa: E402
from velocity.ledger.halt_file import HALT_FOLDER, HALT_MODES, HaltFile, halt_path  # noqa: E402
from velocity.reporting.redact import redact  # noqa: E402
from velocity.risk.halt_history import EVENT_KIND, event_record  # noqa: E402
from velocity.risk.halts import (KILL_NOT_KEPT, OPERATOR, RUNBOOK, Halt, HaltBook, HaltStateError,  # noqa: E402
                                 Policy, Release, Trigger)

RECORDED, NOT_RECORDED, REFUSED = 0, 1, 2
TOOL = "scripts/velocity_kill.py"  # the writer each halt_event of this tool names
WHO = ("Only the operator runs kill and release; an agent or a script runs only status (Juno's S14-P09 review, P2-5). "
       "release asks for the halt id again on a terminal.")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="velocity_kill.py", description="Record the operator's kill command or release "
                                "in the mode's halt file. It sends no order: the engine acts at its next check.",
                                epilog=WHO)
    p.add_argument("--mode", required=True, choices=HALT_MODES, help="the engine's mode (no default)")
    sub = p.add_subparsers(dest="action", required=True)
    kill = sub.add_parser("kill", help="the operator only: stop entries, cancel pending entries, reduce or flatten")
    kill.add_argument("policy", choices=[x.value for x in Policy])
    kill.add_argument("--words", required=True, help="the operator's own words, recorded with the command")
    kill.add_argument("--security", help="one stock (VENUE:TICKER); the whole account when left out (not REDUCE)")
    kill.add_argument("--quantity", type=int, help="REDUCE only: the shares to sell")
    release = sub.add_parser("release", help="the operator only, on a terminal: end a total loss halt or an operator "
                             "kill, from the next session (asks for the halt id again)")
    release.add_argument("halt_id", help="the halt to release, as status lists it")
    release.add_argument("--words", required=True, help="the operator's own words, recorded with the release")
    sub.add_parser("status", help="list the halts binding the decision session in progress (writes nothing; the only "
                   "command an agent or a script runs)")
    return p


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _say(out: TextIO, text: str) -> None:
    print(redact(text), file=out)


def _ask(prompt: str) -> str | None:
    """The operator's answer, typed on a terminal; None when stdin is not one (a script, a pipe, an agent's session),
    which refuses the release (Juno's S14-P09 review, P2-5)."""
    if sys.stdin is None or not sys.stdin.isatty():
        return None
    try:
        print(prompt, end="", file=sys.stderr, flush=True)  # seen on the terminal even when stdout is piped
        return input()
    except (EOFError, KeyboardInterrupt, OSError, ValueError):  # nothing readable typed: refused like a wrong id
        return ""


def _unconfirmed(args: argparse.Namespace, path: Path, confirm: Callable[[str], str | None]) -> str | None:
    """Why a release is refused before the file is read or written: no terminal, or the halt id typed again does not
    match it. None once the operator has typed it again (P2-5)."""
    typed = confirm(redact(f"Release {args.halt_id} in {path}? It loosens risk from the next decision session and is "
                           "recorded as the operator's. Type the halt id again to confirm: "))
    if typed is None:
        return ("a release is the operator's own step, confirmed by typing the halt id again on a terminal, and stdin "
                "is not one. An agent or a script runs only status")
    if typed.strip() != args.halt_id.strip():
        return "the halt id typed again does not match it"
    return None


def _unchecked(halt: Halt) -> str:
    """The warning on every per-stock kill (Juno's S14-P09 review, P2-4): the tool cannot check the id, and how the
    operator checks it at the engine's next close."""
    sid = halt.security_id
    if halt.policy in (Policy.FLATTEN, Policy.REDUCE):
        check = (f"After the engine's next close, check that its journal shows a KILL_{halt.policy.value} sale of "
                 f"{sid} (its decision id starts kill/{halt.halt_id}); risk alerts the operator (urgent) when this "
                 "kill names a stock it neither holds nor has an order in")
    else:
        check = f"Check {sid} against the id Velocity's alerts and journal name for that stock"
    return (f"warning: this tool reads no account, so it cannot check that Velocity holds {sid}. Velocity keys a stock "
            f"by VENUE:TICKER, its primary US listing, and a kill on another venue's id does nothing to the position. "
            f"{check}")


def _in_progress(book: HaltBook, calendar: MarketCalendar, at: dt.datetime) -> dt.date:
    """The decision session in progress at ``at``: the last closed session, never before the newest recorded close
    (as ``HaltBook`` counts it)."""
    newest = max((m.session for m in book.marks()), default=None)
    found = calendar.last_closed_session(at)
    return found if newest is None else max(found, newest)


def _status(book: HaltBook, calendar: MarketCalendar, at: dt.datetime, path: Path, out: TextIO) -> int:
    session = _in_progress(book, calendar, at)
    state = book.state(session)
    _say(out, f"{path}: decision session in progress {session.isoformat()}")
    for h in state.halts:
        where = "the whole account" if h.security_id is None else h.security_id
        words = f" ({h.words})" if h.words else ""
        _say(out, f"  {h.halt_id}: {h.trigger.value}, {h.policy.value} on {where} since {h.session.isoformat()}"
                  f"{words}")
    if not state.halts:
        _say(out, "  no halt binds it")
    if state.problem:
        _say(out, f"PROBLEM: {state.problem}. Every entry waits until the halt file is repaired ({RUNBOOK})")
        return NOT_RECORDED
    return RECORDED


def _words(args: argparse.Namespace) -> str:
    return redact(args.words).strip()  # the operator's words, with any secret or account number hidden


def _record(args: argparse.Namespace, book: HaltBook, at: dt.datetime) -> Halt | Release:
    if args.action == "kill":
        if args.security is not None:
            ticker_of(args.security)  # VENUE:TICKER on a US venue, as the engine keys its holdings: else refused
        return book.kill(Policy(args.policy), words=_words(args), at=at, security_id=args.security,
                         quantity=args.quantity)
    return book.release(args.halt_id, by=OPERATOR, words=_words(args), at=at)


def _shown(record: Halt | Release, fresh: HaltBook) -> bool:
    return record in (fresh.halts() if isinstance(record, Halt) else fresh.releases())


def _landed(args: argparse.Namespace, at: dt.datetime, fresh: HaltBook) -> Halt | Release | None:
    """This command's record in a fresh read, found by what it holds, when the write raised: a write can fail after
    the new file is already in place (its folder's sync), so the file may hold it anyway."""
    if args.action == "kill":
        return next((h for h in fresh.halts() if h.trigger is Trigger.OPERATOR_KILL and h.set_at == at
                     and h.words == _words(args) and h.policy.value == args.policy), None)
    return next((r for r in fresh.releases() if r.halt_id == args.halt_id and r.by == OPERATOR and r.at == at
                 and r.words == _words(args)), None)


def _advice(action: str) -> str:
    """What the operator does when a command is NOT recorded (``docs/runbooks/KILL_COMMAND.md``)."""
    if action == "kill":
        return KILL_NOT_KEPT
    if action == "release":
        return ("The halt still binds. Run status; if it shows a PROBLEM, repair the halt file (restore its last good "
                f"copy; never delete it), then release again ({RUNBOOK})")
    return f"Nothing was written. Repair the halt file if it cannot be read ({RUNBOOK})"


def _ledger_path(mode: str) -> Path:
    """The mode's ledger, as the engine opens it: ``persistence.ledger_path`` in ``config/<mode>.toml``."""
    with open(CONFIG_DIR / f"{mode.lower()}.toml", "rb") as settings:
        return Path(tomllib.load(settings)["persistence"]["ledger_path"]).expanduser()


def _to_ledger(mode: str, record: Halt | Release, ledger: Callable[[str], Path], fresh: HaltBook) -> str:
    """Append ``record``'s ``halt_event`` to the mode's ledger, after the halt file holds it; never raises. A release
    names the facts of the halt it ends, as ``fresh`` (the file read again) holds it, so it ends exactly that one
    (Juno's S14-P09 review round 4, P2-1). Returns the line to print: a ledger that cannot be written changes neither
    the file nor the exit code."""
    path: Path | str = "the mode's ledger"
    try:
        ends = None if isinstance(record, Halt) else next((h for h in fresh.halts() if h.halt_id == record.halt_id),
                                                          None)
        path = ledger(mode)
        with AppendLog.open(path, mode=mode) as log:
            log.append(EVENT_KIND, event_record(record, mode=mode, recorded_by=TOOL, halt=ends))
    except Exception as exc:
        return (f"note: {path} did not record it as well ({type(exc).__name__}: {exc}). The halt file holds it and it "
                "binds; a running engine holds the ledger and records it there at its next check")
    return f"the ledger {path} records it too (halt_event), so a halt file lost later cannot hide it"


def _what(record: Halt | Release) -> str:
    if isinstance(record, Halt):
        where = "the whole account" if record.security_id is None else record.security_id
        return (f"the operator's kill command, {record.policy.value} on {where} ({record.halt_id}), binding from "
                f"decision session {record.session.isoformat()}")
    return (f"the operator's release of {record.halt_id}: it still binds decision session {record.after.isoformat()} "
            "and ends from the next one")


def main(argv: list[str] | None = None, *, folder: Path = HALT_FOLDER, now: Callable[[], dt.datetime] = _now,
         out: TextIO = sys.stdout, confirm: Callable[[str], str | None] = _ask,
         ledger: Callable[[str], Path] | None = None) -> int:
    """Run the command; returns the exit code (the module docstring). ``folder``, ``now``, ``confirm`` (a release's
    halt id typed again, or None with no terminal) and ``ledger`` (the mode's ledger path; by default the mode's
    settings file names it) are for tests."""
    args = _parser().parse_args(argv)
    path = halt_path(args.mode, folder)
    try:
        if args.action == "release":
            why = _unconfirmed(args, path, confirm)  # before the clock is read: the release is made once confirmed
            if why is not None:
                _say(out, f"NOT recorded: refused, nothing was written ({why})")
                return REFUSED
        at = now()
        calendar = MarketCalendar()
        if args.action == "status":
            return _status(HaltBook(args.mode, HaltFile(path), sessions=calendar), calendar, at, path, out)
        new = not path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        book = HaltBook(args.mode, HaltFile(path), sessions=calendar)
        try:
            record = _record(args, book, at)
        except HaltStateError as exc:  # the write raised; the file may still hold it, so it is read again
            landed = _landed(args, at, HaltBook(args.mode, HaltFile(path), sessions=calendar))
            if landed is None:
                _say(out, f"NOT recorded: {exc}")  # the message carries the advice, the kill's or the release's
                return NOT_RECORDED
            _say(out, f"note: the write reported an error ({book.problem}), yet a fresh read of {path} shows the "
                      "record")
            record = landed
        except ValueError as exc:
            if book.problem:  # an unreadable file, not the command, may be why the book refused it
                _say(out, f"NOT recorded: the halt file cannot be read whole ({book.problem}), so the command could "
                          f"not be checked against it ({exc}). {_advice(args.action)}")
                return NOT_RECORDED
            _say(out, f"NOT recorded: refused, nothing was written ({exc})")  # refused before anything was written
            return REFUSED
        fresh = HaltBook(args.mode, HaltFile(path), sessions=calendar)  # a fresh read of the file, as the engine's
        if not _shown(record, fresh):
            _say(out, f"NOT recorded: a fresh read of {path} does not show {_what(record)} ({fresh.problem}). "
                      f"{_advice(args.action)}")
            return NOT_RECORDED
    except Exception as exc:  # fail closed: anything unexpected is NOT recorded
        _say(out, f"NOT recorded: {type(exc).__name__}: {exc}. {_advice(args.action)}")
        return NOT_RECORDED
    _say(out, f"recorded: {_what(record)}, in {path}, in the operator's words ({record.words}). The engine acts at "
              "its next check, through risk: this tool sends no order")
    if isinstance(record, Halt) and record.security_id is not None:
        _say(out, _unchecked(record))
    if fresh.problem:
        _say(out, f"warning: the halt file has a problem ({fresh.problem}): every entry waits until it is repaired "
                  f"({RUNBOOK})")
    if new:
        _say(out, f"note: {path} is new. Check that this is the machine and the mode the engine runs in: an engine "
                  "elsewhere does not read this file")
    _say(out, _to_ledger(args.mode, record, ledger or _ledger_path, fresh))  # last: the file holds it, as said
    return RECORDED


if __name__ == "__main__":
    sys.exit(main())
