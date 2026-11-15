# Review, round 3 (diff check only): S13-P04 round-2 fixes

- **Reviewer:** Juno (velocity-reviewer), 2026-11-15, Opus at xhigh. No IBKR connection, no orders, no Trello writes, no secrets, no V1. `planning/backlog.json` not edited (as asked), so my `team.log` line is for the session that records this.
- **Under review:** `wip/S13-P04` at `e865fd2`, Kai's round-2 fixes R2-1 to R2-8, diffed against my round-2 commit `1c3e6bb`. 9 files, +578 / −44.
- **Scope.** This is the diff-only check that MODEL_POLICY rule 4 allows for floor-1 code. I checked these items:
  - R2-1 in depth, over ib_async's own wrapper;
  - R2-2, R2-3, R2-6, R2-7 and R2-8, quickly;
  - Kai's own flag: a `"Modified"` entry counts as `Acknowledged` without a check of the targets.
- **Method.** My scripts are in the session scratchpad, outside the repo. No expected answer comes from the code under review.
  - **ib_async 2.1.0.** I downloaded it again with `pip download --require-hashes -r requirements/ibkr.txt` into a new scratch directory; the five wheels' SHA-256 match the pins. Then `pip install --require-hashes --no-index --target` put it in a scratch directory, never in the repo's venv. I read:
    - `ib.py`: `placeOrder` 780-814; `disconnect` 382-406;
    - `wrapper.py`: `openOrder` 668-717; `orderStatus` 735-792 (`"Modified"` at 778); `error` 1580-1668;
    - `client.py`: `__init__` 112-117; `reset` 119-132; `connectAsync` 206-236; `disconnect` 238-243;
    - `order.py`: the state sets, 269-299.
  - **`probe_r3.py`** drives `IbkrWriter` over ib_async's own `IB`, `Wrapper`, `IB.sleep` and `IB.reqAllOpenOrders`.
    - Only the socket is replaced. IBKR's answers are scheduled on the event loop as calls into the real `Wrapper.openOrder`, `orderStatus`, `error` and `openOrderEnd`.
    - IBKR's own book is kept apart from ib_async's cache.
    - 14 scenarios, each with an expected result written by hand.
  - **`mutate_r3.py`**: 20 mutants of the round-2 lines, each on a fresh `git archive e865fd2` copy (never the checkout). Each reran the broker, wiring, reader and pin tests with the pinned ib_async.
  - **The proposed fix (R3-1)** was applied to a separate `git archive` copy, and a scratch test was run against both trees.
    - For one run I copied that scratch test into the checkout's `tests/velocity/` and then deleted it. `git status` is clean, and it was not in the full-suite run (the counts reconcile below).

## Tests (PROVEN, run 2026-11-15, `.venv`, Python 3.12.3)

| Check | Result |
|---|---|
| `.venv/bin/pytest tests resources -q` | **3315 passed, 13 skipped** |
| reconciliation of the counts | 3328 collected at `e865fd2` and 3284 at `1c3e6bb`, so +44 tests. The diff adds 39 + 2 + 3 = 44. The +5 skips are the five new ib_async-class tests, which skip without ib_async |
| the six `test_broker_*.py` files plus `tests/test_requirements_pins.py`, with the pinned ib_async on `PYTHONPATH` | **304 passed, 0 skipped** |
| `pip install --require-hashes -r requirements/ibkr.txt` on its own (`--target`, which ignores what the venv has installed) | OK; numpy 2.5.4 comes from `ibkr.txt` itself |
| `py_compile`: `velocity/broker/*.py`, `loader.py`, `fake_ib.py`, the changed tests | clean |
| `scripts/trello_sync.py --check` | backlog OK: 173 cards, 10 labels |
| my 20 mutants | **20 of 20 killed** |
| secrets scan of the added lines | nothing: no account ids, tokens or keys |

## Verdict: PASS WITH FIXES

The R2-1 fix is right, and it is pinned. All the other round-2 items are fixed. One P2 remains, Kai's own flag (R3-1). It is older code that I missed in rounds 1 and 2, not something the round-2 fixes caused. Its fix is one line, and I have already checked that exact line (below). There are two P3 wording fixes. One of them corrects a false claim that I made in round 2.

**No capital is at risk today** (PROVEN, grep): nothing outside the tests builds an `IbkrWriter` or calls `broker_for`.

## R2-1: fixed (PROVEN over ib_async's own wrapper)

- `_await(settle=…)` (`ibkr.py:598-610`) and `applied_now` (`ibkr.py:749-761`).
  - When the wait ends with no code at all, the writer takes one fresh read.
  - The amend is `Acknowledged` only for exactly one stop that is working, with this order id and client, at the stop **and** quantity of the amend.
  - A code that arrives during that read makes it `Unknown`.
- **The claim the fix stands on holds.** "IBKR's `openOrder` echo is the only writer of `trade.order`'s prices."
  - For a modify, `IB.placeOrder` only appends `"Modify"` and never replaces `trade.order` (`ib.py:795-802`).
  - The writer sends a `copy.copy`, and it sets only floats and a bool on that copy.
  - Only `wrapper.openOrder` writes `auxPrice` and `totalQuantity` onto a trade it already holds (`wrapper.py:688-693`).
