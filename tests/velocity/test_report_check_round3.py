"""S06-P08: the fixes after Juno's round-3 review of 2026-10-29 (Ellis).

S1 (the Sources quote the words a status rests on, never cut: Juno's 284-character probe), S2 (a field that never names
its term is marked, not downgraded), S4 (one test per surviving mutant: J06, J12, J14, J15, J16 to J18, J29 and J44),
S5 (the filing's matches that read as denials are counted, a hint only) and S6 (no report pattern for going concern,
which has no field). Every text is synthetic, or quoted from the review or the 2026-10-12 note.
"""

from __future__ import annotations

import pytest
from test_botdata import read
from test_report_check_fixes import AIRO_FILINGS, COMPANIES, airo_report, airo_store, script
from test_report_check_round2 import FILING, build, language

from velocity.research import report_check as rc

# Juno's S1 probe (round 3): 284 characters that affirm a $40M Cantor program, then deny any capacity beyond it at
# character 228, past the 200 characters the Sources used to show.
PROBE = ("$40M at-the-market program with Cantor Fitzgerald under the 2025 S-3 shelf: $12.4M sold through June 30, "
         "2026 at an average of $3.10 a share, leaving some $27.6M of stated capacity per the 10-Q's liquidity note and "
         "its exhibit. No ATM capacity beyond that was confirmed by the cutoff.")


def sources(text: str, term: str) -> str:
    """The Sources line for ``term`` in the script's output."""
    return next(line for line in text.splitlines() if line.startswith(f"  - {term}, "))


# ------------------------------------------------------------------ S1: the words a status rests on, never cut
def test_the_probe_is_the_one_juno_describes() -> None:
    assert (len(PROBE), PROBE.index("No ATM capacity beyond that was confirmed")) == (284, 228)
    assert "No ATM" not in PROBE[:200]  # what the Sources showed before the fix: no denial in sight


def test_the_sources_quote_the_whole_field_and_its_length() -> None:
    data = airo_report()
    data["capital_structure"]["atm_shelf"] = PROBE
    text, _ = build(data, AIRO_FILINGS)
    line = sources(text, "atm")
    assert line.startswith("  - atm, filing only (report says none): filing \"")
    # before the fix: the quote stopped at character 200, so the denial the status rests on was not shown
    assert line.endswith(f"report (capital_structure.atm_shelf, reads as none) \"{PROBE}\" (the whole field, 284 "
                         "characters)")
    assert f"Report's ATM/shelf text: \"{PROBE}\"" in text  # was cut at 160 characters


def test_a_both_whose_naming_words_lie_past_200_characters_is_quoted_whole() -> None:
    # the reverse case: the only words that name the term come late, so a cut quote would hide what "both" rests on
    field = ("Shelf: a 2025 S-3 for up to $150M of common stock, preferred stock, debt securities and units, effective "
             "through 2028, with no takedown before the June 30, 2026 balance sheet; then, in August, the board "
             "approved an ATM program of $25M with the same agent.")
    assert field.index("ATM") > 200
    data = airo_report()
    data["capital_structure"]["atm_shelf"] = field
    text, _ = build(data, AIRO_FILINGS)
    assert sources(text, "atm").endswith(f"report (capital_structure.atm_shelf) \"{field}\" (the whole field, "
                                         f"{len(field)} characters)")
    assert "| both, 1 match to read |" in text


def test_a_mention_in_the_reports_text_is_shown_whole_with_how_many_there_are() -> None:
    data = airo_report()
    data["capital_structure"]["notes"] = [
        "Going-concern language could return if the runway falls below a year at the current burn.",
        "Today no going-concern doubt is disclosed in the 10-Q; management expects the June cash to cover the next "
        "twelve months, per the liquidity paragraph of the MD&A.",
        "A going concern review is due with the 10-K in March."]
    shown = language(FILING, data)["going_concern"]
    assert (shown.report_mentions, shown.report_denials, shown.status) == (3, 1, "filing only (report says none)")
    assert len(shown.report_text) > 200 and "no going-concern doubt" in shown.report_text
    text, _ = build(data, AIRO_FILINGS)
    assert sources(text, "going_concern").endswith(
        f"report (report text, reads as none) {script.quote(shown.report_text)} (the report's text names it 3 times, "
        "1 reads as a denial; shown: the first denied one)")
    data["capital_structure"]["notes"] = data["capital_structure"]["notes"][:1]
    text, _ = build(data, AIRO_FILINGS)
    assert sources(text, "going_concern").endswith(
        "(the report's text names it 1 time, 0 read as denials; shown: the first one)")


