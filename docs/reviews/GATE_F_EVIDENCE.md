# Gate F evidence: the mandatory risk tests (S12-P07)

Vera (tester), 2026-12-04. Package S12-P07; for Juno's review (the package's second acceptance criterion).

**Gate F** (`planning/backlog.json`, `GATE-F`): "All mandatory risk tests pass; kill switch tested." The mandatory
list is master prompt §53 "RISK TESTS" (`docs/instructions/velocity_v2_master_prompt_v3.txt`, 16 items). This note
maps each item, each of the package's adversarial cases and the fail-closed task to the tests that prove them. Every
test named here runs in CI (`.github/workflows/tests.yml`, job `checks`: `python -m pytest tests/velocity -q`).

**Result:** 15 of 16 items PROVEN by passing tests. 1 item (extreme spread) is PARTIAL: it is bounded, and the
bound is tested, but no check reads a spread (finding F2). 1 defect found and pinned by a strict xfail (finding F1).
No production code changed.

Test ids are `file::test` under `tests/velocity/`. New tests are in `test_risk_s12p07.py` (marked **new**).

## 1. Master prompt §53, item by item

| §53 item | Requirement | Tests | Status |
|---|---|---|---|
| Oversized position | RK-2, D18 $150 | `test_risk_engine.py::test_a_proposal_over_a_limit_is_shrunk_with_its_stop`; `::test_nothing_left_inside_a_limit_is_a_veto`; `::test_after_losses_the_equity_share_is_the_tighter_position_cap`; `::test_a_working_entry_fills_its_names_position_cap`; `test_sizing_s12p03.py::test_a_300_live_account_never_gets_a_position_above_150_or_a_planned_loss_above_5`; `test_halts_s12p05.py::test_a_price_breach_in_one_name_is_risks_own_sizing_with_no_sale`; **new** `test_risk_s12p07.py::test_in_live_one_position_holds_150_dollars_to_the_cent` | PROVEN |
| Insufficient cash | ADR-007 rule 2, D2 | `test_limits_s12p04.py::test_the_settled_cash_t_plus_1_known_answer`; `::test_a_300_account_never_spends_unsettled_cash`; `::test_working_entries_and_this_closes_approvals_take_their_cash_and_costs_first`; `::test_an_entry_the_cash_cannot_pay_at_the_open_is_left_unfilled`; `::test_an_exit_is_never_blocked_by_cash`; **new** `test_risk_s12p07.py::test_an_account_with_no_cash_or_less_than_none_buys_nothing_and_still_sells` | PROVEN |
| Sector concentration | RK-2, requirements §7 (30% per SI2601 industry, PAPER) | `test_limits_s12p04.py::test_one_industry_fills_at_three_full_positions`; `::test_the_industry_cap_counts_holdings_working_entries_and_this_closes_approvals`; `::test_the_industry_cap_is_a_share_of_equity_not_of_configured_capital`; `::test_a_holding_of_unknown_industry_counts_toward_the_entrys`; `::test_an_entry_of_unknown_industry_is_vetoed_in_paper_only` | PROVEN (PAPER; D18 has no industry limit: 2 positions of $150, `velocity/risk/ceiling.py`) |
| Portfolio concentration | RK-2 (positions, total invested, share of equity) | `test_risk_engine.py::test_positions_and_totals_count_working_entries_and_this_closes_approvals`; `::test_the_total_cap_counts_holdings_at_their_close`; `::test_the_total_cap_counts_a_working_entry_and_this_closes_approvals`; `::test_the_total_cap_binds_below_the_settled_cash`; **new** `test_risk_s12p07.py::test_in_live_the_300_dollar_budget_holds_to_the_cent_whatever_cash_the_account_holds` | PROVEN |
| Stale market data | S12-P06 `STALE_BARS`, `STALE_SESSION` | `test_guards_s12p06.py::test_an_entry_on_the_sessions_own_bar_passes_and_a_stale_one_is_vetoed`; `::test_an_entry_with_no_bar_in_31_days_is_stale_too`; `::test_an_entry_decided_for_an_older_session_than_the_calendar_says_is_vetoed`; `::test_in_paper_the_sessions_bar_must_be_known_at_the_decision_event`; `test_halts_s12p05.py::test_a_holding_whose_bar_is_late_leaves_the_close_unknown_on_the_live_path`; **new** `test_risk_s12p07.py::test_an_input_risk_cannot_read_vetoes_every_entry_and_never_cancels_a_protective_stop[market raises]`, `[market answers junk]` | PROVEN |
| Stale SI2601 data | ADR-013 rule 4, RI-4, `research.stale_days` | `test_guards_s12p06.py::test_risk_counts_a_run_only_inside_its_own_window`; `::test_the_providers_window_does_not_widen_risks`; `::test_a_stale_final_run_does_not_unlock_a_fresh_provisional_one`; `::test_a_run_known_after_the_decision_is_a_leak_and_raises`; `test_risk_engine.py::test_an_entry_without_an_active_si2601_run_is_vetoed_and_an_exit_never_is` | PROVEN |
| Duplicate order | EX-2, ADR-018 rule 3 | `test_guards_s12p06.py::test_a_buy_beside_a_working_buy_in_the_same_security_is_vetoed_after_sizing`; `::test_a_second_buy_of_one_security_at_one_close_is_vetoed`; `::test_an_exit_beside_a_working_exit_is_vetoed_quietly_and_the_stop_is_no_duplicate`; `::test_a_backtest_never_stacks_a_second_buy_through_run`; `test_risk_engine.py::test_one_review_per_decision_also_after_a_restart`; `test_seam_hardening.py::test_an_approval_is_used_once_and_a_refused_batch_queues_nothing`; `test_ledger.py::test_one_time_ids_are_never_used_twice`; `test_broker_fake.py::test_place_once_then_refuse_the_same_id`; `test_broker_ibkr.py::test_a_second_place_of_the_same_intent_is_refused`; `::test_a_known_order_id_is_never_sent_as_a_new_order` | PROVEN |
| Invalid ticker | SC-2, D1 (`VENUE:TICKER` on a US venue) | `test_risk_engine.py::test_a_canadian_or_malformed_security_id_is_vetoed`; `::test_contracts_that_are_not_a_us_stock_in_usd_are_vetoed_for_entries_and_exits`; `test_broker_ibkr.py::test_a_failed_contract_lookup_refuses`; `::test_the_contract_must_be_the_intents_security`; **new** `test_risk_s12p07.py::test_a_security_id_that_is_not_venue_colon_ticker_on_a_us_venue_is_vetoed_for_an_entry_and_an_exit` (14 ids); `::test_a_us_shaped_id_with_no_contract_is_vetoed_and_a_blank_id_is_no_proposal` | PROVEN |
| Market closed | XNYS calendar, ADR-008 | `test_engine_clock.py::test_weekends_and_holidays_look_back_to_the_last_real_close`; `::test_the_real_clock_never_moves_to_an_event_the_wall_time_has_not_reached`; `test_calendar.py::test_holidays_and_early_closes`; `test_guards_s12p06.py::test_a_buy_for_a_later_session_than_the_newest_closed_is_a_recorded_veto_not_a_raise`; `test_sim_orders.py::test_a_day_order_ends_with_its_session_even_without_a_bar`; `test_broker_ibkr.py::test_place_sends_a_gtc_stop_in_regular_hours_once`; **new** `test_risk_s12p07.py::test_a_decision_for_a_day_the_market_is_closed_is_vetoed_entries_and_exits_alike` (Thanksgiving, a Saturday); `::test_on_an_early_close_day_no_decision_is_made_for_the_session_until_its_1300_close` | PROVEN |
| Broker disconnected | EX-4, RK-4, `CONNECTION_LOST` | `test_halts_s12p05.py::test_every_row_of_the_table_does_what_it_names[CONNECTION_LOST]`; `test_risk_engine.py::test_a_contract_source_that_fails_is_a_veto`; `::test_a_proposal_in_a_mode_that_does_not_match_the_account_is_vetoed` (`ACCOUNT_UNREADABLE` row); `test_broker_gateway.py::test_1100_blocks_every_send_and_read_until_1102_and_a_fresh_read`; `::test_fake_weekly_logout_no_send_resting_stop_stays`; `::test_a_socket_gone_without_an_event_reads_down`; `test_broker_fake.py::test_no_send_without_the_ibkr_link`; `test_broker_reader.py::test_no_link_no_answer`; **new** `test_risk_s12p07.py::test_with_the_broker_disconnected_every_new_order_waits_and_the_resting_stop_is_never_cancelled` | PROVEN |
| Missing price | `ENTRY_UNPRICED`, `NO_MARK` | `test_risk_engine.py::test_an_entry_whose_planned_loss_cannot_be_known_is_vetoed`; `::test_a_holding_is_valued_at_its_newest_close_within_the_simulators_31_days`; `::test_a_market_that_cannot_be_read_is_a_veto_not_a_crash`; `::test_a_working_entry_with_no_price_bound_blocks_new_entries_in_paper_and_live`; `test_broker_gateway.py::test_no_last_trade_is_no_price`; `test_broker_ibkr.py::test_a_used_price_of_zero_is_no_price_and_a_negative_one_fails_closed` | PROVEN |
| Extreme spread | S11-P08 M1, costs | `test_risk_engine.py::test_an_entry_with_no_price_bound_is_vetoed_in_paper_and_live`; `test_sizing_s12p03.py::test_slippage_is_at_least_half_a_tick_a_side`; `::test_risk_prices_the_stop_at_the_stop_slippage`; `::test_the_gap_loss_is_reported_next_to_the_planned_loss`; **new** `test_risk_s12p07.py::test_a_limit_far_above_the_close_is_sized_at_its_limit_so_paying_a_wide_spread_never_breaks_a_d18_limit` | **PARTIAL** (F2) |
| Partial fill | ADR-017 rule 4, Invariant S | `test_sim_orders.py::test_a_partial_fill_gets_a_stop_for_the_shares_filled_and_it_grows`; `::test_a_partly_filled_buy_stop_entry_has_one_stop`; `test_engine_fills.py::test_partial_fills_respect_volume_and_time_in_force`; `test_ledger.py::test_a_decisions_entries_and_exits_are_capped_by_quantity_in_any_order_or_subset`; `test_exit_plan_s11_p04.py::test_a_stop_cancelled_by_a_later_partial_exit_fill_is_re_placed_and_works_from_the_next_session`; **new** `test_risk_s12p07.py::test_a_partly_filled_entry_counts_its_shares_and_its_remainder_and_its_unfilled_part_is_never_sold` | PROVEN |
| Rejected order | ADR-016, ARCHITECTURE §4.2 | `test_broker_ibkr.py::test_rejected_only_when_ibkr_refused`; `::test_each_refusal_code_with_no_working_status_is_rejected`; `::test_ibkr_cancelling_a_new_order_with_no_code_is_rejected`; `::test_refusals_send_nothing`; `::test_a_refused_amend_is_rejected_only_if_the_old_stop_still_works`; `test_broker_fake.py::test_a_failed_amend_leaves_the_old_stop_working`; `test_ledger.py::test_a_stop_in_a_final_state_is_re_placed_once_by_a_new_order_that_names_it`; `test_risk_engine.py::test_one_review_per_decision_also_after_a_restart` (a rejected decision is never approved again) | PROVEN |
| Restart with open position | ADR-017, ADR-018 rule 4, S13-P14 | `test_risk_engine.py::test_after_a_restart_veto_the_position_still_gets_its_stop`; `test_s13_p14.py::test_a_restart_inside_a_recorded_close_records_nothing_twice_sends_nothing_and_alerts`; `::test_a_restart_after_the_closes_window_never_acts_on_it`; `test_halts_s12p05.py::test_a_pending_result_and_its_deadline_survive_a_restart`; `test_kill_command_s14p09.py::test_a_restart_on_a_file_with_one_refused_release_keeps_every_other_record_binding`; **new** `test_risk_s12p07.py::test_the_operators_kill_binds_a_restarted_engine_and_never_cancels_the_positions_stop`; `::test_a_total_loss_halt_binds_a_restarted_engine_on_the_next_sessions_too` | PROVEN (and F1) |
| Unknown broker order | ADR-018 rule 5 (`FOREIGN_ORDER`) | `test_guards_s12p06.py::test_a_working_order_of_unknown_side_blocks_both_sides`; `test_risk_engine.py::test_a_working_entry_with_no_price_bound_blocks_new_entries_in_paper_and_live`; `test_broker_reader.py::test_open_orders_show_every_client`; `test_broker_ibkr.py::test_open_and_completed_orders_of_every_client`; `::test_cancel_of_another_clients_order_sends_nothing`; `test_broker_fake.py::test_cancel_own_order_only`; **new** `test_risk_s12p07.py::test_an_order_velocity_did_not_place_blocks_new_orders_in_its_name_and_no_halt_ever_cancels_it` | PROVEN for risk and the broker; the `FOREIGN_ORDER` classification is reconciliation's (S14, Gate G) |