- **`probe_r3.py` results.** "Applies" means IBKR applies the amend.

| Stop status at IBKR | What IBKR does | Result | How |
|---|---|---|---|
| PreSubmitted | applies 95→97 | `Acknowledged` | The fresh read, after the full wait. ib_async logs nothing after the `"Modify"`, as in my round-2 probe (f) |
| PreSubmitted | sends its status before its echo | `Acknowledged` | The fresh read |
| PreSubmitted | sends nothing | `Unknown` | The read shows 95 |
| PreSubmitted | applies, but sends code 10349 during the read | `Unknown` | "IBKR sent code 10349 during the fresh read" |
| PreSubmitted | applies, with warning 2109 | `Acknowledged` | Within the wait. ib_async's `ValidationError` mark makes IBKR's next status a change, so it is logged and read at the targets; this matches the round-2 rule A12 |
| PreSubmitted | refuses with code 201 | `Rejected("201")` | Unchanged |
| PreSubmitted | fills during the wait | `Unknown` | |
| PreSubmitted | applies a quantity amend (50→30) | `Acknowledged` | From the logged status, with one read |
| Submitted | applies | `Acknowledged` | ib_async's `"Modified"`, with one read |
| Submitted | sends nothing | `Unknown` | |
| Submitted | refuses with code 201 | `Rejected("201")` | |

- **Tests.** All 12 R2-1 tests are new:
  - the price-only amend;
  - its 8 `Unknown` variants;
  - a code during the wait;
  - the quantity amend;
  - the fake's logging.
  - The 4 ib_async-class cases pass with the pinned client. Mutants J1-J9 and J16 are all killed: no fresh read, a fresh read after a warning, late codes ignored, any number of stops, any status, any order id, any client, no targets, the quantity ignored, and the fake logging `"Modified"` for every modify.
- **Fake parity** (`fake_ib.py:177-188` `_report`). It logs a status only when the status or `remaining` changes, or `"Modified"` for an unchanged `Submitted` right after `"Modify"`. This is ib_async's rule (`wrapper.py:767-781`), narrowed to the fields the fake models, as its docstring says.

## P2: validity

