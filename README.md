# Velocity

Velocity swing-trades stocks from the operator's **SI2601** research list through **Interactive Brokers**. Its Orchestrator decides when to buy, at what level, how much, and when to sell. An independent risk engine can always say no. Real money starts only after paper trading and the evidence and safety gates pass, with a $300 test under a cap enforced in code; anything larger needs Gate J and the operator's explicit written approval (`docs/DECISIONS.md` ADR-012).

**Status:** pre-kickoff. The research, product definition, roadmap and proven code library are ready; the build starts with Sprint 0 (see `ROADMAP.md`).

| Start here | |
|---|---|
| `START_HERE.md` | orientation and project layout |
| `PRODUCT.md` | what Velocity is and is not |
| `ROADMAP.md` | stages, dates, gates, operator decisions |
| `AGENTS.md` | rules for every AI session (Claude Code reads it through `CLAUDE.md`) |
| `docs/instructions/` | the operator's governing instruction (master prompt) and Scrum templates |
| `docs/research/` | the research pack: lessons from the previous bot, SI2601, IBKR, strategy |
| `resources/` | proven, tested building blocks (`velocity_resources`, 286 tests) |

**Private repository.** No secrets, credentials, account numbers or licensed market data are committed (see `.gitignore`).

## Developer setup (once per clone)

```bash
git config core.hooksPath .githooks                  # turns on push-after-every-commit
python3 -m venv .venv && .venv/bin/pip install -e "resources[dev]"
.venv/bin/python -m pytest resources/tests -q        # must be green
```