## 2. The package's adversarial cases

| Case | Tests | Status |
|---|---|---|
| Typo in a risk key | `test_config.py::test_bad_paper_settings_refuse_to_start_and_name_the_problem[unknown key]`; `test_config_s12p02.py::test_juno_s_paper_typos_refuse_to_start`; **new** `test_risk_s12p07.py::test_a_typo_in_any_risk_key_refuses_to_start_in_every_mode` (6 keys x 5 modes x instead of / beside the key = 60 cases, each naming the misspelt key); `::test_a_typo_in_the_risk_section_name_refuses_to_start`; `::test_risk_refuses_a_contract_whose_key_has_a_typo_even_past_the_loader`; `::test_the_typo_table_covers_every_risk_key_and_each_typo_differs` | PROVEN |
| D18 + $0.01 | `test_config.py::test_d18_plus_one_cent_refuses` (every D18 number, LIVE and LIVE_READ_ONLY); `::test_a_team_knob_above_its_d18_ceiling_refuses`; `test_risk_engine.py::test_risk_refuses_any_live_limit_above_d18`; `test_halts_s12p05.py::test_live_halts_at_d18s_15_dollars_lost_in_a_day`; `::test_live_halts_at_50_dollars_below_the_peak`; **new** `test_risk_s12p07.py::test_in_live_the_300_dollar_budget_holds_to_the_cent_whatever_cash_the_account_holds` ($300.00 approved, $300.04 cut, with $10,000 of cash); `::test_in_live_one_position_holds_150_dollars_to_the_cent`; `::test_the_d18_ceiling_is_code_that_nothing_in_the_process_can_raise` | PROVEN |
| Halt then restart | **new** `test_risk_s12p07.py::test_the_operators_kill_binds_a_restarted_engine_and_never_cancels_the_positions_stop` (PAPER, LIVE); `::test_a_total_loss_halt_binds_a_restarted_engine_on_the_next_sessions_too`; `test_halts_s12p05.py::test_a_pending_result_and_its_deadline_survive_a_restart`; `test_kill_command_s14p09.py::test_a_restart_on_a_file_with_one_refused_release_keeps_every_other_record_binding` | PROVEN while the halt file survives; **F1** when it does not |
| Duplicate approval | `test_seam_hardening.py::test_an_approval_is_used_once_and_a_refused_batch_queues_nothing`; `test_ledger.py::test_a_leg_is_a_plain_str_or_int_so_one_approval_leg_is_never_used_twice`; `test_risk_engine.py::test_two_risk_objects_on_one_ledger_never_back_two_entries_of_one_decision`; **new** `test_risk_s12p07.py::test_a_duplicate_approval_is_executed_once_and_its_decision_is_never_approved_again`; `::test_a_risk_engine_that_raises_or_answers_no_verdict_sends_no_order_of_its_close_and_the_stop_keeps_working[an approval risk issued for another decision]` | PROVEN |
| Short sale | `test_risk_engine.py::test_selling_more_than_is_held_is_a_short_sale_and_vetoed`; `test_orchestrator_seam.py::test_legs_are_long_or_flat_and_whole_shares`; `test_ledger.py::test_an_approved_leg_is_long_or_flat_and_a_stop_is_a_sell_stop`; `test_sim_orders.py::test_a_second_working_exit_is_refused_and_an_exit_cannot_sell_more_than_held`; **new** `test_risk_s12p07.py::test_selling_one_share_more_than_is_held_is_a_short_sale_in_every_mode` (BACKTEST, PAPER, LIVE); `::test_a_short_sale_cannot_even_be_proposed` | PROVEN |
| Canadian contract | `test_risk_engine.py::test_contracts_that_are_not_a_us_stock_in_usd_are_vetoed_for_entries_and_exits`; `::test_a_canadian_or_malformed_security_id_is_vetoed`; `test_broker_fake.py::test_intent_refuses_bad_values`; `test_broker_ibkr.py::test_the_contract_is_checked_by_con_id_before_the_send`; **new** `test_risk_s12p07.py::test_a_canadian_security_id_is_vetoed_for_an_entry_and_an_exit` (every Canadian venue); `::test_a_us_shaped_id_whose_contract_is_canadian_is_vetoed_for_an_entry_and_an_exit`; `::test_no_venue_is_both_canadian_and_american` | PROVEN |

