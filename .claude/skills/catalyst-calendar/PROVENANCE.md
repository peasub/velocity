# Provenance: catalyst-calendar (S00-P10)

- **Source:** https://github.com/anthropics/financial-services, `plugins/vertical-plugins/equity-research/skills/catalyst-calendar/SKILL.md`, commit `574ed3624aebd0418c7e96cd101262f30210ab26`, copied 2026-10-12. Apache-2.0: `LICENSE` in this folder.
- **Changes:** none to `SKILL.md` (byte for byte).
- **Reviewed by:** ✅ Juno (reviewer), 2026-10-12. The skill is plain instructions: no commands, no network calls, no hooks, no MCP connectors. The plugin's `hooks.json` is empty and was not copied.
- **How Velocity uses it** (🔎 Sage, 📊 Quinn; S11 event policy):
  - **Free sources only (D5, D6):**
    - earnings-release times from SEC 8-K item 2.02 (`velocity/data/fundamentals.py`);
    - the Alpha Vantage earnings calendar, once its key is saved;
    - IBKR's free news on paper;
    - the catalysts in the BOT DATA reports.
  - The skill's Bloomberg, FactSet and Excel steps are skipped.
  - The "Our Positioning" column is research context. It is never an order (RI-3).
