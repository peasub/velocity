# Runbook: the iMac's paper Gateway logs itself in (IBC + Keychain + LaunchAgent)

S18-P10. Dates are UTC unless marked.

**Who asked for it.** The operator, 2026-12-04: "can you log in to my imac and refresh the paper ibkr", and "i asked ibkr paper login which is an app installed on imac for you to log in on when needed". On 2026-12-05 the operator stored the paper login in the iMac's Keychain ("1.ok also stored"), and gave remote access ("you have permission to access the imac remotley. there is no such a law. you have full access.").

**Decision record.** ADR-017's change of 2026-12-05, ACCEPTED by the team for the **paper** Gateway only, as far as the operator's quoted words reach (Juno's S18-P10 round 2). The live Gateway never uses IBC or a stored password (`IBKR_WEEKLY_LOGIN.md`). The API stays read-only.

## Why
- The iMac's IB Gateway 10.50 is the paper Gateway. The laptop's price loader reaches it over the home network (`scripts/broad_rebuild_when_ready.sh`, ADR-014 rule 3), and Velocity's PAPER process will run beside it from S17.
- On 2026-12-04 it was open but sat at its login window (PROVEN: no API port open; its log says "instance of control is not created yet"). Someone had to type the login by hand after every restart.
- IBC (github.com/IbcAlpha/IBC, GPL, free) fills in IBKR's login window and handles the daily restart and the Sunday full restart. **Its repository is archived** (last push 2026-09-01): no fixes will come. See "Exit plan".

## What is installed (all outside ~/Documents)
| On the iMac | From the repo | What it is |
|---|---|---|
| `~/velocity-ibc/ibc/` | IBC 3.24.2 release zip, SHA-256 `2449ef36…0add93` (GitHub's published digest, checked on both machines) | IBC itself |
| `~/velocity-ibc/config.ini` (mode 600) | `ops/imac/ibc_paper_config.ini` | IBC settings: paper, API read-only, port 4002, unknown addresses refused, no credentials, no window logging |
| `~/velocity-ibc/start_paper_gateway.sh` (mode 700) | `ops/imac/start_paper_gateway.sh` | checks the settings file against its pinned SHA-256, reads the Keychain, starts IBC, stops it at the first failed login |
| `~/Library/LaunchAgents/com.velocity.paper-gateway.plist` | `ops/imac/com.velocity.paper-gateway.plist` | starts it at login and each weekday at 05:00 if it is not running |
| `~/velocity-ibc/logs/paper-gateway.log` | n/a | the job's log; credentials appear as `***` |

## The Keychain items
Two items in the iMac user's login Keychain, account `velocity`:
- `velocity-ibkr-paper-user` holds the paper **username**;
- `velocity-ibkr-paper-pass` holds the paper **password**.

To create or replace them, on the iMac, in Terminal:
```
security add-generic-password -U -s velocity-ibkr-paper-user -a velocity -w
security add-generic-password -U -s velocity-ibkr-paper-pass -a velocity -w
```
**Careful: macOS asks for "password data" both times.** At the first command type the paper **username**; at the second, the paper **password**. (On 2026-12-05 the password went into both items, so the Gateway's username field showed the password and one login failed. The launcher now refuses two equal items.)

## Install (from the laptop)
```
sh ~/Documents/velocity/ops/imac/install_paper_gateway.sh
```
It runs on the **laptop** and reaches the iMac over Velocity's SSH key (running it on the iMac gives "No such file or directory"). It prints five steps and ends with:
- `PASS`: the paper API listens on 4002 and IBC logged "Read-Only API checkbox is … set to: true";
- `FAIL` or `STOP`: it says why (a failed login, a live Gateway on 4001, a missing Keychain item, or no API after 3 minutes).

It closes an IB Gateway window that was opened by hand, because IBC starts its own. It never does that while anything listens on the live port 4001.

Check from the laptop afterwards (read-only, paper): `.venv/bin/python scripts/ibkr_check.py --host 10.0.0.238`. First PASS: 2026-12-05 03:0x (1 paper account, 0 positions).

## Everyday
- **Restarts:** the Gateway restarts each night without a new login, and on Sunday IBC closes it fully and logs in again, as IBKR requires. The settings say 11:45 PM and 07:05, read by the Gateway's Java.
  - **In winter** (November to mid-March) Java runs one hour behind the iMac's clock: the iMac uses America/Vancouver at UTC−7 all year, while Java's older time-zone data still applies Pacific winter time (PROVEN from the log, 2026-12-05; the reason INFERRED). They fire at about **00:45** and **Sunday 08:05** on the iMac's clock.
  - **From mid-March to early November** the two clocks match, and they fire at 23:45 and Sunday 07:05.
  - Both are after 01:00 US/Eastern all year.
- **Weekends:** the Saturday-night restart can end the session instead of restarting it (2026-12-05: down from Saturday night until the Monday 05:00 start; PROVEN from the log; the cause, IBKR's weekend maintenance, is INFERRED). Since 2026-12-09 the job also starts on Sunday at 12:00, so weekend price loads from the laptop work.
- **After a reboot:** the job starts when the iMac user's session starts (the iMac logs in by itself). If the Gateway died, the next start (05:00 on weekdays, 12:00 on Sunday) brings it back.
- **A failed login stops everything.** IBC itself would try again after every "Login failed" dialog. The launcher watches for it (and for "Too many failed login attempts"), ends IBC and writes `~/velocity-ibc/LOGIN_FAILED`. Nothing starts again while that file exists. To recover:
  1. read the log lines just before the marker first: the cause may be the Keychain items, an expired paper password or a refusal on IBKR's side;
  2. fix the cause (the Keychain items: above);
  3. delete the file, then start the job.
- **If a second-factor dialog ever appears** (paper has none today), the Gateway waits at it; nothing retries or exits, and the 05:00 start does nothing while the job runs. Close the job and tell Claude.
- **Another login with the paper username:** at each start this Gateway takes over any other paper session (for example your paper TWS at 05:00). Once logged in, it gives way to any later session that chooses to continue, and stays logged out until its next start.
- **Stop it:** `launchctl bootout gui/$(id -u)/com.velocity.paper-gateway` on the iMac. Then check that no Gateway Java is left: `pgrep -fl 'java.*velocity-ibc/config.ini'` prints nothing within 30 seconds. If one is left, close it (`pkill -TERM -f 'java.*velocity-ibc/config.ini'`) before changing the Keychain. IBC's start script can start Java once more after a stop, while an `autorestart` file sits in `~/Jts` (Juno's S18-P10 round 2, R2-3); the launcher's fix comes with S17-P05's reviewed change. **Start it:** `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.velocity.paper-gateway.plist`.
- **Changed the paper password:** run the second `security` line again on the iMac, then stop and start the job.
- **The app icon:** IBC renames `IB Gateway 10.50.app` to `IB Gateway 10.50-1.app` so the Gateway is not opened without IBC by mistake. Do not open it by hand while the job runs.
- **The log** grows with every Gateway window event; it is on S18-P05's rotation list. **It holds the paper account id** (in Gateway window titles, PROVEN 2026-12-09), so it stays on the iMac: mask any `DU…` id before a line goes into a note, a chat or a file in the repo.

## Safety (what keeps it paper and harmless)
- **Paper only.** IBC takes the mode from `--mode=paper`; `TradingMode=paper` says the same.
- **No orders through the API.** `ReadOnlyApi=yes`: API programs cannot place, change or cancel an order.
- **The settings cannot drift.** The launcher refuses unless `config.ini` is byte for byte the reviewed file (its SHA-256 is pinned in the launcher and a test keeps them equal). IBC reads the file with Java's `Properties`, where a later duplicate line wins and `:` or blanks also separate key and value. So "contains `ReadOnlyApi=yes`" would not be enough (Juno's S18-P10 review P2-2; tested).
- **Paper orders later.** Paper orders start only in S17-P05, after Gates F and G, as one reviewed change: `ReadOnlyApi`, the launcher's pinned hash, and their tests.
- **Who may connect.** The Gateway's own trusted list is not changed (the laptop's address stays for read-only research until S17, ADR-014 rule 3). Any other address is refused without a dialog.
- **Secrets.** No credential in any file, note, log or commit of Velocity's. The values live in:
  - the Keychain;
  - while the Gateway runs, the arguments of IBC's start script (`ibcstart.sh --user=… --pw=…`) and of Java. The iMac's one user (`dscl`, 2026-12-04) can see these in the process list, and can read the Keychain item anyway. Accepted for paper.

  If Java ever crashes, it may write `~/Jts/hs_err_pid*.log`, whose command line holds both values (INFERRED from Java's crash-file format). **Delete such a file, never send it.**
- **The password went out as a username once** (2026-12-05), and it was typed in chat on 2026-12-04. Changing the paper password is the operator's call (optional; it is a paper account).
- **V1.** Nothing of V1's is opened, run or changed: its label prefix is `com.velocitybot`, this job's is `com.velocity.paper-gateway`, and port 8501 is not touched.

## A live Gateway on the iMac later (S13-P13, S16)
It must not share this Gateway's settings folder `~/Jts` without care: two Gateways leaving two `autorestart` files there make IBC delete both, and the live Gateway then needs a full 2FA login. Give the live Gateway its own settings folder or a different restart time. Never open the live Gateway from the renamed `-1.app` while the paper job runs.

## Exit plan
When IBKR requires a newer Gateway than 10.50, whether IBC 3.24.2 still works is UNVERIFIED. If it does not:
1. stop and remove the job (`launchctl bootout …`, then delete the plist);
2. rename `IB Gateway 10.50-1.app` back, or install the new Gateway;
3. log in by hand as in `IBKR_WEEKLY_LOGIN.md`;
4. tell Atlas, so ADR-017's paper change is revisited.
