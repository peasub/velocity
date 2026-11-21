# S13-P02: Remy's choices on rule P step 3, the overnight order and the nightly entry stop (2026-11-20)

- **By:** Remy, senior trader (`"by": "remy"`). Reviews only: no order was placed, changed or cancelled, and no IBKR connection was opened.
- **Asks answered:** the open Remy rows of ARCHITECTURE §9 at `bf2af5b` (l.739-740): R2-2, R3-3, P1-2's three choices, P2-2's overnight order, the nightly MISMATCH while a fired sale rests. Also the options for R2-5's card (l.743).
- **Status:** every choice is PROPOSED until Juno checks it. I do not edit §5.2, ADR-017 or ADR-018 here. Rowan writes the CHANGEs below into them. **No operator approval is claimed.** The overnight order stays PAPER only until the operator answers R2-5's card in the operator's own words (ADR-017's change line, DECISIONS l.511).
- **Read:** ARCHITECTURE §3.2, §5.2 rule P (l.373-431), §5.3, §5.4 rows (l.544-560) and §9; ADR-017 (rule 4 and its change lines) and ADR-018 rule 4; Juno's review, rounds 1-3 (`docs/reviews/S13-P02_REVIEW_2026-11-20.md`); Rowan's third pass (`bf2af5b`); my first note (`S13-P02_STOP_PRACTICE_2026-11-20.md`); `velocity/data/universe.py` (the $5 entry floor); the D18 knobs in `config/knobs.toml`.
- **Not checked today:** no primary exchange or IBKR page was read. Market facts below are labelled UNVERIFIED and routed to Sage.

## Verdicts

| Item | Verdict | In one line |
|---|---|---|
| R2-2: how a suspected reverse split ends | **ACCEPT** | It ends only on IBKR's bars or position, or the operator's answer. Never at the close. No Velocity stop meanwhile, and no stop size |
| R3-3: a sale while a reverse split is suspected | **ACCEPT option 1, plus CHANGE A** | Nothing is sold as the stop firing. **Change:** no other Velocity sell goes either (planned sales, the operator's FLATTEN) |
| P1-2 (a): no pre-open re-place for an unknown cause | **ACCEPT** | Wait for the first regular-hours trade, `held` = `expected` included |
| P1-2 (b): a suspected reverse split held back | **ACCEPT** | The same choice as R2-2 |
| P1-2 (c): the cap `floor(expected × f)` | **ACCEPT, plus CHANGE B** | **Change:** step 1 (ii) must also match an issuer's round-up |
| P2-2: an order resting at IBKR overnight | **ACCEPT, plus CHANGES C and D** | **C:** send every stop-fired limit GTC. **D:** if no MOO can rest overnight, rest a SELL STP, not a limit with a floor |
| The nightly MISMATCH while a fired sale rests | **ACCEPT the entry stop, plus CHANGE E** | **E:** make it a named trigger tied to the unsold fired stop, not a side effect of Invariant S |

## 1. R2-2 and R3-3: the suspected reverse split

**R2-2: ACCEPT.** The close, `held` = `expected` and an unchanged series are the evidence the suspicion started on. They cannot end it. Ending it on them gives Juno's case C: a stop for ten times the shares held.

**R3-3: ACCEPT option 1.** No sale size is safe under both readings. Between the two bad cases, the desk takes the one whose loss is bounded:
- **Option 1's worst case is a long position without a stop.** Its loss cannot exceed the position's value. That is at most $150 at D18's ceiling (`live_max_position_usd`). Juno's case D costs about 10.5% of the stop's value beyond the planned stop. On a position near $150 that is about $15 on top of the $5 planned loss, the size of the $15 daily halt. (PROVEN arithmetic on her model case; INFERRED as typical.)
- **Option 2's worst case is a short.** In Juno's 1:2 case it sells 100 against the 50 truly held. The short sits in a small cap just after a reverse split, which is often hard to borrow. Its loss is not bounded by the position. It breaks SC-1, and D18's "never borrowed" cash account. (INFERRED: how IBKR books a sale made before it processes the split is UNVERIFIED.)
- **How often it bites** (INFERRED):
  - Entries need a close of at least $5 (`liquidity.min_price`, PROPOSED). Reverse splits are mostly done by issuers trading under $1 to keep a listing (desk knowledge; the exchanges' minimum-bid rules are UNVERIFIED, not read today). A held name rarely gets there within a swing hold.
  - In a 1:10 case the price reaching the old stop needs a 90% fall from the first trade. So the dilemma is real only for 1:2 or 1:3 splits, and for case D.
  - Case D needs two rare events on one morning: a cancel with no known cause (today, any dividend over 3%, since no loader exists) and a news open at least 50% up.

**CHANGE A (P2, for Juno): while a reverse split is suspected, no Velocity sell goes in that `con_id`.**
- **The hole:** step 3 holds back only the re-placed stop and the stop-fired sale (l.398-399). The escalation (l.403), case D's row (l.554) and "Why X = 0" (l.411) all offer FLATTEN as the operator's way out. A FLATTEN, an Orchestrator EXIT, a time exit, a TRIM or a REDUCE goes for Invariant S (a). The cap `floor(expected × f)` covers only a reverse split step 1 *found*, not a suspected one. So in case C each of them sells IBKR's pre-split 100 against the 10 held: option 2's oversell through another door.
- **Fix:**
  - Every Velocity sell in that `con_id` waits while the suspicion lasts.
  - The operator's answer ends it (R2-2), and may come in the same message as the FLATTEN.
  - Until S14 builds `operator_confirmation`, the runbook step is to check, then act by hand in TWS if needed.
  - A send that only lowers a quantity, such as a cancel, still never waits (P1-3).
- **What the escalation should say,** so the operator can answer within minutes. Case D's cost grows with every session the answer takes.
  - The old stop, the latest delayed price, and whether the price is through the old stop.
  - What to check:
    - IBKR's position and symbol in TWS (a reverse split usually brings a new CUSIP and sometimes a temporary symbol; UNVERIFIED at IBKR);
    - the issuer's press release or 8-K for a reverse split effective that day.
  - The answers Velocity accepts: "split 1:k" or "no split".
  - That a FLATTEN is held until that answer.

**Upstream, one line each (not a change to rule P):**
- A reverse split is announced days before it takes effect (INFERRED, desk practice). Putting announced splits in `corporate_action` before the ex-date turns case C into an identified split at the first trade (step 1 (iv)). That gives a stop for 10, not no stop.
  - Owner: Sage, the free source; this is already Quinn's D2 line.
- Whether to hold through an announced reverse split at all is a pre-registered question for Quinn, in the same form as ADR-019's earnings blackout.

**For Quinn's 1.5 (input, not a decision):** most US small-cap reverse splits are 1:5 or larger (INFERRED, desk knowledge). So a 1.5 line still catches them after a large opening fall. Its misses are 1:2 and 1:3 splits that open well under the implied price.

## 2. P1-2's three choices

- **(a) No pre-open re-place for an unknown cause: ACCEPT.** This was my own narrower proposal, and Juno's case C shows why the widening fails.
  - The cost is N2's window: no Velocity stop from 09:30 until the delayed first trade, about 15 minutes (UNVERIFIED). An open through the stop then sells late at a collared limit, not in the auction. That is a parity cost, already in PARITY.md.
  - Today the most frequent unknown cause is probably a dividend over 3%, since there is no loader (INFERRED). A free dividend source would move those cancels to the pre-open path. That is the cheapest way to shrink the window (Sage, D2's source).
- **(b) The suspected reverse split held back: ACCEPT.** See §1.
- **(c) The cap `floor(expected × f)` while the data does not hold the split: ACCEPT.** It can only under-protect, never oversell.

**CHANGE B (P3, text): step 1 (ii) and `expected` must allow an issuer's round-up.**
- **The hole:** step 1 (ii) matches a reverse split only when `held = floor(expected / k)` (cash in lieu). Many issuers round fractional shares up to a whole share instead (INFERRED, from issuer announcements; UNVERIFIED, Sage).
  - Example: 15 shares through a 1:10 split. IBKR's position then shows 2, not 1. (ii) finds nothing, so R2-2's "IBKR's position shows the split" never ends the suspicion.
  - At D18's small share counts an odd count is the normal case, not an edge.
  - Forward splits such as 3:2 have the same rounding: 7 shares become 10, or 11.
- **Fix:**
  - (ii) matches `floor` or `ceil` of `expected × f`, in both directions, still with the first trade's direction test.
  - The stop's cap stays `floor(expected × f)`. The round-up share has no Velocity stop, and Velocity never sells it, until the data or the operator explains it: at most one share under-protected.
  - `expected` after a split in the data takes `floor`. A round-up then shows as one unexplained share: a false alarm that fails closed, for the operator's record.

## 3. P2-2: the order left at IBKR overnight

**ACCEPT the principle:** a fired stop that has not sold must leave an order resting at IBKR overnight. Juno's P2-2 is right. Protection that needs the iMac to be up at a given minute is the "stop held by Velocity" that ADR-017 rejected. **The MOO stays first:**
- it is a market order for the opening auction, which is how a triggered stop sells and how the backtest fills a gap (`fills.py`; PROVEN for the backtest, INFERRED live);
- it has no floor;
- at D18 sizes (at most $150 against at least $5M of average daily dollar volume) its own market impact is negligible (INFERRED).

**CHANGE C: send every stop-fired limit GTC (`outsideRth=false`) from the first attempt, not DAY.** This is Rowan's alternative (l.425), which I take.
- **Why:** with DAY, the step from the 16:00 expiry to the overnight order needs Velocity to be up after the close. With GTC, if Velocity is down, the working limit simply stays at IBKR.
- **Cost in the session:** none. A GTC and a DAY limit with `outsideRth=false` work the same during regular hours (INFERRED; whether IBKR's precautionary checks treat them alike goes to Sage with N3).
- **At the close, Velocity up:**
  - it replaces the resting limit with the overnight order: cancel, done, then the order, under the one-seller guard;
  - no regular-hours trade happens between 16:00 and 09:30, so the swap opens no window that matters;
  - if the cancel cannot be confirmed, the limit stays, which still leaves an order at IBKR.
- **For Rowan, with Juno:** say how a GTC stop-fired limit is approved across sessions. It should stand like the GTC stop it replaces: a protective leg resting at IBKR, with each later change its own intent (R10). Then square it with DATA_CONTRACTS §3's `valid_for_session` and ADR-017 rule 6's widening, which says "DAY limit" today.

**CHANGE D: if IBKR does not take an OPG order the evening before, rest a SELL STP overnight, not a GTC limit at the final collar.**
- **Why the limit is wrong here:**
  - This state comes after the price fell through the stop and could not be sold within 20% all day, or after a halt into the close. Of all states, it is the one most likely to gap again at the next open (INFERRED: gaps tend to continue, research 11; a halt into the close usually means news is pending).
  - A limit with a floor fails on exactly that gap. That is rule 4's own reason for rejecting STP LMT.
- **The order** (Juno's R2-5 option):
  - SELL STP, GTC, `outsideRth=false`, for (a), in the position's OCA group;
  - at the highest rule-P price below the session's close on IBKR's bars;
  - it stands for the fired stop (`stands_for`). It is not a re-placed protective stop, so the position stays `EXIT_PENDING` with "fired" kept.
- **What happens next:**
  - It triggers on the first regular-hours trade at or under its price. It then sells as a market order on any gap down. It is also inside rule 4's words.
  - If the open is above it, the pre-open run sends the MOO through ADR-018's rollback: cancel the STP, done, then the MOO before the cutoff.
  - If Velocity is down then, the STP stays as an ordinary stop just under the close: the position is protected but not sold, and this is escalated when Velocity is back.
- **Cost against the MOO** (INFERRED):
  - a triggered stop sells in continuous trading just after the open print, not in the auction, which is a little worse on a thin book;
  - on a recovered open with Velocity down, the position is held instead of sold.

**Options for R2-5's card** (Atlas words the card; Piper keeps it in "Your decisions"). Rule 4 is quoted on the card.
1. **Recommended:** the team's reading with C and D.
   - In the session: a collared marketable limit, GTC, stepping down to a 20% floor.
   - Overnight: the next open's MOO, else a SELL STP GTC below the close.
   - It departs from rule 4's words in the session: no SELL STP while the sale works, and a limit with a floor.
2. **Inside rule 4's words overnight only:** the same in the session, but always the SELL STP overnight, with the MOO only from the pre-open run. It still departs from rule 4 in the session.
3. **A market order in the session instead of the collared limit:** what a triggered stop becomes.
   - The team rejected it (ADR-018 alternatives): there is no floor, and the reference is about 15 minutes old.
   - At D18 sizes the floor matters less (INFERRED). It is still not a SELL STP.
   - Not recommended.

Never offer "re-place a SELL STP under the price instead of selling". It loosens a stop that fired (N1), and live would hold what the backtest sold.

## 4. The nightly MISMATCH while a fired sale rests

**ACCEPT: new entries stop account-wide while a fired stop has not sold.**
- A stop that fired and did not sell is an incident: a halt into the close, no bid within 20%, or plumbing. A desk does not add risk while an exit is stuck.
- At D18 (at most 2 positions, $300) one stuck exit is half the book.
- The cause may be account-wide, such as broker refusals or a broken feed.
- Losing a day of swing entries is cheap.

**CHANGE E (P3; Rowan text, Kai code): make it its own trigger.**
- **The problem:** today the entry stop is a side effect of Invariant S failing (no SELL STP). With CHANGE D's SELL STP resting, Invariant S may hold, so the entry stop would vanish on the night it is most needed. A generic "MISMATCH" every night also hides any real mismatch behind it.
- **Fix:**
  - Add a named row to §3.2's table, for example "a stop-fired sale unsold at a reconciliation": CANCEL_PENDING_ENTRIES, account-wide, Telegram urgent. The name is Rowan's to choose.
  - It is reported by name in the reconciliation.
  - It ends at the first reconciliation after the sale fills (`FLAT`) that is CLEAN. No operator record is needed, since Velocity's own executions explain it. The operator's record can also end it.
  - `velocity.risk.halts.TABLE` and its test hold the table and the code equal, so the row is a code change (Kai, S13-P09).

## Routing (one owner each)

| What | Owner |
|---|---|
| CHANGES A to E into rule P step 3, "Not filled by the close", §3.2, §5.2's FLATTEN and `EXIT_PENDING` rows, §5.4 (S13-P09 tests), ADR-017's change line and rule 6's widening, ADR-018 rule 4, DATA_CONTRACTS §3, PARITY | Rowan (text), then Juno's check |
| New UNVERIFIED facts: what IBKR does with an OPG order when the stock is halted through the open; how often issuers round fractional shares up in reverse splits, and how IBKR's position shows it; that a SELL STP with `outsideRth=false` triggers on the opening print. These join l.744's OPG-evening and GTC-in-the-auction items | Sage (primary pages); Vera (S17 paper: the evening OPG acceptance) |
| R2-5's card with the three options above | Atlas (`needs_reply: true`); Piper keeps it |
| Announced splits as `corporate_action` before the ex-date (and dividends, for N2's window) | Sage (the free source; Quinn's D2 line) |
| Holding through an announced reverse split: a pre-registered rule, like ADR-019 | Quinn |

## What this note does not claim

- No operator approval. The overnight order, in any option, is PAPER only until the operator answers R2-5's card.
- No profit, validation or readiness. The costs above are Juno's model cases and arithmetic at D18's ceilings. The frequencies are INFERRED from desk practice, not counted.
- Paper fills are simulated: S17 can show that IBKR accepts these orders, not how they fill.
