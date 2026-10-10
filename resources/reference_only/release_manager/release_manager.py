#!/usr/bin/env python3
"""Prepare and activate isolated live-bot releases without mixed generations.

[DAILY AUDIT FIX] This is operations-only tooling.  It never imports the trading
engine, contacts KuCoin, stops a process, starts the bot, edits live state, or
copies runtime data.  The lifecycle is intentionally split:

1. ``build`` runs the versioned fixed offline gate against a clean, exact HEAD
   commit and emits a source-only bundle, hashed manifest, and hashed standalone
   controller.
2. ``stage`` re-runs that gate with the exact target-host virtualenv, extracts a
   sealed inactive release, and binds explicit host-local runtime assets.
3. ``activate`` fails closed unless known bot/sidecar processes are stopped and
   recent persisted state plus a heartbeat prove local FLAT, then atomically
   changes only ``current``.  It does not query KuCoin and does not start code.
4. The operator starts ``current/scripts/start_live_desk.sh`` separately.  A
   managed start is entry-quarantined while reconciliation and exits stay live.
5. ``verify-live`` proves the new PID, release commit/root, and fresh local-FLAT
   heartbeat; it is not permission to trade.
6. ``arm-live`` writes a serialized request bound to an immutable verification
   snapshot.  The bot then re-proves strict local FLAT plus fresh read-only
   exchange balances, liabilities, active orders, and active symbols.
7. ``verify-armed`` proves the bot accepted that exact request for the lifetime
   of the same commit/PID/process nonce.

The split is the safety feature: staging cannot alter the active checkout,
activation cannot start/restart a real-money process, and no deployment-manager
command places, cancels, or modifies an exchange order.
"""

from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import math
import os
import pwd
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Callable, Iterable, Mapping, Optional, Sequence, Union


RELEASE_SCHEMA = "kucoin_bot.release.v1"
STAGE_SCHEMA = "kucoin_bot.release_stage.v1"
ACTIVATION_SCHEMA = "kucoin_bot.release_activation.v1"
RUNTIME_RECEIPT_SCHEMA = "runtime.applied.v1"
REQUIRED_CREDENTIAL_NAMES = ("KC_API_KEY", "KC_API_SECRET", "KC_API_PASSPHRASE")
MANAGED_TRADING_ENV_VALUES: Mapping[str, str] = {
    "BOT_SYMBOL": "ETH-USDT",
    "BOT_ACCOUNT_MODE": "margin",
    "BOT_MARGIN_TRADE_TYPE": "MARGIN_TRADE",
    "BOT_MARGIN_TRADE_TYPE_FALLBACK": "MARGIN_TRADE",
}
RELEASE_GATE_PATH = "scripts/release_gate.py"
RELEASE_GATE_SENTINEL = "RELEASE_GATE_PASS offline=1"
STARTUP_IDENTITY_SCHEMA = "kucoin_bot.release_startup_identity.v1"
STARTUP_IDENTITY_NAME = "release_startup_identity.json"
ARM_REQUEST_SCHEMA = "kucoin_bot.release_arm_request.v1"
ARM_REQUEST_NAME = "release_arm_request.json"
ARM_VERIFICATION_NAME = "release_arm_verification.json"
ARM_RECEIPT_SCHEMA = "kucoin_bot.release_arm.v1"
ARM_RECEIPT_NAME = "release_arm.json"
EXCHANGE_TRUTH_SCHEMA = "kucoin_bot.release_exchange_reconciliation.v1"
EXCHANGE_TRUTH_NAME = "release_exchange_reconciliation.json"
LIVE_VERIFICATION_SCHEMA = "kucoin_bot.release_live_verification.v1"

CONTROL_FILES = frozenset({
    ".release_commit",
    ".release_bot_version",
    ".runtime_root",
    "release_manifest.json",
    "release_stage.json",
})

# These paths are mutable, host-local, secret, or far too dangerous to package
# from Git.  ``stage`` binds the required runtime surfaces explicitly instead.
ARCHIVE_EXCLUDES = (
    "PRL",
    "P5",
    "run_logs",
    ".env",
    ".env.*",
    ".venv",
    ".venv-1",
    "venv",
    "token",
    "token.pub",
    "SPRINTS_V2.md",
    "TRADE_LOG.md",
    "research/output",
    "sidecar/mirofish/calibration/base_rates.json",
    "sidecar/mirofish/calibration/cell_shifts.json",
    "sidecar/mirofish/calibration/cell_shifts.md",
)

# [DAILY AUDIT FIX][RNA-M09] Build-only history exclusions are versioned
# separately: old sealed predecessor manifests remain verifiable unchanged.
ARCHIVED_RESEARCH_EXCLUDES = ("fable_data",)

REQUIRED_RUNTIME_LINKS: Mapping[str, str] = {
    ".env": "file",
    "PRL": "dir",
    "P5": "dir",
    "run_logs": "dir",
    "SPRINTS_V2.md": "file",
    "TRADE_LOG.md": "file",
    "research/output": "dir",
    # These scheduled calibration outputs are host-local and mutable. The
    # versioned phase_d_weights.json remains sealed in the release manifest.
    "sidecar/mirofish/calibration/base_rates.json": "file",
    "sidecar/mirofish/calibration/cell_shifts.json": "file",
    "sidecar/mirofish/calibration/cell_shifts.md": "file",
}

MIROFISH_CALIBRATION_SCHEMAS: Mapping[str, tuple[str, ...]] = {
    "base_rates.json": ("_meta", "schema", "p5.mirofish.base_rates.v1"),
    "cell_shifts.json": ("schema", "mirofish.cell_shifts.v1"),
}
MIROFISH_CALIBRATION_FILES = frozenset({
    *MIROFISH_CALIBRATION_SCHEMAS,
    "cell_shifts.md",
})

LIVE_PROCESS_MARKERS = (
    "main.py",
    "-m sidecar.",
    "-m research.",
    "research/run_research.py",
    "sidecar.macro_news.run_context",
    "dashboard/dashboard.py",
    "dashboard.dashboard",
    "streamlit run",
)

LEGACY_IMPROVEMENT_AGENT_LABEL = "com.kucoinbot.improvement-agent"
LEGACY_IMPROVEMENT_AGENT_PLIST = f"{LEGACY_IMPROVEMENT_AGENT_LABEL}.plist"
LEGACY_LIVE_BOT_AGENT_LABEL = "com.kucoinbot.live-bot"
LEGACY_LAUNCHAGENT_LABELS = (
    LEGACY_IMPROVEMENT_AGENT_LABEL,
    LEGACY_LIVE_BOT_AGENT_LABEL,
)

FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
BOT_VERSION_RE = re.compile(r"^kucoin_bot_V[0-9]+(?:\.[0-9]+)*$")


class ReleaseError(RuntimeError):
    """A fail-closed release preparation or activation error."""


def _payload_has_managed_trading_identity(payload: Mapping[str, object]) -> bool:
    return (
        str(payload.get("symbol") or "") == MANAGED_TRADING_ENV_VALUES["BOT_SYMBOL"]
        and str(payload.get("account_mode") or "").lower()
        == MANAGED_TRADING_ENV_VALUES["BOT_ACCOUNT_MODE"]
        and payload.get("margin_isolated") is True
        and str(payload.get("margin_trade_type") or "")
        == MANAGED_TRADING_ENV_VALUES["BOT_MARGIN_TRADE_TYPE"]
        and str(payload.get("margin_trade_type_fallback") or "")
        == MANAGED_TRADING_ENV_VALUES["BOT_MARGIN_TRADE_TYPE_FALLBACK"]
    )


@contextmanager
def _runtime_lifecycle_lock(runtime_root: Path):
    """Hold the host-wide activation/runtime singleton lock."""
    lock_path = runtime_root / "run_logs" / "live_bot.lock"
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(lock_path, flags, 0o600)
    except OSError as exc:
        raise ReleaseError("cannot open the live lifecycle lock") from exc
    handle = os.fdopen(fd, "a+", encoding="ascii")
    try:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ReleaseError("live lifecycle lock is not a regular file")
        os.fchmod(handle.fileno(), 0o600)
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ReleaseError("live lifecycle lock is already held") from exc
        yield handle
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()


def _lifecycle_lock_is_held(runtime_root: Path) -> bool:
    try:
        with _runtime_lifecycle_lock(runtime_root):
            return False
    except ReleaseError as exc:
        if "already held" in str(exc):
            return True
        raise


@contextmanager
def _runtime_arm_flow_lock(runtime_root: Path):
    """Serialize manager request publication with bot-owned reconciliation."""
    lock_path = runtime_root / "run_logs" / "release_arm_flow.lock"
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(lock_path, flags, 0o600)
    except OSError as exc:
        raise ReleaseError("cannot open the release arm-flow lock") from exc
    handle = os.fdopen(fd, "a+", encoding="ascii")
    try:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ReleaseError("release arm-flow lock is not a private regular file")
        if info.st_uid != os.getuid():
            raise ReleaseError("release arm-flow lock has the wrong owner")
        os.fchmod(handle.fileno(), 0o600)
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ReleaseError("release arm flow is already in progress") from exc
        yield handle
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()


