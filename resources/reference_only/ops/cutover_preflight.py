"""Strict read-only cutover preflight, with an optional identity-bound graceful stop.

Runs ON THE iMac with the runtime venv, piped from the MacBook:
  ssh ... '/Users/<runtime-user>/Desktop/kucoin_bot_project/.venv-1/bin/python3 - --pid PID --nonce NONCE [--stop]' < scripts/ops/cutover_preflight.py
  ssh ... '/Users/<runtime-user>/Desktop/kucoin_bot_project/.venv-1/bin/python3 -' < scripts/ops/cutover_preflight.py    # after the stop

Generic version of the per-release helpers (cutover_preflight_v925 ... v951): the running
release is read from the deploy tree's `current` symlink and must equal the commit in
`P5/runtime_applied_config.json`; no commit, version or PID is hard-coded.

Checks (any failure raises before anything is signalled): live arm identity, local state
FLAT with no pending settlement, no pause/cooldown/loss-pause/daily-loss/exit-cooldown,
fresh FLAT heartbeat, strictly FLAT exchange truth, quote funds above dust with no liability.
Only with --stop, and only after every check passed, the exact verified foreground process
receives SIGINT (main.py owns graceful teardown of its managed children). It never places,
cancels or repays anything.
"""
import argparse
import asyncio
from datetime import datetime
from decimal import Decimal as D
import json
import os
from pathlib import Path
import signal
import sys
import time
from zoneinfo import ZoneInfo

DEPLOY = Path('/Users/<runtime-user>/kucoin-managed-deploy')
RUNTIME = Path('/Users/<runtime-user>/Desktop/kucoin_bot_project')
source = (DEPLOY / 'current').resolve(strict=True)
OLD = source.name
receipt0 = json.loads((RUNTIME / 'P5/runtime_applied_config.json').read_bytes())
VERSION = str(receipt0['bot_version'])
assert receipt0['release_commit'] == OLD, 'runtime receipt does not belong to the current release'
os.environ.update(KUCOIN_RUNTIME_ROOT=str(RUNTIME), BOT_VERSION=VERSION, PYTHONDONTWRITEBYTECODE='1')
sys.path.insert(0, str(source))
from scripts import release_manager as rm  # noqa: E402
os.environ.update(rm.MANAGED_TRADING_ENV_VALUES)
from config import CFG, KC_API_KEY, KC_API_SECRET, KC_API_PASSPHRASE  # noqa: E402
import client_patch  # noqa: E402,F401
from client import KuCoinClient  # noqa: E402
from release_startup_guard import collect_read_only_exchange_truth, _strict_account_truth  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument('--pid', type=int)
parser.add_argument('--nonce')
parser.add_argument('--stop', action='store_true')
args = parser.parse_args()
assert bool(args.pid) == bool(args.nonce), 'PID and nonce required together'
assert not args.stop or args.pid, 'stop requires verified running identity'


def local_proof():
    now = time.time()
    receipt = json.loads((RUNTIME / 'P5/runtime_applied_config.json').read_bytes())
    assert (receipt['release_commit'], receipt['bot_version']) == (OLD, VERSION)
    state_path = RUNTIME / 'PRL' / VERSION / 'state.json'
    state = json.loads(state_path.read_bytes())
    issues = rm.flat_state_issues(state, now_epoch=now)
    assert not issues, 'local state blockers: ' + repr(issues)
    assert not state.get('pending_exit_accounting'), 'pending settlement is version-bound: let it settle first'
    assert state.get('pause_reason') == '', 'pause reason'
    assert D(str(state['cooldown_until'])) <= D(str(now)), 'cooldown active'
    losses = int(state['prot_consecutive_losses'])
    age = (D(str(now)) - D(str(state['prot_last_exit_ts']))) / 60
    assert losses < int(CFG.max_consecutive_losses) or age >= D(str(CFG.consecutive_loss_pause_minutes)), 'loss pause active'
    today = datetime.now(ZoneInfo('America/Vancouver')).date().isoformat()
    pnl = D(str(state['prot_daily_pnl_bps']))
    assert state['prot_daily_pnl_reset_date'] != today or pnl > D(str(CFG.max_daily_loss_bps)), 'daily loss protection active'
    assert age >= max(D(str(CFG.emergency_cooldown_same_dir_minutes)), D(str(CFG.giveback_cooldown_minutes)),
                      D(str(CFG.profit_exit_cooldown_minutes))), 'exit cooldown active'
    result = {'state_age_s': now - state_path.stat().st_mtime, 'historical_losses': losses,
              'historical_daily_pnl_bps': str(pnl), 'active_protection_blockers': []}
    if args.pid:
        assert (receipt['pid'], receipt['release_process_nonce']) == (args.pid, args.nonce), 'process identity changed'
        os.kill(args.pid, 0)
        assert -5 <= result['state_age_s'] <= 90, 'stale state'
        hb, detail, _ = rm._latest_heartbeat(RUNTIME, VERSION)
        assert -5 <= now - hb <= 60 and rm._heartbeat_proves_local_flat(detail), 'not fresh FLAT'
        result['heartbeat_age_s'] = now - hb
    else:
        assert not rm.matching_live_processes(rm._system_process_rows(), ignore_pids=(os.getpid(), os.getppid())), 'runtime still running'
    return result


async def main():
    if args.pid:
        rm.verify_live_armed(DEPLOY, OLD, max_age_sec=180)
    local_proof()
    client = KuCoinClient(KC_API_KEY, KC_API_SECRET, KC_API_PASSPHRASE)
    try:
        truth = await collect_read_only_exchange_truth(client, CFG)
        print(json.dumps({'check': 'read_only_exchange_preflight', 'truth': truth}, sort_keys=True, default=str), flush=True)
        assert truth['query_ok'] is True and truth['flat'] is True and not truth['blockers'], 'exchange not strictly FLAT'
        quote, base = await _strict_account_truth(client, CFG, mode='margin', symbol=CFG.symbol, base='ETH', quote='USDT')
        assert quote[0] > D(str(CFG.dust_notional_usd)) and quote[2] == 0, 'funds/liability'
    finally:
        client.session.close()
    local = local_proof()
    assert (DEPLOY / 'current').resolve(strict=True) == source, 'source changed'
    print(json.dumps({'status': 'PREFLIGHT_PASS', 'checked_ts': time.time(), 'old_commit': OLD, 'version': VERSION,
                      'pid': args.pid, 'nonce': args.nonce, 'local': local,
                      'quote_free': str(quote[0]), 'base_free': str(base[0]),
                      'running_identity_verified': bool(args.pid)}, sort_keys=True), flush=True)
    if args.stop:
        os.kill(args.pid, signal.SIGINT)
        print(json.dumps({'status': 'SIGINT_SENT', 'pid': args.pid}), flush=True)


asyncio.run(main())
