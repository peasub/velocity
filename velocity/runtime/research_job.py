"""The research loads' own job, outside the daily decision window (S18-P02; ADR-014 rule 4; ARCHITECTURE §6.3)::

    <runtime>/venv/bin/python -m velocity.runtime.research_job --mode PAPER

From S17 the paper account also trades, so research loads share its request pacing and run on the iMac outside the
daily decision window (ADR-014 rule 4, INFERRED; S17 checks it). launchd starts this job at 19:00 on the iMac's clock,
Monday to Friday (``ops/imac/com.velocity.research-load.plist``): 21:00 to 22:00 US/Eastern whether the iMac's zone is
UTC-7 or UTC-8, hours after the window closes and before the paper Gateway's nightly restart (about 00:45 on the
iMac's clock, docs/runbooks/IMAC_PAPER_GATEWAY.md).

- **The decision window** (PROPOSED; S17 checks it): Monday to Friday, 07:00 to 20:00 US/Eastern: the pre-open start
  sequence, reconciliation and sends, the session, then the after-close data refresh, research intake and decisions
  (ARCHITECTURE §3). Exchange holidays count as window days: no calendar is needed, and research only waits.
- The job refuses to start inside the window and takes its own lock (``research.lock``, never the engine's).
- Each load runs as this job's own child with a deadline: it must end ``MARGIN`` before the next window opens. A load
  still running then is stopped through its own process handle (never by name), and the loads after it wait for the
  next night. A load that fails is logged and counted, and the next one still runs.
- Which loads move to the iMac is S17's choice (ADR-014 rule 4): ``RESEARCH_LOADS`` is empty until then, and the job
  logs that it had nothing to load.
- Loads read the paper Gateway read-only (ADR-014); the job names PAPER for that reason only. Nothing here places,
  changes or cancels an order.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import subprocess
import sys
from typing import Any, Callable, Sequence
from zoneinfo import ZoneInfo

from velocity.data.bars import as_utc
from velocity.reporting.redact import redact
from velocity.runtime.layout import RuntimeLayout
from velocity.runtime.lock import AlreadyRunning, RuntimeLock

log = logging.getLogger("velocity.runtime.research")

EXCHANGE_ZONE = ZoneInfo("America/New_York")
WINDOW_OPENS = dt.time(7, 0)
WINDOW_CLOSES = dt.time(20, 0)
MARGIN = dt.timedelta(minutes=30)
JOB_MODE = "PAPER"
RESEARCH_LOADS: tuple[tuple[str, ...], ...] = ()  # each: arguments after the venv's python, run in the code folder (S17)


def in_decision_window(at: dt.datetime) -> bool:
    et = as_utc(at, "at").astimezone(EXCHANGE_ZONE)
    return et.weekday() < 5 and WINDOW_OPENS <= et.time() < WINDOW_CLOSES


def next_window_opens(at: dt.datetime) -> dt.datetime:
    """When the next decision window opens (UTC); ``at`` itself when it is inside one."""
    at = as_utc(at, "at")
    if in_decision_window(at):
        return at
    day = at.astimezone(EXCHANGE_ZONE).date()
    for ahead in range(8):
        d = day + dt.timedelta(days=ahead)
        opens = dt.datetime.combine(d, WINDOW_OPENS, tzinfo=EXCHANGE_ZONE).astimezone(dt.timezone.utc)
        if d.weekday() < 5 and opens > at:
            return opens
    raise AssertionError("a weekday comes within 8 days")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def main(argv: Sequence[str] | None = None, *, layout: RuntimeLayout | None = None,
         loads: Sequence[Sequence[str]] = RESEARCH_LOADS, clock: Callable[[], dt.datetime] = _now,
         run: Callable[..., Any] = subprocess.run) -> int:
    """Run the night's loads; always exit 0 (the job has no restart: launchd starts it again the next evening)."""
    parser = argparse.ArgumentParser(prog="python -m velocity.runtime.research_job", add_help=False,
                                     exit_on_error=False)
    parser.add_argument("--mode", required=True)
    try:
        args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    except (argparse.ArgumentError, SystemExit) as exc:
        log.error("refused: the research job takes only --mode %s (%s)", JOB_MODE, redact(exc))
        return 0
    if args.mode != JOB_MODE:
        log.error("refused: research loads read the paper Gateway only (ADR-014); --mode must be %s", JOB_MODE)
        return 0
    if in_decision_window(clock()):
        log.error("refused: inside the daily decision window (Monday to Friday, %s to %s US/Eastern); research "
                  "loads run outside it (ADR-014 rule 4)", WINDOW_OPENS, WINDOW_CLOSES)
        return 0
    layout = layout or RuntimeLayout.default()
    try:
        lock = RuntimeLock.acquire(layout.research_lock_path, now=clock())
    except AlreadyRunning:
        log.error("refused: another research job holds %s", layout.research_lock_path.name)
        return 0
    except OSError as exc:
        log.error("refused: the research lock cannot be used (%s)", redact(exc))
        return 0
    with lock:
        if not loads:
            log.info("nothing to load: S17 names the research loads that move to the iMac (ADR-014 rule 4)")
            return 0
        done = failed = 0
        for index, load in enumerate(loads):
            left = next_window_opens(clock()) - MARGIN - clock()
            if left <= dt.timedelta(0):
                log.warning("deadline: %d load(s) wait for the next night", len(loads) - index)
                break
            name = " ".join(load[:2])
            try:
                result = run([str(layout.python), *load], cwd=str(layout.app), stdin=subprocess.DEVNULL,
                             timeout=left.total_seconds(), check=False)
            except subprocess.TimeoutExpired:
                failed += 1
                log.error("stopped at the deadline (its own child, by its handle): %s; %d load(s) wait for the "
                          "next night", redact(name), len(loads) - index - 1)
                break
            except OSError as exc:
                failed += 1
                log.error("load %s did not start: %s", redact(name), redact(exc))
                continue
            if result.returncode == 0:
                done += 1
            else:
                failed += 1
                log.error("load %s failed with exit code %s; the next load still runs", redact(name),
                          result.returncode)
        log.info("research loads: %d done, %d failed, of %d", done, failed, len(loads))
    return 0


if __name__ == "__main__":
    import time
    logging.Formatter.converter = time.gmtime  # log times in UTC (ADR-008)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)sZ %(levelname)s %(name)s: %(message)s")
    sys.exit(main())
