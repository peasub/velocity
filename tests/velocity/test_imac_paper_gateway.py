"""The iMac's paper Gateway auto-login files (ops/imac/; docs/runbooks/IMAC_PAPER_GATEWAY.md).

Checks the launchd template, the IBC settings, the launcher and the installer, using a fake
Keychain tool and a fake IBC. Nothing here opens a network connection or starts a Gateway.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import re
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops" / "imac"
PLIST = OPS / "com.velocity.paper-gateway.plist"
CONFIG = OPS / "ibc_paper_config.ini"
LAUNCHER = OPS / "start_paper_gateway.sh"
INSTALLER = OPS / "install_paper_gateway.sh"
RUNBOOK = ROOT / "docs" / "runbooks" / "IMAC_PAPER_GATEWAY.md"

FAKE_USER = "fakeuser-7Q2"
FAKE_PASS = "fake-pass-Zx91!"


def _settings(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        assert key not in out, f"{key} set twice"
        out[key] = value
    return out


# --- the launchd job ---------------------------------------------------------------------

def test_plist_is_valid_paper_only_and_outside_documents():
    data = plistlib.loads(PLIST.read_bytes())
    assert set(data) == {
        "Label", "ProgramArguments", "EnvironmentVariables", "RunAtLoad", "KeepAlive",
        "ProcessType", "StartCalendarInterval", "StandardOutPath", "StandardErrorPath",
    }  # no StartInterval, WatchPaths or other restart trigger
    assert data["Label"] == "com.velocity.paper-gateway"
    assert data["KeepAlive"] is False
    assert data["RunAtLoad"] is True
    assert data["EnvironmentVariables"] == {"VELOCITY_MODE": "PAPER"}
    args = data["ProgramArguments"]
    assert args == ["/bin/bash", "__HOME__/velocity-ibc/start_paper_gateway.sh"]
    for p in args[1:] + [data["StandardOutPath"], data["StandardErrorPath"]]:
        assert p.startswith("__HOME__/velocity-ibc/"), p
        assert "Documents" not in p
    hours = {(d["Weekday"], d["Hour"], d["Minute"]) for d in data["StartCalendarInterval"]}
    assert hours == {(w, 5, 0) for w in range(1, 6)} | {(0, 12, 0)}  # weekdays 05:00, Sunday noon
    assert "LIVE" not in PLIST.read_text()  # no LIVE job is installed in S18


# --- the IBC settings --------------------------------------------------------------------

def test_ibc_settings_are_paper_read_only_and_hold_no_credential():
    s = _settings(CONFIG.read_text())
    assert s["TradingMode"] == "paper"
    assert s["ReadOnlyApi"] == "yes"
    assert s["IbLoginId"] == "" and s["IbPassword"] == ""
    assert s["OverrideTwsApiPort"] == "4002"
    assert s["AcceptIncomingConnectionAction"] == "reject"
    assert s["AllowBlindTrading"] == "no"
    assert s["CommandServerPort"] == "0"
    assert s["FIX"] == "no"
    assert s["LogStructureWhen"] == "never"  # window logging would include the login fields
    assert s["ReloginAfterSecondFactorAuthenticationTimeout"] == "no"  # no login retries
    assert "TrustedTwsApiClientIPs" not in s  # the Gateway's own trusted list is not changed
    assert "BypassOrderPrecautions" not in s


def test_launcher_pins_the_reviewed_settings_file():
    pinned = re.search(r'^CONFIG_SHA256="([0-9a-f]{64})"$', LAUNCHER.read_text(), re.M)
    assert pinned, "launcher must pin the settings file's SHA-256"
    assert pinned.group(1) == hashlib.sha256(CONFIG.read_bytes()).hexdigest()


# --- the launcher, with a fake Keychain and a fake IBC -----------------------------------

FAKE_SECURITY = """#!/bin/bash
# fake: find-generic-password -s NAME -a velocity -w
name="$3"
case "$name" in
  velocity-ibkr-paper-user) var=FAKE_USER ;;
  velocity-ibkr-paper-pass) var=FAKE_PASS ;;
  *) exit 44 ;;
