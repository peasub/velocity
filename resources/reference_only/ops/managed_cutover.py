#!/usr/bin/env python3
"""Managed cutover to a STAGED release, run from the MacBook.

Authority: the operator's standing post-fix deployment authority (CLAUDE.md, 2026-09-01; "approve
always approved", 2026-09-27) covers this whole chain after the fixed release gate has passed and
the release is staged. It never covers a failed gate, a widened --max-age-sec, or any manual
order, cancellation, repayment, transfer or state edit.

Chain (each step must pass before the next; a block before the stop changes nothing):
  1. read the running identity from the iMac (pid, release_process_nonce, release_commit, version)
  2. optional: wait for a quiet FLAT window (scripts/ops/quiet_window.py)
  3. strict preflight with --stop: identity-bound SIGINT of the exact verified bot process
  4. wait for the bot and its managed children to exit
  5. stopped preflight (no process running, exchange strictly FLAT)
  6. release_manager activate --expected-current OLD
  7. start in an iMac-LOCAL Terminal (osascript): the 24/7 process must never be owned by SSH
  8. wait for the new version's first heartbeat, then verify-live + arm-live inside 180 s
  9. wait for RELEASE_ENTRY_AUTHORITY_VERIFIED, then verify-armed

Usage:
  python3 scripts/ops/managed_cutover.py NEW_COMMIT --dry-run        # read-only: identity + preflight, no stop
  python3 scripts/ops/managed_cutover.py NEW_COMMIT --wait-quiet     # normal: wait for a quiet flat window
  python3 scripts/ops/managed_cutover.py NEW_COMMIT                  # on a direct operator order: no quiet wait
  python3 scripts/ops/managed_cutover.py NEW_COMMIT --old-stopped    # the old bot is already stopped (reboot, crash,
                                                                     # or an unarmed process stopped by hand)
Logs go to ~/kucoin-audit-deliverables/ops-logs/cutover-<new8>-<time>/ (override with --log-dir).
Exit codes: 0 done and armed · 2 blocked before any stop (nothing changed) · 3 stopped but the
stopped preflight failed (the old release is stopped: resolve the blocker, then start it again
with its start_live_desk.sh) · 4 activation failed · 5 start/arm/verification timeout.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNTIME = "/Users/<runtime-user>/Desktop/kucoin_bot_project"
DEPLOY = "/Users/<runtime-user>/kucoin-managed-deploy"
VENV_PY = f"{RUNTIME}/.venv-1/bin/python3"
RUNNING_COUNT_CMD = ("ps -axo pid=,command= | grep -E 'kucoin-managed-deploy/releases/.*/main.py|"
                     "release_manager.py run-live|streamlit|support_agent' | grep -v grep | wc -l")
CHAIN = ("identity", "quiet", "preflight_stop", "wait_exit", "stopped_preflight", "activate",
         "start_local_terminal", "verify_live_arm_live", "entry_authority", "verify_armed")

IDENTITY_PY = f"""
import json, os
r = json.load(open("{RUNTIME}/P5/runtime_applied_config.json"))
print(json.dumps({{"pid": r.get("pid"), "nonce": r.get("release_process_nonce"),
                  "release_commit": r.get("release_commit"), "bot_version": r.get("bot_version"),
                  "current": os.path.basename(os.path.realpath("{DEPLOY}/current"))}}))
