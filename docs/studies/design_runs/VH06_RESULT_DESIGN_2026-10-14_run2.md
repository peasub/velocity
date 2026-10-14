# VH-06 earnings blackout: design period (2007-01-01 to 2018-12-31)

Run 2026-10-14 20:59 UTC by `scripts/run_vh06.py`. Pre-registration: `docs/studies/VH06_PREREG.md` (SHA-256 7c2716fe10a58f3f2f8addf0cd112206421cc5d63771485f4aaa186ae77ee6d1); shared design `VH_COMMON.md` (SHA-256 ad877f1b8f9f7328176303b27eeb9526affe8b602b6906e938c50b70db05cb06). Code: commit `ec66022`; stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00, `fundamentals.duckdb` with each release public from its stored time; filer classes `accept_check.csv` (SHA-256 aed4109d534efd86…); CIKs from `sec_events.log` (SHA-256 7e93859dc22678e3…), `SEC_COVERAGE_2026-10-12.md` (SHA-256 e9a6140a2d3343c5…); intervals: moving blocks of 4 weeks.
2,152 stocks (2,159 series); 647,263 eligible weekly signals in 585 weeks. Date unknown (no 8-K item 2.02 release public at the signal close): 15.9% of signals; stocks with no SEC CIK 1 (NASDAQ:TOWN), whose company never filed an 8-K item 2.02 release 292; filers with releases 1,852, of them without a time-shift check 0.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of one month (2026-09-14 to 2026-10-12), not verified for other periods; there the $5M floor was roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).
**VH-06 caveat:** the backtest sees estimated release dates only (no earnings calendar exists before 2026-10-12), while live trading also uses the calendar (ADR-019), so this is the conservative case; 8-K item 2.02 dates the release filing, so a company that announces by press release with a later 8-K is dated late (the estimate-error line shows how far); a company with no 8-K item 2.02 history (foreign filers, for example) is "date unknown" and is never counted as earnings-hit.

Earnings-hit: a 10%+ down opening gap at an actual reaction session in the hold (the 20 sessions after the entry, the last one the exit). Differences are per signal week (the arm's kept signals minus every signal), with 95% intervals from moving blocks of 4 weeks.

| Arm | Trades | Earnings-hit rate | Reduction vs A | Any 10% gap | Mean net per trade | Difference vs A, 95% interval | At 2× slippage |
|---|---|---|---|---|---|---|---|
| A (control): every signal | 647,263 | 0.74% | 0.0% | 1.67% | 0.26% | +0.0 bp (+0.0 bp to +0.0 bp) | +0.0 bp |
| B (blackout, 21 sessions) | 429,444 | 0.06% | 92.3% | 0.99% | 0.09% | -16.2 bp (-24.5 bp to -7.5 bp) | -16.2 bp |
| C (exit before) | 647,263 | 0.13% | 83.1% | 0.86% | 0.10% | -15.0 bp (-36.5 bp to +6.7 bp) | -13.6 bp |
| B* (ceiling: actual dates, not tradable) | 472,843 | 0.00% | 100.0% | 0.94% | 0.11% | -14.9 bp (-21.9 bp to -8.5 bp) | -14.9 bp |
| B10 (blackout, 10 sessions; secondary) | 526,190 | 0.37% | 50.3% | 1.30% | 0.20% | -7.4 bp (-11.5 bp to -3.3 bp) | -7.4 bp |
| B, date unknown dropped (descriptive) | 326,684 | 0.07% | 90.0% | 0.70% | 0.19% | -3.7 bp (-12.1 bp to +5.5 bp) | -3.6 bp |

C′ (placebo for C): 321,563 signals with no actual or expected release in the hold, each sold at the open of a session drawn from C's early exits (seed 20261013); C′ minus A per trade -27.0 bp (-75.0 bp to +23.8 bp). C shortens 32.8% of trades, so holding fewer sessions alone accounts for about -8.8 bp; C net of C′: -6.2 bp.

B (blackout, 21 sessions): earnings-hit rate down 92.3% (B* ceiling 100.0%); mean net -16.2 bp against A (-16.2 bp at 2× slippage).
**Primary verdict, B: design run, no verdict**

C (exit before): earnings-hit rate down 83.1% (B* ceiling 100.0%); mean net -15.0 bp against A (-13.6 bp at 2× slippage).
**Primary verdict, C: design run, no verdict**

Secondary analyses (Holm over the two tests; trial budget 3, spent: B, C and B10):
- B10, ADR-019's interim 10 sessions: earnings-hit rate down 50.3%, mean net -7.4 bp (-11.5 bp to -3.3 bp), Holm p 0.001;
- the hit rate at a 5% gap: A 2.49%, B 0.14% (down 94.6%), C 0.32% (down 87.1%); B minus A per week -2.32%, Holm p 0.001;
- the share of date-unknown signals: 15.9% (descriptive).

Estimate error, |actual − estimated| reaction session in sessions: all 543,767: median 3, 90th percentile 16; within one session 40.6%; by source: ESTIMATED 509,697: median 2, 90th percentile 15; OVERDUE 34,070: median 14, 90th percentile 58.

Control (buy at the next open, sell 20 sessions later): mean net 0.26% per trade; SPY over the same sessions 0.49% (gross, price only).
