# Velocity 2.0 — Scrum Sprint Work Plan & AI Session Dashboard

## Operating Rules
- Equity-native; Interactive Brokers Canada execution.
- V1 ETH/KuCoin is evidence and lessons only.
- SI2601 supplies research candidates; it never directly authorizes orders.
- Sprint 2 must review Report Access, linked PDFs, Drive AGENTS/manuals, and Weekly Order history.
- One AI session normally completes 1 major package or 2–4 tightly related small packages.
- End substantial sessions with tests, dashboard/state/handoff updates, and a logical commit when appropriate.

## Current State
- Current Sprint: S0 — Environment Discovery & Project Protection
- Current Package: VEL-S00-P01 — iMac environment inventory
- Status: NOT STARTED
- Mode: DEVELOPMENT
- Last Completed Package: None
- Next Action: inventory V1, Obsidian, Drive/SI2601 sources, runtime services, logs, data and models.

## Sprint Roadmap
| Sprint | Name | Primary Outcome | Required Gate |
|---|---|---|---|
| S0 | Environment Discovery | Project map + protected V1 + Scrum files | A |
| S1 | V1 Forensic Audit | V1 audit + lessons | A |
| S2 | SI2601 Archive Audit | Report Access + PDFs + Drive + Weekly Order audit | A |
| S3 | Requirements | Locked target requirements | B |
| S4 | Architecture | Modular equity architecture + AGENTS.md | B |
| S5 | Data Foundation | Validated equity data layer | C |
| S6 | SI2601 Contract | Machine-readable research ingestion | E |
| S7 | Backtester | Trustworthy equity simulation | C |
| S8 | Baselines | Simple benchmarks | D |
| S9 | Feature Engine | Versioned leak-resistant features | D |
| S10 | Model Research | Champion/Challenger evidence | D |
| S11 | Strategy Engine | Explicit trade/no-trade intents | F |
| S12 | Portfolio & Risk | Independent risk controls | F |
| S13 | IBKR Canada | Paper-capable broker adapter | F |
| S14 | Reconciliation | Restart-safe recovery | G |
| S15 | Observability | Operator dashboard + health | G |
| S16 | Shadow Trading | Forward testing, zero orders | H |
| S17 | IBKR Paper | Full paper lifecycle validation | I |
| S18 | Hardening | macOS operations/security | I |
| S19 | Live Readiness | Evidence-based readiness report | J |
| S20 | Limited Live Pilot | Human-approved constrained pilot | Human Approval |

## Initial Package Dashboard
| Package ID | Package | Status | Deliverable | Tests | Blocker | Next Action |
|---|---|---|---|---|---|---|
| VEL-S00-P01 | iMac environment inventory | NOT STARTED | PROJECT_MAP.md | N/A | - | Inspect machine |
| VEL-S00-P02 | V1 repository discovery | NOT STARTED | Project map input | N/A | - | Locate repo(s) |
| VEL-S00-P03 | Obsidian vault discovery | NOT STARTED | Project map input | N/A | - | Locate vault |
| VEL-S00-P04 | SI2601 / Drive access discovery | NOT STARTED | Project map input | N/A | - | Locate sources |
| VEL-S00-P05 | Runtime/service discovery | NOT STARTED | Runtime inventory | N/A | - | Inspect services |
| VEL-S00-P06 | Data/log/model discovery | NOT STARTED | Artifact inventory | N/A | - | Locate artifacts |
| VEL-S00-P07 | Initialize Velocity repo | NOT STARTED | New repo | Smoke | P01–P06 | Create separately |
| VEL-S00-P08 | Initialize Scrum files | NOT STARTED | State files | N/A | P07 | Create tracker files |
| VEL-S02-P01 | Inspect Report Access | NOT STARTED | SI2601_ARCHIVE_AUDIT.md | N/A | S0 | Open sheet |
| VEL-S02-P02 | Review linked PDFs | NOT STARTED | SI2601_ARCHIVE_AUDIT.md | N/A | P01 | Sample historical reports |
| VEL-S02-P03 | Review Drive AGENTS/manuals | NOT STARTED | SI2601_ARCHIVE_AUDIT.md | N/A | S0 | Inspect Drive |
| VEL-S02-P04 | Review Weekly Order history | NOT STARTED | SI2601_ARCHIVE_AUDIT.md | N/A | S0 | Reconstruct weekly timeline |

## Sprint 2 Mandatory Checklist
- [ ] Open Report Access sheet and document schema/coverage.
- [ ] Follow report links.
- [ ] Review representative SI2601 PDFs.
- [ ] Review representative SF2601 PDFs.
- [ ] Review Mini-S2601 and full canonical S2601 PDFs.
- [ ] Review S2602 reports where available.
- [ ] Review project AGENTS.md and framework manuals.
- [ ] Review project Drive folder.
- [ ] Review Weekly Order / weekly report/history tabs.
- [ ] Reconstruct point-in-time candidate/score history where feasible.
- [ ] Preserve Mini-S2601 = PROVISIONAL.
- [ ] Preserve full canonical S2601 = FULL VALIDATION.
- [ ] Define candidate contract fields.
- [ ] Record historical limitations and bias risks.
- [ ] Produce docs/SI2601_ARCHIVE_AUDIT.md.

## Session Scope Rule
A normal session should complete one primary deliverable. Use exact package prompts, e.g.:

> Continue Velocity package VEL-S06-P03. Read AGENTS.md, PROJECT_STATE.json, SESSION_HANDOFF.md, SPRINT_DASHBOARD.md and relevant architecture docs first. Complete only this package and its acceptance criteria. Run tests and update all project-state files before ending.

## Definition of Ready
A package starts only when its purpose, dependencies, inputs and acceptance criteria are clear and no unresolved destructive/live-capital decision is hidden inside it.

## Definition of Done
Implementation + relevant tests + docs + state/dashboard/handoff updates + no known critical regression + logical commit when appropriate.

## Current Risks
- Crypto assumptions may be hidden in apparently generic V1 modules.
- Historical SI2601 information may be incomplete or not perfectly point-in-time.
- Report schemas may have changed between framework versions.
- IBKR permissions and real-time market-data subscriptions must not be assumed.
- Live trading remains disabled until S19 evidence review and explicit human authorization.

## Current Blockers
None yet; discovery has not started.

## Next 3 Packages
1. VEL-S00-P01 — iMac environment inventory.
2. VEL-S00-P02 — V1 repository discovery.
3. VEL-S00-P03 — Obsidian vault discovery.

## End-of-Session Handoff Template
- Session Objective:
- Current Sprint:
- Current Package:
- Completed:
- Files Changed:
- Tests Run:
- Test Results:
- Decisions Made:
- New Risks:
- Blockers:
- Git Commit:
- Repository Clean?:
- Exact Next Action:
