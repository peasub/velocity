# Project map

Where Velocity's inputs, tools and history live. Each section is filled by its S00 package. Read-only discovery: nothing listed here was changed, except where a line says so.

## Host machine (S00-P01, 2026-10-28, read-only)

**Source:** the operator ran read-only Terminal lines on the iMac and pasted their output on the S00-P01 card (Trello, 2026-10-28 16:43 and 17:10 UTC). Nothing was changed on the iMac. The update settings were not in either paste: UNVERIFIED, an S18 item.

- **Machine (PROVEN):** macOS 15.8.1 (build 24H32); Intel Core i7-8700 at 3.20 GHz (6 cores); 16 GB memory (17,179,869,184 bytes); a 957 GiB disk with 488 GiB free. Ample for Velocity's daily runs; note that it is an Intel Mac, so any package Velocity installs there must have Intel (x86_64) builds (INFERRED, to check in S18).

- **Power (`pmset -g`, PROVEN):**
  - `sleep 0` ("sleep prevented by sharingd, bluetoothd"): the iMac never sleeps;
  - `displaysleep 10`, `disksleep 10`, `hibernatemode 3`, standby delays 86400 s;
  - **`autorestart 0`: after a power cut the iMac stays off** until someone starts it.
- **Later reads over SSH with Velocity's own key (2026-12-04 and 12-05 UTC, S18-P01 and S18-P10; PROVEN):**
  - macOS 15.8.3 (24H241), up from 15.8.1 by the automatic install;
  - `autorestart 1`: the iMac now restarts after a power cut (D9's fix, done);
  - time zone `America/Vancouver`, UTC−7 all year (`/etc/localtime`). In winter (November to mid-March) the Gateway's bundled Java still applies Pacific winter time (UTC−8), so its clock runs one hour behind (PROVEN from the IBC log, 2026-12-05); from mid-March to early November the two match (INFERRED, Juno's S18-P10 round 2 R2-4);
  - software update (`/Library/Preferences/com.apple.SoftwareUpdate`): `AutomaticallyInstallMacOSUpdates` 1→**0** and `AutomaticDownload` 1→**0** (the operator turned both off, "update done", 2026-12-05); `CriticalUpdateInstall` 1 and `ConfigDataInstall` 1 (security responses and data files still install by themselves);
  - one user account (`spl`); V1's LaunchAgent `com.velocitybot.indexer` is present and untouched; the old bot is retired (operator, 2026-12-04).
- **The iMac policy (D9: "never sleep, restart after power loss, OS-update window, optional UPS"):**
  - never sleep: met;
  - restart after power loss: met since the 2026-12-04 read (`autorestart 1`);
  - OS-update window: automatic macOS installs are off since 2026-12-05, so the operator installs updates by hand; UPS: UNVERIFIED.
