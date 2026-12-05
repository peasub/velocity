"""The iMac's paper Gateway auto-login files (ops/imac/; docs/runbooks/IMAC_PAPER_GATEWAY.md).

Checks the launchd template, the IBC settings and the launcher, using a fake Keychain tool
and a fake IBC. Nothing here opens a network connection or starts a Gateway.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops" / "imac"
PLIST = OPS / "com.velocity.paper-gateway.plist"
CONFIG = OPS / "ibc_paper_config.ini"
LAUNCHER = OPS / "start_paper_gateway.sh"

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


def test_plist_is_valid_paper_only_and_outside_documents():
    data = plistlib.loads(PLIST.read_bytes())
    assert data["Label"] == "com.velocity.paper-gateway"
    assert not data["Label"].startswith("com.velocitybot")  # V1's jobs carry that prefix
    assert data["KeepAlive"] is False  # a failed login is never retried in a loop
    assert data["RunAtLoad"] is True
    assert data["EnvironmentVariables"] == {"VELOCITY_MODE": "PAPER"}
    args = data["ProgramArguments"]
    assert args == ["/bin/bash", "__HOME__/velocity-ibc/start_paper_gateway.sh"]
    paths = args + [data["StandardOutPath"], data["StandardErrorPath"]]
    for p in paths[1:]:
        assert p.startswith("__HOME__/velocity-ibc/"), p
        assert "Documents" not in p
    hours = {(d["Weekday"], d["Hour"], d["Minute"]) for d in data["StartCalendarInterval"]}
    assert hours == {(w, 5, 0) for w in range(1, 6)}
    assert "LIVE" not in PLIST.read_text()  # no LIVE job is installed in S18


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
    assert "TrustedTwsApiClientIPs" not in s  # the Gateway's own trusted list is not changed
    assert "BypassOrderPrecautions" not in s


def _install(tmp_path: Path, config_text: str | None = None) -> dict[str, str]:
    """A fake ~/velocity-ibc with a fake IBC and a fake Keychain tool."""
    home = tmp_path / "home"
    base = home / "velocity-ibc"
    scripts = base / "ibc" / "scripts"
    scripts.mkdir(parents=True)
    (base / "config.ini").write_text(CONFIG.read_text() if config_text is None else config_text)
    shutil.copy(LAUNCHER, base / "start_paper_gateway.sh")
    record = tmp_path / "ibc_args.txt"
    ibcstart = scripts / "ibcstart.sh"
    ibcstart.write_text(f'#!/bin/bash\nprintf "%s\\n" "$@" > "{record}"\necho "fake IBC started"\n')
    security = tmp_path / "security"
    security.write_text(
        "#!/bin/bash\n"
        '# fake: find-generic-password -s NAME -a velocity -w\n'
        'name="$3"\n'
        'case "$name" in\n'
        '  velocity-ibkr-paper-user) [[ -n "${FAKE_USER:-}" ]] && { echo "$FAKE_USER"; exit 0; } ;;\n'
        '  velocity-ibkr-paper-pass) [[ -n "${FAKE_PASS:-}" ]] && { echo "$FAKE_PASS"; exit 0; } ;;\n'
        "esac\n"
        'echo "security: item could not be found" >&2\n'
        "exit 44\n"
    )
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
    return {"base": str(base), "record": str(record), **{f"env_{k}": v for k, v in env.items()}}


def _run(inst: dict[str, str], **overrides: str | None) -> subprocess.CompletedProcess:
    env = {k[4:]: v for k, v in inst.items() if k.startswith("env_")}
    for k, v in overrides.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return subprocess.run(
        ["/bin/bash", str(Path(inst["base"]) / "start_paper_gateway.sh")],
        env=env, capture_output=True, text=True, timeout=30,
    )


def _no_secret(res: subprocess.CompletedProcess) -> None:
    for secret in (FAKE_USER, FAKE_PASS):
        assert secret not in res.stdout and secret not in res.stderr


def test_launcher_starts_ibc_in_paper_mode_without_printing_credentials(tmp_path):
    inst = _install(tmp_path)
    res = _run(inst)
    assert res.returncode == 0, res.stderr
    _no_secret(res)
    assert "fake IBC started" in res.stdout
    args = Path(inst["record"]).read_text().splitlines()
    assert args[:2] == ["10.50", "--gateway"]
    assert "--mode=paper" in args
    assert "--on2fatimeout=exit" in args
    assert f"--ibc-ini={inst['base']}/config.ini" in args
    assert f"--user={FAKE_USER}" in args and f"--pw={FAKE_PASS}" in args
    assert not any(a.startswith("--mode=live") for a in args)


@pytest.mark.parametrize("missing", ["FAKE_USER", "FAKE_PASS"])
def test_launcher_fails_closed_without_a_keychain_item(tmp_path, missing):
    inst = _install(tmp_path)
    res = _run(inst, **{missing: None})
    assert res.returncode == 3
    assert "REFUSED" in res.stderr
    assert not Path(inst["record"]).exists()  # IBC never started
    _no_secret(res)


@pytest.mark.parametrize(
    "change",
    [
        ("TradingMode=paper", "TradingMode=live"),
        ("ReadOnlyApi=yes", "ReadOnlyApi=no"),
        ("IbPassword=", "IbPassword=hunter2"),
        ("IbLoginId=", "IbLoginId=someone"),
    ],
)
def test_launcher_refuses_unsafe_settings(tmp_path, change):
    old, new = change
    text = CONFIG.read_text()
    assert old in text
    inst = _install(tmp_path, text.replace(old + "\n", new + "\n", 1))
    res = _run(inst)
    assert res.returncode == 2, res.stdout + res.stderr
    assert "REFUSED" in res.stderr
    assert not Path(inst["record"]).exists()


def test_launcher_never_traces_or_echoes_the_credential_variables():
    text = LAUNCHER.read_text()
    assert "set -x" not in text.replace("set +x", "")
    for line in text.splitlines():
        if line.lstrip().startswith(("echo", "printf")):
            assert "ib_user" not in line and "ib_pass" not in line, line
