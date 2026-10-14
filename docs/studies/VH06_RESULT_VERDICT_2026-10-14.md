# VH-06 earnings blackout: verdict period (2019-01-01 to 2026-12-31)

Run 2026-10-14 21:12 UTC by `scripts/run_vh06.py`. Pre-registration: `docs/studies/VH06_PREREG.md` (SHA-256 7c2716fe10a58f3f2f8addf0cd112206421cc5d63771485f4aaa186ae77ee6d1); shared design `VH_COMMON.md` (SHA-256 ad877f1b8f9f7328176303b27eeb9526affe8b602b6906e938c50b70db05cb06). Code: commit `b18aba3`; stores: `broad.duckdb` and `bars.duckdb` (SPY) read at vintage 2026-10-14T01:00:00+00:00, `fundamentals.duckdb` with each release public from its stored time; filer classes `accept_check.csv` (SHA-256 aed4109d534efd86…); CIKs from `sec_events.log` (SHA-256 7e93859dc22678e3…), `SEC_COVERAGE_2026-10-12.md` (SHA-256 e9a6140a2d3343c5…); intervals: moving blocks of 4 weeks.
3,910 stocks (3,911 series); 746,865 eligible weekly signals in 402 weeks. Date unknown (no 8-K item 2.02 release public at the signal close): 14.4% of signals; stocks with no SEC CIK 4 (NASDAQ:HIFS, NASDAQ:IRLA, NASDAQ:NBN, NASDAQ:TOWN), whose company never filed an 8-K item 2.02 release 796; filers with releases 3,100, of them without a time-shift check 0.
**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to +0.09); a rule's excess over its control was not measured: docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock sample of one month (2026-09-14 to 2026-10-12), not verified for other periods; there the $5M floor was roughly $10M of consolidated volume; price returns only (no dividends); split-adjusted prices: IBKR restates the whole bar history after every split, so earlier days are seen on the scale of the latest split (a look-ahead in price scale). The $5 price floor (where a study uses one) and the per-share commission (USD 0.005 a share, min USD 1, max 1%) are applied to these adjusted prices, not to the prices traded that day: before a later reverse split a stock can pass the floor while it traded below $5, and its commission is understated; before a later forward split the commission is overstated. Not corrected until a raw-price source with split history exists (ADR-001).
**VH-06 caveat:** the backtest sees estimated release dates only (no earnings calendar exists before 2026-10-12), while live trading also uses the calendar (ADR-019): for the cut in earnings-hits this is the conservative case, but live trading may also block stocks the backtest could not date, so its cost may differ (Juno's S08-P09 round 2, R2-1); 8-K item 2.02 dates the release filing, so a company that announces by press release with a later 8-K is dated late (the estimate-error line shows how far); a company with no 8-K item 2.02 history (foreign filers, for example) is "date unknown" and is never counted as earnings-hit.

Earnings-hit: a 10%+ down opening gap at an actual reaction session in the hold (the 20 sessions after the entry, the last one the exit). Differences are per signal week (the arm's kept signals minus every signal), with 95% intervals from moving blocks of 4 weeks.

| Arm | Trades | Earnings-hit rate | Reduction vs A | Any 10% gap | Mean net per trade | Difference vs A, 95% interval | At 2× slippage |
|---|---|---|---|---|---|---|---|
| A (control): every signal | 746,865 | 1.46% | 0.0% | 3.54% | 0.62% | +0.0 bp (+0.0 bp to +0.0 bp) | +0.0 bp |
| B (blackout, 21 sessions) | 490,038 | 0.10% | 93.2% | 2.44% | 0.28% | -15.4 bp (-28.9 bp to -0.2 bp) | -15.3 bp |
| C (exit before) | 746,865 | 0.21% | 85.8% | 1.93% | 0.41% | -23.0 bp (-52.7 bp to +7.4 bp) | -21.5 bp |
| B* (ceiling: actual dates, not tradable) | 540,058 | 0.00% | 100.0% | 2.35% | 0.35% | -18.1 bp (-29.1 bp to -7.6 bp) | -18.0 bp |
| B10 (blackout, 10 sessions; secondary) | 603,142 | 0.71% | 51.3% | 2.85% | 0.58% | -4.7 bp (-11.3 bp to +1.8 bp) | -4.7 bp |
| B, date unknown dropped (descriptive) | 382,792 | 0.12% | 91.8% | 1.90% | 0.34% | +5.3 bp (-10.3 bp to +22.9 bp) | +5.3 bp |

C′ (placebo for C): 376,497 signals with no actual or expected release in the hold, each sold at the open of a session drawn from C's early exits (seed 20261013); C′ minus A per trade -50.1 bp (-115.9 bp to +15.7 bp). C shortens 33.5% of trades, so holding fewer sessions alone accounts for about -16.8 bp; C net of C′: -6.2 bp.

B (blackout, 21 sessions): earnings-hit rate down 93.2% (B* ceiling 100.0%); mean net -15.4 bp against A (-15.3 bp at 2× slippage).
**Primary verdict, B: INCONCLUSIVE** (evidence: PROVEN on this universe from 2019-01-01, out of sample; INFERRED beyond it, under the caveats above)

C (exit before): earnings-hit rate down 85.8% (B* ceiling 100.0%); mean net -23.0 bp against A (-21.5 bp at 2× slippage).
**Primary verdict, C: INCONCLUSIVE** (evidence: PROVEN on this universe from 2019-01-01, out of sample; INFERRED beyond it, under the caveats above)

Secondary analyses (Holm over the two tests; trial budget 3, spent: B, C and B10):
- B10, ADR-019's interim 10 sessions: earnings-hit rate down 51.3%, mean net -4.7 bp (-11.3 bp to +1.8 bp), Holm p 0.165;
- the hit rate at a 5% gap: A 3.84%, B 0.21% (down 94.5%), C 0.48% (down 87.5%); B minus A per week -3.52%, Holm p 0.001;
- the share of date-unknown signals: 14.4% (descriptive).

Estimate error, |actual − estimated| reaction session in sessions: all 623,397: median 3, 90th percentile 16; within one session 41.4%; by source: ESTIMATED 582,164: median 2, 90th percentile 15; OVERDUE 41,233: median 15, 90th percentile 52.

Control (buy at the next open, sell 20 sessions later): mean net 0.62% per trade; SPY over the same sessions 1.33% (gross, price only).
