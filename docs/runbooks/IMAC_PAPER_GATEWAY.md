# Runbook: the iMac's paper Gateway logs itself in (IBC + Keychain + LaunchAgent)

S18-P10. Asked by the operator on 2026-12-04: "can you log in to my imac and refresh the paper ibkr", and "i asked ibkr paper login which is an app installed on imac for you to log in on when needed". The operator stored the paper login in the iMac's Keychain on 2026-12-04 ("1.ok also stored").

PROPOSED until Juno's review. Paper only; the API stays read-only.

## Why
- The iMac's IB Gateway 10.50 is the paper Gateway. The laptop's price loader reaches it over the home network (`scripts/broad_rebuild_when_ready.sh`, ADR-014 rule 3), and Velocity's PAPER process will run beside it from S17.
- On 2026-12-04 it was open but sat at its login window (PROVEN: no API port open; its log says "instance of control is not created yet"). Someone had to type the login by hand after every restart.
- IBC (github.com/IbcAlpha/IBC, GPL, free) fills in IBKR's login window and handles the daily restart and the Sunday full restart.

## What is installed (all outside ~/Documents)
| On the iMac | From the repo | What it is |
|---|---|---|
| `~/velocity-ibc/ibc/` | IBC 3.24.2 release zip, SHA-256 `2449ef36…0add93` (GitHub's published digest, checked twice) | IBC itself |
| `~/velocity-ibc/config.ini` (mode 600) | `ops/imac/ibc_paper_config.ini` | IBC settings: paper, API read-only, port 4002, unknown addresses refused, no credentials |
| `~/velocity-ibc/start_paper_gateway.sh` (mode 700) | `ops/imac/start_paper_gateway.sh` | reads the Keychain, refuses unless paper and read-only, starts IBC |
| `~/Library/LaunchAgents/com.velocity.paper-gateway.plist` | `ops/imac/com.velocity.paper-gateway.plist` | starts it at login and each weekday at 05:00 if it is not running |
| `~/velocity-ibc/logs/paper-gateway.log` | n/a | the job's log; credentials appear as `***` |

The Keychain items are `velocity-ibkr-paper-user` and `velocity-ibkr-paper-pass`, both under account `velocity`, in the iMac user's login Keychain. They were created by the operator with:

```
security add-generic-password -U -s velocity-ibkr-paper-user -a velocity -w
security add-generic-password -U -s velocity-ibkr-paper-pass -a velocity -w
```

(`-w` last, so macOS asks for the value and it is never on a command line.)

## Install (the operator, from the laptop)
```
sh ~/Documents/velocity/ops/imac/install_paper_gateway.sh
```
It prints five steps and ends with `PASS` (the paper API listens on 4002) or `FAIL` (send Claude the last lines of the log). It closes an IB Gateway window that was opened by hand, because IBC starts its own.

Check from the laptop afterwards (read-only, paper): `.venv/bin/python scripts/ibkr_check.py --host 10.0.0.238`.

## Everyday
- **Restarts:** the Gateway restarts itself each night at 11:45 PM without a new login. On Sunday at 07:05 (Pacific, after 01:00 US/Eastern) IBC closes it fully and logs in again, as IBKR requires.
- **After a reboot:** the job starts when the iMac user's session starts (the iMac logs in by itself). If the Gateway died, the 05:00 weekday start brings it back.
- **No retry loop:** a failed login is not retried until the next start, so a wrong password cannot lock the paper user.
- **Stop it:** `launchctl bootout gui/$(id -u)/com.velocity.paper-gateway` on the iMac. **Start it:** `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.velocity.paper-gateway.plist`.
- **Changed the paper password:** run the second `security add-generic-password` line again on the iMac, then stop and start the job.
- **The app icon:** IBC renames `IB Gateway 10.50.app` to `IB Gateway 10.50-1.app` so the Gateway is not opened without IBC by mistake. Do not open it by hand while the job runs.

## Safety (what keeps it paper and harmless)
- **Paper only.** `TradingMode=paper` plus `--mode=paper`; the launcher refuses any other settings (tested).
- **No orders through the API.** `ReadOnlyApi=yes`: API programs cannot place, change or cancel an order. Paper orders start only in S17-P05, after Gates F and G, as a reviewed change to that one line.
- **Who may connect.** The Gateway's own trusted list is not changed (the laptop's address stays for read-only research until S17, ADR-014 rule 3); any other address is refused without a dialog.
- **Secrets.** No credential in any file, note, log or commit. The values exist in the Keychain and in the memory of the running job. They are also in the arguments IBC passes to Java, which this Mac's own user can see in the process list (INFERRED risk, accepted for paper: the same user can read the Keychain item; the iMac has one user, `dscl` 2026-12-04). The installer warns if the username ever shows up in the job's log.
- **V1.** Nothing of V1's is opened, run or changed: its label prefix is `com.velocitybot`, this job's is `com.velocity.paper-gateway`, and port 8501 is not touched.

## Known gaps (for Juno and Atlas)
- AGENTS.md and S18's tasks still say nobody logs in to the iMac remotely. The operator installed Velocity's SSH key and asked for this work; AGENTS.md's wording waits for the operator's edit.
- `ExistingSessionDetectedAction=primaryoverride`: if the operator logs in to the paper user elsewhere and takes over, this session ends until its next start.
- The iMac still installs macOS updates by itself. The operator agreed to turn that off ("1.ok", 2026-12-04); it needs an admin password, so it is the operator's click: System Settings → General → Software Update → the (i) next to Automatic updates → turn off "Install macOS updates".