**R3-1. A `"Modified"` entry is `Acknowledged` with the stop still at its old price (Kai's flag: confirmed, P2).**
- *Where:* `velocity/broker/ibkr.py:768`, `if entry.message == "Modified" or (entry.status in WORKING and at_targets(trade)):`.
- *What ib_async's `"Modified"` means.* It means only this: an `orderStatus` arrived with `Submitted` unchanged while the last entry was the `"Modify"` (`wrapper.py:767-778`). It does not mean IBKR applied anything.
  - PROVEN: in the probe's "Submitted, IBKR sends nothing" case, ib_async logs `("Submitted", "Modified")` during the writer's own fresh read, and IBKR never applied the modify.
- *Scenario:* an unchanged `Submitted` report arrives during the wait together with an echo that still shows 95. The result is `Acknowledged` (PROVEN: probe case "Submitted, stale status": IBKR's book holds 95, the cache holds 95, the result is `Acknowledged`). Such a report can come from:
  - an open-orders read that another task runs on the same loop during `IB.sleep` (S13-P05's connection);
  - a status IBKR had already sent;
  - IBKR ignoring the modify.
- *Effect:*
  - The ledger records the stop at 97 while IBKR works it at 95.
  - The risk engine's open risk on that position is understated by 2 × 50 shares.
  - The next ratchet is refused as `AMEND_STALE` until a fresh reading heals it.
  - The old stop still protects at its approved level, so this is P2, not P1. But it is the one way this writer can say `Acknowledged` for something IBKR did not do.
  - No test covers it. Removing the `"Modified"` shortcut passes all 239 broker tests.
- *Fix (one line; checked):* at `ibkr.py:768`, replace

  ```python
  if entry.message == "Modified" or (entry.status in WORKING and at_targets(trade)):
  ```
  with
  ```python
  if entry.status in WORKING and at_targets(trade):
  ```
  - Why this is enough:
    - A `"Modified"` entry's status is always `Submitted`, so it is still read, now with the targets check.
    - `_scan` reads every entry since the mark again at each step, so an echo that arrives one step after the status still counts.
    - If no echo comes, the R2-1 fresh read decides.
  - PROVEN on a patched `git archive` copy:
    - the 239 tests of `test_broker_ibkr.py`, `test_broker_wiring.py`, `test_broker_reader.py` and `test_broker_imports.py` all pass with the pinned ib_async;
    - all 14 probe cases give the expected result, and the stale `Submitted` case becomes `Unknown`;
    - the good `Submitted` cases stay `Acknowledged` after one read, with no extra wait.
  - Add a test. This one fails at `e865fd2` and passes with the fix (PROVEN):

    ```python
    def test_a_modified_entry_with_the_old_price_is_not_acknowledged() -> None:
        ib = FakeIB()
        w = writer(ib)
        assert isinstance(w.place(intent()), t.Acknowledged)
        answer_in_sleep(ib, lambda: ib.book[(21, 101)], ("Submitted", "Modified", 0))  # stop still at 95
        result = w.amend(amend_of(intent(), stop=Decimal("97")))
        assert isinstance(result, t.Unknown) and ib.book[(21, 101)].order.auxPrice == 95.0
    ```
    Optionally, add the same case to `test_ib_async_s_own_classes_answer_a_price_only_amend`: a `Submitted` stop where IBKR echoes the old order with an unchanged status gives `Unknown`.
  - Wording:
    - `ibkr.py:40-42`: "for an amend, a working status report (ib_async's `Modified` included) with the stop at the amend's targets, or …";
    - `docs/ARCHITECTURE.md:254`: "An amend is `Acknowledged` on a working status report (ib_async's `Modified` included) with the stop at the amend's targets."
- *Who checks it.* These are the exact line, the test and the wording above, and I have already checked that diff.
  - If Kai's commit matches this text, Nova can confirm the match and close the package (rule 4).
  - Any other change to the writer comes back to me as a diff check, not as a new round.

## P3: hygiene

- **R3-2. "`Client.reset()` clears host and port on a disconnect" is false. I wrote it in round 2 (R2-7), and the fix repeated it.**
  - It appears in three places: `ibkr.py:421-423`, `docs/ARCHITECTURE.md:255` ("ib_async clears and resets them on a reconnect") and the docstring at `test_broker_ibkr.py:1133`.
  - PROVEN in `client.py`:
    - `host`, `port` and `clientId` are set only in `__init__` (`""`, `-1`, `-1`; lines 112-114) and in `connectAsync` (lines 211-213);
    - `reset()` (119-132) does not touch them, so after a disconnect they keep their last values.
  - The check still works:
    - a reconnect to another Gateway goes through `connectAsync`, which writes the new host and port, so `_linked()` refuses it;
    - after a plain disconnect, `isConnected()` is false.
  - *Fix (wording):* "ib_async keeps the last host and port after a disconnect, and `connectAsync` sets them anew, so a reconnect to another Gateway is `Refused(NOT_CONNECTED)`." Optionally, change the test's `dict(host=None, port=None)` case to `dict(host="", port=-1)`, which are ib_async's values before the first connect.
- **R3-3. Note, no change needed.** A price-only ratchet of a `PreSubmitted` stop always waits the full `wait_steps × step` (10 s) before its fresh read, because ib_async logs nothing to end the wait sooner. Ten stops take about 100 s. That is fine for daily swing decisions; S13-P08's timing budget should count it.

## The other round-2 items: fixed

| Round 2 | Status | Evidence (PROVEN) |
|---|---|---|
| R2-2 `ValidationError` as `remaining=0` | **fixed** | `STILL_OPEN` (`ibkr.py:136`) holds ib_async's `ActiveStates` (`order.py:274-283`); the pinned-client test checks `ActiveStates ⊆ STILL_OPEN` and that `DoneStates` is disjoint from it. Mutants J10 and J11 killed |
| R2-3 test gaps | **fixed** | A8-A10: each `REFUSALS` code is tested, and the set is pinned. A11: `Cancelled`/`ApiCancelled` with no code → `Rejected` (J19 killed). A12: a warning, then a working status → `Acknowledged` (J20 killed). A13: the quantity is part of the targets (J9 killed). G3: overwritten `sections`, equal or changed, are refused (J17 killed). The `is_loaded` docstring now says only `mode` and `sections` are compared (`loader.py:422-426`) |
| R2-6 numpy pin | **fixed** | `requirements/ibkr.txt` pins numpy 2.5.4 with the same 66 hashes as `data.txt` (compared with my own `diff`), and tzdata with the same 2 hashes. I read ib_async's tree in the wheels' `Requires-Dist` myself: ib_async → aeventkit, nest_asyncio, tzdata; aeventkit → numpy. That is the test's `IB_ASYNC_TREE`. The file installs on its own |
| R2-7 writer identity | **fixed** (wording in R3-2) | `@dataclass(frozen=True, eq=False)`, with `object.__setattr__` only in `__post_init__`. `_gateway` is `init=False`, so `dataclasses.replace` cannot set it, and a replace would also be refused as a second writer. `_linked()` runs before every `place`, `cancel` and `amend`. Mutants J12, J13 and J14 killed |
| R2-8 TRAIL stop | **fixed** (a doc) | `ibkr.py:158-162` matches `wrapper.py:688-693`: `trailStopPrice` is never copied |
| R2-4, R2-5 | for Atlas | not part of this diff |

## Asked of the author before DONE

1. **R3-1:** the one line, the test and the two wording edits, exactly as above. Nova confirms they match and closes the package.
2. **R3-2:** the wording in three places; the test parameter is optional.
3. **Still for Atlas, not blocking:** R2-4, a FakeWriter parity task on S13-P08; R2-5, the S17 `paper.toml` and `LOOPBACK_MODES` task, plus a note on S13-P05.
