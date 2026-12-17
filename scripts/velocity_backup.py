#!/usr/bin/env python3
"""Backups, the rehearsal restore, log rotation and the operator's ledger restore (S18-P05; velocity.runtime.backup,
velocity.runtime.logrotate; docs/runbooks/BACKUP_AND_RESTORE.md).

    .venv/bin/python scripts/velocity_backup.py status   [--to DIR]
    .venv/bin/python scripts/velocity_backup.py backup   [--to DIR]
    .venv/bin/python scripts/velocity_backup.py rehearse [--to DIR] [--set NAME] [--scratch DIR]
    .venv/bin/python scripts/velocity_backup.py rotate
    .venv/bin/python scripts/velocity_backup.py daily    [--to DIR]     # the com.velocity.housekeeping job
    .venv/bin/python scripts/velocity_backup.py restore-ledger --mode PAPER --set NAME --words "..." [--to DIR]
                                                               [--not-damaged]

``--to`` is the backup folder: ``~/velocity-backups`` on the iMac's own disk by default, or a folder on an external
drive (``/Volumes/<drive>/velocity-backups``); never in git or a cloud folder (the module refuses them).

- ``backup`` writes one set, rehearses it and prunes the old ones; inside the daily decision window (07:00 to 20:00
  US/Eastern, Monday to Friday) the stores are skipped so the engine is never blocked, and the rest is still copied.
- ``rehearse`` restores a set (the newest by default) into a scratch folder and checks it; ``--scratch`` keeps it,
  under ``<scratch>/rehearsal-<set>/``, and is refused when it is, lies in or holds a live folder (the data folder,
  the runtime folder, a ledger's or the halts folder) or the backup folder: a rehearsal never puts anything back.
- ``rotate`` copies each log through ``redact`` to ``<log>.<UTC date>``, cuts it, and deletes copies older than 14 days.
- ``daily`` is ``backup`` then ``rotate``. Both take the housekeeping lock (``<runtime>/run/housekeeping.lock``), never
  the engine's.

**Only the operator runs ``restore-ledger``, on a terminal. An agent (any AI session) or a script runs only
``status``, ``rehearse``, ``backup`` and ``rotate``.** A restore puts an older ledger back, which the hash chain cannot
see (DATA_CONTRACTS §3), so it is the operator's step in ``docs/runbooks/LEDGER_REPAIR.md`` step 3, followed by IBKR
reconciliation before any order. It asks for the set's name typed again, and is refused (exit 2, nothing changed) when
stdin is not a terminal or the name typed does not match, or when the ledger is not damaged (it opens cleanly) unless
the operator adds ``--not-damaged``, which is recorded. It never touches the intent allocator's high-water mark.

Exit codes: 0 done; 1 a part or a log failed, a rehearsal found a problem, the restore did not complete, or any
other error (a disk or permission error included: printed through redact, never a traceback); 2 refused, nothing
changed (or a wrong command line); 3 the set is written but incomplete (a store busy, or skipped in the window). Every
line printed passes ``velocity.reporting.redact``, except a set's name standing alone (a UTC time,
``backup.SET_NAME``: digits, never a secret), which redact's key rule would hide as ``[token]``; a name inside a
labelled value stays hidden with the value (``_shown``). Nothing here connects to IBKR or sends an order.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Callable, Iterable, TextIO

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.config.loader import CONFIG_DIR, Mode  # noqa: E402
from velocity.engine.clock import utc_now  # noqa: E402
from velocity.reporting.redact import redact  # noqa: E402
from velocity.runtime import backup  # noqa: E402
from velocity.runtime.layout import RuntimeLayout  # noqa: E402
from velocity.runtime.lock import AlreadyRunning, RuntimeLock  # noqa: E402
from velocity.runtime.logrotate import FAILED as ROTATION_FAILED  # noqa: E402
from velocity.runtime.logrotate import RotationError, RotationPlan, default_rotation, rotate  # noqa: E402
from velocity.runtime.research_job import in_decision_window  # noqa: E402

DONE, FAILED, REFUSED, INCOMPLETE = 0, 1, 2, 3
HOUSEKEEPING_LOCK = "housekeeping.lock"


# A stand-in's letters: no digit, no hex letter, no U, F or D (an account's prefix), no label word (token, secret,
# password, api_key): ``redact`` leaves 16 of them standing alone as they are, and treats them in a run or after a
# label exactly as it treats a set's name, which is 16 characters of the same classes
_STAND_IN = "GHJKLMNPQRSVWXYZ"


def _stand_in(i: int) -> str:
    return "QZXWQZXWQZXW" + "".join(_STAND_IN[(i >> shift) & 15] for shift in (12, 8, 4, 0))


def _shown(text: str, names: Iterable[str] = ()) -> str:
    """``text`` through ``redact``, each set name in ``names`` left as it is. A name has the shape of an Alpha Vantage
    key (16 upper-case letters and digits) and would read ``[token]`` (Juno's S18-P05 review, P2-1); it is shown only
    when it is a set's UTC time (``SET_NAME``) standing alone. The whole text is redacted at once, each name replaced by
    a stand-in first and put back after, so a label still hides its whole value, a name in it included (R2-P3-2). The
    result is then checked: with each name shown read as ``[token]``, it must be exactly ``redact(text)``, or
    ``redact(text)`` itself is shown (fail closed: a name may be hidden, a secret never shown). The check also covers a
    text that holds a stand-in itself, and a registered secret that holds a name."""
    keep =sorted({n for n in names if n and backup.SET_NAME.fullmatch(n)}, key=len, reverse=True)
    hidden = redact(text)
    if not keep:
        return hidden
    found = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(map(re.escape, keep)) + r")(?![A-Za-z0-9])")
    stand_ins = {name: _stand_in(i) for i, name in enumerate(keep)}
    shown = redact(found.sub(lambda m: stand_ins[m.group(1)], text))
    for name, stand_in in stand_ins.items():
        shown = shown.replace(stand_in, name)
    return shown if found.sub("[token]", shown) == hidden else hidden


def _say(out: TextIO, text: str, names: Iterable[str] = ()) -> None:
    print(_shown(text, names), file=out)


def _ask(prompt: str) -> str | None:
    """The operator's answer, typed on a terminal; None when stdin is not one (a script, a pipe, an agent's session),
    which refuses the restore (as ``scripts/velocity_kill.py`` refuses a release)."""
    if sys.stdin is None or not sys.stdin.isatty():
        return None
    try:
        print(prompt, end="", file=sys.stderr, flush=True)
        return input()
    except (EOFError, KeyboardInterrupt, OSError, ValueError):
        return ""


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scripts/velocity_backup.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "backup", "rehearse", "daily", "restore-ledger"):
        p = sub.add_parser(name)
        p.add_argument("--to", type=Path, default=backup.DEFAULT_DESTINATION, help="the backup folder")
        if name in ("rehearse", "restore-ledger"):
            p.add_argument("--set", dest="set_name", required=name == "restore-ledger",
                           help="the set's name (its UTC time, e.g. 20261216T011500Z)")
        if name == "rehearse":
            p.add_argument("--scratch", type=Path, help="a new or empty folder to restore into, kept afterwards; never "
                                                        "a live folder or the backup folder")
        if name == "restore-ledger":
            p.add_argument("--mode", required=True, choices=[m.value for m in backup.LEDGER_MODES])
            p.add_argument("--words", required=True, help="why, in the operator's own words")
            p.add_argument("--not-damaged", action="store_true",
                           help="replace a ledger that opens cleanly anyway (recorded in RESTORE.json)")
    sub.add_parser("rotate")
    return parser.parse_args(argv)


def _backup(args: argparse.Namespace, plan: backup.BackupPlan, now: dt.datetime, out: TextIO,
            min_free: int) -> int:
    copy_stores = not in_decision_window(now)
    try:
        result = backup.take_backup(plan, now, copy_stores=copy_stores, min_free=min_free)
    except backup.BackupError as exc:
        _say(out, f"NOT backed up: {exc}")
        return FAILED
    _say(out, f"set {result.set_dir.name} in {result.set_dir.parent}: "
              f"{'complete' if result.complete else 'INCOMPLETE'}; {result.linked} unchanged file(s) linked",
         [result.set_dir.name])
    for part in result.parts:
        seq = f" seq {part.seq}" if part.part == "ledger" and part.status == backup.OK else ""
        _say(out, f"  {part.key}: {part.status}{seq}" + (f" ({part.detail})" if part.detail else ""))
    for path in result.pruned:
        _say(out, f"  pruned {path.name}", [path.name])
    if result.failed:
        return FAILED
    return DONE if result.complete else INCOMPLETE


def _rotate(plan: RotationPlan, now: dt.datetime, out: TextIO) -> int:
    try:
        results = rotate(plan, now)
    except (RotationError, OSError) as exc:
        _say(out, f"NOT rotated: {exc}")
        return FAILED
    for r in results:
        line = f"log {r.log}: {r.status}" + (f", {r.copied} bytes to {r.copy.name}" if r.copy else "")
        if r.nul_prefix:
            line += f"; WARNING: {r.nul_prefix} NUL bytes at its start: its writer does not append, lines may be lost"
        if r.pruned:
            line += f"; deleted {len(r.pruned)} copies older than {plan.keep_days} days"
        if r.detail:
            line += f" ({r.detail})"
        _say(out, line)
    return FAILED if any(r.status == ROTATION_FAILED for r in results) else DONE


def _rehearse(args: argparse.Namespace, live: list[Path], out: TextIO) -> int:
    """``live``: the folders a kept scratch folder stays apart from (``backup.live_folders``; P1-1)."""
    found = backup.sets(args.to)
    chosen = [s for s in found if s.name == args.set_name] if args.set_name else found[-1:]
    if not chosen:
        _say(out, f"no finished set {args.set_name or ''} in {args.to}".replace("  ", " "), [args.set_name or ""])
        return REFUSED
    name = chosen[0].name
    try:
        report = backup.rehearse(chosen[0], scratch=args.scratch, apart_from=live)
    except backup.BackupError as exc:
        _say(out, f"NOT rehearsed: {exc}", [name])
        return REFUSED
    for note in report.notes:
        _say(out, f"  {note}", [name])
    for problem in report.problems:
        _say(out, f"  PROBLEM: {problem}", [name])
    _say(out, f"rehearsal of {name}: {'PASS' if report.ok else 'FAIL'}"
              + (f"; restored copy kept in {report.scratch}" if report.scratch else ""), [name])
    return DONE if report.ok else FAILED


def _restore(args: argparse.Namespace, layout: RuntimeLayout, config_dir: Path, now: dt.datetime, out: TextIO,
             confirm: Callable[[str], str | None]) -> int:
    mode = Mode(args.mode)
    ledger = backup.config_value(mode, "persistence", "ledger_path", config_dir)
    set_dir = Path(args.to).expanduser() / args.set_name
    names = [args.set_name, backup.stamp(now)]  # the set, and the stamp of the folder the damaged files go to
    typed = confirm(_shown(f"Restore the {mode.value} ledger {ledger} from the set {args.set_name}? It puts an older "
                           "ledger back, which the hash chain cannot see; IBKR reconciliation must follow before any "
                           "order. Type the set's name again to confirm: ", names))
    if typed is None:
        _say(out, "refused: a restore is the operator's own step, typed on a terminal (stdin is not one); an agent "
                  "or a script runs only status, rehearse, backup and rotate. Nothing was changed")
        return REFUSED
    if typed.strip() != args.set_name:
        _say(out, "refused: the name typed does not match the set; nothing was changed")
        return REFUSED
    try:
        result = backup.restore_ledger(set_dir, Path(ledger).expanduser(), mode=mode, words=args.words, layout=layout,
                                       data_dir=backup.data_folder(config_dir), now=now, not_damaged=args.not_damaged)
    except backup.RestoreRefused as exc:
        text = str(exc)
        _say(out, ("NOT COMPLETE: " if text.startswith("RESTORED, BUT") else "refused: ") + text, names)
        return FAILED if text.startswith("RESTORED, BUT") else REFUSED
    except Exception as exc:  # any error, possibly after the files were replaced: printed, never a traceback (R2-P3-1)
        _say(out, f"NOT COMPLETE: {type(exc).__name__}: {exc}. The restore may have stopped part way: look in "
                  f"{set_dir.parent / backup.BEFORE_RESTORE} for the files that were there and RESTORE.json; no "
                  "orders; ask Claude and Juno", names)
        return FAILED
    _say(out, f"restored: {result.ledger} from {result.set_name}, at seq {result.seq}. The files that were there and "
              f"the record of this restore are in {result.kept_aside}", names)
    if result.not_damaged:
        _say(out, "the ledger it replaced was not shown to be damaged (it opened cleanly, or its check failed): "
                  "replaced on the operator's --not-damaged (recorded)")
    if result.damaged_head:
        _say(out, f"the damaged anchor named seq {result.damaged_head.get('seq')}: lines after {result.seq} are the "
                  "lost range")
    if result.lost_intents:
        _say(out, f"order intents the damaged log still shows after seq {result.seq}: {', '.join(result.lost_intents)}")
    _say(out, "next, before any order:")
    for n, step in enumerate(backup.NEXT_STEPS, 1):
        _say(out, f"  {n}. {step}")
    return DONE


def main(argv: list[str] | None = None, *, layout: RuntimeLayout | None = None,
         plan: backup.BackupPlan | None = None, rotation: RotationPlan | None = None,
         config_dir: Path = CONFIG_DIR, now: Callable[[], dt.datetime] = utc_now, out: TextIO = sys.stdout,
         confirm: Callable[[str], str | None] = _ask, min_free: int = backup.MIN_FREE_BYTES) -> int:
    try:
        args = _parse(argv)
    except SystemExit as exc:
        return REFUSED if exc.code else DONE
    layout = layout or RuntimeLayout.default()
    at = now()
    try:
        return _run(args, layout, plan, rotation, config_dir, at, out, confirm, min_free)
    except Exception as exc:  # any error, a disk one included: printed through redact, never a traceback (R2-P3-1)
        _say(out, f"ERROR: {type(exc).__name__}: {exc}")
        return FAILED


def _run(args: argparse.Namespace, layout: RuntimeLayout, plan: backup.BackupPlan | None,
         rotation: RotationPlan | None, config_dir: Path, at: dt.datetime, out: TextIO,
         confirm: Callable[[str], str | None], min_free: int) -> int:
    if args.command == "status":
        print(json.dumps(backup.status(args.to, at), indent=2, sort_keys=True), file=out)
        return DONE
    if args.command == "restore-ledger":
        return _restore(args, layout, config_dir, at, out, confirm)
    if args.command == "rehearse":
        try:
            plan = plan or backup.default_plan(args.to, layout=layout, config_dir=config_dir)
        except backup.BackupError as exc:
            _say(out, f"NOT rehearsed: {exc}")
            return REFUSED
        return _rehearse(args, backup.live_folders(plan, backup.data_folder(config_dir), layout.root), out)
    rotation = rotation or default_rotation(layout, ledgers=backup.ledger_paths(config_dir),
                                            data_dir=backup.data_folder(config_dir))
    try:
        with RuntimeLock.acquire(layout.run / HOUSEKEEPING_LOCK, now=at):
            if args.command == "rotate":
                return _rotate(rotation, at, out)
            plan = plan or backup.default_plan(args.to, layout=layout, config_dir=config_dir)
            code = _backup(args, plan, at, out, min_free)
            if args.command == "daily" and _rotate(rotation, at, out) == FAILED:
                code = FAILED
            return code
    except AlreadyRunning:
        _say(out, "refused: another housekeeping run holds its lock; nothing was changed")
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
