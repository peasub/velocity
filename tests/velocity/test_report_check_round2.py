"""S06-P08: the fixes after Juno's round-2 review of 2026-10-29 (Ellis).

R2-1 (a report's denial must not read as a mention), finding 2 (a 40-F's exhibits are not read), finding 3 (tests for
the surviving mutants R15/R15b, R11, R17, R06, C04, R39 and the optional R19, R22, R24, R28, R37b, R45, M20b, F02, C05,
C06), finding 4 (pattern gaps), finding 5 (424B3 and 424B7 are not sales) and finding 6 (a periodic report accepted
after the report's evidence cutoff). Every number is synthetic; the report texts in R2-1 are the four quoted in
``docs/research/REPORT_NUMBERS_CHECK_2026-10-12.md`` (Sources) and the denials Juno probed.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest
from test_botdata import read
from test_report_check_fixes import (AIRO_FILINGS, AS_OF, CASH, COMPANIES, DOC, EARLY, RFC, SHARES, airo_report,
                                     airo_store, fact, figures, filing, history, script, store)

from velocity.data.sources.sec import Filing
from velocity.research import report_check as rc

UTC = dt.timezone.utc
D = dt.date

# A filing that has all four kinds of language, one match each.
FILING = ("On January 30, 2026 we entered into an equity distribution agreement with the agent. These conditions raise "
          "substantial doubt about our ability to continue as a going concern. In 2024 we issued 6.0% convertible "
          "senior notes due 2029. We also issued warrants to purchase 1,000,000 shares.")

# The reports' ATM texts as the 2026-10-12 note quotes them (Sources). The first four deny an ATM in some form.
DENIALS = {
    "ABUS": "No current ATM financing requirement is assumed in the run; settlement-derived capital and reduced burn "
            "materially reduce near-term external-funding dependence.",
    "AIRO": "No active incremental ATM confirmed by the evidence cutoff; recheck prospectus/filings before capital "
            "deployment.",
    "ARRY": "No active ATM was used as a current funding assumption in this run; no active common ATM was "
            "independently verified before the source cutoff.",
    "PACB": "Not relied upon in the frozen scoring evidence; no unverified ATM capacity was used as an analytical "
            "input.",
}
MENTIONS = {
    "ATLX": "2025 Form S-3/ATM permits additional common issuance; 2.185M shares raised $11.3M net in H1 2026. "
            "Remaining capacity after June 30 was not independently reconst",
    "CODX": "July 27 prospectus allows up to approximately $7.90138300000000004530420483206398785114288330078125M of "
            "common sales through Maxim at a 3% commission, subject t",
    "DFLI": "$50M ATM launched Jan. 30, 2026; $0.829M net sold in H1 plus ~$0.148M after quarter through Aug. 11 "
            "disclosure. Program remains a material financing channel.",
    "TLX": "Telix has financing capacity including prior ATM/convertible structures; this run does not treat unused "
           "capacity as issued shares. Exact post-transaction future",
    "UMAC": "ATM was used in May 2026 to sell 2.0M shares at $30 for $60M gross / ~$58.2M net; remaining capacity was "
            "not reconstructed in this run.",
}


def language(text: str, data: dict) -> dict[str, rc.Language]:
    return {x.term: x for x in rc.dilution_language(text, data)}


# ------------------------------------------------------------------ R2-1: a report's "no" is not a mention
@pytest.mark.parametrize("ticker", sorted(DENIALS))
def test_the_four_quoted_atm_denials_read_as_report_says_none(ticker: str) -> None:
    atm = language(FILING, {"capital_structure": {"atm_shelf": DENIALS[ticker]}})["atm"]
    assert atm.status == "filing only (report says none)"  # before the fix: "both", which reads as covered
    assert (atm.report_says_none, atm.where, atm.report_text) == (True, "capital_structure.atm_shelf", DENIALS[ticker])
    assert script.language_cell(atm) == "filing only (report says none), 1 match to read"


@pytest.mark.parametrize("ticker", sorted(MENTIONS))
def test_the_five_quoted_atm_texts_that_affirm_one_still_read_as_both(ticker: str) -> None:
    # TLX's "does not", ATLX's and UMAC's "not" stand in another clause than "ATM". CODX's text describes its sales
    # through Maxim without naming an ATM: since Juno's round-3 review (S2) that "both" is marked, never downgraded
    atm = language(FILING, {"capital_structure": {"atm_shelf": MENTIONS[ticker]}})["atm"]
    expected = "both (field does not name it)" if ticker == "CODX" else "both"
    assert (atm.status, atm.report_says_none) == (expected, False)


def test_none_for_convertibles_reads_as_report_says_none() -> None:
    got = language(FILING, {"capital_structure": {"convertibles": "None"}})["convertibles"]
    assert (got.filing_hits, got.status) == (1, "filing only (report says none)")
    assert "6.0% convertible senior notes due 2029" in got.filing_snippet


def test_a_going_concern_denial_in_the_reports_text_reads_as_report_says_none() -> None:
    data = {"risks": [{"text": "No going-concern doubt is disclosed."}]}
    got = language(FILING, data)["going_concern"]
    assert (got.status, got.where, got.report_text) == ("filing only (report says none)", "report text",
                                                        "No going-concern doubt is disclosed.")
    no_doubt = {"summary": "There is no substantial doubt about the company's ability to continue as a going concern."}
    assert language(FILING, no_doubt)["going_concern"].status == "filing only (report says none)"


@pytest.mark.parametrize("value", ["N/A", "n/a", "Nil.", "none disclosed", "Nothing in the filings reviewed", "—",
                                   "-", False, 0, ["None"], "Warrants: none outstanding",
                                   "Outstanding warrants were not verified in this run"])
def test_other_denials_of_a_field(value: object) -> None:
    got = language(FILING, {"capital_structure": {"warrants_options_rsus": value}})["warrants"]
    assert got.status == "filing only (report says none)", value


def test_a_denial_with_no_filing_match_reads_neither_report_says_none() -> None:
    got = language("nothing to see", {"capital_structure": {"atm_shelf": DENIALS["ABUS"]}})["atm"]
    assert got.status == "neither (report says none)"


@pytest.mark.parametrize("field, denied", [("ATM a b c no", True), ("ATM a b c d no", False),
                                           ("x no a b c ATM", True), ("x no a b c d ATM", False)])
def test_a_denial_counts_within_four_words_of_the_term(field: str, denied: bool) -> None:
    assert language(FILING, {"capital_structure": {"atm_shelf": field}})["atm"].report_says_none is denied


def test_an_affirmation_with_a_not_five_words_on_is_a_mention() -> None:
    data = {"capital_structure": {"atm_shelf": "Our $50M ATM program sold shares in May but has not been exhausted."}}
    assert language(FILING, data)["atm"].status == "both"


def test_a_no_in_another_clause_is_not_a_denial_of_the_term() -> None:
    data = {"capital_structure": {"atm_shelf": "The $50M ATM program remains active; no other financing is planned."}}
    assert language(FILING, data)["atm"].status == "both"


def test_one_denied_mention_in_the_reports_text_is_enough_and_is_the_text_shown() -> None:
    data = {"risks": ["Going-concern language could return if the runway falls below a year.",
                      "Today no going-concern doubt is disclosed in the 10-Q."]}
    got = language(FILING, data)["going_concern"]
    assert got.status == "filing only (report says none)" and "no going-concern doubt" in got.report_text
    affirm = language(FILING, {"risks": data["risks"][:1]})["going_concern"]
    assert (affirm.status, affirm.report_says_none) == ("both", False)


def test_the_reports_field_wins_over_its_text() -> None:  # mutant R22
    data = {"capital_structure": {"atm_shelf": "$50M ATM launched Jan. 30, 2026"},
            "risks": ["No ATM program is assumed in the base case."]}
    got = language(FILING, data)["atm"]
    assert (got.status, got.where) == ("both", "capital_structure.atm_shelf")
    denial_first = {"capital_structure": {"atm_shelf": "None"}, "risks": ["The ATM program was used in May."]}
    assert language(FILING, denial_first)["atm"].status == "filing only (report says none)"


def test_an_empty_list_says_nothing() -> None:  # mutant R19
    got = language(FILING, {"capital_structure": {"warrants_options_rsus": [], "atm_shelf": {}}})
    assert (got["warrants"].status, got["warrants"].where, got["warrants"].report_text) == ("filing only", "", "")
    assert got["atm"].status == "filing only"


def test_every_match_is_counted() -> None:  # mutant R24
    text = "We issued warrants in March. The warrants expire in 2031. Pre-funded warrants were exercised."
    got = language(text, {})["warrants"]
    assert got.filing_hits == 3 and script.language_cell(got) == "filing only, 3 matches to read"


# ------------------------------------------------------------------ finding 3 and 4: the filing's patterns
@pytest.mark.parametrize("text", [
    "In 2024 we issued 6.0% convertible senior notes due 2029.",  # mutants R15 and R15b
    "the 2027 convertible notes",
    "a convertible promissory note",
    "Series A convertible preferred stock",
    "ASU 2020-06 simplifies the accounting for convertible debt instruments",  # boilerplate: text to read
    "the convertible senior secured notes",  # finding 4: up to three words between
    "a convertible loan from the lender",
    "the exchangeable senior notes due 2030",
])
def test_convertible_language_is_found(text: str) -> None:
    assert language(text, {})["convertibles"].filing_hits == 1, text


@pytest.mark.parametrize("text", ["the preferred shares are convertible into common stock at the holder's option",
                                  "a convertible arbitrage fund", "convertible"])
def test_convertible_without_an_instrument_nearby_is_not_found(text: str) -> None:
    assert language(text, {})["convertibles"].filing_hits == 0, text


@pytest.mark.parametrize("text", ["The Company represents and warrants that it complies.",
                                  "Each party represent and warrant that it has authority.",
                                  "The Purchaser Represents And Warrants as follows."])
def test_represent_and_warrant_is_not_a_warrant(text: str) -> None:  # finding 4
    assert language(text, {})["warrants"].filing_hits == 0, text


def test_going_concern_is_found_in_either_order() -> None:  # mutant R11
    text = "Management's going concern evaluation found conditions that raise substantial doubt."
    assert language(text, {})["going_concern"].filing_hits == 1


@pytest.mark.parametrize("text", ["Under our ATM program we sold 2,000,000 shares.", "the ATM offering",
                                  "the ATM sales agreement with the agent", "our ATM facility"])
def test_atm_followed_by_its_instrument_is_found(text: str) -> None:  # mutant R17
    assert language(text, {})["atm"].filing_hits == 1, text


def test_atm_alone_in_a_filing_is_not_found() -> None:
    assert language("Cash withdrawals at the ATM network rose.", {})["atm"].filing_hits == 0


# ------------------------------------------------------------------ finding 3: newest by time, never by accession
def test_the_newest_periodic_report_is_the_latest_accepted_not_the_largest_accession() -> None:  # mutant R06
    # ARRY's own pair (the 2026-10-12 note's Sources): its own 10-K, and a later 10-Q from a filing agent whose
    # accession prefix is smaller
    k = Filing("0001820721-26-000008", "10-K", D(2026, 3, 2), dt.datetime(2026, 3, 2, 21, 5, tzinfo=UTC), (), "k.htm")
    q = Filing("0001628280-26-053517", "10-Q", D(2026, 8, 7), dt.datetime(2026, 8, 7, 20, 10, tzinfo=UTC), (), "q.htm")
    assert q.accession < k.accession
    assert rc.latest_periodic([k, q], AS_OF) is q and rc.latest_periodic([q, k], AS_OF) is q


# ------------------------------------------------------------------ finding 3: the revenue and cash paths
def test_a_merged_figure_that_is_stale_is_not_used() -> None:  # mutant R39
    # the should-fix-3 tag switch two years earlier: the merge ends 2024-06-30, 830 days before the report
    old = (fact("Revenues", D(2023, 1, 1), D(2023, 12, 31), "100", "10-K"),
           fact("Revenues", D(2023, 1, 1), D(2023, 6, 30), "40", "q2-23"),
           fact(RFC, D(2024, 1, 1), D(2024, 6, 30), "80", "q2-24"),
           fact(RFC, D(2023, 1, 1), D(2023, 6, 30), "40", "q2-24"))
    f = figures(store(*old), {"fundamentals": {"revenue_ttm": 140}})["revenue_ttm"]
    assert (f.filing, f.source, f.diff_pct) == (None, "no recent twelve months tagged", None)


def test_a_later_revenue_period_makes_a_year_older_even_when_a_cash_date_exists() -> None:  # mutant R37b
    # cash at Dec. 31, 2025 and FY2025 end on one day; a newer tag's H1 2026 shows a later period exists
    s = store(fact(CASH, None, D(2025, 12, 31), "5"), fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100"),
              fact(RFC, D(2026, 1, 1), D(2026, 6, 30), "70"))
    f = figures(s, {"fundamentals": {"revenue_ttm": 100}})["revenue_ttm"]
    assert (f.filing, f.caveat, f.diff_pct) == (Decimal(100), "older period (the filings reach 2026-06-30)", None)


def test_a_ten_month_period_is_not_the_prior_fiscal_year_either() -> None:  # mutant M20b
    # H1 2026 = 70, a transition period Mar. 1 to Dec. 31, 2025 (306 days) = 80, H1 2025 = 50: no twelve months
    assert rc.ttm(history(fact("Revenues", D(2026, 1, 1), D(2026, 6, 30), "70"),
                          fact("Revenues", D(2025, 3, 1), D(2025, 12, 31), "80"),
                          fact("Revenues", D(2025, 1, 1), D(2025, 6, 30), "50"))) is None


def test_two_values_on_the_investment_line_are_not_added_up() -> None:  # mutant R45
    s = store(fact(CASH, None, D(2026, 6, 30), "100", "q2"),
              fact("ShortTermInvestments", None, D(2026, 6, 30), "10", "q2"),
              fact("ShortTermInvestments", None, D(2026, 6, 30), "20", "q2"))
    f = figures(s, {"market_snapshot": {"cash_and_investments": 110}})["cash"]
    assert (f.filing, f.diff_pct) == (None, None)
    assert f.caveat == "several values on one date (ShortTermInvestments: 10, 20)"


def test_two_filings_known_at_one_moment_are_not_mixed() -> None:  # mutant F02
    # neither has an acceptance time, so both count from the same instant; the larger accession is the newer version,
    # as in fact_history, and its one value is compared
    same = dt.datetime(2026, 8, 14, 4, tzinfo=UTC)
    s = store(fact(SHARES, None, D(2026, 8, 10), "1000", "acc-1", same, unit="shares"),
              fact(SHARES, None, D(2026, 8, 10), "1250", "acc-2", same, unit="shares"))
    f = figures(s, {"market_snapshot": {"shares_basic": 1250}})["shares"]
    assert (f.filing, f.caveat, f.diff_pct) == (Decimal(1250), "", 0)


# ------------------------------------------------------------------ finding 5: financing kinds
def test_resales_and_supplements_are_not_sales_and_the_other_forms_are_listed() -> None:
    for form in ("424B3", "424B7"):
        assert rc.financing_kind(filing(form)) == "resale or supplement", form
    for form in ("S-11", "S-11/A", "S-11MEF", "N-2", "N-2/A", "N-2ASR", "N-2MEF"):
        assert rc.financing_kind(filing(form)) == "registration", form
    assert rc.financing_kind(filing("8-K", items=("1.01", "9.01"))) is None  # a material agreement of any kind
    assert rc.financing_kind(filing("8-K", items=("2.03", "3.02"))) == "sale"  # mutant R28
    fs = [filing("424B3", D(2026, 6, 1)), filing("424B5", D(2026, 6, 2))]
    assert [f.form for f in rc.financing(fs, AS_OF)] == ["424B3", "424B5"]
    assert script.financing_cell(fs) == ("sale 1 (latest 424B5 2026-06-02); "
                                         "resale or supplement 1 (latest 424B3 2026-06-01)")


# ------------------------------------------------------------------ the script: findings 2 and 6, C04, C05, C06
def build(report_data: dict, filings: list[Filing], runs: list[str] | None = None,
          extra: list | None = None) -> tuple[str, list]:
    asked: list = []
    docs = {"airo-20260630.htm": DOC, "airo-40f.htm": DOC}
    text = script.build([read(report_data)] + (extra or []), airo_store(), COMPANIES, lambda cik: filings,
                        lambda cik, f: (asked.append(f.primary_document), docs.get(f.primary_document))[1], runs)
    return text, asked


def test_a_periodic_report_after_the_evidence_cutoff_is_marked() -> None:  # finding 6
    data = airo_report()
    data["run"]["source_cutoff_utc"] = "2026-08-01T00:00:00Z"  # before the 10-Q's acceptance, 2026-08-13 20:05 UTC
    text, _ = build(data, AIRO_FILINGS)
    assert "| AIRO | 10-Q 2026-08-13 `10-Q-2026-08-13-` (after the report's evidence cutoff) | filing only, " in text
    on_time, _ = build(airo_report(), AIRO_FILINGS)  # cutoff 2026-10-07 23:59:59 UTC
    assert "evidence cutoff) |" not in on_time
    assert "| AIRO | 10-Q 2026-08-13 `10-Q-2026-08-13-` | filing only, " in on_time
    # by its acceptance time, not its filing day: accepted 20:05 UTC, so public before a cutoff at 20:05 that day
    for cutoff, marked in (("2026-08-13T20:05:00Z", False), ("2026-08-13T20:04:59Z", True)):
        data["run"]["source_cutoff_utc"] = cutoff
        assert ("(after the report's evidence cutoff)" in build(data, AIRO_FILINGS)[0]) is marked, cutoff


def test_a_40f_is_not_checked_because_its_content_is_in_exhibits() -> None:  # finding 2
    fs = [filing("40-F", D(2026, 3, 20), accepted=EARLY, doc="airo-40f.htm")]
    text, asked = build(airo_report(), fs)
    assert ("| AIRO | 40-F 2026-03-20 `40-F-2026-03-20-`: exhibits not read | not checked | not checked | not checked "
            "| not checked |") in text
    assert asked == []  # the wrapper is never fetched


def test_the_legend_says_a_match_is_text_to_read() -> None:
    text, _ = build(airo_report(), AIRO_FILINGS)
    assert "Every cell is text to read, not a finding" in text and "*(report says none)*" in text
    assert "not found in the filing's main document" in text


def test_the_sources_quote_a_denial_as_one() -> None:
    data = airo_report()
    data["capital_structure"]["atm_shelf"] = DENIALS["AIRO"]
    text, _ = build(data, AIRO_FILINGS)
    assert "| filing only (report says none), 1 match to read |" in text
    assert ("  - atm, filing only (report says none): filing \"" in text
            and f"report (capital_structure.atm_shelf, reads as none) \"{DENIALS['AIRO']}\"" in text)


def test_6ks_are_listed_to_read() -> None:  # mutant C05
    text, _ = build(airo_report(), AIRO_FILINGS + [filing("6-K", D(2026, 9, 1))])
    assert "; 6-K to read 1 (latest 6-K 2026-09-01) |" in text


def test_runs_never_takes_a_broken_report() -> None:  # mutant C06
    broken = airo_report()
    broken["run"]["run_id"] = "20261009T000000Z_AIRO_S2601"
    broken["scores"]["gem_score_0_100"] = 150  # out of range: an error, so the report is rejected
    bad = read(broken)
    assert not bad.ok
    text, _ = build(airo_report(), AIRO_FILINGS, runs=["20261009T000000Z_AIRO_S2601"], extra=[bad])
    assert "run `20261009T000000Z_AIRO_S2601` is not a usable report in the archive: not compared" in text
    assert "| AIRO | 2026-10-" not in text


def test_the_store_is_opened_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # mutant C04
    opened: list = []

    class Store:
        def __init__(self, path: str, read_only: bool = False) -> None:
            opened.append((path, read_only))

        def close(self) -> None:
            opened.append("closed")

    monkeypatch.setattr(script, "FundamentalsStore", Store)
    monkeypatch.setattr(script.sec, "user_agent", lambda: "Velocity research test@example.org")
    monkeypatch.setattr(script.sec, "SecClient", lambda *a, **k: object())
    monkeypatch.setattr(script.sec, "companies", lambda client: {})
    db = tmp_path / "fundamentals.duckdb"
    assert script.main(["--archive", str(tmp_path), "--db", str(db)]) == 0
    assert opened == [(str(db), True), "closed"]