esac
if [[ "${!var+set}" != set ]]; then echo "security: item could not be found" >&2; exit 44; fi
printf '%s\\n' "${!var}"
"""


def _install(tmp_path: Path, config_text: str | None = None, ibc_body: str | None = None) -> dict:
    """A fake ~/velocity-ibc with a fake IBC and a fake Keychain tool."""
    home = tmp_path / "home"
    base = home / "velocity-ibc"
    scripts = base / "ibc" / "scripts"
    scripts.mkdir(parents=True)
    (base / "config.ini").write_bytes(
        CONFIG.read_bytes() if config_text is None else config_text.encode()
    )
    shutil.copy(LAUNCHER, base / "start_paper_gateway.sh")
    record = tmp_path / "ibc_args.txt"
    pidfile = tmp_path / "ibc_pid.txt"
    body = ibc_body if ibc_body is not None else 'echo "fake IBC started"\n'
    ibcstart = scripts / "ibcstart.sh"
    ibcstart.write_text(
        f'#!/bin/bash\necho $$ > "{pidfile}"\nprintf "%s\\n" "$@" > "{record}"\n{body}'
    )
    security = tmp_path / "security"
    security.write_text(FAKE_SECURITY)
    for f in (ibcstart, security):
        f.chmod(f.stat().st_mode | stat.S_IXUSR)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "VELOCITY_IBC_BASE": str(base),
        "VELOCITY_SECURITY_TOOL": str(security),
        "FAKE_USER": FAKE_USER,
        "FAKE_PASS": FAKE_PASS,
    }
    return {"base": base, "record": record, "pidfile": pidfile, "env": env}


def _run(inst: dict, timeout: int = 30, **overrides: str | None) -> subprocess.CompletedProcess:
    env = dict(inst["env"])
    for k, v in overrides.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return subprocess.run(
        ["/bin/bash", str(inst["base"] / "start_paper_gateway.sh")],
        env=env, capture_output=True, text=True, timeout=timeout,
    )


def _no_secret(res: subprocess.CompletedProcess) -> None:
    for secret in (FAKE_USER, FAKE_PASS):
        assert secret not in res.stdout and secret not in res.stderr


def test_launcher_starts_ibc_in_paper_mode_without_printing_credentials(tmp_path):
    inst = _install(tmp_path)
    res = _run(inst)
    assert res.returncode == 0, res.stderr
    _no_secret(res)
    assert "fake IBC started" in res.stdout  # IBC's output reaches the job's log
    args = inst["record"].read_text().splitlines()
    assert args[:2] == ["10.50", "--gateway"]
    assert "--mode=paper" in args
    assert "--on2fatimeout=exit" in args
    assert f"--ibc-ini={inst['base']}/config.ini" in args
    assert f"--user={FAKE_USER}" in args and f"--pw={FAKE_PASS}" in args
    assert not any(a.startswith("--mode=live") for a in args)
    assert not list(inst["base"].glob(".ibc-output.*"))  # the pipe is removed


@pytest.mark.parametrize("missing", ["FAKE_USER", "FAKE_PASS"])
def test_launcher_fails_closed_without_a_keychain_item(tmp_path, missing):
    inst = _install(tmp_path)
    res = _run(inst, **{missing: None})
    assert res.returncode == 3
    assert "REFUSED" in res.stderr
    assert not inst["record"].exists()  # IBC never started
    _no_secret(res)


@pytest.mark.parametrize("empty", ["FAKE_USER", "FAKE_PASS"])
def test_launcher_fails_closed_on_an_empty_keychain_item(tmp_path, empty):
    inst = _install(tmp_path)
    res = _run(inst, **{empty: ""})
    assert res.returncode == 3
    assert "empty" in res.stderr
    assert not inst["record"].exists()


def test_launcher_refuses_a_username_equal_to_the_password(tmp_path):
    # This week's mistake: the password typed into both Keychain items.
    inst = _install(tmp_path)
    res = _run(inst, FAKE_USER=FAKE_PASS)
    assert res.returncode == 3
    assert "same value" in res.stderr
    assert not inst["record"].exists()
    _no_secret(res)


@pytest.mark.parametrize(
    "change",
    [
        ("TradingMode=paper\n", "TradingMode=live\n"),
        ("ReadOnlyApi=yes\n", "ReadOnlyApi=no\n"),
        ("IbPassword=\n", "IbPassword=hunter2\n"),
        ("IbLoginId=\n", "IbLoginId=someone\n"),
        # java.util.Properties: a later duplicate wins, and ':' or blanks separate key and value
        ("SuppressInfoMessages=yes\n", "SuppressInfoMessages=yes\nReadOnlyApi=no\n"),
        ("SuppressInfoMessages=yes\n", "SuppressInfoMessages=yes\nReadOnlyApi:no\n"),
        ("SuppressInfoMessages=yes\n", "SuppressInfoMessages=yes\n  ReadOnlyApi no\n"),
        ("SuppressInfoMessages=yes\n", "SuppressInfoMessages=yes\nIbPassword : x\n"),
        ("LogStructureWhen=never\n", "LogStructureWhen=open\n"),
        ("ReloginAfterSecondFactorAuthenticationTimeout=no\n",
         "ReloginAfterSecondFactorAuthenticationTimeout=yes\n"),
    ],
)
def test_launcher_refuses_any_change_to_the_reviewed_settings(tmp_path, change):
    old, new = change
    text = CONFIG.read_text()
    assert old in text
    inst = _install(tmp_path, text.replace(old, new, 1))
    res = _run(inst)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "REFUSED" in res.stderr
    assert not inst["record"].exists()


def test_launcher_refuses_when_ibc_is_missing(tmp_path):
    inst = _install(tmp_path)
    (inst["base"] / "ibc" / "scripts" / "ibcstart.sh").unlink()
    res = _run(inst)
    assert res.returncode == 2
    assert "not installed" in res.stderr


def test_launcher_does_nothing_while_ibc_already_runs(tmp_path):
    inst = _install(tmp_path)
    ini = inst["base"] / "config.ini"
    # A process whose command line looks like IBC's Java with this config file.
    fake_java = subprocess.Popen(["/bin/bash", "-c", f'exec -a "java -cp x {ini}" sleep 30'])
    try:
        time.sleep(0.3)
        res = _run(inst)
    finally:
        fake_java.kill()
        fake_java.wait()
    assert res.returncode == 0
    assert "already running" in res.stdout
    assert not inst["record"].exists()


@pytest.mark.parametrize(
    "failure_line",
    [
        "2026-12-05 03:00:00:000 IBC: Login failed",
        "2026-12-05 03:00:00:000 IBC: Too many failed login attempts. Please wait 53 seconds"
        " before attempting to re-login again.",
    ],
)
def test_launcher_stops_ibc_after_the_first_failed_login(tmp_path, failure_line):
    # IBC 3.24.2 cold-restarts and logs in again after "Login failed"; the fake keeps running
    # the way ibcstart.sh's loop would, and the launcher must end it.
    body = f'echo "{failure_line}"\nwhile true; do sleep 1; echo "IBC will restart shortly"; done\n'
    inst = _install(tmp_path, ibc_body=body)
    res = _run(inst, timeout=20)
    assert res.returncode == 4, res.stdout + res.stderr
    assert "will not retry" in res.stderr
    _no_secret(res)
    mark = inst["base"] / "LOGIN_FAILED"
    assert mark.exists()
    assert FAKE_USER not in mark.read_text() and FAKE_PASS not in mark.read_text()
    pid = int(inst["pidfile"].read_text())
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)  # the fake ibcstart.sh is gone
    # Nothing starts again until the operator removes the marker.
    inst["record"].unlink()
    again = _run(inst)
    assert again.returncode == 5
    assert not inst["record"].exists()


def test_launcher_kills_ibcstart_and_its_java_at_the_first_failed_login(tmp_path):
    # Juno S18-P10 round 2, R2-1: the real ibcstart.sh traps TERM, forwards it to Java and,
    # seeing COLDRESTART, starts Java again. So the launcher must KILL ibcstart.sh and close
    # Java itself. This fake ignores TERM and SIGPIPE and has a Java-like child.
    base = tmp_path / "home" / "velocity-ibc"
    ini = base / "config.ini"
    body = (
        f'( exec -a "java -cp x {ini} paper" sleep 30 ) &\n'
        "trap '' PIPE\n"
        "trap ':' TERM\n"
        'echo "2026-12-05 03:00:00:000 IBC: Login failed"\n'
        'while true; do sleep 1; echo "IBC will restart shortly"; done\n'
    )
    inst = _install(tmp_path, ibc_body=body)
    try:
        res = _run(inst, timeout=20)
        assert res.returncode == 4, res.stdout + res.stderr
        time.sleep(0.5)
        pid = int(inst["pidfile"].read_text())
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)  # ibcstart.sh is gone, though it ignores TERM
        left = subprocess.run(["pgrep", "-f", f"java -cp x {ini}"], capture_output=True, text=True)
        assert left.stdout.strip() == "", "the Java-like child survived"
    finally:
        subprocess.run(["pkill", "-KILL", "-f", f"java -cp x {ini}"], capture_output=True)


def test_launcher_never_traces_or_echoes_the_credential_variables():
    text = LAUNCHER.read_text()
    assert "set -x" not in text.replace("set +x", "")
    for line in text.splitlines():
        if line.lstrip().startswith(("echo", "printf")):
            assert "ib_user" not in line and "ib_pass" not in line, line


# --- the installer (static) --------------------------------------------------------------

def test_installer_touches_only_velocity_and_reads_no_secret():
    text = INSTALLER.read_text()
    code = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
    assert "com.velocitybot" not in code and "8501" not in code  # V1's label and port
    assert "IdentitiesOnly=yes" in text and ".ssh/velocity_imac" in text
    assert "kucoin" not in text.lower()
    boots = [x.strip() for x in code.splitlines() if "launchctl bootout" in x]
    assert boots == [
        'launchctl bootout "gui/$(id -u)/com.velocity.paper-gateway" 2>/dev/null || true'
    ]
    assert not re.search(r"find-generic-password[^\n]*-w", text)  # never reads a value
    # Juno S18-P10 round 2, R2-2: each guard is pinned as written, with its exit.
    for guard in (
        'if nc -z -G 2 127.0.0.1 4001 2>/dev/null; then\n'
        '  echo "STOP: something listens on the live port 4001. Close the live Gateway by hand'
        ' first; this installer never closes it."\n'
        '  exit 6\n',
        'if [ -e ~/velocity-ibc/LOGIN_FAILED ]; then\n'
        '  echo "STOP: an earlier paper login failed',
        "  exit 5\nfi\n",
        '  if [ -e ~/velocity-ibc/LOGIN_FAILED ]; then\n'
        '    echo "FAIL: IBKR refused the paper login',
        "    exit 4\n  fi\n",
        "seen=$(wc -l < \"$LOG\" 2>/dev/null || echo 0)",
        '  if nc -z -G 2 127.0.0.1 4002 2>/dev/null \\\n'
        '     && tail -n +"$((seen + 1))" "$LOG" | grep -aE "Read-Only API checkbox is'
        ' (already|now) set to: true" >/dev/null; then\n',
    ):
        assert guard in text, guard
    # grep -q under pipefail makes tail die of SIGPIPE on a long log: never PASS (R2-2 a)
    assert "grep -aEq" not in code and "grep -q -" not in code
    sha = re.search(r'^ZIP_SHA="([0-9a-f]{64})"$', text, re.M).group(1)
    assert sha[:8] in RUNBOOK.read_text() and sha[-6:] in RUNBOOK.read_text()