## 3. Fail closed (Juno's S12-P08 review S4; V1's RNA-B01 is the model)

The task: "a risk check that raises, returns anything but a verdict, or cannot read its inputs, and a halt state that
cannot be read or is malformed, are each a veto of every entry (never an approval); protective stops stay allowed
(ARCHITECTURE §3.2)".

| What fails | Tests | What they show |
|---|---|---|
| A risk engine that raises or answers anything but a verdict | **new** `test_risk_s12p07.py::test_a_risk_engine_that_raises_or_answers_no_verdict_sends_no_order_of_its_close_and_the_stop_keeps_working` (12 cases: a raise, a missing import, `None`, `True`, V1's `(True, "ok")`, the text `APPROVED`, a dict, a veto subclass, a veto of another decision, a forged approval, a real approval of another decision); `test_seam_hardening.py::test_a_verdict_must_answer_its_own_proposal` | The run stops before the close's approvals reach the executor: no entry is queued, not even one risk approved earlier at the same close; nothing is approved in the ledger; the open position's stop keeps working |
| One of risk's own checks raises | **new** `test_risk_s12p07.py::test_a_risk_check_that_raises_is_never_an_approval_and_an_entry_check_never_blocks_an_exit` (8 checks); `test_risk_engine.py::test_the_review_is_in_the_ledger_before_it_is_returned`; `test_sizing_s12p03.py::test_a_leak_in_the_close_read_stops_the_review_too` | The review raises and records no approval; a broken entry-only check (research gate, sizing) never blocks an exit |
| An input risk cannot read | **new** `test_risk_s12p07.py::test_an_input_risk_cannot_read_vetoes_every_entry_and_never_cancels_a_protective_stop` (exposure, account, contracts, market, research, money, halt store; each raising and each answering junk: 14 cases); `test_halts_s12p05.py::test_a_money_source_that_raises_or_answers_nonsense_is_unknown` | Two different entries are each vetoed with the input's own reason, recorded. An exit passes when only entries read the input; an input every order needs (exposure, account, contract) holds the exit too, while the resting stop protects (ARCHITECTURE §3.1). No cancel names a protective stop |
| A halt state that cannot be read or is malformed | **new** `test_risk_s12p07.py::test_a_halt_state_that_cannot_be_read_or_is_malformed_vetoes_every_entry_and_lets_exits_and_stops_be` (25 damaged files x PAPER, LIVE, with an intact control); `test_halts_s12p05.py::test_an_unreadable_halt_file_blocks_entries_and_is_never_written_over`; `::test_a_store_that_lost_a_halt_blocks_every_entry_and_never_loosens`; `::test_a_write_that_fails_still_binds_the_process` | Every entry is `HALT_STATE_UNREADABLE`, at review and at the send-time read (`halt_state()`); the exit is approved; no cancel names the stop; one urgent alert; the file is never written over |

"Protective stops stay allowed" is tested as far as the code exists: no failure cancels a resting stop, and exits
pass where §3.2 says they do. The protective-only send-time `risk.confirm` (a stop re-place or ratchet under a halt) is
S13-P07's and is not built; its tests come with it.

**Kill switch** (Gate F's second criterion): `test_halts_s12p05.py::test_every_row_of_the_table_does_what_it_names`
(every trigger and every operator policy), `::test_flatten_on_the_operators_command_sells_every_share_at_the_open_once`,
`::test_reduce_sells_the_explained_excess_once`, `::test_cancel_pending_entries_cancels_working_entries_and_never_the_stop`,
and the command tool, `test_kill_command_s14p09.py`.

## 4. Findings

- **F1 (P2, defect; strict xfail `test_risk_s12p07.py::test_a_halt_file_lost_between_two_runs_never_reads_as_no_halts`).**
  A halt file that is gone at a restart, or that the runbook's repair restored from a copy older than a halt
  (`docs/runbooks/KILL_COMMAND.md`: "restore the last good copy"), reads as a new or older book. The restarted LIVE
  engine then approves an entry, though the operator's kill is recorded in the file it replaced and named in the
  ledger's last `risk_review` (`halt_state`). The loss check (`_lost`) covers only records the running process knows. The
  total halt and the kill command, which only the operator may end, are lost the same way. PROVEN by the xfail (both
  forms fail today). Proposed for Kai and Rowan: at start, read the newest `risk_review`'s `halt_state` from the
  mode's ledger, and treat any halt it names that the file does not hold (and no recorded release ends) as a problem
  (`HALT_STATE_UNREADABLE`) until the operator repairs the file. A design change on the money path, so not made here.
  - *2026-12-04, Kai (S14-P09), code fix, PROPOSED until Juno's review:* risk checks the halt file against the mode's
    ledger at every read (`velocity/risk/halt_history.py`): the halts every review's `halt_state` and every new
    `halt_event` record name, less those ended or released per the ledger. A missing one is `HALT_STATE_UNREADABLE`,
    every entry vetoed, exits approved. The strict xfail is removed: both cases pass, with tests in
    `test_halt_history_s14p09.py` (DATA_CONTRACTS §3 `halt_event`). Gate F's ruling stays the reviewers'.
- **F2 (P2, gap): extreme spread.** Risk reads daily bars and no quote, so no check sees a bid/ask spread. Today's
  bounds are tested: every PAPER and LIVE entry is a LIMIT valued at its limit, so a wide spread paid up to the limit
  stays inside the position cap and the planned loss; slippage is at least half a tick. Not bounded: the protective
  stop's own fill in a wide market (priced only at `stop_slippage_bps`) and an entry limit set far above the close.
  For Rowan: a decision on a spread or liquidity check (IBKR's free delayed quote at send time, `velocity.broker.gateway`,
  or `velocity.data.volume`, which has no per-bar reader for the engine yet). Until then §53's "extreme spread" is only
  partly met.
- **F3 (P3, contract for S13's reader).** Risk tells Velocity's orders apart by their role (`entry`, `exit`,
  `protective`). An order Velocity did not place must reach risk's exposure with another role: labelled `exit`, a
  FLATTEN would cancel it (`Risk.cancels`), and labelled `protective`, an exit could be stacked beside it. The new test
  pins the behaviour with a role of `foreign`; S13-P07's reader test should pin the label.

## 5. Suites run (2026-12-04)

- `.venv/bin/python -m pytest tests/velocity -q`: 3882 passed, 11 skipped, 2 xfailed (F1).
- `.venv/bin/python -m pytest tests -q --ignore=tests/velocity`: 402 passed, 2 skipped.
- `cd resources && ../.venv/bin/python -m pytest tests -q`: 292 passed, 1 skipped.
- `scripts/trello_sync.py --check`: backlog OK.
- `test_risk_s12p07.py` alone: 213 passed, 2 xfailed (F1).

No production code was changed. Nothing here connects to IBKR or sends an order; every account id is a fake.