def _utc_iso(epoch: Optional[float] = None) -> str:
    value = time.time() if epoch is None else float(epoch)
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _venv_fingerprint(root: Path) -> str:
    """Hash the shared interpreter/dependency generation, including bytecode."""
    digest = hashlib.sha256()
    count = 0
    for path in sorted(root.rglob("*"), key=lambda item: item.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        if path.is_dir() and not path.is_symlink():
            continue
        count += 1
        if count > 200_000:
            raise ReleaseError("virtualenv file inventory is unexpectedly large")
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        if path.is_symlink():
            digest.update(b"L\0")
            digest.update(os.readlink(path).encode("utf-8"))
            try:
                resolved = path.resolve(strict=True)
            except (OSError, FileNotFoundError) as exc:
                raise ReleaseError(f"virtualenv contains a broken symlink: {relative}") from exc
            digest.update(b"\0")
            digest.update(str(resolved).encode("utf-8"))
            if resolved.is_file():
                digest.update(b"\0")
                digest.update(_sha256_path(resolved).encode("ascii"))
            elif resolved.is_dir():
                if not _is_within(resolved, root):
                    raise ReleaseError(
                        f"virtualenv contains an external directory symlink: {relative}"
                    )
            else:
                raise ReleaseError(f"virtualenv symlink has unsupported target: {relative}")
        elif path.is_file():
            digest.update(b"F\0")
            digest.update(f"{stat.S_IMODE(path.stat().st_mode):04o}".encode("ascii"))
            digest.update(b"\0")
            digest.update(_sha256_path(path).encode("ascii"))
        else:
            raise ReleaseError(f"virtualenv contains unsupported filesystem entry: {relative}")
        digest.update(b"\n")
    if count == 0:
        raise ReleaseError("virtualenv file inventory is empty")
    return digest.hexdigest()


def _atomic_write_json(path: Path, payload: Mapping[str, object], *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _run(
    argv: Sequence[str],
    *,
    cwd: Path,
    capture: bool = False,
    env: Optional[Mapping[str, str]] = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        cwd=str(cwd),
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        env=None if env is None else dict(env),
    )


def _offline_test_env() -> dict[str, str]:
    """Remove every live credential/identity/Python injection from gate runs."""
    safe = {
        name: value
        for name, value in os.environ.items()
        if not (
            name in REQUIRED_CREDENTIAL_NAMES
            or name in {
                "BOT_VERSION", "KUCOIN_RELEASE_COMMIT", "KUCOIN_RUNTIME_ROOT",
                "KUCOIN_LIFECYCLE_LOCK_FD", "KUCOIN_RELEASE_PROCESS_NONCE",
            }
            or name.startswith("PYTHON")
        )
    }
    safe["KUCOIN_OFFLINE_RELEASE_TEST"] = "1"
    safe["PYTHONDONTWRITEBYTECODE"] = "1"
    safe["PYTHONNOUSERSITE"] = "1"
    return safe


def _run_release_gate(
    source_root: Path,
    python: Path,
    *,
    load_target_site: bool = False,
) -> tuple[str, ...]:
    # The release controller itself is stdlib-isolated.  The fixed gate imports
    # trading modules whose declared dependencies (for example ``certifi``)
    # live in the selected interpreter's site-packages, so build and target
    # staging both load that interpreter's installed dependencies. ``-I``
    # still ignores PYTHON* injection and the user site; credentials and live
    # identity are removed by ``_offline_test_env``.
    command = (
        (str(python), "-I", RELEASE_GATE_PATH)
        if load_target_site
        else (str(python), "-I", "-S", RELEASE_GATE_PATH)
    )
    result = _run(command, cwd=source_root, capture=True, env=_offline_test_env())
    if result.returncode != 0:
        # The environment is credential-sanitized above. Preserve a bounded
        # tail so an isolated-archive failure is diagnosable without rerunning
        # against the live checkout or weakening the gate.
        combined = "\n".join(
            part for part in ((result.stdout or ""), (result.stderr or "")) if part
        )
        detail = "\n".join(combined.splitlines()[-20:])[-4000:]
        suffix = f":\n{detail}" if detail else ""
        raise ReleaseError(
            f"release test command failed with rc={result.returncode}{suffix}"
        )
    lines = tuple(line.strip() for line in (result.stdout or "").splitlines() if line.strip())
    if not any(line.startswith(RELEASE_GATE_SENTINEL) for line in lines):
        raise ReleaseError("release test command did not emit its mandatory PASS sentinel")
    return command


def _git(repo_root: Path, *args: str) -> str:
    result = _run(("git", *args), cwd=repo_root, capture=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "git command failed").strip()
        raise ReleaseError(detail)
    return (result.stdout or "").strip()


def _git_status_paths(repo_root: Path) -> tuple[str, ...]:
    """Return exact dirty paths without trimming porcelain status columns."""
    # [DAILY AUDIT FIX] ``_git`` intentionally strips scalar Git output.  That
    # is unsafe for porcelain status because a leading blank is the index
    # status column: `` M P5/file`` became ``M P5/file`` and row[3:] then
    # truncated the runtime path to ``5/file``.  ``-z`` makes paths literal and
    # gives rename/copy records a separate second path instead of a delimiter
    # that may also occur inside a valid filename.
    result = _run(
        ("git", "status", "--porcelain=v1", "-z", "--untracked-files=all"),
        cwd=repo_root,
        capture=True,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "git status failed").strip()
        raise ReleaseError(detail)
    output = result.stdout or ""
    if not output:
        return ()
    records = output.split("\0")
    if records[-1] != "":
        raise ReleaseError("Git returned unterminated porcelain status output")
    records.pop()
    paths: list[str] = []
    index = 0
    while index < len(records):
        record = records[index]
        if len(record) < 4 or record[2] != " ":
            raise ReleaseError("Git returned malformed porcelain status output")
        status = record[:2]
        if any(code not in " MTADRCU?!" for code in status):
            raise ReleaseError("Git returned an unknown porcelain status code")
        paths.append(_safe_archive_name(record[3:]))
        index += 1
        if "R" in status or "C" in status:
            if index >= len(records):
                raise ReleaseError("Git returned incomplete rename/copy status output")
            paths.append(_safe_archive_name(records[index]))
            index += 1
    return tuple(paths)


def _is_within(candidate: Path, parent: Path) -> bool:
    try:
        candidate.relative_to(parent)
        return True
    except ValueError:
        return False


def _require_disjoint(left: Path, right: Path, *, labels: tuple[str, str]) -> None:
    if left == right or _is_within(left, right) or _is_within(right, left):
        raise ReleaseError(f"{labels[0]} and {labels[1]} must be disjoint paths")


def _require_clean_head(repo_root: Path) -> tuple[str, str]:
    status_paths = _git_status_paths(repo_root)
    if status_paths:
        raise ReleaseError("source worktree is not clean: " + ", ".join(status_paths[:8]))
    commit = _git(repo_root, "rev-parse", "--verify", "HEAD^{commit}").lower()
    tree = _git(repo_root, "rev-parse", "--verify", "HEAD^{tree}").lower()
    if not FULL_SHA_RE.fullmatch(commit) or not FULL_SHA_RE.fullmatch(tree):
        raise ReleaseError("Git did not resolve a full commit/tree identity")
    return commit, tree


def _safe_archive_name(raw: str) -> str:
    if not raw or raw.startswith("/") or "\\" in raw:
        raise ReleaseError(f"unsafe archive path: {raw!r}")
    path = PurePosixPath(raw)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ReleaseError(f"unsafe archive path: {raw!r}")
    return path.as_posix()


def _archive_records(bundle: Path) -> dict[str, dict[str, object]]:
    records: dict[str, dict[str, object]] = {}
    try:
        archive = tarfile.open(bundle, mode="r:*")
    except (OSError, tarfile.TarError) as exc:
        raise ReleaseError(f"cannot read release bundle: {type(exc).__name__}") from exc
    with archive:
        for member in archive.getmembers():
            name = _safe_archive_name(member.name)
            if member.isdir():
                continue
            if not member.isreg():
                raise ReleaseError(f"release bundle contains a non-regular member: {name}")
            if name in records:
                raise ReleaseError(f"release bundle contains duplicate member: {name}")
            source = archive.extractfile(member)
            if source is None:
                raise ReleaseError(f"release bundle member is unreadable: {name}")
            digest = hashlib.sha256()
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
            records[name] = {
                "sha256": digest.hexdigest(),
                "executable": bool(member.mode & 0o111),
            }
    return dict(sorted(records.items()))


def _forbidden_archive_path(path: str) -> bool:
    if path in {"token", "token.pub", "SPRINTS_V2.md", "TRADE_LOG.md"}:
        return True
    if path == ".env" or path.startswith(".env."):
        return True
    if path in {
        "sidecar/mirofish/calibration/base_rates.json",
        "sidecar/mirofish/calibration/cell_shifts.json",
        "sidecar/mirofish/calibration/cell_shifts.json.tmp",
        "sidecar/mirofish/calibration/cell_shifts.md",
    }:
        return True
    return any(
        path == prefix or path.startswith(prefix + "/")
        for prefix in (
            "PRL",
            "P5",
            "run_logs",
            ".venv",
            ".venv-1",
            "venv",
            "research/output",
        )
    )


def _load_manifest(path: Path) -> dict[str, object]:
    try:
        if path.stat().st_size > 5 * 1024 * 1024:
            raise ReleaseError("release manifest is unexpectedly large")
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ReleaseError:
        raise
    except Exception as exc:
        raise ReleaseError(f"cannot read release manifest: {type(exc).__name__}") from exc
    if not isinstance(payload, dict) or payload.get("schema") != RELEASE_SCHEMA:
        raise ReleaseError("release manifest schema is invalid")
    commit = str(payload.get("commit_sha") or "").lower()
    tree = str(payload.get("tree_sha") or "").lower()
    parent_commit = str(payload.get("parent_commit_sha") or "").lower()
    parent_tree = str(payload.get("parent_tree_sha") or "").lower()
    if not all(FULL_SHA_RE.fullmatch(value) for value in (commit, tree, parent_commit, parent_tree)):
        raise ReleaseError("release manifest commit/tree identity is invalid")
    if parent_commit == commit:
        raise ReleaseError("release manifest parent commit cannot equal its commit")
    changed_paths = payload.get("changed_paths")
    if not isinstance(changed_paths, list) or not changed_paths:
        raise ReleaseError("release manifest changed-path inventory is invalid")
    normalized_changed = [_safe_archive_name(str(path)) for path in changed_paths]
    if normalized_changed != changed_paths or normalized_changed != sorted(set(normalized_changed)):
        raise ReleaseError("release manifest changed-path inventory is not canonical")
    bot_version = str(payload.get("bot_version") or "")
    if not BOT_VERSION_RE.fullmatch(bot_version):
        raise ReleaseError("release manifest BOT_VERSION is invalid")
    if payload.get("test_result") != "PASS":
        raise ReleaseError("release manifest does not record a passing test result")
    test_command = payload.get("test_command")
    if not isinstance(test_command, list) or not test_command or not all(
        isinstance(part, str) and part for part in test_command
    ):
        raise ReleaseError("release manifest test command is invalid")
    current_gate = len(test_command) == 3 and test_command[1:] == [
        "-I", RELEASE_GATE_PATH,
    ]
    legacy_gate = len(test_command) == 4 and test_command[1:] == [
        "-I", "-S", RELEASE_GATE_PATH,
    ]
    # Existing V8.42 releases were sealed with the exact legacy command.  The
    # next controller must be able to verify that selected predecessor during
    # activation, while every new build emits only ``current_gate``.
    if not (current_gate or legacy_gate):
        raise ReleaseError("release manifest did not use the mandatory offline release gate")
    bundle_name = str(payload.get("bundle_name") or "")
    if not re.fullmatch(r"kucoin_bot_[0-9a-f]{40}\.tar\.gz", bundle_name):
        raise ReleaseError("release manifest bundle name is invalid")
    controller_name = str(payload.get("controller_name") or "")
    if controller_name != f"kucoin_bot_{commit}.release_manager.py":
        raise ReleaseError("release manifest controller name is invalid")
    if payload.get("excluded_runtime_paths") != list(ARCHIVE_EXCLUDES):
        raise ReleaseError("release manifest runtime exclusions are invalid")
    research_excludes = payload.get("excluded_research_paths", [])
    if research_excludes not in ([], list(ARCHIVED_RESEARCH_EXCLUDES)):
        raise ReleaseError("release manifest research exclusions are invalid")
    files = payload.get("files")
    if not isinstance(files, dict) or not files:
        raise ReleaseError("release manifest has no source file inventory")
    for raw_name, record in files.items():
        name = _safe_archive_name(str(raw_name))
        if name != raw_name or _forbidden_archive_path(name):
            raise ReleaseError(f"release manifest contains forbidden path: {name}")
        if any(name == prefix or name.startswith(prefix + "/") for prefix in research_excludes):
            raise ReleaseError(f"release manifest contains excluded research path: {name}")
        if not isinstance(record, dict):
            raise ReleaseError(f"release manifest record is invalid: {name}")
        digest = str(record.get("sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ReleaseError(f"release manifest digest is invalid: {name}")
        if not isinstance(record.get("executable"), bool):
            raise ReleaseError(f"release manifest mode is invalid: {name}")
    gate_record = files.get(RELEASE_GATE_PATH)
    if not isinstance(gate_record, dict) or payload.get("release_gate_sha256") != gate_record.get("sha256"):
        raise ReleaseError("release manifest gate digest is invalid")
    return payload


def _require_matching_controller(manifest: Mapping[str, object]) -> None:
    """Bind every mutating/verification command to the target's tested manager."""
    files = manifest.get("files")
    record = files.get("scripts/release_manager.py") if isinstance(files, dict) else None
    expected = str(record.get("sha256") or "") if isinstance(record, dict) else ""
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ReleaseError("release manifest has no controller digest")
    if _sha256_path(Path(__file__).resolve()) != expected:
        raise ReleaseError("release controller bytes do not match the target manifest")


def _source_bot_version(repo_root: Path) -> str:
    try:
        text = (repo_root / "logger.py").read_text(encoding="utf-8")
    except OSError as exc:
        raise ReleaseError("logger.py is required to identify BOT_VERSION") from exc
    matches = re.findall(
        r"BOT_VERSION\s*=\s*os\.getenv\(\s*[\"']BOT_VERSION[\"']\s*,\s*[\"'](kucoin_bot_V[0-9.]+)[\"']\s*\)",
        text,
    )
    if len(matches) != 1:
        raise ReleaseError("could not identify one source BOT_VERSION default")
    return matches[0]


def _commit_parent_identity(repo_root: Path, commit: str) -> tuple[str, str, list[str]]:
    ancestry = _git(repo_root, "rev-list", "--parents", "-n", "1", commit).split()
    if len(ancestry) != 2 or ancestry[0].lower() != commit:
        raise ReleaseError("release commits must have exactly one parent")
    parent = ancestry[1].lower()
    parent_tree = _git(repo_root, "rev-parse", "--verify", f"{parent}^{{tree}}").lower()
    if not FULL_SHA_RE.fullmatch(parent) or not FULL_SHA_RE.fullmatch(parent_tree):
        raise ReleaseError("release parent commit/tree identity is invalid")
    changed = []
    for raw in _git(repo_root, "diff-tree", "--no-commit-id", "--name-only", "-r", commit).splitlines():
        name = _safe_archive_name(raw.strip())
        changed.append(name)
    if not changed:
        raise ReleaseError("release commit contains no changed paths")
    return parent, parent_tree, sorted(set(changed))


def build_release(
    repo_root: Path,
    output_dir: Path,
    *,
    now_epoch: Optional[float] = None,
) -> tuple[Path, Path, dict[str, object]]:
    """Test clean HEAD and create a source-only bundle plus manifest."""
    root = repo_root.expanduser().resolve(strict=True)
    output = output_dir.expanduser().resolve()
    _require_disjoint(root, output, labels=("repo_root", "output_dir"))
    command = (sys.executable, "-I", RELEASE_GATE_PATH)

    commit, tree = _require_clean_head(root)
    parent_commit, parent_tree, changed_paths = _commit_parent_identity(root, commit)
    stem = f"kucoin_bot_{commit}"
    bundle = output / f"{stem}.tar.gz"
    manifest_path = output / f"{stem}.manifest.json"
    controller_path = output / f"{stem}.release_manager.py"
    with TemporaryDirectory(prefix="kucoin-release-build-") as temporary_dir:
        scratch = Path(temporary_dir)
        tested_bundle = scratch / bundle.name
        test_root = scratch / "tested-source"
        archive_args = [
            "git", "archive", "--format=tar.gz", f"--output={tested_bundle}", commit, "--", ".",
            *(f":(exclude){path}" for path in (*ARCHIVE_EXCLUDES, *ARCHIVED_RESEARCH_EXCLUDES)),
        ]
        archive_result = _run(archive_args, cwd=root, capture=True)
        if archive_result.returncode != 0:
            detail = (archive_result.stderr or archive_result.stdout or "git archive failed").strip()
            raise ReleaseError(detail)
        records = _archive_records(tested_bundle)
        forbidden = [path for path in records if _forbidden_archive_path(path)]
        if forbidden:
            raise ReleaseError("runtime/secret path escaped bundle exclusions: " + ", ".join(forbidden[:8]))
        for required in (
            "main.py", "logger.py", "scripts/start_live_desk.sh",
            "scripts/release_manager.py", RELEASE_GATE_PATH,
        ):
            if required not in records:
                raise ReleaseError(f"release bundle is missing required source: {required}")
        test_root.mkdir(mode=0o700)
        _extract_bundle(tested_bundle, test_root, records)
        command = _run_release_gate(
            test_root,
            Path(sys.executable),
            load_target_site=True,
        )
        _verify_tested_source_unchanged(test_root, records)
        after_commit, after_tree = _require_clean_head(root)
        if (after_commit, after_tree) != (commit, tree):
            raise ReleaseError("source identity changed while isolated release tests ran")

        output.mkdir(parents=True, exist_ok=True)
        if bundle.exists() or manifest_path.exists() or controller_path.exists():
            raise ReleaseError("release output already exists; refusing to overwrite it")
        temporary_bundle = output / f".{bundle.name}.tmp.{os.getpid()}"
        temporary_controller = output / f".{controller_path.name}.tmp.{os.getpid()}"
        bundle_digest = _sha256_path(tested_bundle)
        try:
            shutil.copyfile(tested_bundle, temporary_bundle)
            os.chmod(temporary_bundle, 0o600)
            os.replace(temporary_bundle, bundle)
            shutil.copyfile(test_root / "scripts" / "release_manager.py", temporary_controller)
            os.chmod(temporary_controller, 0o700)
            os.replace(temporary_controller, controller_path)
        except Exception:
            for candidate in (temporary_bundle, temporary_controller, bundle, controller_path):
                try:
                    candidate.unlink()
                except FileNotFoundError:
                    pass
            raise
        payload: dict[str, object] = {
            "schema": RELEASE_SCHEMA,
            "created_utc": _utc_iso(now_epoch),
            "commit_sha": commit,
            "tree_sha": tree,
            "parent_commit_sha": parent_commit,
            "parent_tree_sha": parent_tree,
            "changed_paths": changed_paths,
            "bot_version": _source_bot_version(test_root),
            "bundle_name": bundle.name,
            "bundle_sha256": bundle_digest,
            "controller_name": controller_path.name,
            "test_command": list(command),
            "test_result": "PASS",
            "release_gate_sha256": str(records[RELEASE_GATE_PATH]["sha256"]),
            "excluded_runtime_paths": list(ARCHIVE_EXCLUDES),
            "excluded_research_paths": list(ARCHIVED_RESEARCH_EXCLUDES),
            "files": records,
        }
        try:
            _atomic_write_json(manifest_path, payload, mode=0o600)
            return bundle, manifest_path, payload
        except Exception:
            for candidate in (bundle, controller_path, manifest_path):
                try:
                    candidate.unlink()
                except FileNotFoundError:
                    pass
            raise


def _validate_bundle(bundle: Path, manifest: Mapping[str, object]) -> dict[str, dict[str, object]]:
    if bundle.name != str(manifest.get("bundle_name") or ""):
        raise ReleaseError("release bundle filename does not match the manifest")
    expected_bundle = str(manifest.get("bundle_sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_bundle):
        raise ReleaseError("release manifest bundle digest is invalid")
    if _sha256_path(bundle) != expected_bundle:
        raise ReleaseError("release bundle digest does not match the manifest")
    actual = _archive_records(bundle)
    expected = manifest.get("files")
    if actual != expected:
        raise ReleaseError("release bundle file inventory does not match the manifest")
    return actual


def _extract_bundle(bundle: Path, target_root: Path, records: Mapping[str, Mapping[str, object]]) -> None:
    with tarfile.open(bundle, mode="r:*") as archive:
        for member in archive.getmembers():
            name = _safe_archive_name(member.name)
            target = target_root.joinpath(*PurePosixPath(name).parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isreg() or name not in records:
                raise ReleaseError(f"unexpected bundle member during extraction: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise ReleaseError(f"bundle member became unreadable: {name}")
            with target.open("xb") as destination:
                shutil.copyfileobj(source, destination, length=1024 * 1024)
            os.chmod(target, 0o755 if bool(records[name]["executable"]) else 0o644)


def _verify_tested_source_unchanged(
    test_root: Path,
    records: Mapping[str, Mapping[str, object]],
) -> None:
    """Prove the packaged source bytes/modes are the bytes that finished tests."""
    for name, record in records.items():
        path = test_root.joinpath(*PurePosixPath(name).parts)
        if path.is_symlink() or not path.is_file():
            raise ReleaseError(f"release test mutated or removed source: {name}")
        if _sha256_path(path) != str(record.get("sha256") or ""):
            raise ReleaseError(f"release test mutated source bytes: {name}")
        executable = bool(stat.S_IMODE(path.stat().st_mode) & 0o111)
        if executable != bool(record.get("executable")):
            raise ReleaseError(f"release test mutated source mode: {name}")
    for path in test_root.rglob("*"):
        if path.is_dir() or path.is_symlink():
            continue
        relative = path.relative_to(test_root).as_posix()
        if relative in records:
            continue
        if _forbidden_archive_path(relative) or "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        raise ReleaseError(f"release test created an unexpected source-tree file: {relative}")


def _runtime_target(runtime_root: Path, relative: str, expected_type: str) -> Path:
    candidate = runtime_root.joinpath(*PurePosixPath(relative).parts)
    try:
        resolved = candidate.resolve(strict=True)
    except (FileNotFoundError, OSError) as exc:
        raise ReleaseError(f"required runtime asset is missing: {relative}") from exc
    if not _is_within(resolved, runtime_root):
        raise ReleaseError(f"required runtime asset escapes the runtime root: {relative}")
    if candidate.is_symlink() or candidate.absolute() != resolved:
        raise ReleaseError(f"required runtime asset must be a physical named path: {relative}")
    if expected_type == "file" and not resolved.is_file():
        raise ReleaseError(f"required runtime asset is not a file: {relative}")
    if expected_type == "dir" and not resolved.is_dir():
        raise ReleaseError(f"required runtime asset is not a directory: {relative}")
    return resolved


def _require_distinct_runtime_targets(targets: Mapping[str, Path]) -> None:
    """Reject hard-link/alias collapse between independently mutable assets."""
    inode_owners: dict[tuple[int, int], str] = {}
    for relative, target in targets.items():
        target_stat = target.stat()
        identity = (int(target_stat.st_dev), int(target_stat.st_ino))
        prior_owner = inode_owners.get(identity)
        if prior_owner is not None:
            raise ReleaseError(
                f"runtime assets alias the same inode: {prior_owner}, {relative}"
            )
        inode_owners[identity] = relative


def _mirofish_calibration_contract(
    runtime_root: Path,
) -> tuple[dict[str, object], dict[str, Path]]:
    """Validate mutable calibration without pinning its live contents.

    The stage receipt records initial hashes as provenance. Later checks allow
    legitimate refreshes but revalidate physical paths, ownership, modes, and
    the schemas consumed by the predictor and protective veto.
    """
    relative_dir = "sidecar/mirofish/calibration"
    directory = _runtime_target(runtime_root, relative_dir, "dir")
    directory_stat = directory.stat()
    directory_mode = stat.S_IMODE(directory_stat.st_mode)
    if (
        directory_stat.st_uid != os.getuid()
        or not directory_mode & stat.S_IWUSR
        or directory_mode & (stat.S_IWGRP | stat.S_IWOTH)
    ):
        raise ReleaseError(
            "runtime MiroFish calibration directory must be owner-writable "
            "and not writable by group/others"
        )
    files: dict[str, dict[str, object]] = {}
    targets: dict[str, Path] = {}
    for name in sorted(MIROFISH_CALIBRATION_FILES):
        relative = f"{relative_dir}/{name}"
        path = _runtime_target(runtime_root, relative, "file")
        path_stat = path.stat()
        if (
            path_stat.st_uid != os.getuid()
            or int(path_stat.st_nlink) != 1
            or stat.S_IMODE(path_stat.st_mode) & (stat.S_IWGRP | stat.S_IWOTH)
        ):
            raise ReleaseError(
                f"runtime MiroFish calibration file ownership/mode is unsafe: {name}"
            )
        schema: Optional[str] = None
        schema_contract = MIROFISH_CALIBRATION_SCHEMAS.get(name)
        if schema_contract is not None:
            try:
                payload: object = json.loads(path.read_text(encoding="utf-8"))
                for key in schema_contract[:-1]:
                    if not isinstance(payload, dict):
                        payload = None
                        break
                    payload = payload.get(key)
                schema = str(payload or "")
            except Exception as exc:
                raise ReleaseError(
                    f"runtime MiroFish calibration JSON is unreadable: {name}"
                ) from exc
            if schema != schema_contract[-1]:
                raise ReleaseError(
                    f"runtime MiroFish calibration schema is invalid: {name}"
                )
        elif path_stat.st_size <= 0:
            raise ReleaseError("runtime MiroFish calibration markdown is empty")
        files[name] = {
            "schema": schema,
            "initial_sha256": _sha256_path(path),
        }
        targets[relative] = path
    return {"directory": str(directory), "files": files}, targets


def _select_venv(runtime_root: Path, explicit: Optional[Path] = None) -> Path:
    candidates = [explicit] if explicit is not None else [runtime_root / ".venv-1", runtime_root / ".venv"]
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            expanded = candidate.expanduser().absolute()
            resolved = expanded.resolve(strict=True)
        except (FileNotFoundError, OSError):
            continue
        if expanded != resolved:
            continue
        python = resolved / "bin" / "python3"
        if resolved.is_dir() and python.is_file() and os.access(python, os.X_OK):
            return resolved
    raise ReleaseError("no usable runtime virtualenv was found (.venv-1/.venv bin/python3)")


def _seal_release(root: Path, records: Mapping[str, Mapping[str, object]]) -> None:
    for name, record in records.items():
        path = root.joinpath(*PurePosixPath(name).parts)
        os.chmod(path, 0o555 if bool(record["executable"]) else 0o444)
    for name in CONTROL_FILES:
        path = root / name
        if path.exists() and not path.is_symlink():
            os.chmod(path, 0o444)
    directories = [path for path in root.rglob("*") if path.is_dir() and not path.is_symlink()]
    for directory in sorted(directories, key=lambda path: len(path.parts), reverse=True):
        os.chmod(directory, 0o555)
    os.chmod(root, 0o555)


def _discard_inactive_tree(path: Path, releases_root: Path) -> None:
    """Remove only a validated temporary staging tree created by this module."""
    try:
        resolved_parent = path.parent.resolve(strict=True)
    except OSError:
        return
    if resolved_parent != releases_root.resolve(strict=True) or not path.name.startswith(".stage-"):
        raise ReleaseError("refusing to clean an unvalidated staging path")
    if not path.exists() and not path.is_symlink():
        return
    for child in path.rglob("*"):
        if child.is_symlink():
            continue
        try:
            os.chmod(child, 0o700 if child.is_dir() else 0o600)
        except OSError:
            pass
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    shutil.rmtree(path)


def _verify_release_files(release_dir: Path, manifest: Mapping[str, object]) -> None:
    if release_dir.is_symlink() or not release_dir.is_dir():
        raise ReleaseError("staged release root is not a physical directory")
    if stat.S_IMODE(release_dir.stat().st_mode) != 0o555:
        raise ReleaseError("staged release root is not sealed")
    expected = manifest.get("files")
    if not isinstance(expected, dict):
        raise ReleaseError("release manifest file inventory is invalid")
    seen: set[str] = set()
    for name, record in expected.items():
        if not isinstance(record, dict):
            raise ReleaseError(f"release file record is invalid: {name}")
        path = release_dir.joinpath(*PurePosixPath(name).parts)
        if path.is_symlink() or not path.is_file():
            raise ReleaseError(f"staged source file is missing or replaced: {name}")
        if _sha256_path(path) != record.get("sha256"):
            raise ReleaseError(f"staged source file drifted: {name}")
        expected_mode = 0o555 if bool(record.get("executable")) else 0o444
        if stat.S_IMODE(path.stat().st_mode) != expected_mode:
            raise ReleaseError(f"staged source mode drifted: {name}")
        seen.add(str(name))

    actual: set[str] = set()
    actual_symlinks: set[str] = set()
    for path in release_dir.rglob("*"):
        rel = path.relative_to(release_dir).as_posix()
        if path.is_symlink():
            actual_symlinks.add(rel)
            continue
        if path.is_dir():
            if stat.S_IMODE(path.stat().st_mode) != 0o555:
                raise ReleaseError(f"staged source directory mode drifted: {rel}")
            continue
        if not path.is_file():
            continue
        if rel not in CONTROL_FILES:
            actual.add(rel)
    if actual != seen:
        extra = sorted(actual - seen)
        missing = sorted(seen - actual)
        raise ReleaseError(f"staged source inventory drifted extra={extra[:4]} missing={missing[:4]}")
    expected_symlinks = set(REQUIRED_RUNTIME_LINKS) | {".venv-1"}
    if actual_symlinks != expected_symlinks:
        extra = sorted(actual_symlinks - expected_symlinks)
        missing = sorted(expected_symlinks - actual_symlinks)
        raise ReleaseError(
            f"staged symlink inventory drifted extra={extra[:4]} missing={missing[:4]}"
        )


def _load_stage_receipt(release_dir: Path) -> dict[str, object]:
    try:
        payload = json.loads((release_dir / "release_stage.json").read_text(encoding="utf-8"))
    except Exception as exc:
        raise ReleaseError(f"staged release receipt is unreadable: {type(exc).__name__}") from exc
    if not isinstance(payload, dict) or payload.get("schema") != STAGE_SCHEMA:
        raise ReleaseError("staged release receipt schema is invalid")
    return payload


def _verify_runtime_links(release_dir: Path, receipt: Mapping[str, object]) -> Path:
    runtime_root_text = str(receipt.get("runtime_root") or "")
    if not runtime_root_text:
        raise ReleaseError("staged release receipt has no runtime root")
    runtime_root = Path(runtime_root_text).expanduser().resolve(strict=True)
    links = receipt.get("runtime_links")
    if not isinstance(links, dict):
        raise ReleaseError("staged release runtime-link receipt is invalid")
    expected_names = set(REQUIRED_RUNTIME_LINKS) | {".venv-1"}
    if set(links) != expected_names:
        raise ReleaseError("staged release runtime-link set is incomplete")
    resolved_targets: dict[str, Path] = {}
    for relative, target_text in links.items():
        link = release_dir.joinpath(*PurePosixPath(str(relative)).parts)
        if not link.is_symlink():
            raise ReleaseError(f"runtime binding is not a symlink: {relative}")
        try:
            actual = link.resolve(strict=True)
            expected = Path(str(target_text)).expanduser().resolve(strict=True)
        except (OSError, FileNotFoundError) as exc:
            raise ReleaseError(f"runtime binding is broken: {relative}") from exc
        if actual != expected:
            raise ReleaseError(f"runtime binding target changed: {relative}")
        resolved_targets[str(relative)] = expected
        if relative in REQUIRED_RUNTIME_LINKS:
            expected_runtime_target = _runtime_target(
                runtime_root,
                str(relative),
                REQUIRED_RUNTIME_LINKS[str(relative)],
            )
            if expected != expected_runtime_target:
                raise ReleaseError(f"runtime binding escaped its named runtime asset: {relative}")
            if relative == ".env":
                env_stat = expected_runtime_target.stat()
                if env_stat.st_uid != os.getuid() or stat.S_IMODE(env_stat.st_mode) & 0o077:
                    raise ReleaseError("runtime .env ownership/mode drifted from the private contract")
    current_calibration, calibration_targets = _mirofish_calibration_contract(runtime_root)
    staged_calibration = receipt.get("mirofish_calibration")
    if not isinstance(staged_calibration, dict):
        raise ReleaseError("staged MiroFish calibration receipt is invalid")
    if staged_calibration.get("directory") != current_calibration["directory"]:
        raise ReleaseError("staged MiroFish calibration directory changed")
    staged_files = staged_calibration.get("files")
    current_files = current_calibration["files"]
    if not isinstance(staged_files, dict) or set(staged_files) != set(current_files):
        raise ReleaseError("staged MiroFish calibration file receipt is invalid")
    assert isinstance(current_files, dict)
    for name, current_record in current_files.items():
        staged_record = staged_files.get(name)
        assert isinstance(current_record, dict)
        if (
            not isinstance(staged_record, dict)
            or staged_record.get("schema") != current_record.get("schema")
            or not re.fullmatch(
                r"[0-9a-f]{64}", str(staged_record.get("initial_sha256") or "")
            )
        ):
            raise ReleaseError(f"staged MiroFish calibration receipt is invalid: {name}")
    resolved_targets.update(calibration_targets)
    _require_distinct_runtime_targets(resolved_targets)
    raw_venv = Path(str(links[".venv-1"])).expanduser()
    venv = _select_venv(runtime_root, raw_venv)
    if not venv.is_dir() or not (venv / "bin" / "python3").is_file():
        raise ReleaseError("staged virtualenv binding is unusable")
    return runtime_root


def _verify_staged_release(
    release_dir: Path,
    manifest: Mapping[str, object],
    *,
    expected_runtime_root: Optional[Path] = None,
    expected_venv: Optional[Path] = None,
) -> tuple[dict[str, object], Path]:
    """Verify sealed source plus the exact host/runtime identity receipt."""
    _verify_release_files(release_dir, manifest)
    receipt = _load_stage_receipt(release_dir)
    for key in ("commit_sha", "tree_sha", "bot_version"):
        if str(receipt.get(key) or "") != str(manifest.get(key) or ""):
            raise ReleaseError(f"staged release {key} disagrees with its manifest")
    if receipt.get("managed_trading_identity") != dict(MANAGED_TRADING_ENV_VALUES):
        raise ReleaseError("staged release trading identity receipt is invalid")
    copied_manifest = release_dir / "release_manifest.json"
    if str(receipt.get("manifest_sha256") or "") != _sha256_path(copied_manifest):
        raise ReleaseError("staged release manifest digest disagrees with its receipt")
    commit_marker = (release_dir / ".release_commit").read_text(encoding="ascii").strip()
    version_marker = (release_dir / ".release_bot_version").read_text(encoding="ascii").strip()
    runtime_marker = (release_dir / ".runtime_root").read_text(encoding="utf-8").strip()
    if commit_marker != str(manifest.get("commit_sha") or ""):
        raise ReleaseError("release commit marker disagrees with its manifest")
    if version_marker != str(manifest.get("bot_version") or ""):
        raise ReleaseError("release BOT_VERSION marker disagrees with its manifest")
    runtime_root = _verify_runtime_links(release_dir, receipt)
    if runtime_marker != str(runtime_root):
        raise ReleaseError("release runtime-root marker disagrees with its receipt")
    for name in CONTROL_FILES:
        path = release_dir / name
        if path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o444:
            raise ReleaseError(f"staged release control file drifted: {name}")
    if expected_runtime_root is not None:
        expected_runtime = expected_runtime_root.expanduser().resolve(strict=True)
        if runtime_root != expected_runtime:
            raise ReleaseError("existing release is bound to a different runtime root")
    if expected_venv is not None:
        links = receipt.get("runtime_links")
        assert isinstance(links, dict)
        bound_venv = Path(str(links[".venv-1"])).expanduser().resolve(strict=True)
        if bound_venv != expected_venv.expanduser().resolve(strict=True):
            raise ReleaseError("existing release is bound to a different virtualenv")
    expected_venv_fingerprint = str(receipt.get("venv_fingerprint_sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_venv_fingerprint):
        raise ReleaseError("staged virtualenv fingerprint receipt is invalid")
    links = receipt.get("runtime_links")
    assert isinstance(links, dict)
    bound_venv = Path(str(links[".venv-1"])).expanduser().resolve(strict=True)
    if _venv_fingerprint(bound_venv) != expected_venv_fingerprint:
        raise ReleaseError("shared virtualenv generation drifted after staging")
    # Re-read the private file on every stage/activate/start verification.  Only
    # names and fixed non-secret trading identity are surfaced in errors.
    _require_managed_credentials(runtime_root, {})
    target_command = receipt.get("target_venv_test_command")
    try:
        command_python = (
            Path(str(target_command[0])).expanduser().resolve(strict=True)
            if isinstance(target_command, list) and target_command
            else None
        )
        bound_python = (bound_venv / "bin" / "python3").resolve(strict=True)
    except (OSError, FileNotFoundError):
        command_python = None
        bound_python = object()
    if (
        receipt.get("target_venv_test_result") != "PASS"
        or not isinstance(target_command, list)
        or len(target_command) != 3
        or target_command[1:] != ["-I", RELEASE_GATE_PATH]
        or command_python != bound_python
    ):
        raise ReleaseError("staged release lacks an exact target-virtualenv PASS receipt")
    return receipt, runtime_root


def stage_release(
    bundle: Path,
    manifest_path: Path,
    deploy_root: Path,
    runtime_root: Path,
    *,
    expected_manifest_sha256: str,
    venv_path: Optional[Path] = None,
    now_epoch: Optional[float] = None,
) -> Path:
    """Create a sealed inactive release; never alter ``deploy_root/current``."""
    bundle_path = bundle.expanduser().resolve(strict=True)
    manifest_file = manifest_path.expanduser().resolve(strict=True)
    expected_manifest_digest = str(expected_manifest_sha256).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_manifest_digest):
        raise ReleaseError("stage requires the exact manifest SHA-256")
    if _sha256_path(manifest_file) != expected_manifest_digest:
        raise ReleaseError("release manifest digest does not match the expected SHA-256")
    deploy = deploy_root.expanduser().resolve()
    runtime = runtime_root.expanduser().resolve(strict=True)
    _require_disjoint(deploy, runtime, labels=("deploy_root", "runtime_root"))
    manifest = _load_manifest(manifest_file)
    _require_matching_controller(manifest)
    records = _validate_bundle(bundle_path, manifest)
    commit = str(manifest["commit_sha"])

    env_target = _runtime_target(runtime, ".env", "file")
    if stat.S_IMODE(env_target.stat().st_mode) & 0o077:
        raise ReleaseError("runtime .env must not be readable or writable by group/others")
    _require_managed_credentials(runtime, {})
    runtime_targets = {
        relative: _runtime_target(runtime, relative, expected_type)
        for relative, expected_type in REQUIRED_RUNTIME_LINKS.items()
    }
    runtime_targets[".venv-1"] = _select_venv(runtime, venv_path)
    mirofish_calibration, calibration_targets = _mirofish_calibration_contract(runtime)
    distinct_runtime_targets = dict(runtime_targets)
    distinct_runtime_targets.update(calibration_targets)
    _require_distinct_runtime_targets(distinct_runtime_targets)
    _require_disjoint(deploy, runtime_targets[".venv-1"], labels=("deploy_root", "virtualenv"))
    for relative, target in runtime_targets.items():
        if relative == ".venv-1":
            continue
        _require_disjoint(
            runtime_targets[".venv-1"],
            target,
            labels=("virtualenv", f"runtime asset {relative}"),
        )

    # Re-run the same fixed gate against the exact target-host interpreter and
    # dependency generation before any release directory can become active.
    # The bundle is extracted into an isolated scratch tree, so imports/tests
    # cannot create a new live PRL version or touch host runtime state.
    target_venv_fingerprint = _venv_fingerprint(runtime_targets[".venv-1"])
    with TemporaryDirectory(prefix="kucoin-release-target-test-") as target_test_dir:
        target_test_root = Path(target_test_dir) / "tested-source"
        target_test_root.mkdir(mode=0o700)
        _extract_bundle(bundle_path, target_test_root, records)
        target_test_command = _run_release_gate(
            target_test_root,
            runtime_targets[".venv-1"] / "bin" / "python3",
            load_target_site=True,
        )
        _verify_tested_source_unchanged(target_test_root, records)
    if _venv_fingerprint(runtime_targets[".venv-1"]) != target_venv_fingerprint:
        raise ReleaseError("target virtualenv changed while its release gate ran")

    releases = deploy / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    if releases.is_symlink():
        raise ReleaseError("deploy_root/releases must not be a symlink")
    current = deploy / "current"
    current_before = os.readlink(current) if current.is_symlink() else None
    if current.exists() and not current.is_symlink():
        raise ReleaseError("deploy_root/current exists but is not a symlink")

    release_dir = releases / commit
    if release_dir.exists() or release_dir.is_symlink():
        if release_dir.is_symlink() or not release_dir.is_dir():
            raise ReleaseError("existing release path is not a physical directory")
        existing_manifest = _load_manifest(release_dir / "release_manifest.json")
        if existing_manifest != manifest:
            raise ReleaseError("an existing release directory has a different manifest")
        _verify_staged_release(
            release_dir,
            existing_manifest,
            expected_runtime_root=runtime,
            expected_venv=runtime_targets[".venv-1"],
        )
        if (os.readlink(current) if current.is_symlink() else None) != current_before:
            raise ReleaseError("current changed during idempotent staging")
        return release_dir

    temporary = releases / f".stage-{commit}-{os.getpid()}"
    if temporary.exists() or temporary.is_symlink():
        raise ReleaseError("temporary staging path already exists")
    temporary.mkdir(mode=0o700)
    try:
        _extract_bundle(bundle_path, temporary, records)
        runtime_links: dict[str, str] = {}
        for relative, target in runtime_targets.items():
            link = temporary.joinpath(*PurePosixPath(relative).parts)
            link.parent.mkdir(parents=True, exist_ok=True)
            if link.exists() or link.is_symlink():
                raise ReleaseError(f"bundle unexpectedly occupied runtime link path: {relative}")
            os.symlink(str(target), link)
            runtime_links[relative] = str(target)

        (temporary / ".release_commit").write_text(commit + "\n", encoding="ascii")
        (temporary / ".release_bot_version").write_text(
            str(manifest["bot_version"]) + "\n", encoding="ascii"
        )
        (temporary / ".runtime_root").write_text(str(runtime) + "\n", encoding="utf-8")
        shutil.copyfile(manifest_file, temporary / "release_manifest.json")
        stage_receipt: dict[str, object] = {
            "schema": STAGE_SCHEMA,
            "staged_utc": _utc_iso(now_epoch),
            "commit_sha": commit,
            "tree_sha": str(manifest["tree_sha"]),
            "bot_version": str(manifest["bot_version"]),
            "manifest_sha256": _sha256_path(manifest_file),
            "runtime_root": str(runtime),
            "managed_trading_identity": dict(MANAGED_TRADING_ENV_VALUES),
            "runtime_links": runtime_links,
            "mirofish_calibration": mirofish_calibration,
            "venv_fingerprint_sha256": target_venv_fingerprint,
            "target_venv_test_command": list(target_test_command),
            "target_venv_test_result": "PASS",
            "activation": "NOT_PERFORMED",
            "start": "NOT_PERFORMED",
        }
        _atomic_write_json(temporary / "release_stage.json", stage_receipt, mode=0o600)
        _seal_release(temporary, records)
        _verify_staged_release(
            temporary,
            manifest,
            expected_runtime_root=runtime,
            expected_venv=runtime_targets[".venv-1"],
        )
        if (os.readlink(current) if current.is_symlink() else None) != current_before:
            raise ReleaseError("current changed while the inactive release was staged")

        # [V8.42 FIX] The target macOS 15.7.7 host returned EACCES from
        # rename(2) when the source directory itself was 0555, even though its
        # parent was owner-writable.  Keep every child sealed, open only the
        # staging root for the rename, then reseal and re-verify before this
        # inactive generation can be consumed.
        renamed = False
        try:
            os.chmod(temporary, 0o755)
            os.replace(temporary, release_dir)
            renamed = True
            os.chmod(release_dir, 0o555)
            _verify_staged_release(
                release_dir,
                manifest,
                expected_runtime_root=runtime,
                expected_venv=runtime_targets[".venv-1"],
            )
            current_unchanged = (
                current.is_symlink() and os.readlink(current) == current_before
            ) if current_before is not None else (
                not current.exists() and not current.is_symlink()
            )
            if not current_unchanged:
                raise ReleaseError("current changed while the inactive release was finalized")
        except Exception as finalize_exc:
            if renamed and release_dir.exists() and not release_dir.is_symlink():
                current_unchanged = (
                    current.is_symlink() and os.readlink(current) == current_before
                ) if current_before is not None else (
                    not current.exists() and not current.is_symlink()
                )
                if current_unchanged:
                    try:
                        os.chmod(release_dir, 0o755)
                        os.replace(release_dir, temporary)
                    except OSError as cleanup_exc:
                        raise ReleaseError(
                            "inactive release finalization failed and could not be retracted"
                        ) from cleanup_exc
                else:
                    raise ReleaseError(
                        "inactive release finalization failed after current changed; "
                        "the unverified generation remains fail-closed"
                    ) from finalize_exc
            raise
        return release_dir
    except Exception:
        if temporary.exists() or temporary.is_symlink():
            _discard_inactive_tree(temporary, releases)
        raise


def parse_process_rows(text: str) -> list[tuple[int, str]]:
    rows: list[tuple[int, str]] = []
    for raw in text.splitlines():
        match = re.match(r"^\s*(\d+)\s+(.*)$", raw)
        if not match:
            continue
        rows.append((int(match.group(1)), match.group(2).strip()))
    return rows


def _system_process_rows() -> list[tuple[int, str]]:
    result = subprocess.run(
        ["ps", "-axo", "pid=,command="],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        raise ReleaseError("cannot prove the live process inventory")
    return parse_process_rows(result.stdout or "")


def matching_live_processes(
    rows: Iterable[tuple[int, str]],
    *,
    ignore_pids: Iterable[int] = (),
) -> list[tuple[int, str]]:
    ignored = {int(value) for value in ignore_pids}
    matches: list[tuple[int, str]] = []
    for pid, command in rows:
        if int(pid) in ignored:
            continue
        lower = str(command).lower()
        if any(marker.lower() in lower for marker in LIVE_PROCESS_MARKERS):
            matches.append((int(pid), str(command)))
    return matches


def _launchctl(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run one read-only launchctl inspection without a shell."""
    try:
        return subprocess.run(
            ["/bin/launchctl", *args],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise ReleaseError("cannot inspect the legacy improvement LaunchAgent") from exc


def _require_legacy_launchagent_disabled(
    *,
    home: Optional[Path] = None,
    uid: Optional[int] = None,
    runner: Callable[[Sequence[str]], subprocess.CompletedProcess[str]] = _launchctl,
) -> None:
    """Prove the legacy standalone writer cannot wake during a managed run."""
    user_id = os.getuid() if uid is None else int(uid)
    if home is None:
        try:
            user_home = Path(pwd.getpwuid(user_id).pw_dir)
        except (KeyError, OSError) as exc:
            raise ReleaseError("cannot resolve the launchd user's physical home") from exc
    else:
        user_home = home.expanduser()
    agents_dir = user_home / "Library" / "LaunchAgents"
    for label in LEGACY_LAUNCHAGENT_LABELS:
        plist = agents_dir / f"{label}.plist"
        if plist.exists() or plist.is_symlink():
            raise ReleaseError(
                f"legacy LaunchAgent plist is still installed ({label}); boot it out, "
                "disable its label, and move the plist outside LaunchAgents"
            )

    domain = f"gui/{user_id}"
    disabled_result = runner(("print-disabled", domain))
    if disabled_result.returncode != 0:
        raise ReleaseError("cannot prove the legacy improvement LaunchAgent is disabled")
    disabled_text = f"{disabled_result.stdout or ''}\n{disabled_result.stderr or ''}"
    for label in LEGACY_LAUNCHAGENT_LABELS:
        disabled_pattern = re.compile(rf'"{re.escape(label)}"\s*=>\s*disabled\b')
        if not disabled_pattern.search(disabled_text):
            raise ReleaseError(f"legacy LaunchAgent is not explicitly disabled ({label})")

        service = f"{domain}/{label}"
        loaded_result = runner(("print", service))
        if loaded_result.returncode == 0:
            raise ReleaseError(f"legacy LaunchAgent is still loaded ({label})")
        loaded_text = f"{loaded_result.stdout or ''}\n{loaded_result.stderr or ''}".lower()
        if "could not find service" not in loaded_text or label.lower() not in loaded_text:
            raise ReleaseError(f"cannot prove the legacy LaunchAgent is unloaded ({label})")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError as exc:
        raise ReleaseError(f"cannot inspect runtime PID {pid}") from exc
    except OSError:
        return False


def _process_identity(pid: int) -> tuple[str, Path]:
    command_result = subprocess.run(
        ["ps", "-p", str(int(pid)), "-o", "command="],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    cwd_result = subprocess.run(
        ["/usr/sbin/lsof", "-a", "-p", str(int(pid)), "-d", "cwd", "-Fn"],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    command = (command_result.stdout or "").strip()
    cwd_values = [row[1:] for row in (cwd_result.stdout or "").splitlines() if row.startswith("n")]
    if command_result.returncode != 0 or cwd_result.returncode != 0 or not command or len(cwd_values) != 1:
        raise ReleaseError(f"cannot prove runtime process identity for PID {pid}")
    try:
        cwd = Path(cwd_values[0]).resolve(strict=True)
    except (OSError, FileNotFoundError) as exc:
        raise ReleaseError(f"runtime process cwd is invalid for PID {pid}") from exc
    return command, cwd


def _read_json(path: Path, label: str) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ReleaseError(f"{label} is unreadable: {type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise ReleaseError(f"{label} is not an object")
    return payload


def _read_private_receipt(path: Path, parent: Path, label: str) -> tuple[dict[str, object], str]:
    """Read one owner-only physical control receipt and bind its exact bytes."""
    resolved = _require_physical_file(path, parent, label)
    info = resolved.stat()
    if info.st_nlink != 1:
        raise ReleaseError(f"{label} must not be hard-linked")
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ReleaseError(f"{label} ownership/mode is not owner-only")
    if info.st_size <= 1 or info.st_size > 128 * 1024:
        raise ReleaseError(f"{label} size is invalid")
    return _read_json(resolved, label), _sha256_path(resolved)


def _write_private_receipt(path: Path, parent: Path, payload: Mapping[str, object], label: str) -> str:
    """Atomically supersede only an absent or already-safe control receipt."""
    if path.exists() or path.is_symlink():
        _read_private_receipt(path, parent, label)
    _atomic_write_json(path, payload, mode=0o600)
    _stored, digest = _read_private_receipt(path, parent, label)
    return digest


def _require_physical_file(path: Path, parent: Path, label: str) -> Path:
    try:
        resolved = path.resolve(strict=True)
        resolved_parent = parent.resolve(strict=True)
    except (OSError, FileNotFoundError) as exc:
        raise ReleaseError(f"{label} is missing") from exc
    if path.is_symlink() or not path.is_file() or resolved.parent != resolved_parent:
        raise ReleaseError(f"{label} is not a physical file in its expected directory")
    return resolved


def _decimal_zero(value: object) -> bool:
    """Accept an explicit finite numeric zero, never a missing/null/bool value."""
    if value is None or isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return False
    if isinstance(value, str) and not value.strip():
        return False
    try:
        parsed = Decimal(str(value))
        return parsed.is_finite() and parsed == 0
    except (InvalidOperation, ValueError):
        return False


def _expired_numeric(value: object, *, now_epoch: float) -> bool:
    """Require the explicit persisted scalar type and a finite expired value."""
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    parsed = float(value)
    return math.isfinite(parsed) and parsed <= float(now_epoch)


def _terminal_order_history_safe(value: object) -> bool:
    """Allow persisted history only when every record is explicitly terminal."""
    if not isinstance(value, dict) or set(value) != {"orders"}:
        return False
    orders = value.get("orders")
    if not isinstance(orders, list) or len(orders) > 10000:
        return False
    required = {
        "order_id",
        "client_oid",
        "purpose",
        "side",
        "price",
        "original_qty",
        "filled_qty",
        "state",
        "submitted_ts",
        "last_update_ts",
        "exchange_status",
        "stale_check_count",
        "notes",
    }
    for record in orders:
        if not isinstance(record, dict) or set(record) != required:
            return False
        if record.get("state") not in {"FILLED", "CANCELLED", "REJECTED", "EXPIRED"}:
            return False
        if (
            not isinstance(record.get("order_id"), str)
            or not record["order_id"]
            or not isinstance(record.get("client_oid"), str)
            or not record["client_oid"]
            or record.get("purpose") not in {"ENTRY", "TP1", "TP2", "EXIT", "EMERGENCY"}
            or record.get("side") not in {"buy", "sell"}
            or not isinstance(record.get("notes"), str)
            or (
                record.get("exchange_status") is not None
                and not isinstance(record.get("exchange_status"), str)
            )
        ):
            return False
        for key in ("price", "original_qty", "filled_qty"):
            raw = record.get(key)
            if raw is None or isinstance(raw, bool) or not isinstance(raw, (str, int, float, Decimal)):
                return False
            try:
                parsed = Decimal(str(raw))
            except (InvalidOperation, ValueError):
                return False
            if not parsed.is_finite() or parsed < 0:
                return False
        for key in ("submitted_ts", "last_update_ts"):
            raw = record.get(key)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                return False
            if not math.isfinite(float(raw)) or float(raw) < 0:
                return False
        stale_checks = record.get("stale_check_count")
        if isinstance(stale_checks, bool) or not isinstance(stale_checks, int) or stale_checks < 0:
            return False
    return True


def flat_state_issues(state_payload: Mapping[str, object], *, now_epoch: float) -> list[str]:
    issues: list[str] = []
    if not math.isfinite(float(now_epoch)):
        return ["clock"]
    required = {
        "mode", "position_qty", "position_dir", "position_side",
        "entry_order", "tp1_order", "tp2_order", "exit_order",
        "exit_inflight", "ghost_exit_order_id", "ghost_exit_side",
        "ghost_exit_guard_until", "halt_reason", "active_trade_id",
        "order_manager", "order_ops_degraded_until", "pause_until",
        "cancel_fail_streak",
    }
    issues.extend(f"missing:{key}" for key in sorted(required - set(state_payload)))
    if state_payload.get("mode") != "FLAT":
        issues.append("mode")
    if not _decimal_zero(state_payload.get("position_qty")):
        issues.append("position_qty")
    if not _decimal_zero(state_payload.get("position_dir")):
        issues.append("position_dir")
    if state_payload.get("position_side") is not None:
        issues.append("position_side")
    for key in ("entry_order", "tp1_order", "tp2_order", "exit_order"):
        if state_payload.get(key) is not None:
            issues.append(key)
    if state_payload.get("exit_inflight") is not False:
        issues.append("exit_inflight")
    if state_payload.get("pending_exit_accounting", {}) != {}:
        issues.append("exit_accounting_pending")
    for key in ("ghost_exit_order_id", "ghost_exit_side", "halt_reason", "active_trade_id"):
        if state_payload.get(key) != "":
            issues.append(key)
    order_manager = state_payload.get("order_manager")
    if not _terminal_order_history_safe(order_manager):
        issues.append("order_manager")
    for key in ("ghost_exit_guard_until", "order_ops_degraded_until", "pause_until"):
        if not _expired_numeric(state_payload.get(key), now_epoch=now_epoch):
            issues.append(key)
    streak = state_payload.get("cancel_fail_streak")
    if isinstance(streak, bool) or not isinstance(streak, int) or streak != 0:
        issues.append("cancel_fail_streak")
    return sorted(set(issues))


def _parse_iso_epoch(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReleaseError("heartbeat timestamp is invalid") from exc
    if parsed.tzinfo is None:
        raise ReleaseError("heartbeat timestamp has no timezone")
    epoch = parsed.timestamp()
    if not math.isfinite(epoch):
        raise ReleaseError("heartbeat timestamp is not finite")
    return epoch


def _latest_heartbeat(runtime_root: Path, version: str) -> tuple[float, str, Path]:
    if not BOT_VERSION_RE.fullmatch(str(version)):
        raise ReleaseError("heartbeat BOT_VERSION is invalid")
    version_dir = runtime_root / "PRL" / version
    try:
        resolved_version_dir = version_dir.resolve(strict=True)
        resolved_prl = (runtime_root / "PRL").resolve(strict=True)
    except (FileNotFoundError, OSError) as exc:
        raise ReleaseError(f"heartbeat version directory is missing for {version}") from exc
    if version_dir.is_symlink() or resolved_version_dir.parent != resolved_prl:
        raise ReleaseError("heartbeat version directory escaped the runtime PRL root")
    logs = sorted(version_dir.glob(f"{version}_*.csv"), reverse=True)
    for path in logs:
        _require_physical_file(path, resolved_version_dir, "heartbeat log")
        try:
            with path.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - 2 * 1024 * 1024))
                text = handle.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        for raw in reversed(text.splitlines()):
            try:
                row = next(csv.reader([raw]))
            except (csv.Error, StopIteration):
                continue
            if len(row) >= 4 and row[2].strip() == "HB":
                return _parse_iso_epoch(row[0].strip()), row[3], path
    raise ReleaseError(f"no heartbeat row found for {version}")


def _heartbeat_proves_local_flat(detail: str) -> bool:
    """Require the persisted heartbeat's local flat/order summary tokens."""
    text = str(detail or "")
    return all((
        re.search(r"(?:^|\s)mode=FLAT(?:\s|$)", text),
        re.search(r"(?:^|\s)pos=0(?:\.0+)?(?:\s|$)", text),
        re.search(r"(?:^|\s)side=-(?:\s|$)", text),
        re.search(r"(?:^|\s)open=0(?:\s|$)", text),
    ))


def _require_recent_flat_runtime(
    runtime_root: Path,
    *,
    now_epoch: float,
    max_age_sec: float,
    pid_alive: Callable[[int], bool],
) -> dict[str, object]:
    if not math.isfinite(float(now_epoch)):
        raise ReleaseError("activation clock is not finite")
    if not math.isfinite(float(max_age_sec)) or not 0.0 < float(max_age_sec) <= 300.0:
        raise ReleaseError("max_age_sec must be finite and within (0, 300]")
    receipt_path = runtime_root / "P5" / "runtime_applied_config.json"
    _require_physical_file(receipt_path, runtime_root / "P5", "runtime receipt")
    receipt = _read_json(receipt_path, "runtime receipt")
    if receipt.get("schema") != RUNTIME_RECEIPT_SCHEMA:
        raise ReleaseError("runtime receipt schema is invalid")
    version = str(receipt.get("bot_version") or "")
    try:
        pid = int(receipt.get("pid") or 0)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ReleaseError("runtime receipt PID is invalid") from exc
    if not BOT_VERSION_RE.fullmatch(version) or pid <= 0:
        raise ReleaseError("runtime receipt identity is invalid")
    try:
        alive = bool(pid_alive(pid))
    except ReleaseError:
        raise
    except Exception as exc:
        raise ReleaseError("cannot prove the prior runtime PID is stopped") from exc
    if alive:
        raise ReleaseError(f"prior runtime PID is still alive: {pid}")

    state_path = runtime_root / "PRL" / version / "state.json"
    try:
        resolved_state = state_path.resolve(strict=True)
        resolved_version_dir = (runtime_root / "PRL" / version).resolve(strict=True)
    except (FileNotFoundError, OSError) as exc:
        raise ReleaseError("persisted runtime state is missing") from exc
    if state_path.is_symlink() or resolved_state.parent != resolved_version_dir:
        raise ReleaseError("persisted runtime state escaped its version directory")
    state_payload = _read_json(state_path, "persisted runtime state")
    state_mtime = float(state_path.stat().st_mtime)
    state_age = float(now_epoch) - state_mtime
    if not math.isfinite(state_age):
        raise ReleaseError("persisted runtime state age is not finite")
    if state_age < -5.0 or state_age > float(max_age_sec):
        raise ReleaseError(f"persisted runtime state is stale (age={state_age:.1f}s)")
    issues = flat_state_issues(state_payload, now_epoch=now_epoch)
    if issues:
        raise ReleaseError("persisted runtime is not safely FLAT: " + ", ".join(issues))

    heartbeat_ts, detail, heartbeat_path = _latest_heartbeat(runtime_root, version)
    heartbeat_age = float(now_epoch) - heartbeat_ts
    if heartbeat_age < -5.0 or heartbeat_age > float(max_age_sec):
        raise ReleaseError(f"last heartbeat is stale (age={heartbeat_age:.1f}s)")
    if not _heartbeat_proves_local_flat(detail):
        raise ReleaseError("last heartbeat does not prove local FLAT/zero position/orders")
    return {
        "prior_pid": pid,
        "prior_bot_version": version,
        "state_path": str(state_path),
        "state_sha256": _sha256_path(state_path),
        "heartbeat_path": str(heartbeat_path),
        "heartbeat_ts": heartbeat_ts,
        "heartbeat_age_sec": heartbeat_age,
    }


def _current_commit(deploy_root: Path) -> Optional[str]:
    current = deploy_root / "current"
    if not current.exists() and not current.is_symlink():
        return None
    if not current.is_symlink():
        raise ReleaseError("deploy_root/current is not a symlink")
    try:
        resolved = current.resolve(strict=True)
    except (OSError, FileNotFoundError) as exc:
        raise ReleaseError("deploy_root/current is a broken symlink") from exc
    releases = (deploy_root / "releases").resolve(strict=True)
    if resolved.parent != releases or not FULL_SHA_RE.fullmatch(resolved.name):
        raise ReleaseError("deploy_root/current does not point to a managed release")
    return resolved.name


def _dotenv_values(path: Path) -> dict[str, str]:
    """Parse the same small dotenv subset as config.py; callers never print values."""
    try:
        if path.stat().st_size > 1024 * 1024:
            raise ReleaseError("runtime .env is unexpectedly large")
        lines = path.read_text(encoding="utf-8").splitlines()
    except ReleaseError:
        raise
    except OSError as exc:
        raise ReleaseError("runtime .env is unreadable") from exc
    values: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _separator, value = line.partition("=")
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if name:
            values[name] = value
    return values


def _managed_release_context(release_root: Path) -> tuple[Path, dict[str, object], Path, Path]:
    """Validate the active physical release and return its runtime/venv roots."""
    release = release_root.expanduser().resolve(strict=True)
    if release_root.is_symlink() or not release.is_dir():
        raise ReleaseError("managed release root must be a physical directory")
    if release.parent.name != "releases" or not FULL_SHA_RE.fullmatch(release.name):
        raise ReleaseError("managed release is outside the releases/<sha> layout")
    deploy = release.parent.parent.resolve(strict=True)
    if _current_commit(deploy) != release.name:
        raise ReleaseError("managed release is not selected by current")
    manifest = _load_manifest(release / "release_manifest.json")
    _require_matching_controller(manifest)
    if str(manifest.get("commit_sha") or "") != release.name:
        raise ReleaseError("managed release commit identity is inconsistent")
    receipt, runtime_root = _verify_staged_release(release, manifest)
    active_path = deploy / "active_release.json"
    _require_physical_file(active_path, deploy, "active release receipt")
    active = _read_json(active_path, "active release receipt")
    if active.get("schema") != ACTIVATION_SCHEMA:
        raise ReleaseError("active release receipt schema is invalid")
    if str(active.get("commit_sha") or "") != release.name:
        raise ReleaseError("active release receipt identifies another commit")
    try:
        active_root = Path(str(active.get("release_root") or "")).resolve(strict=True)
        active_runtime = Path(str(active.get("runtime_root") or "")).resolve(strict=True)
    except (OSError, FileNotFoundError) as exc:
        raise ReleaseError("active release receipt paths are invalid") from exc
    if active_root != release or active_runtime != runtime_root:
        raise ReleaseError("active release receipt paths disagree with the staged release")
    links = receipt.get("runtime_links")
    assert isinstance(links, dict)
    venv = Path(str(links[".venv-1"])).expanduser().resolve(strict=True)
    return release, manifest, runtime_root, venv


def _require_managed_credentials(runtime_root: Path, env: Mapping[str, str]) -> dict[str, str]:
    """Return the private managed environment after identity/conflict checks."""
    dotenv = _dotenv_values(runtime_root / ".env")
    missing: list[str] = []
    conflicts: list[str] = []
    for name in REQUIRED_CREDENTIAL_NAMES:
        # Managed releases use the private runtime .env as the single host
        # authority.  An inherited shell export must never silently select a
        # different exchange account/generation.
        value = str(dotenv.get(name) or "")
        if not value.strip() or "PUT_YOUR" in value:
            missing.append(name)
        if name in env and str(env[name]) != value:
            conflicts.append(name)
    if missing:
        raise ReleaseError("managed credential names are missing/placeholder: " + ",".join(missing))
    if conflicts:
        raise ReleaseError(
            "inherited credential names conflict with the runtime .env: "
            + ",".join(conflicts)
        )
    invalid_identity = [
        name
        for name, expected in MANAGED_TRADING_ENV_VALUES.items()
        if str(dotenv.get(name) or "") != expected
    ]
    identity_conflicts = [
        name
        for name in MANAGED_TRADING_ENV_VALUES
        if name in env and str(env[name]) != str(dotenv.get(name) or "")
    ]
    if invalid_identity:
        raise ReleaseError(
            "managed trading identity is missing or invalid in runtime .env: "
            + ",".join(invalid_identity)
        )
    if identity_conflicts:
        raise ReleaseError(
            "inherited trading identity conflicts with the runtime .env: "
            + ",".join(identity_conflicts)
        )
    return {
        name: str(dotenv[name])
        for name in (*REQUIRED_CREDENTIAL_NAMES, *MANAGED_TRADING_ENV_VALUES)
    }


def run_live_release(release_root: Path) -> None:
    """Explicitly exec the selected release while holding its singleton lock."""
    release, manifest, runtime_root, venv = _managed_release_context(release_root)
    python = venv / "bin" / "python3"
    if not python.is_file() or not os.access(python, os.X_OK):
        raise ReleaseError("managed release interpreter is unusable")
    with _runtime_lifecycle_lock(runtime_root) as lock_handle:
        _require_legacy_launchagent_disabled()
        matches = matching_live_processes(
            _system_process_rows(),
            ignore_pids=(os.getpid(), os.getppid()),
        )
        if matches:
            pids = ",".join(str(pid) for pid, _command in matches[:12])
            raise ReleaseError(f"live or support processes are still present (pids={pids})")
        # Close the remaining start race: prove selection/integrity again while
        # the lifecycle lock is held, then carry that lock through exec/main.
        checked_release, checked_manifest, checked_runtime, checked_venv = _managed_release_context(release)
        if (checked_release, checked_runtime, checked_venv) != (release, runtime_root, venv):
            raise ReleaseError("managed release identity changed during startup")
        if checked_manifest != manifest:
            raise ReleaseError("managed release manifest changed during startup")
        _require_legacy_launchagent_disabled()
        credential_env = _require_managed_credentials(checked_runtime, os.environ)
        os.environ["KUCOIN_RELEASE_COMMIT"] = release.name
        os.environ["KUCOIN_RUNTIME_ROOT"] = str(runtime_root)
        os.environ["BOT_VERSION"] = str(manifest["bot_version"])
        os.environ["PYTHONPYCACHEPREFIX"] = str(
            runtime_root / "run_logs" / "pycache" / release.name
        )
        os.environ["PYTHONNOUSERSITE"] = "1"
        for name, value in credential_env.items():
            os.environ[name] = value
        for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONINSPECT"):
            os.environ.pop(name, None)
        Path(os.environ["PYTHONPYCACHEPREFIX"]).mkdir(parents=True, exist_ok=True)
        os.set_inheritable(lock_handle.fileno(), True)
        os.environ["KUCOIN_LIFECYCLE_LOCK_FD"] = str(lock_handle.fileno())
        os.chdir(release)
        try:
            os.execve(str(python), [str(python), str(release / "main.py")], dict(os.environ))
        except OSError as exc:
            raise ReleaseError("managed release exec failed") from exc


def _same_version_disallowed_changes(
    previous_manifest: Mapping[str, object],
    target_manifest: Mapping[str, object],
) -> list[str]:
    """Fail closed: same-version releases may change only audited ops/report paths."""
    exact_allowed = {
        "scripts/release_manager.py",
        "scripts/start_live_desk.sh",
        "sidecar/support_agent_supervisor.py",
        "sidecar/trade_quality/brain_feed.py",
        "sidecar/trade_quality/trade_log_agent.py",
    }
    allowed_prefixes = (
        "tests/",
    )
    previous_files = previous_manifest.get("files")
    target_files = target_manifest.get("files")
    if not isinstance(previous_files, dict) or not isinstance(target_files, dict):
        raise ReleaseError("cannot compare release source inventories")
    changed: list[str] = []
    for path in sorted(set(previous_files) | set(target_files)):
        text_path = str(path)
        if previous_files.get(path) == target_files.get(path):
            continue
        if text_path.endswith(".md") or text_path in exact_allowed or text_path.startswith(allowed_prefixes):
            continue
        changed.append(text_path)
    return changed


def _initial_same_version_disallowed_changes(manifest: Mapping[str, object]) -> list[str]:
    """Allow only this release-control adoption scope without a version bump."""
    exact_allowed = {
        RELEASE_GATE_PATH,
        "scripts/release_manager.py",
        "scripts/start_live_desk.sh",
        "sidecar/support_agent_supervisor.py",
        "sidecar/trade_quality/brain_feed.py",
        "sidecar/trade_quality/trade_log_agent.py",
    }
    changed_paths = manifest.get("changed_paths")
    if not isinstance(changed_paths, list):
        raise ReleaseError("release changed-path inventory is invalid")
    return [
        str(path)
        for path in changed_paths
        if not (
            str(path).endswith(".md")
            or str(path).startswith("tests/")
            or str(path) in exact_allowed
        )
    ]


def _require_initial_legacy_baseline(
    runtime_root: Path,
    manifest: Mapping[str, object],
) -> dict[str, object]:
    """Prove the first managed release is based on the clean legacy source."""
    legacy_commit = _git(runtime_root, "rev-parse", "--verify", "HEAD^{commit}").lower()
    legacy_tree = _git(runtime_root, "rev-parse", "--verify", "HEAD^{tree}").lower()
    if legacy_commit != str(manifest.get("parent_commit_sha") or ""):
        raise ReleaseError("legacy checkout is not the release commit's exact parent")
    if legacy_tree != str(manifest.get("parent_tree_sha") or ""):
        raise ReleaseError("legacy checkout tree is not the release parent tree")
    disallowed: list[str] = []
    allowed_runtime_changes: list[str] = []
    for normalized in _git_status_paths(runtime_root):
        if _forbidden_archive_path(normalized):
            allowed_runtime_changes.append(normalized)
        else:
            disallowed.append(normalized)
    if disallowed:
        raise ReleaseError(
            "legacy checkout has non-runtime source/worktree changes: "
            + ", ".join(sorted(set(disallowed))[:8])
        )
    return {
        "legacy_commit_sha": legacy_commit,
        "legacy_tree_sha": legacy_tree,
        "legacy_runtime_dirty_paths": len(set(allowed_runtime_changes)),
        "legacy_source_clean": True,
    }


def _activate_release_locked(
    *,
    deploy: Path,
    commit: str,
    expected: str,
    release_dir: Path,
    manifest: Mapping[str, object],
    runtime_root: Path,
    max_age_sec: float,
    now_epoch: Optional[float],
    process_rows: Optional[Iterable[tuple[int, str]]],
    pid_alive: Callable[[int], bool],
    replace: Callable[[Union[os.PathLike[str], str], Union[os.PathLike[str], str]], None],
    legacy_baseline: Callable[[Path, Mapping[str, object]], dict[str, object]],
    legacy_launchagent_guard: Callable[[], None],
) -> dict[str, object]:
    provided_rows = list(process_rows) if process_rows is not None else None

    def _rows() -> list[tuple[int, str]]:
        return list(provided_rows) if provided_rows is not None else _system_process_rows()

    legacy_launchagent_guard()
    matches = matching_live_processes(_rows(), ignore_pids=(os.getpid(), os.getppid()))
    if matches:
        pids = ",".join(str(pid) for pid, _command in matches[:12])
        raise ReleaseError(f"live or support processes are still present (pids={pids})")

    now = time.time() if now_epoch is None else float(now_epoch)
    prior_runtime = _require_recent_flat_runtime(
        runtime_root,
        now_epoch=now,
        max_age_sec=max_age_sec,
        pid_alive=pid_alive,
    )
    target_version = str(manifest["bot_version"])
    if target_version != str(prior_runtime["prior_bot_version"]):
        target_version_dir = runtime_root / "PRL" / target_version
        if target_version_dir.exists() or target_version_dir.is_symlink():
            raise ReleaseError(
                f"fresh target BOT_VERSION already has runtime artifacts: {target_version_dir}"
            )
    observed_current = _current_commit(deploy)
    expected_value = None if expected == "none" else expected
    if observed_current != expected_value:
        raise ReleaseError(
            f"current compare-and-swap mismatch expected={expected_value or 'none'} "
            f"observed={observed_current or 'none'}"
        )
    legacy_identity: dict[str, object] = {}
    if observed_current is None:
        legacy_identity = legacy_baseline(runtime_root, manifest)
        if target_version == str(prior_runtime["prior_bot_version"]):
            disallowed = _initial_same_version_disallowed_changes(manifest)
            if disallowed:
                raise ReleaseError(
                    "initial same-version adoption changes non-allowlisted source: "
                    + ", ".join(disallowed[:8])
                )
    if observed_current and observed_current != commit:
        previous_dir = deploy / "releases" / observed_current
        previous_manifest = _load_manifest(previous_dir / "release_manifest.json")
        _verify_staged_release(previous_dir, previous_manifest)
        if str(previous_manifest["bot_version"]) == target_version:
            disallowed = _same_version_disallowed_changes(previous_manifest, manifest)
            if disallowed:
                raise ReleaseError(
                    "same-version activation changes non-allowlisted source: "
                    + ", ".join(disallowed[:8])
                )

    current = deploy / "current"
    temporary_link = deploy / f".current.tmp.{os.getpid()}"
    temporary_receipt = deploy / f".active_release.tmp.{os.getpid()}.json"
    if temporary_link.exists() or temporary_link.is_symlink() or temporary_receipt.exists():
        raise ReleaseError("activation temporary path already exists")
    activation: dict[str, object] = {
        "schema": ACTIVATION_SCHEMA,
        "activated_utc": _utc_iso(now),
        "commit_sha": commit,
        "tree_sha": str(manifest["tree_sha"]),
        "bot_version": target_version,
        "previous_commit_sha": observed_current or "",
        "runtime_root": str(runtime_root),
        "release_root": str(release_dir.resolve(strict=True)),
        "source_started": False,
        **legacy_identity,
        **prior_runtime,
    }
    switched = False
    try:
        os.symlink(str(Path("releases") / commit), temporary_link)
        _atomic_write_json(temporary_receipt, activation, mode=0o600)
        if _current_commit(deploy) != observed_current:
            raise ReleaseError("current changed during activation")
        late_matches = matching_live_processes(
            _rows(), ignore_pids=(os.getpid(), os.getppid())
        )
        if late_matches:
            pids = ",".join(str(pid) for pid, _command in late_matches[:12])
            raise ReleaseError(f"process appeared during activation (pids={pids})")
        legacy_launchagent_guard()
        replace(temporary_link, current)
        switched = True
        try:
            if _current_commit(deploy) != commit:
                raise ReleaseError("current did not resolve to the activated commit")
            replace(temporary_receipt, deploy / "active_release.json")
        except Exception as exc:
            try:
                if observed_current is None:
                    current.unlink()
                else:
                    rollback_link = deploy / f".current.rollback.{os.getpid()}"
                    try:
                        os.symlink(str(Path("releases") / observed_current), rollback_link)
                        os.replace(rollback_link, current)
                    finally:
                        try:
                            rollback_link.unlink()
                        except FileNotFoundError:
                            pass
                switched = False
            except Exception as rollback_exc:
                raise ReleaseError(
                    "activation failed after switch and prior current could not be restored; remain stopped"
                ) from rollback_exc
            raise ReleaseError("activation failed after switch; prior current was restored") from exc
    finally:
        for path in (temporary_link, temporary_receipt):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
    if not switched:
        raise ReleaseError("activation did not complete")
    return activation


def activate_release(
    deploy_root: Path,
    commit_sha: str,
    *,
    confirm_sha: str,
    expected_current: str,
    max_age_sec: float = 180.0,
    now_epoch: Optional[float] = None,
    process_rows: Optional[Iterable[tuple[int, str]]] = None,
    pid_alive: Callable[[int], bool] = _pid_alive,
    replace: Callable[
        [Union[os.PathLike[str], str], Union[os.PathLike[str], str]], None
    ] = os.replace,
    legacy_baseline: Callable[
        [Path, Mapping[str, object]], dict[str, object]
    ] = _require_initial_legacy_baseline,
    legacy_launchagent_guard: Callable[[], None] = _require_legacy_launchagent_disabled,
) -> dict[str, object]:
    """Atomically switch ``current``; deliberately does not stop or start anything."""
    deploy = deploy_root.expanduser().resolve(strict=True)
    commit = str(commit_sha).lower()
    confirm = str(confirm_sha).lower()
    expected = str(expected_current).lower()
    if not FULL_SHA_RE.fullmatch(commit) or confirm != commit:
        raise ReleaseError("activation requires the exact full target SHA twice")
    if expected != "none" and not FULL_SHA_RE.fullmatch(expected):
        raise ReleaseError("expected_current must be a full SHA or 'none'")

    release_dir = deploy / "releases" / commit
    if release_dir.is_symlink() or not release_dir.is_dir():
        raise ReleaseError("target release is not a physical directory")
    if release_dir.resolve(strict=True).parent != (deploy / "releases").resolve(strict=True):
        raise ReleaseError("target release escaped the managed releases directory")
    manifest = _load_manifest(release_dir / "release_manifest.json")
    _require_matching_controller(manifest)
    if str(manifest["commit_sha"]) != commit or release_dir.name != commit:
        raise ReleaseError("target directory and release manifest commit disagree")
    _stage_receipt, runtime_root = _verify_staged_release(release_dir, manifest)

    with _runtime_lifecycle_lock(runtime_root):
        return _activate_release_locked(
            deploy=deploy,
            commit=commit,
            expected=expected,
            release_dir=release_dir,
            manifest=manifest,
            runtime_root=runtime_root,
            max_age_sec=max_age_sec,
            now_epoch=now_epoch,
            process_rows=process_rows,
            pid_alive=pid_alive,
            replace=replace,
            legacy_baseline=legacy_baseline,
            legacy_launchagent_guard=legacy_launchagent_guard,
        )


def verify_live_release(
    deploy_root: Path,
    commit_sha: str,
    *,
    max_age_sec: float = 180.0,
    now_epoch: Optional[float] = None,
    pid_alive: Callable[[int], bool] = _pid_alive,
    process_rows: Optional[Iterable[tuple[int, str]]] = None,
    process_identity: Callable[[int], tuple[str, Path]] = _process_identity,
    lifecycle_lock_held: Callable[[Path], bool] = _lifecycle_lock_is_held,
) -> dict[str, object]:
    if not math.isfinite(float(max_age_sec)) or not 0.0 < float(max_age_sec) <= 300.0:
        raise ReleaseError("max_age_sec must be finite and within (0, 300]")
    deploy = deploy_root.expanduser().resolve(strict=True)
    commit = str(commit_sha).lower()
    if not FULL_SHA_RE.fullmatch(commit) or _current_commit(deploy) != commit:
        raise ReleaseError("current does not point to the requested full commit")
    release_dir = deploy / "releases" / commit
    manifest = _load_manifest(release_dir / "release_manifest.json")
    _require_matching_controller(manifest)
    _stage_receipt, runtime_root = _verify_staged_release(release_dir, manifest)
    context_release, context_manifest, context_runtime, _venv = _managed_release_context(release_dir)
    if context_release != release_dir.resolve(strict=True) or context_runtime != runtime_root:
        raise ReleaseError("active managed release context is inconsistent")
    if context_manifest != manifest:
        raise ReleaseError("active managed release manifest is inconsistent")
    if not lifecycle_lock_held(runtime_root):
        raise ReleaseError("activated runtime does not hold the lifecycle singleton lock")

    receipt_path = runtime_root / "P5" / "runtime_applied_config.json"
    receipt, receipt_sha256 = _read_private_receipt(
        receipt_path,
        runtime_root / "P5",
        "runtime receipt",
    )
    if receipt.get("schema") != RUNTIME_RECEIPT_SCHEMA:
        raise ReleaseError("runtime receipt schema is invalid")
    if str(receipt.get("release_commit") or "").lower() != commit:
        raise ReleaseError("runtime receipt does not identify the activated commit")
    try:
        receipt_root = Path(str(receipt.get("repo_root") or "")).resolve(strict=True)
    except (OSError, FileNotFoundError) as exc:
        raise ReleaseError("runtime receipt repo_root is invalid") from exc
    if receipt_root != release_dir.resolve(strict=True):
        raise ReleaseError("runtime receipt repo_root is not the activated release")
    try:
        pid = int(receipt.get("pid") or 0)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ReleaseError("activated runtime PID is invalid") from exc
    try:
        alive = pid > 0 and bool(pid_alive(pid))
    except Exception as exc:
        raise ReleaseError("cannot prove the activated runtime PID") from exc
    if not alive:
        raise ReleaseError("activated runtime PID is not alive")
    rows = list(process_rows) if process_rows is not None else _system_process_rows()
    main_rows = [(row_pid, command) for row_pid, command in rows if "main.py" in command.lower()]
    if len(main_rows) != 1 or main_rows[0][0] != pid:
        raise ReleaseError("activated runtime is not the sole main.py process")
    try:
        process_command, process_cwd = process_identity(pid)
    except ReleaseError:
        raise
    except Exception as exc:
        raise ReleaseError("cannot prove activated runtime process identity") from exc
    expected_main = str((release_dir / "main.py").resolve(strict=True))
    if expected_main not in process_command or process_cwd != release_dir.resolve(strict=True):
        raise ReleaseError("activated runtime command/cwd does not match the physical release")
    now = time.time() if now_epoch is None else float(now_epoch)
    try:
        started = float(receipt.get("ts") or 0.0)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ReleaseError("activated runtime receipt timestamp is invalid") from exc
    if not math.isfinite(now) or not math.isfinite(started):
        raise ReleaseError("activated runtime clock/receipt timestamp is not finite")
    start_age = now - started
    if start_age < -5.0 or start_age > float(max_age_sec):
        raise ReleaseError(f"activated runtime receipt is stale (age={start_age:.1f}s)")
    version = str(receipt.get("bot_version") or "")
    if version != str(manifest["bot_version"]):
        raise ReleaseError("runtime receipt BOT_VERSION does not match the release manifest")
    if not _payload_has_managed_trading_identity(receipt):
        raise ReleaseError("runtime receipt trading identity is invalid")
    process_nonce = str(receipt.get("release_process_nonce") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", process_nonce):
        raise ReleaseError("runtime receipt has no valid release process nonce")
    startup_identity, startup_identity_sha256 = _read_private_receipt(
        runtime_root / "run_logs" / STARTUP_IDENTITY_NAME,
        runtime_root / "run_logs",
        "startup identity",
    )
    if (
        startup_identity.get("schema") != STARTUP_IDENTITY_SCHEMA
        or str(startup_identity.get("commit_sha") or "").lower() != commit
        or startup_identity.get("pid") != pid
        or isinstance(startup_identity.get("pid"), bool)
        or str(startup_identity.get("process_nonce") or "").lower() != process_nonce
        or not _payload_has_managed_trading_identity(startup_identity)
    ):
        raise ReleaseError("startup identity does not match the activated process")
    if (
        str(receipt.get("release_startup_identity_sha256") or "").lower()
        != startup_identity_sha256
    ):
        raise ReleaseError("runtime receipt does not bind the startup identity bytes")
    try:
        identity_root = Path(str(startup_identity.get("repo_root") or "")).resolve(strict=True)
        identity_started = float(startup_identity.get("started_ts"))
    except (OSError, FileNotFoundError, TypeError, ValueError, OverflowError) as exc:
        raise ReleaseError("startup identity path/timestamp is invalid") from exc
    if (
        identity_root != release_dir.resolve(strict=True)
        or not math.isfinite(identity_started)
        or identity_started > started
        or started - identity_started > 30.0
    ):
        raise ReleaseError("startup identity is not bound to the runtime receipt")
    heartbeat_ts, detail, heartbeat_path = _latest_heartbeat(runtime_root, version)
    heartbeat_age = now - heartbeat_ts
    if heartbeat_age < -5.0 or heartbeat_age > float(max_age_sec):
        raise ReleaseError(f"activated runtime heartbeat is stale (age={heartbeat_age:.1f}s)")
    if heartbeat_ts <= started:
        raise ReleaseError("no post-start heartbeat proves the activated runtime")
    if not _heartbeat_proves_local_flat(detail):
        raise ReleaseError("activated heartbeat does not prove local FLAT/zero position/orders")
    if not lifecycle_lock_held(runtime_root):
        raise ReleaseError("activated runtime lifecycle lock was lost during verification")

    payload: dict[str, object] = {
        "schema": LIVE_VERIFICATION_SCHEMA,
        "verified_utc": _utc_iso(now),
        "commit_sha": commit,
        "tree_sha": str(manifest["tree_sha"]),
        "pid": pid,
        "bot_version": version,
        "managed_trading_identity": dict(MANAGED_TRADING_ENV_VALUES),
        "repo_root": str(receipt_root),
        "process_nonce": process_nonce,
        "runtime_receipt_sha256": receipt_sha256,
        "startup_identity_sha256": startup_identity_sha256,
        "receipt_age_sec": start_age,
        "heartbeat_age_sec": heartbeat_age,
        "heartbeat_path": str(heartbeat_path),
        "heartbeat_local_flat": True,
        "entry_quarantine": "AWAITING_EXPLICIT_ARM",
        "verdict": "STARTUP_AND_HEARTBEAT_PROVEN",
        "profitability": "UNVERIFIED",
    }
    _atomic_write_json(runtime_root / "run_logs" / "latest_release_verification.json", payload, mode=0o600)
    return payload


def _request_live_arm_locked(
    deploy_root: Path,
    commit_sha: str,
    *,
    confirm_sha: str,
    max_age_sec: float = 180.0,
    now_epoch: Optional[float] = None,
    pid_alive: Callable[[int], bool] = _pid_alive,
    process_rows: Optional[Iterable[tuple[int, str]]] = None,
    process_identity: Callable[[int], tuple[str, Path]] = _process_identity,
    lifecycle_lock_held: Callable[[Path], bool] = _lifecycle_lock_is_held,
) -> dict[str, object]:
    """Request bot-owned read-only reconciliation; never arms entries itself."""
    commit = str(commit_sha).lower()
    if str(confirm_sha).lower() != commit or not FULL_SHA_RE.fullmatch(commit):
        raise ReleaseError("arm request requires the exact full target SHA twice")
    deploy = deploy_root.expanduser().resolve(strict=True)
    if _current_commit(deploy) != commit:
        raise ReleaseError("current does not point to the requested full commit")
    release_dir = deploy / "releases" / commit
    manifest = _load_manifest(release_dir / "release_manifest.json")
    _require_matching_controller(manifest)
    _release, _context_manifest, runtime_root, _venv = _managed_release_context(release_dir)
    run_logs = runtime_root / "run_logs"
    rows = list(process_rows) if process_rows is not None else None

    # [DAILY AUDIT FIX 2026-08-22] Preserve an already-proven arm chain.
    # verify_live_release() atomically refreshes the single latest verification
    # receipt.  Doing that before checking an existing arm used to destroy the
    # exact digest bound into the bot-owned arm receipt, so a harmless repeated
    # arm-live command made verify-armed impossible.  Prove the complete chain
    # first and return without rewriting any receipt.  If the existing chain is
    # stale or corrupt, fail without modifying evidence.  A receipt belonging
    # to a prior PID/nonce may be superseded after fresh FLAT verification.
    arm_path = run_logs / ARM_RECEIPT_NAME
    if arm_path.exists() or arm_path.is_symlink():
        arm, _arm_sha256 = _read_private_receipt(arm_path, run_logs, "arm receipt")
        runtime_receipt, _runtime_sha256 = _read_private_receipt(
            runtime_root / "P5" / "runtime_applied_config.json",
            runtime_root / "P5",
            "runtime receipt",
        )
        current_pid = runtime_receipt.get("pid")
        current_nonce = str(runtime_receipt.get("release_process_nonce") or "").lower()
        arm_pid = arm.get("pid")
        arm_nonce = str(arm.get("process_nonce") or "").lower()
        if (
            arm.get("schema") != ARM_RECEIPT_SCHEMA
            or isinstance(arm_pid, bool)
            or not isinstance(arm_pid, int)
            or arm_pid <= 0
            or not re.fullmatch(r"[0-9a-f]{64}", arm_nonce)
        ):
            raise ReleaseError("existing arm receipt identity is malformed; no receipts changed")
        if arm_pid == current_pid and arm_nonce == current_nonce:
            try:
                already_armed = verify_live_armed(
                    deploy,
                    commit,
                    max_age_sec=max_age_sec,
                    now_epoch=now_epoch,
                    pid_alive=pid_alive,
                    process_rows=rows,
                    process_identity=process_identity,
                    lifecycle_lock_held=lifecycle_lock_held,
                )
            except ReleaseError as exc:
                raise ReleaseError(
                    "current-process arm receipt exists but its full chain cannot be proven; "
                    "no receipts changed"
                ) from exc
            return {
                **already_armed,
                "status": "ALREADY_ARMED_PROVEN",
                "request_written": False,
            }

    verification = verify_live_release(
        deploy,
        commit,
        max_age_sec=max_age_sec,
        now_epoch=now_epoch,
        pid_alive=pid_alive,
        process_rows=rows,
        process_identity=process_identity,
        lifecycle_lock_held=lifecycle_lock_held,
    )
    verification_path = run_logs / "latest_release_verification.json"
    stored_verification, _latest_verification_sha256 = _read_private_receipt(
        verification_path,
        run_logs,
        "release verification",
    )
    if stored_verification != verification:
        raise ReleaseError("release verification changed before the arm request")
    # Freeze the exact verification used for this arm.  The mutable latest
    # status can now be refreshed later without invalidating the arm chain.
    verification_sha256 = _write_private_receipt(
        run_logs / ARM_VERIFICATION_NAME,
        run_logs,
        verification,
        "arm verification",
    )
    pid = verification.get("pid")
    process_nonce = str(verification.get("process_nonce") or "").lower()
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        raise ReleaseError("release verification PID is invalid")
    if not re.fullmatch(r"[0-9a-f]{64}", process_nonce):
        raise ReleaseError("release verification process nonce is invalid")

    requested = time.time() if now_epoch is None else float(now_epoch)
    if not math.isfinite(requested):
        raise ReleaseError("arm request clock is not finite")
    payload: dict[str, object] = {
        "schema": ARM_REQUEST_SCHEMA,
        "requested_ts": requested,
        "commit_sha": commit,
        "pid": pid,
        "process_nonce": process_nonce,
        "request_nonce": secrets.token_hex(32),
        "verification_sha256": verification_sha256,
    }
    request_sha256 = _write_private_receipt(
        run_logs / ARM_REQUEST_NAME,
        run_logs,
        payload,
        "arm request",
    )
    return {
        **payload,
        "status": "ARM_REQUESTED_NOT_YET_ARMED",
        "request_sha256": request_sha256,
        "request_written": True,
        "next_check": str(run_logs / ARM_RECEIPT_NAME),
    }


def request_live_arm(
    deploy_root: Path,
    commit_sha: str,
    *,
    confirm_sha: str,
    max_age_sec: float = 180.0,
    now_epoch: Optional[float] = None,
    pid_alive: Callable[[int], bool] = _pid_alive,
    process_rows: Optional[Iterable[tuple[int, str]]] = None,
    process_identity: Callable[[int], tuple[str, Path]] = _process_identity,
    lifecycle_lock_held: Callable[[Path], bool] = _lifecycle_lock_is_held,
) -> dict[str, object]:
    """Publish one serialized arm request; never arms entries itself."""
    commit = str(commit_sha).lower()
    if str(confirm_sha).lower() != commit or not FULL_SHA_RE.fullmatch(commit):
        raise ReleaseError("arm request requires the exact full target SHA twice")
    deploy = deploy_root.expanduser().resolve(strict=True)
    if _current_commit(deploy) != commit:
        raise ReleaseError("current does not point to the requested full commit")
    release_dir = deploy / "releases" / commit
    manifest = _load_manifest(release_dir / "release_manifest.json")
    _require_matching_controller(manifest)
    _release, _context_manifest, runtime_root, _venv = _managed_release_context(release_dir)
    rows = list(process_rows) if process_rows is not None else None
    with _runtime_arm_flow_lock(runtime_root):
        return _request_live_arm_locked(
            deploy,
            commit,
            confirm_sha=confirm_sha,
            max_age_sec=max_age_sec,
            now_epoch=now_epoch,
            pid_alive=pid_alive,
            process_rows=rows,
            process_identity=process_identity,
            lifecycle_lock_held=lifecycle_lock_held,
        )


def verify_live_armed(
    deploy_root: Path,
    commit_sha: str,
    *,
    max_age_sec: float = 180.0,
    now_epoch: Optional[float] = None,
    pid_alive: Callable[[int], bool] = _pid_alive,
    process_rows: Optional[Iterable[tuple[int, str]]] = None,
    process_identity: Callable[[int], tuple[str, Path]] = _process_identity,
    lifecycle_lock_held: Callable[[Path], bool] = _lifecycle_lock_is_held,
) -> dict[str, object]:
    """Prove the bot, not the deploy tool, accepted the explicit arm request."""
    if not math.isfinite(float(max_age_sec)) or not 0.0 < float(max_age_sec) <= 300.0:
        raise ReleaseError("max_age_sec must be finite and within (0, 300]")
    deploy = deploy_root.expanduser().resolve(strict=True)
    commit = str(commit_sha).lower()
    if not FULL_SHA_RE.fullmatch(commit) or _current_commit(deploy) != commit:
        raise ReleaseError("current does not point to the requested full commit")
    release_dir = deploy / "releases" / commit
    manifest = _load_manifest(release_dir / "release_manifest.json")
    _require_matching_controller(manifest)
    _release, _context_manifest, runtime_root, _venv = _managed_release_context(release_dir)
    if not lifecycle_lock_held(runtime_root):
        raise ReleaseError("armed runtime does not hold the lifecycle singleton lock")

    runtime_receipt, runtime_digest = _read_private_receipt(
        runtime_root / "P5" / "runtime_applied_config.json",
        runtime_root / "P5",
        "runtime receipt",
    )
    try:
        raw_pid = runtime_receipt.get("pid")
        if isinstance(raw_pid, bool) or not isinstance(raw_pid, int):
            raise TypeError("pid")
        pid = raw_pid
        receipt_root = Path(str(runtime_receipt.get("repo_root") or "")).resolve(strict=True)
    except (TypeError, ValueError, OverflowError, OSError, FileNotFoundError) as exc:
        raise ReleaseError("armed runtime receipt identity is invalid") from exc
    process_nonce = str(runtime_receipt.get("release_process_nonce") or "").lower()
    startup_digest_expected = str(
        runtime_receipt.get("release_startup_identity_sha256") or ""
    ).lower()
    if (
        runtime_receipt.get("schema") != RUNTIME_RECEIPT_SCHEMA
        or str(runtime_receipt.get("release_commit") or "").lower() != commit
        or str(runtime_receipt.get("bot_version") or "") != str(manifest["bot_version"])
        or not _payload_has_managed_trading_identity(runtime_receipt)
        or pid <= 0
        or receipt_root != release_dir.resolve(strict=True)
        or not re.fullmatch(r"[0-9a-f]{64}", process_nonce)
        or not re.fullmatch(r"[0-9a-f]{64}", startup_digest_expected)
    ):
        raise ReleaseError("armed runtime receipt does not match the active release")
    try:
        alive = bool(pid_alive(pid))
    except Exception as exc:
        raise ReleaseError("cannot prove the armed runtime PID") from exc
    if not alive:
        raise ReleaseError("armed runtime PID is not alive")
    rows = list(process_rows) if process_rows is not None else _system_process_rows()
    main_rows = [(row_pid, command) for row_pid, command in rows if "main.py" in command.lower()]
    if len(main_rows) != 1 or main_rows[0][0] != pid:
        raise ReleaseError("armed runtime is not the sole main.py process")
    try:
        process_command, process_cwd = process_identity(pid)
    except Exception as exc:
        raise ReleaseError("cannot prove armed runtime command/cwd") from exc
    if (
        str((release_dir / "main.py").resolve(strict=True)) not in process_command
        or process_cwd != release_dir.resolve(strict=True)
    ):
        raise ReleaseError("armed runtime command/cwd does not match the physical release")

    run_logs = runtime_root / "run_logs"
    startup, startup_digest = _read_private_receipt(
        run_logs / STARTUP_IDENTITY_NAME,
        run_logs,
        "startup identity",
    )
    try:
        startup_root = Path(str(startup.get("repo_root") or "")).resolve(strict=True)
        startup_started = float(startup.get("started_ts"))
    except (TypeError, ValueError, OverflowError, OSError, FileNotFoundError) as exc:
        raise ReleaseError("armed startup identity path/timestamp is invalid") from exc
    if (
        startup_digest != startup_digest_expected
        or startup.get("schema") != STARTUP_IDENTITY_SCHEMA
        or str(startup.get("commit_sha") or "").lower() != commit
        or startup.get("pid") != pid
        or isinstance(startup.get("pid"), bool)
        or str(startup.get("process_nonce") or "").lower() != process_nonce
        or not _payload_has_managed_trading_identity(startup)
        or startup_root != release_dir.resolve(strict=True)
        or not math.isfinite(startup_started)
    ):
        raise ReleaseError("armed startup identity chain is invalid")

    verification, verification_digest = _read_private_receipt(
        run_logs / ARM_VERIFICATION_NAME,
        run_logs,
        "arm verification",
    )
    request, request_digest = _read_private_receipt(
        run_logs / ARM_REQUEST_NAME,
        run_logs,
        "arm request",
    )
    exchange, exchange_digest = _read_private_receipt(
        run_logs / EXCHANGE_TRUTH_NAME,
        run_logs,
        "exchange truth",
    )
    arm, arm_digest = _read_private_receipt(
        run_logs / ARM_RECEIPT_NAME,
        run_logs,
        "arm receipt",
    )
    request_nonce = str(request.get("request_nonce") or "").lower()
    identity_common = (
        str(request.get("commit_sha") or "").lower() == commit
        and request.get("pid") == pid
        and not isinstance(request.get("pid"), bool)
        and str(request.get("process_nonce") or "").lower() == process_nonce
        and re.fullmatch(r"[0-9a-f]{64}", request_nonce) is not None
    )
    if (
        verification.get("schema") != LIVE_VERIFICATION_SCHEMA
        or str(verification.get("commit_sha") or "").lower() != commit
        or verification.get("pid") != pid
        or str(verification.get("process_nonce") or "").lower() != process_nonce
        or str(verification.get("startup_identity_sha256") or "").lower() != startup_digest
        or str(verification.get("runtime_receipt_sha256") or "").lower() != runtime_digest
        or verification.get("heartbeat_local_flat") is not True
        or verification.get("verdict") != "STARTUP_AND_HEARTBEAT_PROVEN"
        or request.get("schema") != ARM_REQUEST_SCHEMA
        or not identity_common
        or str(request.get("verification_sha256") or "").lower() != verification_digest
    ):
        raise ReleaseError("arm request/verification identity chain is invalid")
    if (
        exchange.get("schema") != EXCHANGE_TRUTH_SCHEMA
        or str(exchange.get("commit_sha") or "").lower() != commit
        or exchange.get("pid") != pid
        or str(exchange.get("process_nonce") or "").lower() != process_nonce
        or str(exchange.get("request_nonce") or "").lower() != request_nonce
        or str(exchange.get("request_sha256") or "").lower() != request_digest
        or str(exchange.get("verification_sha256") or "").lower() != verification_digest
        or str(exchange.get("startup_identity_sha256") or "").lower() != startup_digest
        or exchange.get("query_ok") is not True
        or exchange.get("flat") is not True
        or exchange.get("verdict") != "SAFE_TO_ARM"
    ):
        raise ReleaseError("bot-owned exchange reconciliation did not prove safe arming")
    if (
        arm.get("schema") != ARM_RECEIPT_SCHEMA
        or str(arm.get("commit_sha") or "").lower() != commit
        or arm.get("pid") != pid
        or str(arm.get("process_nonce") or "").lower() != process_nonce
        or str(arm.get("request_nonce") or "").lower() != request_nonce
        or str(arm.get("request_sha256") or "").lower() != request_digest
        or str(arm.get("verification_sha256") or "").lower() != verification_digest
        or str(arm.get("startup_identity_sha256") or "").lower() != startup_digest
        or str(arm.get("exchange_truth_sha256") or "").lower() != exchange_digest
        or arm.get("verdict") != "ARMED_FOR_NEW_ENTRIES"
    ):
        raise ReleaseError("bot-owned arm receipt chain is invalid")
    now = time.time() if now_epoch is None else float(now_epoch)
    try:
        verified_ts = _parse_iso_epoch(str(verification.get("verified_utc") or ""))
        requested_raw = request.get("requested_ts")
        if isinstance(requested_raw, bool):
            raise TypeError("requested_ts")
        requested_ts = float(requested_raw)
        reconciled_ts = float(exchange.get("reconciled_ts"))
        armed_ts = float(arm.get("armed_ts"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ReleaseError("arm evidence timestamp is invalid") from exc
    arm_age = now - armed_ts
    if (
        not all(
            math.isfinite(value)
            for value in (
                now,
                startup_started,
                verified_ts,
                requested_ts,
                reconciled_ts,
                armed_ts,
            )
        )
        or startup_started > verified_ts
        or verified_ts > requested_ts + 0.01
        or requested_ts > reconciled_ts
        or reconciled_ts > armed_ts
        or requested_ts - verified_ts > float(max_age_sec)
        or armed_ts - reconciled_ts > 5.0
        or arm_age < -5.0
    ):
        raise ReleaseError("bot-owned arm evidence is invalid or out of order")
    if not lifecycle_lock_held(runtime_root):
        raise ReleaseError("armed runtime lifecycle lock was lost during verification")
    return {
        "schema": ARM_RECEIPT_SCHEMA,
        "status": "ARMED_FOR_NEW_ENTRIES",
        "commit_sha": commit,
        "pid": pid,
        "bot_version": str(manifest["bot_version"]),
        "arm_age_sec": arm_age,
        "arm_scope": "PROCESS_LIFETIME",
        "arm_receipt_sha256": arm_digest,
        "exchange_truth_sha256": exchange_digest,
        "profitability": "UNVERIFIED",
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="test clean HEAD and create a source-only bundle")
    build.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    build.add_argument("--output-dir", type=Path, required=True)

    stage = sub.add_parser("stage", help="create an inactive sealed release")
    stage.add_argument("--bundle", type=Path, required=True)
    stage.add_argument("--manifest", type=Path, required=True)
    stage.add_argument("--manifest-sha256", required=True)
    stage.add_argument("--deploy-root", type=Path, required=True)
    stage.add_argument("--runtime-root", type=Path, required=True)
    stage.add_argument("--venv", type=Path)

    activate = sub.add_parser("activate", help="switch current after stopped/FLAT checks; never starts")
    activate.add_argument("--deploy-root", type=Path, required=True)
    activate.add_argument("--commit", required=True)
    activate.add_argument("--confirm", required=True)
    activate.add_argument("--expected-current", required=True, help="full prior SHA or 'none'")
    activate.add_argument("--max-age-sec", type=float, default=180.0)

    verify = sub.add_parser("verify-live", help="prove new PID, release identity, and heartbeat")
    verify.add_argument("--deploy-root", type=Path, required=True)
    verify.add_argument("--commit", required=True)
    verify.add_argument("--max-age-sec", type=float, default=180.0)

    arm = sub.add_parser(
        "arm-live",
        help="request bot-owned fresh exchange reconciliation and entry arming",
    )
    arm.add_argument("--deploy-root", type=Path, required=True)
    arm.add_argument("--commit", required=True)
    arm.add_argument("--confirm", required=True)
    arm.add_argument("--max-age-sec", type=float, default=180.0)

    armed = sub.add_parser(
        "verify-armed",
        help=(
            "prove the same running process accepted the arm; max-age limits the "
            "verification-to-request gap, not the process-lifetime arm"
        ),
    )
    armed.add_argument("--deploy-root", type=Path, required=True)
    armed.add_argument("--commit", required=True)
    armed.add_argument("--max-age-sec", type=float, default=180.0)

    run_live = sub.add_parser("run-live", help="explicitly exec the active managed release")
    run_live.add_argument("--release-root", type=Path, required=True)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "build":
            bundle, manifest, payload = build_release(
                args.repo_root,
                args.output_dir,
            )
            result = {
                "status": "BUILT_NOT_STAGED",
                "commit_sha": payload["commit_sha"],
                "bundle": str(bundle),
                "manifest": str(manifest),
                "manifest_sha256": _sha256_path(manifest),
                "controller": str(bundle.parent / str(payload["controller_name"])),
                "controller_sha256": _sha256_path(
                    bundle.parent / str(payload["controller_name"])
                ),
            }
        elif args.command == "stage":
            release = stage_release(
                args.bundle,
                args.manifest,
                args.deploy_root,
                args.runtime_root,
                expected_manifest_sha256=args.manifest_sha256,
                venv_path=args.venv,
            )
            result = {
                "status": "STAGED_NOT_ACTIVE",
                "release": str(release),
                "commit_sha": release.name,
            }
        elif args.command == "activate":
            result = activate_release(
                args.deploy_root,
                args.commit,
                confirm_sha=args.confirm,
                expected_current=args.expected_current,
                max_age_sec=args.max_age_sec,
            )
            result["status"] = "ACTIVATED_NOT_STARTED"
            result["start_command"] = str(
                Path(str(result["release_root"])) / "scripts" / "start_live_desk.sh"
            )
        elif args.command == "verify-live":
            result = verify_live_release(
                args.deploy_root,
                args.commit,
                max_age_sec=args.max_age_sec,
            )
        elif args.command == "arm-live":
            result = request_live_arm(
                args.deploy_root,
                args.commit,
                confirm_sha=args.confirm,
                max_age_sec=args.max_age_sec,
            )
        elif args.command == "verify-armed":
            result = verify_live_armed(
                args.deploy_root,
                args.commit,
                max_age_sec=args.max_age_sec,
            )
        else:
            run_live_release(args.release_root)
            raise ReleaseError("managed release exec returned unexpectedly")
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except ReleaseError as exc:
        print(f"RELEASE_BLOCKED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