- **Background jobs** (`launchctl list`, the operator's account, Apple's own left out): CleanMyMac 4 (HealthMonitor, Menu, Updater), a Google Chrome app, `ssh-agent`, VS Code's updater (`com.microsoft.VSCode.ShipIt`, so VS Code was installed at some point; INFERRED), Excel, Google Updater. No job of the old bot shows in this account: it runs under another account or as a system job (INFERRED; those are not visible without admin rights).
- **cron:** none.
- **Listening ports** (`lsof`, the operator's account only):
  - 5000 and 7000: macOS AirPlay (ControlCenter);
  - **8501: a Python program listening on every network interface** (INFERRED: the old bot's dashboard, Streamlit's default port);
  - 49154: `rapportd` (Apple devices);
  - the paper IB Gateway's 4002 did not show (not running then, or under another account).
- **For Velocity (S18):**
  - its dashboard must not use 8501 on the iMac: it serves on 8502, bound to 127.0.0.1 only (`.streamlit/config.toml` and the launcher, 2026-10-28);
  - keep off 5000 and 7000;
  - its launchd jobs use the `com.velocity2.*` prefix (see Runtime and services);
  - check that CleanMyMac's cleanups leave Velocity's data and logs alone (INFERRED risk).

## V1 repository (S00-P02, 2026-10-12, read-only)

- **Where:**
  - the repo `~/Documents/kucoin_bot_project`: 4.7 GB, 650 commits, last `ed25d9b4` on 2026-10-10, 455 Python files;
  - `~/kucoin-runtime-mirror` (2.8 GB): a copy of the iMac runtime (`imac/`, `manual-audits/`).
- **What it is:** the KuCoin ETH-USDT crypto bot. It is live, owned by another workstream, and **never edited, run or deployed** from Velocity (D15).
- **Where it is described:**
  - the core trading path: research `05_…`;
  - sidecars and tools: `06_…`;
  - versions and incidents: `13_…`;
  - performance: `04_…`;
  - lessons: `01_…`.
  All are under `docs/research/V1_RESEARCH_2026-10-04/`.
- **Reuse:** only through `resources/` (286 tests, with provenance recorded).

## Obsidian vault (S00-P03, 2026-10-12, read-only)

- **Where:** `~/Documents/Obsidian/VELOCITY BOT/`. It has 385 pages (16 MB).
- **Top folders:** `Archive`, `ML`, `Memory`, `Orch Files`, `PM`, `Research`, `Sidecars`, `_archive`, `_sources`, `fable_data`. The entry pages are `index.md` and `Welcome.md`.
- **Already read:** its doctrine, studies, versions and agent pages are summarised in research `01_…`, `07_…` and `08_…`. Velocity treats it as V1 evidence and never edits it.

## SI2601 and Google Drive sources (S00-P04, 2026-10-11)

All of these are owned by the operator's Google account and read through the claude.ai Drive connector. Velocity never writes to them; the one exception is the D14 archive moves the operator asked for.

| Source | Where | What it holds |
|---|---|---|
| SI2601 workbook | Sheet `SI2601 Weekly Industry Gem Report` (`19SYuYQwOWj8XDm5O4cviyxY_sSZuu5f5MVaDbDeNOV0`), Drive folder "ChatGPT" | 7 weekly SI2601 runs (2026-08-26 → 10-04), Report Access, the performance ledger, model state, skill lab, change log; see `docs/research/SI2601_ARCHIVE_AUDIT.md` |
| Report archive | Folder `Stock Bro Research Reports` (`1pDUcXdubutif-5GhbYt3On3mLGXEa-uE`) | Report PDFs (linked from Report Access) and the current framework files |
| BOT DATA | Folder `BOT DATA` (`1IKJoUkXlxLYcq0RXKY885Knwk4QuxYjM`), inside the report archive | One JSON per report since 2026-09-26, plus the locked contract `stockbro.botdata.v1`, its schema and template; see `docs/research/SI2601_BOT_DATA_REVIEW_2026-10-11.md` |
| Framework files (current) | Top level of the report archive | `AGENTS.md`, the master manual, the SI2601 manual, the S2601 layers v1.2–v1.4.2, S2602 v1.1, the joint controls and the design system; see `docs/research/SI2601_FRAMEWORK_INVENTORY_2026-10-11.md` |
| Framework files (old) | Folder `ARCHIVE - old framework versions` (`1IyBYoxCSMvYRtrLoFuD2naLFuyy5Cndl`); on the laptop, `~/Desktop/Files/ARCHIVE_old_frameworks/` | Old versions, release bundles and audits, moved 2026-10-11 (D14) |
| Report template | Folder `Templates` (`17pz2BCeK8fjl6Qu01pHBYJFzJfTqlB81`) | `S2601 TEMP`, the locked report template |
| Weekly Order | Not found | No tab or file of that name. The weekly tabs and the ledger hold the weekly history; nothing records real trades. |

## Runtime and services (S00-P05; laptop part 2026-10-12, read-only)

**Laptop (MacBook Air, Mac15,13)**, background jobs from the old bot's workstream. Velocity must not disturb them:
- **LaunchAgents:**
  - `com.kucoinbot.evidence-sync`: rsync over ssh pulling the iMac runtime into `~/kucoin-runtime-mirror`;
  - `com.velocitybot.indexer` and `com.velocitybot.second-brain-health`: the V1 vault tools. Note the "velocitybot" name: Velocity's own jobs must use a different prefix, `com.velocity2.*`.
- **No cron jobs.**
- **Ports in use:** 5000 and 7000 (macOS AirPlay), 9333 (a long-running headless Chrome). The VS Code helpers use random local ports.
- **For Velocity:**
  - read-only IBKR checks from here use the iMac's paper Gateway (`10.0.0.238:4002`);
  - Velocity's own runtime lives on the iMac, not the laptop.

**iMac** (S00-P01's paste, 2026-10-28; details under Host machine): no cron jobs; in the operator's account no job of the old bot, and a Python program on port 8501 open to the network (INFERRED: the old bot's dashboard). The old bot's own jobs and the IB Gateway did not show from that account.

## Data, logs and models (S00-P06, 2026-10-12)

- **V1 (crypto only, reference only):**
  - the trade ledgers, ML archive and reports are summarised in research `04_…` and `07_…`;
  - in the repo: `research/` 184 KB, `fable_data/` 1.9 MB, `run_logs/` 12 KB; `LIVE_EVIDENCE/` is empty.
  - **Not reusable as data:** it is ETH-USDT 15-minute crypto.
  - **Reusable as lessons and tested code:** `docs/research`, `resources/`.
- **SI2601 sources (Drive; listed above):**
  - the workbook: 188 KB, 20 tabs, a 475-row ledger;
  - 40 report PDFs indexed in Report Access;
  - 16 BOT DATA JSON files plus the contract, schema and template.
  - **Reusable:** all of it, as research input (RI-1 to RI-6).
- **Velocity's own data:**
  - none yet; S05 builds the daily-bar store (ADR-001);
  - runtime logs, the ledger and state stay on the iMac and never go to git.