def test_a_quote_stays_on_one_line() -> None:
    assert script.quote("  $50M ATM\nlaunched   Jan. 30\t2026 ") == '"$50M ATM launched Jan. 30 2026"'
    data = airo_report()
    data["capital_structure"]["atm_shelf"] = "$50M ATM\n- launched Jan. 30, 2026"  # a line break that reads as a list
    text, _ = build(data, AIRO_FILINGS)
    assert not any(line.startswith("- launched") for line in text.splitlines())
    assert sources(text, "atm").endswith('"$50M ATM - launched Jan. 30, 2026" (the whole field, 33 characters)')


def test_a_field_that_is_not_text_is_quoted_as_json() -> None:
    data = airo_report()
    data["capital_structure"]["atm_shelf"] = {"program": "$50M ATM", "active": True}
    text, _ = build(data, AIRO_FILINGS)
    assert "Report's ATM/shelf text: \"{\"program\": \"$50M ATM\", \"active\": true}\"" in text


# ------------------------------------------------------------------ S2: a field that never names its term
@pytest.mark.parametrize("field, term, value", [
    ("warrants_options_rsus", "warrants", "Options 4.1M and RSUs 1.2M outstanding."),  # Juno's probes
    ("atm_shelf", "atm", "S-3 shelf of $200M effective through 2027; no takedowns."),
    ("atm_shelf", "atm", "July 27 prospectus allows up to approximately $7.90M of common sales through Maxim."),
    ("convertibles", "convertibles", "6.0% senior notes due 2029 convert at $12.50 a share."),
])
def test_a_field_that_never_names_its_term_is_marked_not_downgraded(field: str, term: str, value: str) -> None:
    got = language(FILING, {"capital_structure": {field: value}})[term]
    assert (got.status, got.report_says_none, got.report_mentions) == ("both (field does not name it)", False, 0)
    assert script.language_cell(got) == "both (field does not name it), 1 match to read"
    alone = language("nothing to see", {"capital_structure": {field: value}})[term]
    assert alone.status == "report only (field does not name it)"


@pytest.mark.parametrize("field, term, value", [
    ("warrants_options_rsus", "warrants", "4.1M warrants at $11.50 outstanding."),
    ("atm_shelf", "atm", "$50M equity distribution agreement with the agent, $9M sold in May."),
    ("convertibles", "convertibles", "Convertible notes of $50M due 2029."),
])
def test_a_field_that_names_its_term_is_not_marked(field: str, term: str, value: str) -> None:
    got = language(FILING, {"capital_structure": {field: value}})[term]
    assert (got.status, got.report_mentions) == ("both", 1)


def test_the_reports_text_and_a_denial_are_never_marked() -> None:
    text_path = language(FILING, {"capital_structure": {"notes": ["4.1M warrants remain outstanding."]}})["warrants"]
    assert (text_path.status, text_path.where) == ("both", "report text")
    assert language(FILING, {"capital_structure": {"atm_shelf": "None"}})["atm"].status == \
        "filing only (report says none)"


def test_the_legend_explains_the_marks() -> None:
    text, _ = build(airo_report(), AIRO_FILINGS)
    assert "- *(field does not name it)*: added to *both* or *report only*" in text
    assert "- *(k of n read as denials)*:" in text
    assert "Sources quote each report field whole, with its length" in text


# ------------------------------------------------------------------ S4: one test per surviving mutant
def test_the_reports_text_shows_the_denied_mention_even_far_from_the_first() -> None:  # mutant J06
    filler = "The runway covers the plan through 2027 on the base case, with the June cash and the credit line. " * 3
    data = {"risks": ["Going-concern language could return if the runway falls below a year.", filler,
                      "Today no going-concern doubt is disclosed in the 10-Q."]}
    got = language(FILING, data)["going_concern"]
    assert "no going-concern doubt" in got.report_text and "could return" not in got.report_text


def test_a_denial_in_the_clause_before_the_term_does_not_count() -> None:  # mutant J12
    data = {"capital_structure": {"atm_shelf": "S-3 shelf: no takedown yet; the ATM program sold $9M in May."}}
    got = language(FILING, data)["atm"]
    assert (got.status, got.report_says_none) == ("both", False)


def test_one_report_string_does_not_run_into_the_next() -> None:  # mutant J14
    # the report's strings are joined with " | ", which ends a clause: "not" belongs to the first string
    data = {"risks": ["Funding is not a concern", "warrants were issued in May"]}
    got = language(FILING, data)["warrants"]
    assert (got.status, got.where, got.report_says_none) == ("both", "report text", False)


@pytest.mark.parametrize("value", ["The company has not used its $7.90M ATM program.",  # "." inside a number
                                   "The company has not used S-3/ATM capacity."])  # "/" inside a word
def test_a_dot_in_a_number_or_a_slash_does_not_end_a_clause(value: str) -> None:  # mutant J15
    got = language(FILING, {"capital_structure": {"atm_shelf": value}})["atm"]
    assert got.status == "filing only (report says none)", value


