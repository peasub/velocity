#!/usr/bin/env python3
"""Pull-only iMac runtime evidence snapshots for MacBook development.

This controller is intentionally independent from the trading bot.  It never
imports bot modules, reads ``.env``, contacts KuCoin, or writes to the iMac.
It copies a fixed allowlist over SSH/rsync into an external, owner-only mirror,
cross-binds the live runtime identity before and after the copy, hashes every
received file, and moves ``CURRENT`` only after the snapshot verifies.

Snapshots captured while the bot and sidecars run are labelled
``LIVE_NONATOMIC``.  Their manifests prove the exact received bytes and one
stable runtime generation; they do not claim every remote file was observed at
one simultaneous instant.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import fnmatch
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Any, Iterable, Mapping, Optional, Sequence


CONFIG_SCHEMA = "kucoin_bot.imac_evidence_sync_config.v1"
# v4 proves the support-agent logs consumed by Audit+ are captured alongside
# the live PRL, reports, bounded ML inputs, and research surfaces.  An upgraded
# controller must reject an older incomplete CURRENT snapshot.
SNAPSHOT_SCHEMA = "kucoin_bot.runtime_evidence_snapshot.v4"
STATUS_SCHEMA = "kucoin_bot.imac_evidence_sync_status.v1"
MANIFEST_SCHEMA = "kucoin_bot.runtime_evidence_manifest.v1"
LABEL = "com.kucoinbot.evidence-sync"
VERSION_RE = re.compile(r"^kucoin_bot_V[0-9]+(?:\.[0-9]+)*$")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SHA64_RE = re.compile(r"^[0-9a-f]{64}$")
HOST_RE = re.compile(r"^[A-Za-z0-9.-]+$")
USER_RE = re.compile(r"^[A-Za-z0-9._-]+$")
SNAPSHOT_ID_RE = re.compile(
    r"^[0-9]{8}T[0-9]{12}Z-LIVE_NONATOMIC-kucoin_bot_V[0-9]+(?:\.[0-9]+)*$"
)
MAX_REMOTE_HEARTBEAT_AGE_SEC = 300.0
DEFAULT_STATUS_MAX_AGE_SEC = 1800.0
DEFAULT_STATUS_MAX_HEARTBEAT_AGE_SEC = 1800.0
# [DAILY AUDIT FIX 2026-08-30] A count-only 48-hour policy allowed more than
# 13 GiB of repeated local snapshots once each capture grew past 500 MiB.
# Keep enough recent generations for audit recovery, but bound the durable
# laptop payload independently of cadence and capture growth.
RETENTION_COUNT = 4
FINAL_VERSION_RETENTION_COUNT = 3
SNAPSHOT_RETENTION_BYTES = 3 * 1024 * 1024 * 1024
MAX_SNAPSHOT_BYTES = 1 * 1024 * 1024 * 1024
MAX_SNAPSHOT_FILES = 100_000
MIN_FREE_BYTES = 5 * 1024 * 1024 * 1024

CONTROL_FILES = (
    "P5/runtime_applied_config.json",
    "run_logs/latest_release_verification.json",
    "run_logs/release_startup_identity.json",
)
ROOT_BOARD_FILES = ("SPRINTS_V2.md", "TRADE_LOG.md")
CALIBRATION_FILES = (
    "sidecar/mirofish/calibration/base_rates.json",
    "sidecar/mirofish/calibration/cell_shifts.json",
    "sidecar/mirofish/calibration/cell_shifts.md",
)
# [S170 / RNA-M13] Bounded prior-version evidence. A capture held only the
# live version's PRL, so after every release the managed Audit+ found no taken
# losers and no pooled missed windows and marked CORE steps 4/5 SKIPPED, while
# the iMac's own run (which sees every version) graded them. Finished versions
# no longer change, so their bounded raw files are pulled read-only and
# hard-linked across snapshots. They are fetched LAST under their own budget:
# priors that do not fit are dropped and recorded, never failing the capture.
PRIOR_VERSION_COUNT = 8
PRIOR_VERSION_BUDGET_BYTES = 192 * 1024 * 1024
PRIOR_VERSION_BUDGET_FILES = 4_000
PRIOR_VERSION_HEADROOM_BYTES = 64 * 1024 * 1024
PRIOR_VERSION_INCLUDES = (
    "/kucoin_bot_V*_*.csv",
    "/trade_quality_ledger.csv",
    "/brain_telemetry_bus_*.csv",
    "/daily_opportunity_annotations.csv",
    "/trade_readiness_log.csv",
    "/p5_ledger_join_*.csv",
    "/timing_advisor_shadow*.csv",
    "/ml37_exit_landmark_producer_manifest_v2.jsonl",
    "/opportunity_registry.json",
)
PRIOR_VERSION_RE = re.compile(r"kucoin_bot_V(\d+)\.(\d+)")
# [DAILY AUDIT FIX][S194] Money denominators survive report-only releases.
# Raw heartbeat/decision evidence retains the eight-version scope above; older
# ledgers share that surface's existing byte/file budget and are manifest-bound.
MONEY_LEDGER_FLOOR = "kucoin_bot_V9.35"
MONEY_LEDGER_COVERAGE_PATH = "PRL/REPORTS/runtime_money_ledger_coverage.json"
MONEY_LEDGER_COVERAGE_SCHEMA = "runtime.money_ledger_coverage.v1"
RUN_LOG_INCLUDES = (
    "/*release*.json",
    "/active_release.json",
    "/support_agent_*.log",
)
# [DAILY AUDIT FIX 2026-08-26] ML36/ML37 and the integrity guard consume the
# canonical ``latest_*`` pointers in PRL/ML_ARCHIVE, not only PRL/REPORTS.
# The historical archive is currently several GiB, so keep this surface
# deliberately bounded to the current canonical bundle.
ML_ARCHIVE_INCLUDES = ("/latest_*",)
DEFAULT_EXCLUDES = (
    ".DS_Store",
    "*.lock",
    "*.tmp",
    "__pycache__/",
    ".rsync-partial/",
    # [S193] ml_evidence_generation stages a generation in .pending/ and renames it once sealed;
    # readers only use sealed generations. Pulling the staging dir raced the rename (rsync rc 23,
    # "open (2) ... No such file or directory") and blocked a managed Audit+ on 2026-10-04.
    ".pending/",
    ".env",
    ".env.*",
    "credentials",
    "credentials.json",
    "token",
    "token.json",
    "api_keys.json",
    "*.key",
    "*.pem",
    ".venv*/",
    "venv/",
)
FORBIDDEN_PARTS = {
    ".env",
    ".ssh",
    ".venv",
    ".venv-1",
    "venv",
    "private_key",
    "id_rsa",
    "id_ed25519",
    "credentials",
    "credentials.json",
    "token",
    "token.json",
    "api_keys.json",
}


class EvidenceSyncError(RuntimeError):
    """Fail-closed evidence synchronization error."""


@dataclass(frozen=True)
class SyncConfig:
    host: str
    user: str
    remote_root: str
    mirror_root: Path
    repo_root: Path
    key_path: Path
    known_hosts_path: Path
    interval_sec: int = 900
    controller_sha256: str = ""

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "SyncConfig":
        if payload.get("schema") != CONFIG_SCHEMA:
            raise EvidenceSyncError("sync config schema is invalid")
        expected = {
            "schema",
            "host",
            "user",
            "remote_root",
            "mirror_root",
            "repo_root",
            "key_path",
            "known_hosts_path",
            "interval_sec",
            "controller_sha256",
        }
        if set(payload) != expected:
            raise EvidenceSyncError("sync config fields are invalid")
        try:
            interval = int(payload["interval_sec"])
        except (TypeError, ValueError) as exc:
            raise EvidenceSyncError("sync interval is invalid") from exc
        config = cls(
            host=str(payload["host"]),
            user=str(payload["user"]),
            remote_root=str(payload["remote_root"]),
            mirror_root=Path(str(payload["mirror_root"])),
            repo_root=Path(str(payload["repo_root"])),
            key_path=Path(str(payload["key_path"])),
            known_hosts_path=Path(str(payload["known_hosts_path"])),
            interval_sec=interval,
            controller_sha256=str(payload["controller_sha256"]),
        )
        _validate_config_values(config)
        return config

    def payload(self) -> dict[str, Any]:
        return {
            "schema": CONFIG_SCHEMA,
            "host": self.host,
            "user": self.user,
            "remote_root": self.remote_root,
            "mirror_root": str(self.mirror_root),
            "repo_root": str(self.repo_root),
            "key_path": str(self.key_path),
            "known_hosts_path": str(self.known_hosts_path),
            "interval_sec": self.interval_sec,
            "controller_sha256": self.controller_sha256,
        }


@dataclass(frozen=True)
class RuntimeIdentity:
    bot_version: str
    commit_sha: str
    pid: int
    process_nonce: str
    repo_root: str
    startup_identity_sha256: str
    symbol: str
    account_mode: str
    heartbeat_path: str

    def payload(self) -> dict[str, Any]:
        return {
            "bot_version": self.bot_version,
            "commit_sha": self.commit_sha,
            "pid": self.pid,
            "process_nonce": self.process_nonce,
            "repo_root": self.repo_root,
            "startup_identity_sha256": self.startup_identity_sha256,
            "symbol": self.symbol,
            "account_mode": self.account_mode,
            "heartbeat_path": self.heartbeat_path,
        }


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_text(value: Optional[datetime] = None) -> str:
    current = value or _utc_now()
    return current.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _physical_path(path: Path, kind: str) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError as exc:
        raise EvidenceSyncError(f"required {kind} is missing: {path}") from exc
    if stat.S_ISLNK(info.st_mode):
        raise EvidenceSyncError(f"required {kind} must not be a symlink: {path}")
    if kind == "directory" and not stat.S_ISDIR(info.st_mode):
        raise EvidenceSyncError(f"required directory is invalid: {path}")
    if kind == "file" and not stat.S_ISREG(info.st_mode):
        raise EvidenceSyncError(f"required file is invalid: {path}")
    return info


def _ensure_private_dir(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        path.mkdir(parents=True, mode=0o700)
    info = _physical_path(path, "directory")
    if info.st_uid != os.getuid():
        raise EvidenceSyncError(f"directory owner is invalid: {path}")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise EvidenceSyncError(f"directory must be owner-only: {path}")


def _private_file(path: Path) -> os.stat_result:
    info = _physical_path(path, "file")
    if info.st_uid != os.getuid():
        raise EvidenceSyncError(f"file owner is invalid: {path}")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise EvidenceSyncError(f"file must be owner-only: {path}")
    return info


def _atomic_write_bytes(path: Path, data: bytes, mode: int = 0o600) -> None:
    _ensure_private_dir(path.parent)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temp_path = Path(temporary)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        os.chmod(path, mode)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: Mapping[str, Any], mode: int = 0o600) -> None:
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_bytes(path, encoded, mode=mode)


def _read_json_bytes(path: Path) -> tuple[bytes, dict[str, Any]]:
    try:
        data = path.read_bytes()
        payload = json.loads(data.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EvidenceSyncError(f"invalid JSON evidence: {path.name}") from exc
    if not isinstance(payload, dict):
        raise EvidenceSyncError(f"JSON evidence must be an object: {path.name}")
    return data, payload


def _validate_config_values(config: SyncConfig) -> None:
    if not HOST_RE.fullmatch(config.host):
        raise EvidenceSyncError("sync host is invalid")
    if not USER_RE.fullmatch(config.user):
        raise EvidenceSyncError("sync user is invalid")
    remote = PurePosixPath(config.remote_root)
    if not remote.is_absolute() or ".." in remote.parts:
        raise EvidenceSyncError("remote runtime root is invalid")
    if any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_./-" for char in config.remote_root):
        raise EvidenceSyncError("remote runtime root contains unsafe characters")
    if config.interval_sec < 60 or config.interval_sec > 86400:
        raise EvidenceSyncError("sync interval must be between 60 and 86400 seconds")
    if config.controller_sha256 and not SHA64_RE.fullmatch(config.controller_sha256):
        raise EvidenceSyncError("controller digest is invalid")
    for path, label in (
        (config.mirror_root, "mirror root"),
        (config.repo_root, "repo root"),
        (config.key_path, "SSH key"),
        (config.known_hosts_path, "known-hosts file"),
    ):
        if not path.is_absolute():
            raise EvidenceSyncError(f"{label} must be absolute")
    mirror = config.mirror_root.resolve(strict=False)
    repo = config.repo_root.resolve(strict=False)
    if _is_within(mirror, repo) or _is_within(repo, mirror):
        raise EvidenceSyncError("mirror root and source repo must be disjoint")


def _validate_host_paths(config: SyncConfig) -> None:
    _validate_config_values(config)
    repo_info = _physical_path(config.repo_root, "directory")
    if repo_info.st_uid != os.getuid() or not (config.repo_root / ".git").exists():
        raise EvidenceSyncError("source repo identity is invalid")
    _private_file(config.key_path)
    _private_file(config.known_hosts_path)
    _ensure_private_dir(config.mirror_root)
    _ensure_private_dir(config.mirror_root / "snapshots")


def _runtime_identity(
    receipt_bytes: bytes,
    receipt: Mapping[str, Any],
    verification_bytes: bytes,
    verification: Mapping[str, Any],
    startup_bytes: bytes,
    startup: Mapping[str, Any],
    remote_root: str,
) -> RuntimeIdentity:
    if receipt.get("schema") != "runtime.applied.v1":
        raise EvidenceSyncError("runtime receipt schema is invalid")
    if verification.get("schema") != "kucoin_bot.release_live_verification.v1":
        raise EvidenceSyncError("live verification schema is invalid")
    if startup.get("schema") != "kucoin_bot.release_startup_identity.v1":
        raise EvidenceSyncError("startup identity schema is invalid")
    version = str(receipt.get("bot_version", ""))
    commit = str(receipt.get("release_commit", ""))
    nonce = str(receipt.get("release_process_nonce", ""))
    startup_digest = _sha256_bytes(startup_bytes)
    receipt_digest = _sha256_bytes(receipt_bytes)
    repo_root = str(receipt.get("repo_root", ""))
    symbol = str(receipt.get("symbol", ""))
    account_mode = str(receipt.get("account_mode", ""))
    pid = receipt.get("pid")
    ts = receipt.get("ts")
    if not VERSION_RE.fullmatch(version):
        raise EvidenceSyncError("runtime receipt version is invalid")
    if not SHA40_RE.fullmatch(commit):
        raise EvidenceSyncError("runtime receipt commit is invalid")
    if not SHA64_RE.fullmatch(nonce):
        raise EvidenceSyncError("runtime receipt process nonce is invalid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        raise EvidenceSyncError("runtime receipt PID is invalid")
    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or not math.isfinite(float(ts)) or float(ts) <= 0:
        raise EvidenceSyncError("runtime receipt timestamp is invalid")
    if not repo_root.startswith("/") or not symbol or not account_mode:
        raise EvidenceSyncError("runtime receipt identity is incomplete")
    if receipt.get("release_startup_identity_sha256") != startup_digest:
        raise EvidenceSyncError("runtime receipt does not bind startup identity")
    if verification.get("verdict") != "STARTUP_AND_HEARTBEAT_PROVEN":
        raise EvidenceSyncError("live verification verdict is not proven")
    if verification.get("runtime_receipt_sha256") != receipt_digest:
        raise EvidenceSyncError("live verification does not bind runtime receipt")
    if verification.get("startup_identity_sha256") != startup_digest:
        raise EvidenceSyncError("live verification does not bind startup identity")
    expected_pairs = (
        (verification.get("bot_version"), version, "verification version"),
        (verification.get("commit_sha"), commit, "verification commit"),
        (verification.get("pid"), pid, "verification PID"),
        (verification.get("process_nonce"), nonce, "verification nonce"),
        (verification.get("repo_root"), repo_root, "verification root"),
        (startup.get("commit_sha"), commit, "startup commit"),
        (startup.get("pid"), pid, "startup PID"),
        (startup.get("process_nonce"), nonce, "startup nonce"),
        (startup.get("repo_root"), repo_root, "startup root"),
        (startup.get("symbol"), symbol, "startup symbol"),
        (startup.get("account_mode"), account_mode, "startup account mode"),
    )
    for observed, expected, label in expected_pairs:
        if observed != expected:
            raise EvidenceSyncError(f"{label} does not match runtime receipt")
    heartbeat = str(verification.get("heartbeat_path", ""))
    heartbeat_path = PurePosixPath(heartbeat)
    expected_parent = PurePosixPath(remote_root) / "PRL" / version
    if not heartbeat_path.is_absolute() or heartbeat_path.parent != expected_parent:
        raise EvidenceSyncError("live heartbeat path escapes active version")
    if not heartbeat_path.name.startswith(f"{version}_") or heartbeat_path.suffix != ".csv":
        raise EvidenceSyncError("live heartbeat filename is invalid")
    identity = verification.get("managed_trading_identity")
    if not isinstance(identity, dict):
        raise EvidenceSyncError("managed trading identity is missing")
    if identity.get("BOT_SYMBOL") != symbol or identity.get("BOT_ACCOUNT_MODE") != account_mode:
        raise EvidenceSyncError("managed trading identity disagrees with runtime receipt")
    return RuntimeIdentity(
        bot_version=version,
        commit_sha=commit,
        pid=pid,
        process_nonce=nonce,
        repo_root=repo_root,
        startup_identity_sha256=startup_digest,
        symbol=symbol,
        account_mode=account_mode,
        heartbeat_path=heartbeat,
    )


def _control_identity(control_dir: Path, remote_root: str) -> tuple[RuntimeIdentity, dict[str, str]]:
    receipt_bytes, receipt = _read_json_bytes(control_dir / "P5" / "runtime_applied_config.json")
    verification_bytes, verification = _read_json_bytes(
        control_dir / "run_logs" / "latest_release_verification.json"
    )
    startup_bytes, startup = _read_json_bytes(
        control_dir / "run_logs" / "release_startup_identity.json"
    )
    identity = _runtime_identity(
        receipt_bytes,
        receipt,
        verification_bytes,
        verification,
        startup_bytes,
        startup,
        remote_root,
    )
    hashes = {
        "runtime_applied_config.json": _sha256_bytes(receipt_bytes),
        "latest_release_verification.json": _sha256_bytes(verification_bytes),
        "release_startup_identity.json": _sha256_bytes(startup_bytes),
    }
    return identity, hashes


def _latest_runtime_heartbeat_utc(
    runtime: Path,
    identity: RuntimeIdentity,
    remote_root: str,
) -> datetime:
    remote = PurePosixPath(remote_root)
    heartbeat = PurePosixPath(identity.heartbeat_path)
    try:
        relative = heartbeat.relative_to(remote)
    except ValueError as exc:
        raise EvidenceSyncError("bound heartbeat escapes runtime root") from exc
    bound = runtime / Path(*relative.parts)
    _physical_path(bound, "file")
    version_dir = bound.parent
    _physical_path(version_dir, "directory")
    latest: Optional[datetime] = None
    logs = sorted(version_dir.glob(f"{identity.bot_version}_*.csv"))
    if not logs:
        raise EvidenceSyncError("active runtime has no heartbeat log")
    for local in logs:
        _physical_path(local, "file")
        try:
            with local.open("r", encoding="utf-8", newline="") as handle:
                for row in csv.reader(handle):
                    if len(row) < 3 or row[2] != "HB":
                        continue
                    try:
                        observed = datetime.fromisoformat(row[0].replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    if observed.tzinfo is None:
                        continue
                    observed = observed.astimezone(timezone.utc)
                    if latest is None or observed > latest:
                        latest = observed
        except (OSError, UnicodeError, csv.Error) as exc:
            raise EvidenceSyncError("runtime heartbeat log is unreadable") from exc
    if latest is None:
        raise EvidenceSyncError("active runtime has no parseable HB event")
    return latest


def _heartbeat_age_sec(observed: datetime, reference: datetime) -> float:
    age = (reference.astimezone(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds()
    if not math.isfinite(age) or age < -5.0:
        raise EvidenceSyncError("bound heartbeat timestamp is invalid or in the future")
    return age


class RsyncTransport:
    """Fixed-direction rsync transport; every remote operand is a source."""

    def __init__(self, config: SyncConfig) -> None:
        self.config = config

    def _remote_root(self) -> str:
        return f"{self.config.user}@{self.config.host}:{self.config.remote_root}/"

    @staticmethod
    def _relative(relative: str) -> PurePosixPath:
        rel = PurePosixPath(relative)
        if rel.is_absolute() or not rel.parts or ".." in rel.parts:
            raise EvidenceSyncError("remote relative path is invalid")
        return rel

    @classmethod
    def _destination_root(cls, destination: Path, relative: str) -> Path:
        rel = cls._relative(relative)
        root = destination
        for expected in reversed(rel.parts):
            if root.name != expected:
                raise EvidenceSyncError("local evidence destination shape is invalid")
            root = root.parent
        return root

    @classmethod
    def filter_arguments(
        cls,
        relative: str,
        *,
        directory: bool,
        includes: Sequence[str],
        excludes: Sequence[str],
    ) -> list[str]:
        """Select one surface while keeping the runtime root as rsync source.

        Naming a child directory as the rsync source would follow a symlink at
        that exact path before ``--safe-links`` can reject it.  Including the
        child from the fixed runtime-root source preserves/rejects the link
        instead of traversing it.
        """
        rel = cls._relative(relative)
        parts = list(rel.parts)
        rules: list[str] = []
        for index in range(1, len(parts) + (1 if directory else 0)):
            prefix = "/" + "/".join(parts[:index]) + "/"
            rules.append(f"--include={prefix}")
        # Security and surface-specific exclusions must precede broad includes.
        for pattern in excludes:
            mapped = (
                "/" + "/".join(parts) + pattern
                if pattern.startswith("/")
                else pattern
            )
            rules.append(f"--exclude={mapped}")
        if directory:
            if includes:
                for pattern in includes:
                    mapped = (
                        "/" + "/".join(parts) + pattern
                        if pattern.startswith("/")
                        else "/" + "/".join(parts) + "/" + pattern
                    )
                    rules.append(f"--include={mapped}")
            else:
                rules.append(f"--include=/{'/'.join(parts)}/***")
        else:
            rules.append(f"--include=/{'/'.join(parts)}")
        rules.append("--exclude=*")
        return rules

    def _ssh_command(self) -> str:
        argv = (
            "/usr/bin/ssh",
            "-i",
            str(self.config.key_path),
            "-o",
            "BatchMode=yes",
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            f"UserKnownHostsFile={self.config.known_hosts_path}",
            "-o",
            "ConnectTimeout=10",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=2",
        )
        return shlex.join(argv)

    def command(
        self,
        relative: str,
        destination: Path,
        *,
        directory: bool,
        link_dest: Optional[Path] = None,
        includes: Sequence[str] = (),
        excludes: Sequence[str] = DEFAULT_EXCLUDES,
    ) -> list[str]:
        destination_root = self._destination_root(destination, relative)
        argv = [
            "/usr/bin/rsync",
            "-rltz",
            "-c",
            "--links",
            "--safe-links",
            "--delay-updates",
            "--partial-dir=.rsync-partial",
            # [S192] -c makes the sender read every included file before sending a byte;
            # PRL/ML_ARCHIVE/latest_* alone is 546 MB, and on a cold iMac disk that took
            # longer than the old 60 s I/O timeout, so every pull failed from 2026-10-03
            # 01:55Z (rsync "poll: timeout"). Keep -c; allow 300 s of silence.
            "--timeout=300",
            "--itemize-changes",
        ]
        if link_dest is not None and link_dest.exists():
            link_root = self._destination_root(link_dest, relative)
            argv.append(f"--link-dest={link_root}")
        argv.extend(
            self.filter_arguments(
                relative,
                directory=directory,
                includes=includes,
                excludes=excludes,
            )
        )
        argv.extend(("-e", self._ssh_command()))
        argv.append(self._remote_root())
        argv.append(str(destination_root) + "/")
        return argv

    def _run(self, argv: Sequence[str]) -> None:
        forbidden = {"--delete", "--delete-after", "--inplace", "--remove-source-files"}
        if any(arg in forbidden or arg.startswith("--rsync-path") for arg in argv):
            raise EvidenceSyncError("unsafe rsync option was requested")
        env = {
            "HOME": str(Path.home()),
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "LANG": "C",
            "LC_ALL": "C",
        }
        try:
            result = subprocess.run(
                list(argv),
                check=False,
                capture_output=True,
                text=True,
                timeout=1200,   # [S192] above the 300 s rsync I/O timeout (was 300)
                env=env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise EvidenceSyncError("rsync transport failed to start or timed out") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            suffix = detail[-1][:300] if detail else "no detail"
            raise EvidenceSyncError(f"rsync pull failed rc={result.returncode}: {suffix}")

    def fetch_file(self, relative: str, destination: Path) -> None:
        destination_root = self._destination_root(destination, relative)
        destination_root.mkdir(parents=True, exist_ok=True)
        self._run(
            self.command(
                relative,
                destination,
                directory=False,
                excludes=(),
            )
        )
        if not destination.is_file() or destination.is_symlink():
            raise EvidenceSyncError(f"required remote file was not received: {relative}")

    def fetch_tree(
        self,
        relative: str,
        destination: Path,
        *,
        link_dest: Optional[Path] = None,
        includes: Sequence[str] = (),
        excludes: Sequence[str] = DEFAULT_EXCLUDES,
        required: bool = True,
    ) -> None:
        destination_root = self._destination_root(destination, relative)
        destination_root.mkdir(parents=True, exist_ok=True)
        self._run(
            self.command(
                relative,
                destination,
                directory=True,
                link_dest=link_dest,
                includes=includes,
                excludes=excludes,
            )
        )
        if required and (not destination.is_dir() or destination.is_symlink()):
            raise EvidenceSyncError(f"required remote directory was not received: {relative}")


class LocalTransport:
    """Hermetic transport used only by offline tests."""

    def __init__(self, source_root: Path) -> None:
        self.source_root = source_root

    def _source(self, relative: str) -> Path:
        source = self.source_root / relative
        resolved = source.resolve(strict=False)
        if not _is_within(resolved, self.source_root.resolve()):
            raise EvidenceSyncError("local fixture path escaped source root")
        return source

    @staticmethod
    def _matches(relative: str, patterns: Sequence[str]) -> bool:
        if not patterns:
            return True
        candidate = "/" + relative.lstrip("/")
        return any(fnmatch.fnmatch(candidate, pattern) for pattern in patterns)

    @staticmethod
    def _excluded(relative: str, patterns: Sequence[str]) -> bool:
        name = PurePosixPath(relative).name
        candidate = relative.replace(os.sep, "/")
        if "/*/" in patterns and "/" in candidate:
            return True
        return any(
            fnmatch.fnmatch(name, pattern.rstrip("/"))
            or fnmatch.fnmatch(candidate, pattern.rstrip("/"))
            for pattern in patterns
        )

    @staticmethod
    def _same_file(left: Path, right: Path) -> bool:
        return (
            left.is_file()
            and right.is_file()
            and left.stat().st_size == right.stat().st_size
            and _sha256_file(left) == _sha256_file(right)
        )

    def fetch_file(self, relative: str, destination: Path) -> None:
        source = self._source(relative)
        if not source.is_file() or source.is_symlink():
            raise EvidenceSyncError(f"fixture file is missing: {relative}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    def fetch_tree(
        self,
        relative: str,
        destination: Path,
        *,
        link_dest: Optional[Path] = None,
        includes: Sequence[str] = (),
        excludes: Sequence[str] = DEFAULT_EXCLUDES,
        required: bool = True,
    ) -> None:
        source = self._source(relative)
        if not source.exists() and not source.is_symlink() and not required:
            return
        if not source.is_dir() or source.is_symlink():
            raise EvidenceSyncError(f"fixture directory is missing: {relative}")
        destination.mkdir(parents=True, exist_ok=True)
        for item in sorted(source.rglob("*")):
            rel = item.relative_to(source)
            rel_text = rel.as_posix()
            if item.is_dir() and not item.is_symlink():
                continue
            if self._excluded(rel_text, excludes) or not self._matches(rel_text, includes):
                continue
            target = destination / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if item.is_symlink():
                target.symlink_to(os.readlink(item))
                continue
            if not item.is_file():
                raise EvidenceSyncError("fixture contains an unsupported file type")
            prior = link_dest / rel if link_dest is not None else None
            if prior is not None and self._same_file(item, prior):
                os.link(prior, target)
            else:
                shutil.copy2(item, target)


def _snapshot_from_current(mirror_root: Path) -> Optional[Path]:
    current = mirror_root / "CURRENT"
    if not current.exists() and not current.is_symlink():
        return None
    try:
        info = current.lstat()
        target_text = os.readlink(current)
    except OSError as exc:
        raise EvidenceSyncError("CURRENT pointer is invalid") from exc
    if not stat.S_ISLNK(info.st_mode):
        raise EvidenceSyncError("CURRENT must be a symlink")
    relative = Path(target_text)
    if relative.is_absolute() or len(relative.parts) != 2 or relative.parts[0] != "snapshots":
        raise EvidenceSyncError("CURRENT target shape is invalid")
    candidate = mirror_root / relative
    candidate_info = _physical_path(candidate, "directory")
    if candidate_info.st_uid != os.getuid():
        raise EvidenceSyncError("CURRENT snapshot owner is invalid")
    target = candidate.resolve(strict=True)
    snapshots = (mirror_root / "snapshots").resolve(strict=True)
    if target.parent != snapshots:
        raise EvidenceSyncError("CURRENT escapes the snapshots directory")
    return target


def _previous_surface(previous: Optional[Path], relative: str) -> Optional[Path]:
    if previous is None:
        return None
    candidate = previous / "runtime" / relative
    if candidate.is_dir() and not candidate.is_symlink():
        return candidate
    return None


def _linkable_previous(previous: Optional[Path]) -> Optional[Path]:
    if previous is None:
        return None
    try:
        _, receipt = _read_json_bytes(previous / "snapshot.json")
    except EvidenceSyncError:
        return None
    if receipt.get("schema") != SNAPSHOT_SCHEMA:
        # Pre-agent snapshots remain readable evidence but are not trusted as
        # hard-link sources for a new sealed generation.
        return None
    verify_snapshot(previous, require_private=True)
    return previous


def _fetch_control(transport: Any, destination: Path) -> None:
    for relative in CONTROL_FILES:
        transport.fetch_file(relative, destination / relative)


def _replace_control(runtime: Path, control: Path) -> None:
    for relative in CONTROL_FILES:
        source = control / relative
        target = runtime / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)


def _validate_received_tree(runtime: Path) -> None:
    root = runtime.resolve(strict=True)
    for path in sorted(runtime.rglob("*")):
        relative = path.relative_to(runtime)
        lowered = {part.lower() for part in relative.parts}
        if lowered & FORBIDDEN_PARTS or any(part.lower().startswith(".env") for part in relative.parts):
            raise EvidenceSyncError(f"forbidden evidence path received: {relative}")
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if stat.S_ISLNK(info.st_mode):
            raise EvidenceSyncError(f"symlink evidence is not accepted: {relative}")
        if not stat.S_ISREG(info.st_mode):
            raise EvidenceSyncError(f"special evidence file is not accepted: {relative}")
        if not _is_within(path.resolve(strict=True), root):
            raise EvidenceSyncError(f"evidence file escaped snapshot root: {relative}")


def _manifest(runtime: Path) -> tuple[list[dict[str, Any]], int]:
    entries: list[dict[str, Any]] = []
    total_bytes = 0
    for path in sorted(runtime.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        info = path.stat()
        total_bytes += info.st_size
        entries.append(
            {
                "path": path.relative_to(runtime).as_posix(),
                "size": info.st_size,
                "mtime_ns": info.st_mtime_ns,
                "sha256": _sha256_file(path),
                "type": "file",
            }
        )
    return entries, total_bytes


def _write_manifest(staging: Path, entries: Sequence[Mapping[str, Any]]) -> str:
    lines = [
        json.dumps({"schema": MANIFEST_SCHEMA}, sort_keys=True, separators=(",", ":"))
    ]
    lines.extend(json.dumps(entry, sort_keys=True, separators=(",", ":")) for entry in entries)
    data = ("\n".join(lines) + "\n").encode("utf-8")
    path = staging / "files.manifest.jsonl"
    _atomic_write_bytes(path, data, mode=0o600)
    return _sha256_bytes(data)


def _seal_snapshot(root: Path) -> None:
    paths = sorted(root.rglob("*"), key=lambda path: len(path.parts), reverse=True)
    for path in paths:
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            os.chmod(path, 0o500)
        elif stat.S_ISREG(info.st_mode):
            os.chmod(path, 0o400)
        else:
            raise EvidenceSyncError("snapshot sealing encountered a special file")
    os.chmod(root, 0o500)


def _finalize_sealed_snapshot(
    staging: Path,
    final: Path,
    *,
    replace: Optional[Any] = None,
) -> None:
    """Atomically publish a sealed snapshot without exposing a writable view."""

    snapshots = staging.parent.resolve(strict=True)
    if (
        staging.is_symlink()
        or not staging.name.startswith(".incoming-")
        or staging.resolve(strict=True).parent != snapshots
        or final.parent.resolve(strict=True) != snapshots
        or not SNAPSHOT_ID_RE.fullmatch(final.name)
        or final.exists()
        or final.is_symlink()
    ):
        raise EvidenceSyncError("snapshot finalization paths are unsafe")
    info = staging.lstat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o500:
        raise EvidenceSyncError("snapshot staging root is not sealed")

    move = replace or os.replace
    renamed = False
    try:
        # [DAILY AUDIT FIX 2026-08-26] The iMac's macOS 15.7.7 rejects
        # rename(2) when the source directory itself is 0500.  Every child is
        # already sealed; open only this owner-private root for the rename.
        os.chmod(staging, 0o700)
        move(staging, final)
        renamed = True
        os.chmod(final, 0o500)
    except Exception as finalize_exc:
        if renamed and final.exists() and not final.is_symlink():
            try:
                os.chmod(final, 0o700)
                os.replace(final, staging)
                os.chmod(staging, 0o500)
            except OSError as cleanup_exc:
                try:
                    if final.exists() and not final.is_symlink():
                        os.chmod(final, 0o500)
                except OSError:
                    pass
                raise EvidenceSyncError(
                    "snapshot finalization failed and could not be retracted"
                ) from cleanup_exc
        elif staging.exists() and not staging.is_symlink():
            try:
                os.chmod(staging, 0o500)
            except OSError:
                pass
        raise finalize_exc


def _discard_staging(path: Path, snapshots: Path) -> None:
    try:
        if path.parent.resolve(strict=True) != snapshots.resolve(strict=True):
            return
        if not path.name.startswith(".incoming-") or path.is_symlink():
            return
        for child in sorted(path.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if child.is_dir() and not child.is_symlink():
                os.chmod(child, 0o700)
            # Regular files may be hard-linked to the preceding immutable
            # snapshot.  Unlinking them only needs a writable parent; chmod
            # would mutate the shared inode and corrupt already-published
            # evidence after a failed pull.
        os.chmod(path, 0o700)
        shutil.rmtree(path)
    except OSError:
        pass


def _prior_version_names(version: str, count: int = PRIOR_VERSION_COUNT) -> list[str]:
    """Return the newest ``count`` earlier versions of the same major series."""
    match = PRIOR_VERSION_RE.fullmatch(str(version))
    if not match or count <= 0:
        return []
    major, minor = int(match.group(1)), int(match.group(2))
    return [
        f"kucoin_bot_V{major}.{number}"
        for number in range(minor - 1, max(minor - 1 - count, 0), -1)
    ]


def _tree_usage(root: Path) -> tuple[int, int]:
    total = files = 0
    if not root.exists():
        return 0, 0
    for path in root.rglob("*"):
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            files += 1
            total += info.st_size
    return total, files


def _fetch_prior_versions(
    transport: Any,
    runtime: Path,
    staging: Path,
    live_version: str,
    link_previous: Optional[Path],
    *,
    count: int = PRIOR_VERSION_COUNT,
    budget_bytes: int = PRIOR_VERSION_BUDGET_BYTES,
    budget_files: int = PRIOR_VERSION_BUDGET_FILES,
    max_bytes: int = MAX_SNAPSHOT_BYTES,
    max_files: int = MAX_SNAPSHOT_FILES,
) -> dict[str, Any]:
    """Pull bounded raw files of finished versions; drop them if they do not fit."""
    requested = _prior_version_names(live_version, count)
    receipt: dict[str, Any] = {
        "requested": requested,
        "captured": [],
        "bytes": 0,
        "files": 0,
        "status": "NONE_REQUESTED" if not requested else "",
        "includes": list(PRIOR_VERSION_INCLUDES),
    }
    if not requested:
        return receipt
    used_bytes, used_files = _tree_usage(staging)
    allowed_bytes = min(
        budget_bytes, max_bytes - used_bytes - PRIOR_VERSION_HEADROOM_BYTES
    )
    allowed_files = min(budget_files, max_files - used_files - 100)
    fetched: list[str] = []
    for name in requested:
        relative = f"PRL/{name}"
        transport.fetch_tree(
            relative,
            runtime / relative,
            link_dest=_previous_surface(link_previous, relative),
            includes=PRIOR_VERSION_INCLUDES,
            required=False,
        )
        target = runtime / relative
        if target.is_dir() and not target.is_symlink() and any(target.iterdir()):
            fetched.append(name)
        elif target.is_dir() and not target.is_symlink():
            target.rmdir()
    total_bytes = total_files = 0
    for name in fetched:
        size, files = _tree_usage(runtime / "PRL" / name)
        total_bytes += size
        total_files += files
    if total_bytes > allowed_bytes or total_files > allowed_files:
        for name in fetched:
            shutil.rmtree(runtime / "PRL" / name)
        receipt.update(
            status="OVER_BUDGET_DROPPED",
            dropped_bytes=total_bytes,
            dropped_files=total_files,
            allowed_bytes=max(allowed_bytes, 0),
            allowed_files=max(allowed_files, 0),
        )
        return receipt
    receipt.update(
        captured=fetched,
        bytes=total_bytes,
        files=total_files,
        status="CAPTURED" if fetched else "NONE_AVAILABLE",
    )
    return receipt


def _fetch_money_ledgers(
    transport: Any, runtime: Path, staging: Path, live_version: str,
    link_previous: Optional[Path], prior_versions: Mapping[str, Any],
    *, budget_bytes: int = PRIOR_VERSION_BUDGET_BYTES,
    budget_files: int = PRIOR_VERSION_BUDGET_FILES,
    max_bytes: int = MAX_SNAPSHOT_BYTES, max_files: int = MAX_SNAPSHOT_FILES,
) -> dict[str, Any]:
    """Capture only older money ledgers; disclose missing/dropped history."""
    live = PRIOR_VERSION_RE.fullmatch(live_version)
    floor = PRIOR_VERSION_RE.fullmatch(MONEY_LEDGER_FLOOR)
    supported_series = bool(live and floor and live[1] == floor[1])
    requested: list[str] = []
    truncated = False
    if live and floor and live[1] == floor[1]:
        major, first, last = int(live[1]), int(floor[2]), int(live[2]) - 1
        # Enumeration itself is bounded even on a malformed huge version.
        truncated = last - first + 1 > PRIOR_VERSION_BUDGET_FILES
        first = max(first, last - PRIOR_VERSION_BUDGET_FILES + 1)
        requested = [f"kucoin_bot_V{major}.{n}" for n in range(last, first - 1, -1)
                     if not (runtime / "PRL" / f"kucoin_bot_V{major}.{n}"
                             / "trade_quality_ledger.csv").is_file()]
    receipt: dict[str, Any] = {
        "schema": MONEY_LEDGER_COVERAGE_SCHEMA, "floor": MONEY_LEDGER_FLOOR,
        "live_version": live_version, "requested": requested, "captured": [],
        "unavailable": [], "dropped": [], "bytes": 0, "files": 0,
        "includes": ["/trade_quality_ledger.csv"],
        "recent_raw_requested": list(prior_versions.get("requested") or []),
        "recent_raw_captured": list(prior_versions.get("captured") or []),
        "recent_raw_status": prior_versions.get("status"),
        "range_truncated": truncated,
        "status": ("UNSUPPORTED_VERSION_SERIES" if not supported_series
                   else "NONE_REQUESTED" if not requested else ""),
    }
    def recent_ledger_coverage() -> None:
        names = prior_versions.get("requested", [])
        receipt["recent_ledger_captured"] = [name for name in names
            if (runtime / "PRL" / name / "trade_quality_ledger.csv").is_file()]
        receipt["recent_ledger_unavailable"] = [name for name in names
            if not (runtime / "PRL" / name / "trade_quality_ledger.csv").is_file()]
    if not requested:
        recent_ledger_coverage()
        return receipt
    used_bytes, used_files = _tree_usage(staging)
    allowed_bytes = max(0, min(
        budget_bytes - int(prior_versions.get("bytes") or 0),
        max_bytes - used_bytes - PRIOR_VERSION_HEADROOM_BYTES,
    ))
    allowed_files = max(0, min(
        budget_files - int(prior_versions.get("files") or 0),
        max_files - used_files - 100,
    ))
    fetched: list[str] = []
    for name in requested:
        relative = f"PRL/{name}"
        transport.fetch_tree(
            relative, runtime / relative,
            link_dest=_previous_surface(link_previous, relative),
            includes=("/trade_quality_ledger.csv",), required=False,
        )
        target = runtime / relative
        ledger = target / "trade_quality_ledger.csv"
        if ledger.is_file() and not ledger.is_symlink():
            fetched.append(name)
        else:
            receipt["unavailable"].append(name)
            if target.is_dir() and not target.is_symlink() and not any(target.iterdir()):
                target.rmdir()
    total_bytes = total_files = 0
    for name in fetched:
        # A recent directory may already hold raw evidence but no ledger. Its
        # raw bytes were budgeted above; count only this newly received file.
        total_bytes += (runtime / "PRL" / name / "trade_quality_ledger.csv").stat().st_size
        total_files += 1
    if total_bytes > allowed_bytes or total_files > allowed_files:
        for name in fetched:
            target = runtime / "PRL" / name
            (target / "trade_quality_ledger.csv").unlink()
            if not any(target.iterdir()):
                target.rmdir()
        receipt.update(status="OVER_BUDGET_DROPPED", dropped=fetched,
                       dropped_bytes=total_bytes, dropped_files=total_files,
                       allowed_bytes=allowed_bytes, allowed_files=allowed_files)
    else:
        receipt.update(captured=fetched, bytes=total_bytes, files=total_files,
                       status="CAPTURED" if fetched else "NONE_AVAILABLE")
    recent_ledger_coverage()
    return receipt


def _enforce_capture_budget(
    root: Path,
    *,
    max_bytes: int = MAX_SNAPSHOT_BYTES,
    max_files: int = MAX_SNAPSHOT_FILES,
) -> None:
    total = 0
    files = 0
    for path in root.rglob("*"):
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            files += 1
            total += info.st_size
            if files > max_files or total > max_bytes:
                raise EvidenceSyncError(
                    "evidence capture exceeds the local file-count/byte budget"
                )


def _require_capture_headroom(mirror_root: Path) -> None:
    try:
        free = shutil.disk_usage(mirror_root).free
    except OSError as exc:
        raise EvidenceSyncError("could not determine evidence-mirror free space") from exc
    required = MIN_FREE_BYTES + MAX_SNAPSHOT_BYTES
    if free < required:
        raise EvidenceSyncError(
            f"insufficient evidence-mirror headroom free={free} required={required}"
        )


def _remove_old_snapshot(path: Path, snapshots: Path, current: Path) -> None:
    info = _physical_path(path, "directory")
    if info.st_uid != os.getuid() or not SNAPSHOT_ID_RE.fullmatch(path.name):
        raise EvidenceSyncError("retention encountered an unsafe snapshot target")
    if path.resolve(strict=True).parent != snapshots.resolve(strict=True):
        raise EvidenceSyncError("retention snapshot escaped the mirror")
    if path.resolve(strict=True) == current.resolve(strict=True):
        raise EvidenceSyncError("retention refused to remove CURRENT")
    for child in sorted(path.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        child_info = child.lstat()
        if stat.S_ISLNK(child_info.st_mode):
            raise EvidenceSyncError("retention encountered a snapshot symlink")
        if stat.S_ISDIR(child_info.st_mode):
            os.chmod(child, 0o700)
    os.chmod(path, 0o700)
    shutil.rmtree(path)


def _snapshot_retention_bytes(payload: Mapping[str, Any]) -> int:
    if "runtime_size_bytes" not in payload:
        raise EvidenceSyncError("snapshot retention byte receipt is missing")
    value = payload["runtime_size_bytes"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise EvidenceSyncError("snapshot retention byte receipt is invalid")
    return value


def _snapshot_retention_inventory(
    mirror_root: Path,
) -> tuple[Path, Optional[Path], list[tuple[Path, str, int]], int]:
    """Return only receipt-valid managed snapshots under physical local roots."""

    mirror_info = _physical_path(mirror_root, "directory")
    if mirror_info.st_uid != os.getuid():
        raise EvidenceSyncError("mirror root owner is invalid")
    snapshots = mirror_root / "snapshots"
    snapshots_info = _physical_path(snapshots, "directory")
    if snapshots_info.st_uid != os.getuid():
        raise EvidenceSyncError("snapshots directory owner is invalid")
    if snapshots.resolve(strict=True).parent != mirror_root.resolve(strict=True):
        raise EvidenceSyncError("snapshots directory escaped the mirror root")

    current = _snapshot_from_current(mirror_root)
    candidates: list[tuple[Path, str, int]] = []
    unmanaged_count = 0
    for path in snapshots.iterdir():
        if not SNAPSHOT_ID_RE.fullmatch(path.name):
            # Preserve and report every unrecognised/manual entry.  It remains
            # outside the managed byte ceiling until an operator reviews it.
            unmanaged_count += 1
            continue
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise EvidenceSyncError("retention encountered an unsafe snapshot entry")
        try:
            _, payload = _read_json_bytes(path / "snapshot.json")
        except EvidenceSyncError:
            # Unknown/manual evidence is preserved and explicitly reported; it
            # is outside the managed payload cap until an operator reviews it.
            unmanaged_count += 1
            continue
        identity = payload.get("runtime_identity")
        version = identity.get("bot_version") if isinstance(identity, dict) else None
        if (
            payload.get("schema") != SNAPSHOT_SCHEMA
            or payload.get("snapshot_id") != path.name
            or not isinstance(version, str)
            or not VERSION_RE.fullmatch(version)
        ):
            unmanaged_count += 1
            continue
        try:
            runtime_bytes = _snapshot_retention_bytes(payload)
        except EvidenceSyncError:
            unmanaged_count += 1
            continue
        candidates.append((path, version, runtime_bytes))
    candidates.sort(key=lambda item: item[0].name, reverse=True)
    return snapshots, current, candidates, unmanaged_count


def _prune_snapshots(
    mirror_root: Path,
    *,
    keep_count: int = RETENTION_COUNT,
    keep_version_count: int = FINAL_VERSION_RETENTION_COUNT,
    max_total_bytes: int = SNAPSHOT_RETENTION_BYTES,
) -> int:
    if keep_count < 2:
        raise EvidenceSyncError("snapshot retention count is unsafe")
    if keep_version_count < 1:
        raise EvidenceSyncError("snapshot version retention count is unsafe")
    if max_total_bytes < 1:
        raise EvidenceSyncError("snapshot retention byte budget is unsafe")
    snapshots, current, candidates, _unmanaged_count = (
        _snapshot_retention_inventory(mirror_root)
    )
    if current is None:
        return 0
    current_resolved = current.resolve(strict=True)
    current_row = next(
        (row for row in candidates if row[0].resolve(strict=True) == current_resolved),
        None,
    )
    if current_row is None:
        raise EvidenceSyncError("CURRENT is not eligible for managed retention")

    preferred: list[tuple[Path, str, int]] = list(candidates[:keep_count])
    anchored_versions: set[str] = set()
    for row in candidates:
        _path, version, _bytes = row
        if version in anchored_versions:
            continue
        if len(anchored_versions) >= keep_version_count:
            break
        preferred.append(row)
        anchored_versions.add(version)

    # CURRENT is mandatory.  Every other recent/version-final preference is
    # soft and admitted newest-first only while the conservative sum of each
    # receipt's logical runtime bytes remains within the durable laptop cap.
    keep = {current_resolved}
    retained_bytes = current_row[2]
    seen = {current_resolved}
    for path, _version, runtime_bytes in preferred:
        resolved = path.resolve(strict=True)
        if resolved in seen:
            continue
        seen.add(resolved)
        if retained_bytes + runtime_bytes > max_total_bytes:
            continue
        keep.add(resolved)
        retained_bytes += runtime_bytes
    removed = 0
    for path, _version, _bytes in reversed(candidates):
        if path.resolve(strict=True) in keep:
            continue
        _remove_old_snapshot(path, snapshots, current)
        removed += 1
    return removed


def _publish_current(mirror_root: Path, snapshot: Path) -> None:
    relative = Path("snapshots") / snapshot.name
    temporary = mirror_root / f".CURRENT-{os.getpid()}"
    if temporary.exists() or temporary.is_symlink():
        raise EvidenceSyncError("temporary CURRENT pointer already exists")
    temporary.symlink_to(relative)
    os.replace(temporary, mirror_root / "CURRENT")


def prune_local_snapshots(config: SyncConfig) -> dict[str, Any]:
    """Apply local retention without contacting or mutating the iMac."""

    # Validate the literal configured roots before any traversal or deletion.
    # In particular, never let a replaced ``snapshots`` symlink redefine the
    # retention boundary.
    _ensure_private_dir(config.mirror_root)
    _ensure_private_dir(config.mirror_root / "snapshots")
    removed = _prune_snapshots(config.mirror_root)
    _snapshots, current, candidates, unmanaged_count = (
        _snapshot_retention_inventory(config.mirror_root)
    )
    if current is None:
        raise EvidenceSyncError("CURRENT snapshot is unavailable after retention")
    return {
        "status": "PASS",
        "operation": "LOCAL_PRUNE_ONLY",
        "remote_mutation": False,
        "removed_snapshot_count": removed,
        "retained_snapshot_count": len(candidates),
        "retained_snapshot_payload_bytes": sum(row[2] for row in candidates),
        "retained_unmanaged_snapshot_count": unmanaged_count,
        "snapshot_payload_budget_bytes": SNAPSHOT_RETENTION_BYTES,
        "current_snapshot": current.name,
    }


def _snapshot_id(now: datetime, version: str) -> str:
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{stamp}-LIVE_NONATOMIC-{version}"


def _write_status(
    mirror_root: Path,
    *,
    status: str,
    attempted_utc: str,
    snapshot_payload: Optional[Mapping[str, Any]] = None,
    error: str = "",
    pruned_snapshot_count: int = 0,
) -> None:
    prior: dict[str, Any] = {}
    path = mirror_root / "last_attempt.json"
    if path.exists() and path.is_file() and not path.is_symlink():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prior = loaded
        except (OSError, json.JSONDecodeError):
            prior = {}
    payload: dict[str, Any] = {
        "schema": STATUS_SCHEMA,
        "status": status,
        "attempted_utc": attempted_utc,
        "error": error[:500],
        "last_success_utc": prior.get("last_success_utc"),
        "last_success_snapshot_id": prior.get("last_success_snapshot_id"),
        "live_version": prior.get("live_version"),
        "live_commit": prior.get("live_commit"),
        "file_count": prior.get("file_count"),
        "total_bytes": prior.get("total_bytes"),
        "latest_heartbeat_utc": prior.get("latest_heartbeat_utc"),
        "runtime_fresh_at_capture": prior.get("runtime_fresh_at_capture"),
        "pruned_snapshot_count": pruned_snapshot_count,
    }
    if status == "PASS" and snapshot_payload is not None:
        payload.update(
            {
                "last_success_utc": snapshot_payload["capture_completed_utc"],
                "last_success_snapshot_id": snapshot_payload["snapshot_id"],
                "live_version": snapshot_payload["runtime_identity"]["bot_version"],
                "live_commit": snapshot_payload["runtime_identity"]["commit_sha"],
                "file_count": snapshot_payload["regular_file_count"],
                "total_bytes": snapshot_payload["runtime_size_bytes"],
                "latest_heartbeat_utc": snapshot_payload["latest_heartbeat_utc"],
                "runtime_fresh_at_capture": snapshot_payload[
                    "runtime_fresh_at_capture"
                ],
            }
        )
    _atomic_write_json(path, payload, mode=0o600)


def pull_once(
    config: SyncConfig,
    *,
    transport: Optional[Any] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    started = now or _utc_now()
    attempted_utc = _utc_text(started)
    snapshots = config.mirror_root / "snapshots"
    staging: Optional[Path] = None
    try:
        _validate_host_paths(config)
        pruned_before = _prune_snapshots(config.mirror_root)
        _require_capture_headroom(config.mirror_root)
        staging = Path(tempfile.mkdtemp(prefix=".incoming-", dir=str(snapshots)))
        os.chmod(staging, 0o700)
    except Exception as exc:
        if staging is not None and staging.exists():
            _discard_staging(staging, snapshots)
        error = str(exc) if isinstance(exc, EvidenceSyncError) else type(exc).__name__
        try:
            _write_status(
                config.mirror_root,
                status="FAIL",
                attempted_utc=attempted_utc,
                error=error,
            )
        except Exception:
            pass
        if isinstance(exc, EvidenceSyncError):
            raise
        raise EvidenceSyncError("unexpected evidence-sync preflight failure") from exc
    assert staging is not None
    active_transport = transport or RsyncTransport(config)
    published = False
    try:
        control_before = staging / ".control-before"
        _fetch_control(active_transport, control_before)
        identity_before, hashes_before = _control_identity(
            control_before, config.remote_root
        )
        snapshot_id = _snapshot_id(started, identity_before.bot_version)
        if not SNAPSHOT_ID_RE.fullmatch(snapshot_id):
            raise EvidenceSyncError("generated snapshot ID is invalid")
        final = snapshots / snapshot_id
        if final.exists() or final.is_symlink():
            raise EvidenceSyncError("snapshot ID already exists")
        previous = _snapshot_from_current(config.mirror_root)
        link_previous = _linkable_previous(previous)
        runtime = staging / "runtime"

        active_rel = f"PRL/{identity_before.bot_version}"
        active_transport.fetch_tree(
            active_rel,
            runtime / active_rel,
            link_dest=_previous_surface(link_previous, active_rel),
        )
        _enforce_capture_budget(staging)
        active_transport.fetch_tree(
            "PRL/REPORTS",
            runtime / "PRL/REPORTS",
            link_dest=_previous_surface(link_previous, "PRL/REPORTS"),
        )
        _enforce_capture_budget(staging)
        active_transport.fetch_tree(
            "PRL/ML_ARCHIVE",
            runtime / "PRL/ML_ARCHIVE",
            link_dest=_previous_surface(link_previous, "PRL/ML_ARCHIVE"),
            includes=ML_ARCHIVE_INCLUDES,
        )
        _enforce_capture_budget(staging)
        # P5 top-level files are small; exclude every subdirectory, then pull
        # only the active version's bounded archive below.
        active_transport.fetch_tree(
            "P5",
            runtime / "P5",
            link_dest=_previous_surface(link_previous, "P5"),
            excludes=DEFAULT_EXCLUDES + ("/*/",),
        )
        _enforce_capture_budget(staging)
        archive_rel = f"P5/archive/{identity_before.bot_version}"
        active_transport.fetch_tree(
            archive_rel,
            runtime / archive_rel,
            link_dest=_previous_surface(link_previous, archive_rel),
            required=False,
        )
        _enforce_capture_budget(staging)
        active_transport.fetch_tree(
            "run_logs",
            runtime / "run_logs",
            link_dest=_previous_surface(link_previous, "run_logs"),
            includes=RUN_LOG_INCLUDES,
        )
        _enforce_capture_budget(staging)
        active_transport.fetch_tree(
            "research/output",
            runtime / "research/output",
            link_dest=_previous_surface(link_previous, "research/output"),
        )
        _enforce_capture_budget(staging)
        for relative in ROOT_BOARD_FILES + CALIBRATION_FILES:
            active_transport.fetch_file(relative, runtime / relative)
        _enforce_capture_budget(staging)
        prior_versions = _fetch_prior_versions(
            active_transport,
            runtime,
            staging,
            identity_before.bot_version,
            link_previous,
            count=PRIOR_VERSION_COUNT,
            budget_bytes=PRIOR_VERSION_BUDGET_BYTES,
            budget_files=PRIOR_VERSION_BUDGET_FILES,
            max_bytes=MAX_SNAPSHOT_BYTES,
            max_files=MAX_SNAPSHOT_FILES,
        )
        _enforce_capture_budget(staging)
        money_ledgers = _fetch_money_ledgers(
            active_transport, runtime, staging, identity_before.bot_version,
            link_previous, prior_versions,
            budget_bytes=PRIOR_VERSION_BUDGET_BYTES,
            budget_files=PRIOR_VERSION_BUDGET_FILES,
            max_bytes=MAX_SNAPSHOT_BYTES, max_files=MAX_SNAPSHOT_FILES,
        )
        coverage_parent = (runtime / MONEY_LEDGER_COVERAGE_PATH).parent
        coverage_info = _physical_path(coverage_parent, "directory")
        if coverage_info.st_uid != os.getuid():
            raise EvidenceSyncError("money coverage directory owner is invalid")
        # This is an incoming local directory, never a remote/snapshot inode;
        # copied directory modes may be 755 until the final snapshot seal.
        os.chmod(coverage_parent, 0o700)
        coverage_path = runtime / MONEY_LEDGER_COVERAGE_PATH
        coverage_bytes = (json.dumps(money_ledgers, indent=2, sort_keys=True) + "\n").encode("utf-8")
        previous_coverage = (link_previous / "runtime" / MONEY_LEDGER_COVERAGE_PATH
                             if link_previous is not None else None)
        if (previous_coverage is not None and previous_coverage.is_file()
                and not previous_coverage.is_symlink()
                and previous_coverage.read_bytes() == coverage_bytes):
            # Stable captured metadata keeps the prior mtime/inode, so an
            # unchanged evidence pull retains its deterministic manifest.
            if coverage_path.exists() or coverage_path.is_symlink():
                coverage_path.unlink()
            os.link(previous_coverage, coverage_path)
        else:
            _atomic_write_bytes(coverage_path, coverage_bytes)
        _enforce_capture_budget(staging)

        control_after = staging / ".control-after"
        _fetch_control(active_transport, control_after)
        _enforce_capture_budget(staging)
        identity_after, hashes_after = _control_identity(control_after, config.remote_root)
        if identity_after != identity_before or hashes_after != hashes_before:
            raise EvidenceSyncError("runtime generation changed during evidence pull")
        _replace_control(runtime, control_after)
        shutil.rmtree(control_before)
        if control_after.exists():
            shutil.rmtree(control_after)

        version_dir = runtime / "PRL" / identity_before.bot_version
        if not (version_dir / "state.json").is_file():
            raise EvidenceSyncError("active version state.json was not received")
        _validate_received_tree(runtime)
        entries, total_bytes = _manifest(runtime)
        manifest_sha = _write_manifest(staging, entries)
        completed = _utc_now()
        latest_heartbeat = _latest_runtime_heartbeat_utc(
            runtime,
            identity_before,
            config.remote_root,
        )
        heartbeat_age = _heartbeat_age_sec(latest_heartbeat, completed)
        runtime_fresh = heartbeat_age <= MAX_REMOTE_HEARTBEAT_AGE_SEC
        payload: dict[str, Any] = {
            "schema": SNAPSHOT_SCHEMA,
            "snapshot_id": snapshot_id,
            "source_host": f"{config.user}@{config.host}",
            "source_runtime_root": config.remote_root,
            "capture_started_utc": attempted_utc,
            "capture_completed_utc": _utc_text(completed),
            "atomicity": "LIVE_NONATOMIC",
            "direction": "IMAC_TO_MACBOOK_PULL_ONLY",
            "remote_mutation": False,
            "remote_delete_semantics": False,
            "local_retention_policy": {
                "rolling_snapshot_count": RETENTION_COUNT,
                "preserve_latest_snapshot_for_newest_bot_versions": (
                    FINAL_VERSION_RETENTION_COUNT
                ),
                "snapshot_payload_budget_bytes": SNAPSHOT_RETENTION_BYTES,
            },
            "runtime_identity": identity_before.payload(),
            "latest_heartbeat_utc": _utc_text(latest_heartbeat),
            "heartbeat_age_at_capture_sec": heartbeat_age,
            "runtime_fresh_at_capture": runtime_fresh,
            "control_hashes": hashes_before,
            "scope": [
                active_rel,
                "PRL/REPORTS",
                "PRL/ML_ARCHIVE/latest_*",
                "P5 top-level files",
                archive_rel,
                "run_logs/*release*.json",
                "run_logs/support_agent_*.log",
                "research/output",
                *ROOT_BOARD_FILES,
                *CALIBRATION_FILES,
                *[f"PRL/{name}" for name in prior_versions["captured"]],
                *[f"PRL/{name}/trade_quality_ledger.csv" for name in money_ledgers["captured"]],
                MONEY_LEDGER_COVERAGE_PATH,
            ],
            "prior_versions": prior_versions,
            "money_ledgers": money_ledgers,
            "regular_file_count": len(entries),
            "runtime_size_bytes": total_bytes,
            "manifest_sha256": manifest_sha,
            "retention_count": RETENTION_COUNT,
            "retention_version_count": FINAL_VERSION_RETENTION_COUNT,
            "retention_payload_budget_bytes": SNAPSHOT_RETENTION_BYTES,
            "max_snapshot_bytes": MAX_SNAPSHOT_BYTES,
            "max_snapshot_files": MAX_SNAPSHOT_FILES,
            "minimum_free_bytes": MIN_FREE_BYTES,
            "warning": (
                "Captured while runtime writers could be active. Hashes prove "
                "the received bytes and stable process identity, not one "
                "simultaneous remote epoch."
            ),
        }
        _atomic_write_json(staging / "snapshot.json", payload, mode=0o600)
        _seal_snapshot(staging)
        _finalize_sealed_snapshot(staging, final)
        published = True
        verify_snapshot(final, require_private=True)
        _publish_current(config.mirror_root, final)
        pruned_after = _prune_snapshots(config.mirror_root)
        _write_status(
            config.mirror_root,
            status="PASS",
            attempted_utc=attempted_utc,
            snapshot_payload=payload,
            pruned_snapshot_count=pruned_before + pruned_after,
        )
        return payload
    except Exception as exc:
        if not published and staging.exists():
            _discard_staging(staging, snapshots)
        error = str(exc) if isinstance(exc, EvidenceSyncError) else type(exc).__name__
        try:
            _write_status(
                config.mirror_root,
                status="FAIL",
                attempted_utc=attempted_utc,
                error=error,
            )
        except Exception:
            pass
        if isinstance(exc, EvidenceSyncError):
            raise
        raise EvidenceSyncError("unexpected evidence-sync failure") from exc


def verify_snapshot(snapshot: Path, *, require_private: bool = True) -> dict[str, Any]:
    info = _physical_path(snapshot, "directory")
    if require_private and stat.S_IMODE(info.st_mode) != 0o500:
        raise EvidenceSyncError("snapshot root mode is invalid")
    data, payload = _read_json_bytes(snapshot / "snapshot.json")
    del data
    if payload.get("schema") != SNAPSHOT_SCHEMA:
        raise EvidenceSyncError("snapshot schema is invalid")
    if payload.get("snapshot_id") != snapshot.name:
        raise EvidenceSyncError("snapshot directory and receipt disagree")
    manifest_path = snapshot / "files.manifest.jsonl"
    manifest_data = manifest_path.read_bytes()
    if _sha256_bytes(manifest_data) != payload.get("manifest_sha256"):
        raise EvidenceSyncError("snapshot manifest digest mismatch")
    lines = manifest_data.decode("utf-8").splitlines()
    if not lines:
        raise EvidenceSyncError("snapshot manifest is empty")
    try:
        header = json.loads(lines[0])
    except json.JSONDecodeError as exc:
        raise EvidenceSyncError("snapshot manifest header is invalid") from exc
    if header != {"schema": MANIFEST_SCHEMA}:
        raise EvidenceSyncError("snapshot manifest schema is invalid")
    expected_paths: set[str] = set()
    total_bytes = 0
    for line in lines[1:]:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EvidenceSyncError("snapshot manifest row is invalid") from exc
        if not isinstance(entry, dict) or set(entry) != {
            "mtime_ns", "path", "sha256", "size", "type"
        }:
            raise EvidenceSyncError("snapshot manifest row fields are invalid")
        relative = PurePosixPath(str(entry["path"]))
        if relative.is_absolute() or ".." in relative.parts or str(relative) in expected_paths:
            raise EvidenceSyncError("snapshot manifest path is invalid")
        if entry["type"] != "file" or not SHA64_RE.fullmatch(str(entry["sha256"])):
            raise EvidenceSyncError("snapshot manifest identity is invalid")
        path = snapshot / "runtime" / Path(*relative.parts)
        file_info = _physical_path(path, "file")
        if require_private and stat.S_IMODE(file_info.st_mode) != 0o400:
            raise EvidenceSyncError("snapshot file mode is invalid")
        if file_info.st_size != entry["size"] or _sha256_file(path) != entry["sha256"]:
            raise EvidenceSyncError(f"snapshot file digest mismatch: {relative}")
        expected_paths.add(str(relative))
        total_bytes += file_info.st_size
    observed_paths = {
        path.relative_to(snapshot / "runtime").as_posix()
        for path in (snapshot / "runtime").rglob("*")
        if path.is_file() and not path.is_symlink()
    }
    if observed_paths != expected_paths:
        raise EvidenceSyncError("snapshot runtime inventory does not match manifest")
    if len(expected_paths) != payload.get("regular_file_count"):
        raise EvidenceSyncError("snapshot file count mismatch")
    if total_bytes != payload.get("runtime_size_bytes"):
        raise EvidenceSyncError("snapshot byte count mismatch")
    identity, hashes = _control_identity(snapshot / "runtime", str(payload.get("source_runtime_root", "")))
    if identity.payload() != payload.get("runtime_identity") or hashes != payload.get("control_hashes"):
        raise EvidenceSyncError("snapshot control identity mismatch")
    latest_heartbeat = _latest_runtime_heartbeat_utc(
        snapshot / "runtime",
        identity,
        str(payload.get("source_runtime_root", "")),
    )
    if payload.get("latest_heartbeat_utc") != _utc_text(latest_heartbeat):
        raise EvidenceSyncError("snapshot heartbeat timestamp mismatch")
    return payload


def _load_config(path: Path, *, verify_controller: bool = True) -> SyncConfig:
    _private_file(path)
    _, payload = _read_json_bytes(path)
    config = SyncConfig.from_payload(payload)
    if verify_controller:
        current_sha = _sha256_file(Path(__file__).resolve())
        if current_sha != config.controller_sha256:
            raise EvidenceSyncError("installed sync controller digest mismatch")
    return config


def _acquire_lock(mirror_root: Path):
    _ensure_private_dir(mirror_root)
    path = mirror_root / ".sync.lock"
    handle = path.open("a+", encoding="ascii")
    os.chmod(path, 0o600)
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise EvidenceSyncError("another evidence pull is already running") from exc
    return handle


def _install_view(repo_root: Path, mirror_root: Path) -> Path:
    ignore = repo_root / ".gitignore"
    text = ignore.read_text(encoding="utf-8")
    if "/LIVE_EVIDENCE" not in {line.strip() for line in text.splitlines()}:
        raise EvidenceSyncError("repo .gitignore must contain /LIVE_EVIDENCE")
    view = repo_root / "LIVE_EVIDENCE"
    target = mirror_root / "CURRENT" / "runtime"
    if view.exists() or view.is_symlink():
        if not view.is_symlink() or os.readlink(view) != str(target):
            raise EvidenceSyncError("existing LIVE_EVIDENCE path is not the managed view")
        return view
    temporary = repo_root / f".LIVE_EVIDENCE-{os.getpid()}"
    temporary.symlink_to(target)
    os.replace(temporary, view)
    return view


def _plist_payload(
    controller: Path,
    config_path: Path,
    stdout_path: Path,
    stderr_path: Path,
    interval_sec: int,
) -> dict[str, Any]:
    return {
        "Label": LABEL,
        "ProgramArguments": [
            "/usr/bin/python3",
            "-I",
            "-S",
            str(controller),
            "pull",
            "--config",
            str(config_path),
        ],
        "RunAtLoad": True,
        "KeepAlive": False,
        "StartInterval": interval_sec,
        "ThrottleInterval": 60,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardOutPath": str(stdout_path),
        "StandardErrorPath": str(stderr_path),
    }


def _launch_service_loaded(launchctl_runner: Any) -> bool:
    service = f"gui/{os.getuid()}/{LABEL}"
    result = launchctl_runner(
        ["/bin/launchctl", "print", service],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return True
    detail = ((result.stderr or "") + "\n" + (result.stdout or "")).lower()
    if "could not find service" in detail or "no such process" in detail:
        return False
    raise EvidenceSyncError("could not inspect the evidence-sync LaunchAgent")


def _unlink_installer_file(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        return
    try:
        path.unlink()
    except OSError:
        pass


def _installed_artifacts_match(
    controller: Path,
    controller_bytes: bytes,
    config_path: Path,
    config_bytes: bytes,
    plist_path: Path,
    plist_bytes: bytes,
) -> bool:
    paths = (controller, config_path, plist_path)
    present = [path.exists() or path.is_symlink() for path in paths]
    if not any(present):
        return False
    if not all(present):
        raise EvidenceSyncError("partial evidence-sync installation requires inspection")
    expected = (
        (controller, controller_bytes),
        (config_path, config_bytes),
        (plist_path, plist_bytes),
    )
    for path, data in expected:
        _private_file(path)
        if path.read_bytes() != data:
            raise EvidenceSyncError(
                "existing evidence-sync installation differs; in-place upgrade is refused"
            )
    return True


def install_launch_agent(
    config: SyncConfig,
    *,
    source_controller: Path,
    user_home: Path,
    load: bool = False,
    launchctl_runner: Any = subprocess.run,
) -> dict[str, Any]:
    _validate_config_values(config)
    _physical_path(config.repo_root, "directory")
    _private_file(config.key_path)
    _private_file(config.known_hosts_path)
    _ensure_private_dir(config.mirror_root)
    _ensure_private_dir(config.mirror_root / "snapshots")
    app_dir = user_home / "Library" / "Application Support" / "KuCoinBotEvidenceSync"
    logs_dir = user_home / "Library" / "Logs" / "KuCoinBotEvidenceSync"
    agents_dir = user_home / "Library" / "LaunchAgents"
    for directory in (app_dir, logs_dir, agents_dir):
        _ensure_private_dir(directory)
    controller = app_dir / "runtime_evidence_sync.py"
    _physical_path(source_controller, "file")
    controller_bytes = source_controller.read_bytes()
    controller_sha = _sha256_bytes(controller_bytes)
    installed = SyncConfig(
        host=config.host,
        user=config.user,
        remote_root=config.remote_root,
        mirror_root=config.mirror_root,
        repo_root=config.repo_root,
        key_path=config.key_path,
        known_hosts_path=config.known_hosts_path,
        interval_sec=config.interval_sec,
        controller_sha256=controller_sha,
    )
    config_path = app_dir / "config.json"
    config_bytes = (
        json.dumps(installed.payload(), indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    plist_path = agents_dir / f"{LABEL}.plist"
    plist = _plist_payload(
        controller,
        config_path,
        logs_dir / "stdout.log",
        logs_dir / "stderr.log",
        installed.interval_sec,
    )
    plist_bytes = plistlib.dumps(plist, fmt=plistlib.FMT_XML)
    loaded_before = _launch_service_loaded(launchctl_runner)
    matched = _installed_artifacts_match(
        controller,
        controller_bytes,
        config_path,
        config_bytes,
        plist_path,
        plist_bytes,
    )
    if loaded_before and not matched:
        raise EvidenceSyncError(
            "a different loaded evidence-sync agent exists; in-place upgrade is refused"
        )
    published = False
    if not matched:
        candidate = agents_dir / f".{LABEL}.{os.getpid()}.plist"
        if candidate.exists() or candidate.is_symlink():
            raise EvidenceSyncError("temporary LaunchAgent plist already exists")
        _atomic_write_bytes(candidate, plist_bytes, mode=0o600)
        lint = subprocess.run(
            ["/usr/bin/plutil", "-lint", str(candidate)],
            check=False,
            capture_output=True,
            text=True,
        )
        if lint.returncode != 0:
            _unlink_installer_file(candidate)
            raise EvidenceSyncError("generated LaunchAgent plist failed plutil lint")
        try:
            _atomic_write_bytes(controller, controller_bytes, mode=0o500)
            _atomic_write_bytes(config_path, config_bytes, mode=0o600)
            os.replace(candidate, plist_path)
            published = True
        except Exception:
            _unlink_installer_file(candidate)
            _unlink_installer_file(plist_path)
            _unlink_installer_file(config_path)
            _unlink_installer_file(controller)
            raise
    view = _install_view(config.repo_root, config.mirror_root)
    loaded_after = loaded_before
    if load and not loaded_before:
        domain = f"gui/{os.getuid()}"
        service = f"{domain}/{LABEL}"
        loaded = launchctl_runner(
            ["/bin/launchctl", "bootstrap", domain, str(plist_path)],
            check=False,
            capture_output=True,
            text=True,
        )
        try:
            if loaded.returncode != 0 or not _launch_service_loaded(launchctl_runner):
                raise EvidenceSyncError("could not bootstrap evidence-sync LaunchAgent")
            loaded_after = True
        except Exception:
            launchctl_runner(
                ["/bin/launchctl", "bootout", service],
                check=False,
                capture_output=True,
                text=True,
            )
            if published:
                _unlink_installer_file(plist_path)
                _unlink_installer_file(config_path)
                _unlink_installer_file(controller)
            raise
    if load and not loaded_after:
        raise EvidenceSyncError("evidence-sync LaunchAgent is not loaded")
    if loaded_after:
        install_status = (
            "ALREADY_INSTALLED_AND_LOADED" if matched else "INSTALLED_AND_LOADED"
        )
    else:
        install_status = (
            "ALREADY_INSTALLED_NOT_LOADED" if matched else "INSTALLED_NOT_LOADED"
        )
    return {
        "status": install_status,
        "label": LABEL,
        "plist": str(plist_path),
        "controller": str(controller),
        "controller_sha256": controller_sha,
        "config": str(config_path),
        "mirror_root": str(config.mirror_root),
        "repo_view": str(view),
        "interval_sec": installed.interval_sec,
    }


def status(
    config: SyncConfig,
    *,
    max_age_sec: float,
    max_heartbeat_age_sec: float = DEFAULT_STATUS_MAX_HEARTBEAT_AGE_SEC,
) -> dict[str, Any]:
    if not math.isfinite(max_age_sec) or max_age_sec <= 0:
        raise EvidenceSyncError("status max age is invalid")
    if not math.isfinite(max_heartbeat_age_sec) or max_heartbeat_age_sec <= 0:
        raise EvidenceSyncError("status heartbeat max age is invalid")
    path = config.mirror_root / "last_attempt.json"
    _, payload = _read_json_bytes(path)
    if payload.get("schema") != STATUS_SCHEMA or payload.get("status") != "PASS":
        raise EvidenceSyncError("latest evidence pull did not pass")
    text = payload.get("last_success_utc")
    if not isinstance(text, str):
        raise EvidenceSyncError("latest evidence success time is missing")
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EvidenceSyncError("latest evidence success time is invalid") from exc
    checked_at = _utc_now()
    age = (checked_at - when.astimezone(timezone.utc)).total_seconds()
    if age < -5 or age > max_age_sec:
        raise EvidenceSyncError(f"latest evidence capture is stale age_sec={age:.1f}")
    current = _snapshot_from_current(config.mirror_root)
    if current is None or current.name != payload.get("last_success_snapshot_id"):
        raise EvidenceSyncError("CURRENT does not match latest passing pull")
    snapshot = verify_snapshot(current, require_private=True)
    if snapshot.get("runtime_fresh_at_capture") is not True:
        raise EvidenceSyncError("latest runtime heartbeat was stale at capture")
    heartbeat_text = snapshot.get("latest_heartbeat_utc")
    if not isinstance(heartbeat_text, str):
        raise EvidenceSyncError("latest runtime heartbeat time is missing")
    try:
        heartbeat_at = datetime.fromisoformat(heartbeat_text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EvidenceSyncError("latest runtime heartbeat time is invalid") from exc
    heartbeat_age = _heartbeat_age_sec(heartbeat_at, checked_at)
    if heartbeat_age > max_heartbeat_age_sec:
        raise EvidenceSyncError(
            f"latest runtime heartbeat is stale age_sec={heartbeat_age:.1f}"
        )
    result = dict(payload)
    result["evidence_capture_age_sec"] = age
    result["runtime_heartbeat_age_sec"] = heartbeat_age
    result["current_snapshot"] = str(current)
    result["manifest_sha256"] = snapshot["manifest_sha256"]
    return result


def _default_config(args: argparse.Namespace) -> SyncConfig:
    return SyncConfig(
        host=args.host,
        user=args.user,
        remote_root=args.remote_root,
        mirror_root=Path(args.mirror_root).expanduser().resolve(strict=False),
        repo_root=Path(args.repo_root).expanduser().resolve(strict=True),
        key_path=Path(args.key).expanduser().resolve(strict=True),
        known_hosts_path=Path(args.known_hosts).expanduser().resolve(strict=True),
        interval_sec=args.interval_sec,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    install = sub.add_parser("install", help="install the MacBook user LaunchAgent")
    install.add_argument("--repo-root", required=True)
    install.add_argument("--mirror-root", required=True)
    install.add_argument("--host", required=True)
    install.add_argument("--user", required=True)
    install.add_argument("--remote-root", required=True)
    install.add_argument("--key", required=True)
    install.add_argument("--known-hosts", required=True)
    install.add_argument("--interval-sec", type=int, default=900)
    install.add_argument("--load", action="store_true")
    install.add_argument("--user-home", default=str(Path.home()))

    pull = sub.add_parser("pull", help="perform one pull-only evidence capture")
    pull.add_argument("--config", required=True)

    prune = sub.add_parser(
        "prune", help="apply bounded local retention without contacting the iMac"
    )
    prune.add_argument("--config", required=True)

    verify = sub.add_parser("verify", help="verify one immutable snapshot")
    verify.add_argument("--snapshot", required=True)

    show = sub.add_parser("status", help="verify current snapshot freshness")
    show.add_argument("--config", required=True)
    show.add_argument("--max-age-sec", type=float, default=DEFAULT_STATUS_MAX_AGE_SEC)
    show.add_argument(
        "--max-heartbeat-age-sec",
        type=float,
        default=DEFAULT_STATUS_MAX_HEARTBEAT_AGE_SEC,
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    os.umask(0o077)
    args = _parser().parse_args(argv)
    try:
        if args.command == "install":
            config = _default_config(args)
            result = install_launch_agent(
                config,
                source_controller=Path(__file__).resolve(),
                user_home=Path(args.user_home).expanduser().resolve(strict=True),
                load=args.load,
            )
        elif args.command == "pull":
            config = _load_config(Path(args.config).expanduser().resolve(strict=True))
            lock = _acquire_lock(config.mirror_root)
            try:
                result = pull_once(config)
            finally:
                lock.close()
        elif args.command == "prune":
            config = _load_config(Path(args.config).expanduser().resolve(strict=True))
            lock = _acquire_lock(config.mirror_root)
            try:
                result = prune_local_snapshots(config)
            finally:
                lock.close()
        elif args.command == "verify":
            result = verify_snapshot(
                Path(args.snapshot).expanduser().resolve(strict=True),
                require_private=True,
            )
        else:
            config = _load_config(Path(args.config).expanduser().resolve(strict=True))
            result = status(
                config,
                max_age_sec=args.max_age_sec,
                max_heartbeat_age_sec=args.max_heartbeat_age_sec,
            )
    except EvidenceSyncError as exc:
        print(f"EVIDENCE_SYNC_BLOCKED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
