# The Velocity team (Scrum)

**Setup:** set up 2026-10-12 at the operator's request:

> "setup a develop agent team project manager, researcher, excuter, senior programers, testers … like a scrum master team and have them aciated to work on this project ujtil its complete and tehy can retire once the project is done"

## Roles (`.claude/agents/`)

| Role | Agent | Does |
|---|---|---|
| Scrum master | `velocity-scrum-master` | runs each cycle: picks, plans, delegates, enforces Done, escalates, retires the team |
| Project manager | `velocity-pm` | sprints, packages, gates, risks, dates |
| Researcher | `velocity-researcher` | sourced facts (IBKR, data, literature, SI2601) |
| Quant | `velocity-thinker` | hypotheses, pre-registration, statistics |
| Architect | `velocity-designer` | interfaces, contracts, ADRs |
| Senior developer (executor) | `velocity-developer` | builds the package with tests |
| Tester / QA | `velocity-tester` | acceptance tests, edge cases, defects |
| Reviewer | `velocity-reviewer` | independent check of anything substantial |
| Board keeper | `velocity-board-keeper` | backlog, notes, board sync |
| Extractor | `velocity-extractor` | V1 code into `resources/`, when needed |

At most **2 agents at once** (AGENTS.md: usage limits).

## Cadence

- **Every 3 hours,** the scheduled cloud routine runs one cycle with the Scrum master in charge. Local sessions run the same cycle for work that needs this laptop or the iMac (IBKR paper, the old bot's files).
- **One cycle:**
  1. board;
  2. pick one package (or 2–4 small ones);
  3. plan;
  4. build;
  5. test;
  6. review (if substantial);
  7. close;
  8. push.

## Definition of Done

1. Every acceptance criterion is met and has a test or a cited document.
2. All suites pass locally, and CI is green after the push.
3. No secrets, no orders, no live connection, nothing from V1 run.
4. The backlog, dashboard, handoff and state are updated, with one short plain-English session note.
5. Anything the operator must decide is on a card with `needs_reply`.

## Retirement

- **When every sprint is DONE:** the Scrum master writes `planning/TEAM_STATUS.md` (RETIRED) and asks the operator to delete the routine (https://claude.ai/code/routines).
- **When only operator-blocked work remains:** a cycle changes nothing.