@pytest.mark.parametrize("field, term, value", [
    ("atm_shelf", "atm", "The company has never used an ATM program."),  # mutant J16
    ("warrants_options_rsus", "warrants", "Financed without warrants or preferred stock."),  # mutant J17
    ("atm_shelf", "atm", "Remaining ATM capacity: nil."),  # mutant J18
    ("atm_shelf", "atm", "Remaining ATM capacity: n/a"),  # mutant J18
    ("warrants_options_rsus", "warrants", "Outstanding warrants: N/A"),
])
def test_never_without_nil_and_na_near_the_term_are_denials(field: str, term: str, value: str) -> None:
    # none of these starts with a denial, so only the near rule can read it
    assert not rc._STARTS_DENIAL.match(value)
    got = language(FILING, {"capital_structure": {field: value}})[term]
    assert (got.status, got.report_denials) == ("filing only (report says none)", 1), value


@pytest.mark.parametrize("value", ["Convertible notes: none outstanding.", "Exchangeable notes: none."])
def test_the_near_rule_reads_a_convertibles_field(value: str) -> None:  # mutant J29
    got = language(FILING, {"capital_structure": {"convertibles": value}})["convertibles"]
    assert (got.status, got.report_mentions, got.report_denials) == ("filing only (report says none)", 1, 1)


@pytest.mark.parametrize("text, hits", [("the convertible senior secured subordinated notes", 1),  # three words between
                                        ("shares convertible at any time into notes", 0)])  # four words between
def test_three_words_at_most_between_convertible_and_its_instrument(text: str, hits: int) -> None:  # mutant J44
    assert language(text, {})["convertibles"].filing_hits == hits, text


def test_a_denial_four_long_words_away_still_counts() -> None:  # the REACH window is wide enough
    data = {"capital_structure": {"atm_shelf": "Management has not authorized any additional ATM program."}}
    assert language(FILING, data)["atm"].status == "filing only (report says none)"


# ------------------------------------------------------------------ S5: the filing's own denials, counted
# Juno's four filing denials (round 3, S5): each counts as a match, and each reads as a denial.
FILING_DENIALS = ("We have no outstanding non-convertible senior notes. The Company has no warrants outstanding. "
                  "Management concluded that substantial doubt about the Company's ability to continue as a going "
                  "concern does not exist. We have not entered into any at-the-market offering program.")


def test_the_filings_denials_are_counted_and_shown() -> None:
    data = {"capital_structure": {"atm_shelf": "None", "convertibles": "None", "warrants_options_rsus": "None"},
            "risks": ["No going-concern doubt is disclosed."]}
    got = language(FILING_DENIALS, data)
    assert {t: (x.filing_hits, x.filing_denials) for t, x in got.items()} == {
        "going_concern": (1, 1), "convertibles": (1, 1), "warrants": (1, 1), "atm": (1, 1)}
    for x in got.values():  # the status does not change: it is a hint that both sides may agree there are none
        assert script.language_cell(x) == "filing only (report says none), 1 match to read (1 of 1 reads as a denial)"


def test_an_affirming_filing_has_no_denials_and_its_cell_is_unchanged() -> None:
    got = language(FILING, {"capital_structure": {"atm_shelf": "$50M ATM launched Jan. 30, 2026"}})
    assert [x.filing_denials for x in got.values()] == [0, 0, 0, 0]
    assert script.language_cell(got["atm"]) == "both, 1 match to read"


@pytest.mark.parametrize("text, cell", [
    ("We issued warrants in March. No warrants were exercised. The warrants expire in 2031.",
     "filing only, 3 matches to read (1 of 3 reads as a denial)"),
    ("We issued warrants in March. No warrants were exercised. There were no warrants left.",
     "filing only, 3 matches to read (2 of 3 read as denials)"),
])
def test_some_of_the_filings_matches_read_as_denials(text: str, cell: str) -> None:
    assert script.language_cell(language(text, {})["warrants"]) == cell


def test_a_denial_deep_in_a_long_filing_is_found() -> None:
    text = "Revenue grew in every segment. " * 20000 + "The Company has no warrants outstanding."
    got = language(text, {})["warrants"]
    assert (got.filing_hits, got.filing_denials) == (1, 1)


def test_the_script_shows_the_filings_denials() -> None:
    doc = "<p>The Company has no warrants outstanding.</p>"
    text = script.build([read(airo_report())], airo_store(), COMPANIES, lambda cik: AIRO_FILINGS, lambda cik, f: doc)
    assert "| filing only, 1 match to read (1 of 1 reads as a denial) |" in text


# ------------------------------------------------------------------ S6: hygiene
def test_every_report_field_has_a_term_pattern_and_going_concern_has_neither() -> None:
    assert set(rc.REPORT_TERMS) == {t for t, field in rc.REPORT_FIELDS.items() if field}
    assert rc.REPORT_FIELDS["going_concern"] is None and "going_concern" not in rc.REPORT_TERMS
