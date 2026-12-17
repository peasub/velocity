"""Where Velocity's runtime lives on the iMac (S18-P02; ARCHITECTURE §6.1; DATA_CONTRACTS §3, §5, §6).

Rowan's layout, written by Kai (PROPOSED until Juno's check). Everything sits in the user's home folder, never under
``~/Documents``, ``~/Desktop``, ``~/Downloads`` or iCloud: macOS privacy protection stops a background job from
reading those unless it is granted disk access (the 2026-10-10 LaunchAgent lesson, AGENTS.md).

Two folders, kept apart so a restore of one never rolls the other back:

- ``~/velocity-runtime/`` (``RUNTIME_ROOT``), the runtime folder:
  - ``app/``: the code, a clean checkout the operator installs (S18-P08); the jobs read it and never write it;
  - ``venv/``: the Python environment, built from the hash-pinned ``requirements/*.txt`` (S18-P03's Python);
  - ``run/``: ``velocity.lock``, the single-instance lock (ARCHITECTURE §5.1 rule 4; ``velocity.runtime.lock``);
    ``research.lock``, the research job's own; ``<mode>.restarts.json``, the crash-loop record
    (``velocity.runtime.restarts``); ``<mode>.health.json``, the health file (``velocity.reporting.health``, S18-P06);
  - ``logs/``: what each launchd job writes (``paper.log``, ``rehearsal.log``, ``research-load.log``); S18-P05
    rotates them, never the ledger;
  - ``allocator/``: the intent allocator's high-water mark, ``<mode>.json`` (S13-P08 writes it), outside the ledger's
    folder and outside the data folder, so a ledger restored from a backup never takes the counter back with it
    (DATA_CONTRACTS §3; Juno's S11-P07 review round 2, R2-3).
- ``~/velocity-data/`` (``environment.data_dir`` in all five mode files): the machine-local ``settings.toml`` (a path
  fixed in ``velocity.config.loader``), the ledger with its ``.head`` and ``.lock`` (``persistence.ledger_path``), the
  halt files (``halts/<mode>.json``), the operator's alert outbox (``alerts/<mode>.jsonl``, ``outbox_path``) and the
  data stores (``bars.duckdb``, ``broad.duckdb``, the research archive).

Nothing here holds a secret: secrets stay in the login Keychain (ADR-002 rule 7).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from pathlib import Path

from velocity.config.loader import Mode

RUNTIME_ROOT = Path.home() / "velocity-runtime"
DATA_ROOT = Path.home() / "velocity-data"
ALERT_FOLDER = DATA_ROOT / "alerts"  # fixed in code, as the halt files are (velocity.ledger.halt_file)
OUTBOX_MODES = (Mode.PAPER, Mode.LIVE_READ_ONLY, Mode.LIVE)  # DEV and BACKTEST keep alerts in memory (alerts.py)
JOB_NAMES = {Mode.PAPER: "paper", Mode.BACKTEST: "rehearsal"}  # the service jobs: com.velocity.<name>, logs/<name>.log

# Home-relative folders that macOS privacy protection (TCC) closes to a background job (AGENTS.md, 2026-10-10).
PROTECTED = ("Documents", "Desktop", "Downloads", "Library/Mobile Documents", "Library/CloudStorage")


class LayoutError(ValueError):
    """The runtime layout is unsafe; nothing may start on it."""


def _mode(mode: Mode | str) -> Mode:
    try:
        return Mode(mode)
    except ValueError:
        raise LayoutError(f"unknown mode {mode!r}") from None


@dataclass(frozen=True)
class RuntimeLayout:
    """The runtime folder's parts. ``root`` is absolute; the parts are fixed names under it."""

    root: Path

    def __post_init__(self) -> None:
        root = Path(self.root).expanduser()
        if not root.is_absolute():
            raise LayoutError(f"the runtime folder must be an absolute path, not {self.root}")
        object.__setattr__(self, "root", root)

    @classmethod
    def default(cls) -> "RuntimeLayout":
        return cls(RUNTIME_ROOT)

    @property
    def app(self) -> Path:
        return self.root / "app"

    @property
    def venv(self) -> Path:
        return self.root / "venv"

    @property
    def python(self) -> Path:
        return self.venv / "bin" / "python"

    @property
    def run(self) -> Path:
        return self.root / "run"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def allocator(self) -> Path:
        return self.root / "allocator"

    @property
    def lock_path(self) -> Path:
        return self.run / "velocity.lock"

    @property
    def research_lock_path(self) -> Path:
        return self.run / "research.lock"

    def restart_record(self, mode: Mode | str) -> Path:
        return self.run / f"{_mode(mode).value.lower()}.restarts.json"

    def health_path(self, mode: Mode | str) -> Path:
        """The service's health file (``velocity.reporting.health``, S18-P06), which the dashboard's hero bar reads."""
        return self.run / f"{_mode(mode).value.lower()}.health.json"

    def allocator_path(self, mode: Mode | str) -> Path:
        return self.allocator / f"{_mode(mode).value.lower()}.json"

    def log_path(self, job: str) -> Path:
        if not job or "/" in job or job.startswith("."):
            raise LayoutError(f"a log name is one plain file name, not {job!r}")
        return self.logs / f"{job}.log"


def outbox_path(mode: Mode | str, folder: Path = ALERT_FOLDER) -> Path:
    """The mode's alert outbox (``velocity.reporting.alerts.Alerts``). LayoutError for DEV and BACKTEST: a replay
    never writes an outbox file (S12-P05)."""
    m = _mode(mode)
    if m not in OUTBOX_MODES:
        raise LayoutError(f"{m.value} keeps its alerts in memory: only PAPER, LIVE_READ_ONLY and LIVE have an outbox file")
    return Path(folder) / f"{m.value.lower()}.jsonl"


def _real(path: Path) -> Path:
    return Path(path).expanduser().resolve()  # links resolved: a link into ~/Documents is inside it


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def _folded(path: Path) -> tuple[str, ...]:
    return tuple(unicodedata.normalize("NFD", unicodedata.normalize("NFD", part).casefold()) for part in path.parts)


def same_or_inside(path: Path | str, folder: Path | str) -> bool:
    """Whether ``path`` is ``folder`` or lies in it, compared as the iMac's disk compares names: APFS (as macOS
    formats it) ignores case and Unicode normalization, so ``~/Velocity-Runtime`` is ``~/velocity-runtime``. On a
    case-sensitive disk this finds a few more paths inside, never fewer: a guard built on it refuses more, never less
    (Juno's S18-P05 review round 2, R2-P3-4; the backup's and the rotation's folder guards use it)."""
    inner, outer = _folded(Path(path)), _folded(Path(folder))
    return inner[:len(outer)] == outer


def protected_folder(path: Path, home: Path | None = None) -> str | None:
    """The protected home folder ``path`` lies in (``"Documents"`` …), or None."""
    home_real = _real(home if home is not None else Path.home())
    real = _real(path)
    for name in PROTECTED:
        if _inside(real, home_real / name):
            return name
    return None


def check_layout(layout: RuntimeLayout, *, ledger_path: Path, data_dir: Path, home: Path | None = None) -> None:
    """Refuse a layout a background job cannot read, or one where a restore could roll the allocator back with the
    ledger. Raises LayoutError naming the problem; returns None when the layout is safe."""
    parts = {"runtime folder": layout.root, "code": layout.app, "venv": layout.venv, "run folder": layout.run,
             "logs": layout.logs, "allocator": layout.allocator, "ledger": Path(ledger_path),
             "data folder": Path(data_dir)}
    for what, path in parts.items():
        found = protected_folder(path, home)
        if found:
            raise LayoutError(f"the {what} ({path}) is inside ~/{found}, which macOS closes to background jobs")
    root, data = _real(layout.root), _real(data_dir)
    ledger_folder = _real(ledger_path).parent
    allocator = _real(layout.allocator)
    if _inside(root, data) or _inside(data, root):
        raise LayoutError("the runtime folder and the data folder must be apart: a restore of one must never "
                          "roll the other back")
    if _inside(ledger_folder, root):
        raise LayoutError("the ledger must live outside the runtime folder, so a restore of that folder never rolls "
                          "the ledger and the allocator back together")
    for what, folder in (("ledger folder", ledger_folder), ("data folder", data)):
        if _inside(allocator, folder) or _inside(folder, allocator):
            raise LayoutError(f"the allocator's high-water mark must be kept apart from the {what} "
                              "(DATA_CONTRACTS §3): a restore of both would roll both back")