"""


def ssh_base(key: str, host: str) -> list:
    return ["ssh", "-o", "ConnectTimeout=8", "-i", key, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", host]


def parse_identity(text: str) -> dict:
    ident = json.loads(text.strip().splitlines()[-1])
    for k in ("pid", "nonce", "release_commit", "bot_version", "current"):
        if not ident.get(k):
            raise SystemExit(f"running identity incomplete: {k} missing")
    if ident["release_commit"] != ident["current"]:
        raise SystemExit("runtime receipt does not belong to the current release")
    return ident


def preflight_command(ident: dict, *, stop: bool) -> str:
    """Remote command for scripts/ops/cutover_preflight.py (piped on stdin)."""
    cmd = f"{VENV_PY} - --pid {int(ident['pid'])} --nonce {ident['nonce']}"
    return cmd + (" --stop" if stop else "")


def start_applescript(new: str) -> str:
    return ('tell application "Terminal"\n activate\n set launchTab to do script '
            f'"/bin/bash {DEPLOY}/releases/{new}/scripts/start_live_desk.sh"\n return tty of launchTab\nend tell\n')


class Runner:
    def __init__(self, ns):
        self.ns = ns
        self.ssh = ssh_base(ns.key, ns.host)
        self.log = Path(ns.log_dir or Path.home() / "kucoin-audit-deliverables" / "ops-logs"
                        / f"cutover-{ns.new[:8]}-{datetime.now().strftime('%Y%m%dT%H%M%S')}")
        self.log.mkdir(parents=True, exist_ok=True)

    def remote(self, name: str, command: str, stdin: str | None = None, timeout: float = 300.0) -> tuple:
        p = subprocess.run(self.ssh + [command], input=stdin, capture_output=True, text=True, timeout=timeout)
        (self.log / f"{name}.log").write_text(p.stdout + ("\n--- stderr ---\n" + p.stderr if p.stderr else ""))
        self.last_error = next((l for l in reversed(p.stderr.splitlines()) if l.strip()), "")
        return p.returncode, p.stdout

    def reason(self, out: str) -> str:
        """The refusal reason: the preflight's AssertionError line, else the last output line."""
        return (self.last_error or (out.strip().splitlines()[-1] if out.strip() else "see log"))[:300]

    def say(self, msg: str) -> None:
        line = f"{datetime.now().strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        with open(self.log / "steps.log", "a") as f:
            f.write(line + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("new", help="40-hex commit of the STAGED release")
    ap.add_argument("--dry-run", action="store_true", help="identity + strict preflight without --stop; changes nothing")
    ap.add_argument("--wait-quiet", action="store_true", help="wait for a quiet FLAT window first")
    ap.add_argument("--old-stopped", action="store_true",
                    help="the old bot is not running: skip the identity-bound stop and start from the stopped preflight")
    ap.add_argument("--max-wait-min", type=float, default=240.0)
    ap.add_argument("--key", default=str(Path.home() / ".ssh/<ssh-key-name>"))
    ap.add_argument("--host", default="<runtime-user>@<runtime-host>")
    ap.add_argument("--log-dir", default=None)
    ns = ap.parse_args(argv)
    if len(ns.new) != 40 or any(c not in "0123456789abcdef" for c in ns.new):
        raise SystemExit("NEW_COMMIT must be the full 40-hex commit")
    r = Runner(ns)
    preflight_src = (HERE / "cutover_preflight.py").read_text()

    rc, out = r.remote("identity", "/usr/bin/python3 -", IDENTITY_PY)
    ident = parse_identity(out)
    old = ident["release_commit"]
    r.say(f"running {ident['bot_version']} {old[:8]} pid={ident['pid']}; target {ns.new[:8]}")
    rc, out = r.remote("new_version", f"grep -m1 'BOT_VERSION = os.getenv' {DEPLOY}/releases/{ns.new}/logger.py")
    if rc != 0 or "kucoin_bot_V" not in out:
        r.say("BLOCKED: the target release is not staged on the iMac")
        return 2
    new_version = out.split('"')[-2]
    r.say(f"staged target version {new_version}")

    if ns.dry_run:
        rc, out = r.remote("preflight_dry", preflight_command(ident, stop=False), preflight_src)
        ok = rc == 0 and "PREFLIGHT_PASS" in out
        r.say("DRY_RUN " + ("PREFLIGHT_PASS (nothing was stopped)" if ok else f"BLOCKED: {r.reason(out)}"))
        return 0 if ok else 2

    if ns.wait_quiet:
        deadline = time.time() + ns.max_wait_min * 60
        while True:
            rc, out = r.remote("quiet", "python3 -", (HERE / "quiet_window.py").read_text(), timeout=60)
            if rc == 0:
                r.say("QUIET window found")
                break
            if time.time() > deadline:
                r.say(f"BLOCKED: no quiet window in {ns.max_wait_min:.0f} min ({out.strip()})")
                return 2
            time.sleep(60)

    if ns.old_stopped:
        rc, out = r.remote("running_check", RUNNING_COUNT_CMD, timeout=30)
        if out.strip() != "0":
            r.say("BLOCKED: --old-stopped was given but a bot process is still running (nothing changed)")
            return 2
        r.say("old bot already stopped; continuing from the stopped preflight")
    else:
        rc, out = r.remote("preflight_stop", preflight_command(ident, stop=True), preflight_src)
        if "SIGINT_SENT" not in out:
            r.say(f"BLOCKED before any stop (nothing changed): {r.reason(out)}")
            return 2
        r.say("preflight PASS; SIGINT sent to the verified bot process")

    for i in range(0 if ns.old_stopped else 24):
        rc, out = r.remote("wait_exit", RUNNING_COUNT_CMD, timeout=30)
        if out.strip() == "0":
            r.say(f"old process exited after ~{(i + 1) * 5}s")
            break
        time.sleep(5)
    else:
        if not ns.old_stopped:
            r.say("old process did not exit within 120 s; the stopped preflight will refuse")

    rc, out = r.remote("stopped_preflight", f"{VENV_PY} -", preflight_src)
    if "PREFLIGHT_PASS" not in out:
        r.say(f"STOPPED_PREFLIGHT_BLOCKED ({r.reason(out)}): the old release is stopped. Resolve the blocker, then start the old "
              f"release again ({DEPLOY}/releases/{old}/scripts/start_live_desk.sh in an iMac-local Terminal).")
        return 3
    rc, out = r.remote("activate", f"/usr/bin/python3 -I -S {DEPLOY}/releases/{ns.new}/scripts/release_manager.py activate "
                                   f"--deploy-root {DEPLOY} --commit {ns.new} --confirm {ns.new} --expected-current {old} --max-age-sec 180")
    if rc != 0:
        r.say("ACTIVATE_FAILED (see activate.log)")
        return 4
    r.say(f"activated {new_version}")
    rc, out = r.remote("start", "/usr/bin/osascript -", start_applescript(ns.new))
    r.say(f"started in iMac-local Terminal {out.strip()}")

    hb_check = (f"python3 -c \"import json,time,glob,sys,datetime\n"
                f"r=json.load(open('{RUNTIME}/P5/runtime_applied_config.json'))\n"
                f"ok=r.get('bot_version')=='{new_version}' and time.time()-float(r.get('ts') or 0)<=150\n"
                f"fs=sorted(glob.glob('{RUNTIME}/PRL/{new_version}/{new_version}_2026-*.csv'))\n"
                f"hb=[l for l in open(fs[-1]) if ',HB,' in l] if ok and fs else []\n"
                f"sys.exit(0 if hb and datetime.datetime.fromisoformat(hb[-1].split(',')[0]).timestamp()>float(r['ts']) else 1)\"")
    for _ in range(40):
        rc, _out = r.remote("first_heartbeat", hb_check, timeout=30)
        if rc == 0:
            break
        time.sleep(3)
    else:
        r.say("HB_TIMEOUT: no heartbeat from the new release")
        return 5
    rm = f"{DEPLOY}/releases/{ns.new}/scripts/release_manager.py"
    rc, out = r.remote("verify_live_arm_live",
                       f"/usr/bin/python3 -I -S {rm} verify-live --deploy-root {DEPLOY} --commit {ns.new} --max-age-sec 180 && "
                       f"/usr/bin/python3 -I -S {rm} arm-live --deploy-root {DEPLOY} --commit {ns.new} --confirm {ns.new} --max-age-sec 180")
    r.say(f"verify-live + arm-live rc={rc}")
    if rc != 0:
        return 5
    auth = (f"grep -h 'RELEASE_ENTRY_AUTHORITY_VERIFIED\\|RELEASE_ARM_BLOCKED' {RUNTIME}/PRL/{new_version}/{new_version}_2026-*.csv "
            f"| tail -1 | grep -q RELEASE_ENTRY_AUTHORITY_VERIFIED")
    for _ in range(40):
        rc, _out = r.remote("entry_authority", auth, timeout=30)
        if rc == 0:
            break
        time.sleep(3)
    else:
        r.say("ARM_TIMEOUT: no RELEASE_ENTRY_AUTHORITY_VERIFIED")
        return 5
    rc, out = r.remote("verify_armed", f"/usr/bin/python3 -I -S {rm} verify-armed --deploy-root {DEPLOY} --commit {ns.new} --max-age-sec 180")
    armed = rc == 0 and "ARMED_FOR_NEW_ENTRIES" in out
    r.say("ARMED_FOR_NEW_ENTRIES" if armed else "verify-armed did not confirm (see verify_armed.log)")
    print(json.dumps({"status": "DONE" if armed else "UNCONFIRMED", "old": old, "new": ns.new,
                      "version": new_version, "log_dir": str(r.log)}), flush=True)
    return 0 if armed else 5


if __name__ == "__main__":
    sys.exit(main())
