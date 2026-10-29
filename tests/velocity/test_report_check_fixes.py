"""S06-P08: the fixes after Juno's review of 2026-10-15 (Ellis, 2026-10-29).

Should-fix 3 (an older year after a revenue tag switch), 5 (financing filings by kind), 6 (why the report has no
number; a report without a company name), 7 (two share classes on one date), note 9 (the stale edge in any zone),
mutants M10 and M20, and must-fix 2 (going-concern, convertible, warrant and ATM language in the newest periodic
report). Every number here is synthetic and every expected value is worked out by hand in the test.
"""

from __future__ import annotations

import copy
import datetime as dt
import importlib.util
import io
import json
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from test_botdata import airo, read

from velocity.data.fundamentals import FundamentalsStore
from velocity.data.sources import sec
from velocity.data.sources.sec import Fact, Filing
from velocity.research import report_check as rc

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
NY = ZoneInfo("America/New_York")
D = dt.date
CIK = 42
AS_OF = dt.datetime(2026, 10, 8, 1, 25, tzinfo=UTC)  # a report's generated_at
EARLY = dt.datetime(2026, 8, 13, 20, 5, tzinfo=UTC)  # long before the report
SHARES = "EntityCommonStockSharesOutstanding"
CASH = "CashAndCashEquivalentsAtCarryingValue"
RFC = "RevenueFromContractWithCustomerExcludingAssessedTax"


def fact(concept: str, start: dt.date | None, end: dt.date, value: str, acc: str = "a", known: dt.datetime = EARLY,
         unit: str = "USD", cik: int = CIK) -> Fact:
    taxonomy = "dei" if concept == SHARES else "us-gaap"
    return Fact(cik, taxonomy, concept, unit, start, end, Decimal(value), "10-Q", None, None, acc, known)


def store(*facts: Fact) -> FundamentalsStore:
    s = FundamentalsStore()
    s.add_facts(list(facts))  # one batch, as scripts/load_sec.py loads a company
    return s


def figures(s: FundamentalsStore, data: dict | None = None, as_of: dt.datetime = AS_OF) -> dict[str, rc.Figure]:
    return {f.name: f for f in rc.check(data or {}, s, CIK, as_of)}


def history(*facts: Fact) -> list[tuple]:
    return store(*facts).fact_history(CIK, "Revenues", AS_OF, "USD")


# ------------------------------------------------------------------ should-fix 3: a revenue tag switch
# Juno's probe: FY2025 (100) and H1 2025 (40) under "Revenues"; H1 2026 (80) and its H1 2025 comparative (40) under
# the newer tag. Neither tag alone has the three pieces of the year to date formula.
SWITCH = (fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100", "10-K"),
          fact("Revenues", D(2025, 1, 1), D(2025, 6, 30), "40", "q2-25"),
          fact(RFC, D(2026, 1, 1), D(2026, 6, 30), "80", "q2-26"),
          fact(RFC, D(2025, 1, 1), D(2025, 6, 30), "40", "q2-26"))


def test_after_a_tag_switch_the_tags_are_merged_when_they_agree_on_a_shared_period() -> None:
    f = figures(store(*SWITCH), {"fundamentals": {"revenue_ttm": 140}})["revenue_ttm"]
    # 80 (H1 2026, new tag) + 100 (FY2025, old tag) - 40 (H1 2025, the same under both tags) = 140, to June 30, 2026
    assert (f.filing, f.period_end, f.label, f.caveat) == (Decimal(140), D(2026, 6, 30), "INFERRED", "")
    assert f.diff_pct == 0 and not f.flagged  # before the fix: 140 against FY2025's 100, +40.0% FLAG
    assert "merged (they agree on 1 shared period)" in f.source


def test_an_older_year_after_a_tag_switch_is_shown_but_never_compared() -> None:
    disagree = SWITCH[:3] + (fact(RFC, D(2025, 1, 1), D(2025, 6, 30), "41", "q2-26"),)  # no merge: 40 is not 41
    f = figures(store(*disagree), {"fundamentals": {"revenue_ttm": 140}})["revenue_ttm"]
    assert (f.filing, f.period_end, f.label) == (Decimal(100), D(2025, 12, 31), "PROVEN")  # FY2025, the old tag
    assert f.caveat == "older period (the filings reach 2026-06-30)"
    assert f.diff_pct is None and not f.flagged


def test_twelve_months_older_than_the_newest_balance_sheet_are_not_compared() -> None:
    """A third tag holds the newest quarters: the June balance sheet shows that FY2025 is not the latest year."""
    s = store(fact(CASH, None, D(2026, 6, 30), "5"), fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100"))
    f = figures(s, {"fundamentals": {"revenue_ttm": 140}})["revenue_ttm"]
    assert f.caveat == "older period (the filings reach 2026-06-30)" and f.diff_pct is None and not f.flagged


def test_on_one_end_a_single_tag_wins_over_the_merge() -> None:
    s = store(fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100"), fact(RFC, D(2026, 1, 1), D(2026, 6, 30), "70"),
              fact(RFC, D(2025, 1, 1), D(2025, 12, 31), "100"), fact(RFC, D(2025, 1, 1), D(2025, 6, 30), "50"))
    f = figures(s)["revenue_ttm"]
    assert (f.filing, f.label, f.caveat) == (Decimal(120), "PROVEN", "") and f.source.startswith(RFC + " ")


def test_merge_needs_two_tags_that_share_a_period_and_agree_on_it() -> None:
    fy = (D(2025, 1, 1), D(2025, 12, 31), Decimal(100), "10-K", "k", AS_OF)
    h1 = (D(2026, 1, 1), D(2026, 6, 30), Decimal(80), "10-Q", "q", AS_OF)
    fy_again = (D(2025, 1, 1), D(2025, 12, 31), Decimal(100), "10-Q", "q", AS_OF)
    assert rc.merge([[fy, h1]]) is None  # one tag
    assert rc.merge([[fy], [h1]]) is None  # nothing shared: the tags may measure different things
    assert rc.merge([[fy], [h1, fy_again[:2] + (Decimal(101),) + fy_again[3:]]]) is None  # they disagree
    assert rc.merge([[fy], [h1, fy_again]]) == ([fy, h1], 1)  # the first tag's row is kept


# ------------------------------------------------------------------ should-fix 6: why the report has no number
@pytest.mark.parametrize("snapshot, note", [({"shares_basic": "140"}, 'text "140"'), ({"shares_basic": None}, "null"),
                                            ({}, "missing"), ({"shares_basic": True}, "not a number (bool)")])
def test_the_report_side_says_why_it_has_no_number(snapshot: dict, note: str) -> None:
    s = store(fact(SHARES, None, D(2026, 8, 10), "140", unit="shares"))
    f = figures(s, {"market_snapshot": snapshot})["shares"]
    assert (f.report, f.report_note, f.diff_pct) == (None, note, None)


def test_a_json_number_has_no_note() -> None:
    f = figures(store(fact(SHARES, None, D(2026, 8, 10), "140", unit="shares")),
                {"market_snapshot": {"shares_basic": 140}})["shares"]
    assert (f.report, f.report_note, f.diff_pct) == (Decimal(140), "", 0)


# ------------------------------------------------------------------ should-fix 7: two share classes on one date
@pytest.mark.parametrize("order", [("1000", "250"), ("250", "1000")])
def test_two_share_classes_on_one_cover_date_are_shown_but_not_compared(order: tuple[str, str]) -> None:
    s = store(*(fact(SHARES, None, D(2026, 8, 10), v, "q2", unit="shares") for v in order))
    f = figures(s, {"market_snapshot": {"shares_basic": 1000}})["shares"]
    assert (f.filing, f.period_end, f.diff_pct, f.flagged) == (None, D(2026, 8, 10), None, False)
    assert f.caveat == "several values on one date (EntityCommonStockSharesOutstanding: 250, 1000)"
    assert s.fact_values(CIK, SHARES, AS_OF, "shares", None, D(2026, 8, 10)) == [Decimal(250), Decimal(1000)]


def test_a_later_filing_with_one_value_is_compared_again() -> None:
    s = store(fact(SHARES, None, D(2026, 8, 10), "1000", "q2", unit="shares"),
              fact(SHARES, None, D(2026, 8, 10), "250", "q2", unit="shares"),
              fact(SHARES, None, D(2026, 8, 10), "1250", "q2-a", dt.datetime(2026, 9, 1, tzinfo=UTC), unit="shares"))
    assert figures(s)["shares"].filing == Decimal(1250) and figures(s)["shares"].caveat == ""
    before = figures(s, as_of=dt.datetime(2026, 8, 20, tzinfo=UTC))["shares"]  # the amendment was not public yet
    assert before.filing is None and before.caveat.startswith("several values on one date")
    with pytest.raises(ValueError):
        s.fact_values(CIK, SHARES, AS_OF.replace(tzinfo=None), "shares", None, D(2026, 8, 10))


def test_two_values_for_cash_on_one_date_are_not_added_up() -> None:
    s = store(fact(CASH, None, D(2026, 6, 30), "100", "q2"), fact(CASH, None, D(2026, 6, 30), "40", "q2"))
    f = figures(s, {"market_snapshot": {"cash_and_investments": 100}})["cash"]
    assert (f.filing, f.diff_pct) == (None, None) and f.caveat.startswith("several values on one date")


# ------------------------------------------------------------------ note 9 and mutants M10, M20
def test_the_stale_edge_is_the_same_instant_in_any_zone() -> None:
    # AS_OF is 2026-10-08 01:25 UTC, which is 2026-10-07 21:25 in New York. 2025-09-02 is 401 days before the UTC
    # date: stale. Read with the New York date it was 400 days, so it was used before the fix.
    s = store(fact(SHARES, None, D(2025, 9, 2), "5", unit="shares"))
    assert figures(s, as_of=AS_OF.astimezone(NY))["shares"].filing is None
    assert figures(s, as_of=AS_OF)["shares"].filing is None


def test_the_prior_fiscal_year_is_the_one_that_ends_just_before_the_year_to_date() -> None:
    # H1 2026 = 70, FY2025 = 100, H1 2025 = 50: 70 + 100 - 50 = 120. A twelve-month period to Mar 31, 2026 (999: the
    # old fiscal year of a company that moved to calendar years) ends later than FY2025, but not before the year to
    # date, so it is never the prior year (mutant M10 took it).
    got = rc.ttm(history(fact("Revenues", D(2026, 1, 1), D(2026, 6, 30), "70"),
                         fact("Revenues", D(2025, 1, 1), D(2025, 12, 31), "100"),
                         fact("Revenues", D(2025, 4, 1), D(2026, 3, 31), "999"),
                         fact("Revenues", D(2025, 1, 1), D(2025, 6, 30), "50")))
    assert got[:2] == (Decimal(120), D(2026, 6, 30))


def test_a_ten_month_transition_period_is_not_a_year() -> None:
    # Mar 1 to Dec 31, 2025 is 306 days: a move of the year end from February to December (mutant M20 took it as a year)
    assert rc.ttm(history(fact("Revenues", D(2025, 3, 1), D(2025, 12, 31), "80"))) is None


# ------------------------------------------------------------------ should-fix 5: financing filings by kind
def filing(form: str, day: dt.date = D(2026, 6, 1), items: tuple[str, ...] = (), accepted: dt.datetime | None = None,
           doc: str | None = None) -> Filing:
    return Filing(f"{form}-{day}-{'-'.join(items)}", form, day, accepted, items, doc)


def test_each_financing_form_has_its_kind() -> None:
    for form in ("424B1", "424B2", "424B4", "424B5", "424B8", "D"):
        assert rc.financing_kind(filing(form)) == "sale", form
    for form in ("424B3", "424B7"):  # Juno's round-2 review, finding 5: often a resale, raising nothing
        assert rc.financing_kind(filing(form)) == "resale or supplement", form
    for form in ("S-1", "S-1/A", "S-1MEF", "S-3", "S-3/A", "S-3ASR", "S-3MEF", "F-1", "F-1/A", "F-1MEF", "F-3", "F-3/A",
                 "F-3ASR", "F-3MEF", "F-10", "F-10/A"):
        assert rc.financing_kind(filing(form)) == "registration", form  # capacity: raises nothing by itself
    assert rc.financing_kind(filing("8-K", items=("1.01", "3.02"))) == "sale"
    assert rc.financing_kind(filing("8-K/A", items=("2.03", "9.01"))) == "debt"
    assert rc.financing_kind(filing("8-K", items=("2.030",))) is None  # items match whole
    assert rc.financing_kind(filing("6-K")) == "6-K" and rc.financing_kind(filing("6-K/A")) == "6-K"
    for form in ("S-8", "S-4", "F-4", "POS AM", "S-3D", "D/A", "425", "10-Q", "8-K"):
        assert rc.financing_kind(filing(form)) is None, form


def test_6ks_are_listed_only_when_asked_for() -> None:
    fs = [filing("6-K", D(2026, 6, 1)), filing("424B8", D(2026, 6, 2)), filing("F-3ASR", D(2026, 6, 3)),
          filing("8-K", D(2026, 6, 4), ("2.03",))]
    assert [f.form for f in rc.financing(fs, AS_OF)] == ["424B8", "F-3ASR", "8-K"]
    assert [f.form for f in rc.financing(fs, AS_OF, kinds=rc.ALL_KINDS)] == ["6-K", "424B8", "F-3ASR", "8-K"]


# ------------------------------------------------------------------ must-fix 2: the filing's dilution language
def test_the_newest_periodic_report_public_before_the_report() -> None:
    fs = [filing("10-K", D(2026, 3, 1), accepted=dt.datetime(2026, 3, 1, 21, tzinfo=UTC), doc="k.htm"),
          filing("10-Q", D(2026, 8, 13), accepted=EARLY, doc="q2.htm"),
          filing("10-K/A", D(2026, 9, 1), accepted=dt.datetime(2026, 9, 1, tzinfo=UTC), doc="ka.htm"),  # Part III only
          filing("10-Q", D(2026, 10, 7), doc="late.htm"),  # no acceptance time: public Oct 8, 04:00 UTC, after AS_OF
          filing("10-Q", D(2026, 11, 12), accepted=dt.datetime(2026, 11, 12, 21, tzinfo=UTC), doc="q3.htm")]
    assert rc.latest_periodic(fs, AS_OF).primary_document == "q2.htm"
    assert rc.latest_periodic(fs, dt.datetime(2026, 3, 1, 20, 59, tzinfo=UTC)) is None  # a minute before the 10-K
    with pytest.raises(ValueError):
        rc.latest_periodic(fs, AS_OF.replace(tzinfo=None))


DOC = """<html><head><style>p { color: red }</style></head><body>
<div style="display:none"><ix:header><ix:hidden><ix:nonNumeric name="dei:Security12bTitle">Warrants</ix:nonNumeric>
</ix:hidden></ix:header></div>
<p>These conditions raise substantial doubt about Co-Diagnostics, Inc.&#8217;s ability to continue as a
<b>going concern</b>.</p>
<p>In March we sold 2,000,000 shares and pre-funded warrants to purchase 500,000 shares.</p>
<p>The Company represents and warrants that it complies. Options are valued at the market price on the grant date.</p>
<p>On January 30, 2026 we entered into an At The Market Offering Agreement.</p></body></html>"""


def test_the_filing_text_drops_markup_and_the_hidden_xbrl_header() -> None:
    text = rc.filing_text(DOC)
    assert "<" not in text and "color" not in text and "Security12bTitle" not in text
    assert "Co-Diagnostics, Inc.’s ability to continue as a going concern ." in text


def test_dilution_language_beside_what_the_report_says() -> None:
    data = {"capital_structure": {"atm_shelf": "$50M ATM launched Jan. 30, 2026", "convertibles": None,
                                  "warrants_options_rsus": "  "},
            "risks": [{"text": "Going-concern language could return if the runway falls below a year."}]}
    got = {x.term: x for x in rc.dilution_language(rc.filing_text(DOC), data)}
    # one going-concern phrase; one warrant ("represents and warrants" is not one, nor is the hidden cover-page title);
    # one ATM ("at the market price" is not one); no convertible
    assert {t: (x.filing_hits, x.status) for t, x in got.items()} == {
        "going_concern": (1, "both"), "convertibles": (0, "neither"), "warrants": (1, "filing only"),
        "atm": (1, "both")}
    assert got["going_concern"].where == "report text" and "Going-concern language" in got["going_concern"].report_text
    assert got["atm"].where == "capital_structure.atm_shelf" and got["atm"].report_text.startswith("$50M ATM")
    assert "pre-funded warrants to purchase" in got["warrants"].filing_snippet
    assert got["warrants"].report_text == "" and got["warrants"].where == ""  # the field name itself never matches


def test_a_report_that_mentions_warrants_outside_the_field_counts_as_mentioning_them() -> None:
    data = {"capital_structure": {"notes": ["About 4.1M warrants at $11.50 remain outstanding \u2014 per the 10-Q."]}}
    got = {x.term: x for x in rc.dilution_language("no such language here", data)}
    assert (got["warrants"].status, got["warrants"].where) == ("report only", "report text")
    assert "outstanding \u2014 per the 10-Q" in got["warrants"].report_text  # quoted as written, not as escaped JSON


# ------------------------------------------------------------------ sec: the filing's main document
class Resp(io.BytesIO):
    headers: dict = {}

    def __enter__(self) -> "Resp":
        return self

    def __exit__(self, *a: object) -> bool:
        return False


def test_a_filing_names_its_main_document_and_the_reader_fetches_it() -> None:
    sub = {"filings": {"recent": {
        "accessionNumber": ["0001493152-26-037762", "0001493152-26-037001"], "filingDate": ["2026-08-13", "2026-08-01"],
        "acceptanceDateTime": ["2026-08-13T20:05:00.000Z", ""], "form": ["10-Q", "8-K"], "items": ["", "2.02"],
        "primaryDocument": ["codx-20260630.htm", ""]}, "files": []}}
    url = "https://www.sec.gov/Archives/edgar/data/1692415/000149315226037762/codx-20260630.htm"
    bodies = {sec.SUBMISSIONS_URL.format(name="CIK0001692415.json"): json.dumps(sub).encode(), url: DOC.encode()}
    seen: list[str] = []
    c = sec.SecClient("Velocity research test@example.org", sleep=lambda s: None,
                      opener=lambda req, t: (seen.append(req.full_url), Resp(bodies[req.full_url]))[1])
    fs = sec.filings(c, 1692415)
    assert [(f.form, f.primary_document) for f in fs] == [("8-K", None), ("10-Q", "codx-20260630.htm")]
    assert sec.document_url(1692415, fs[1]) == url and sec.document_url(1692415, fs[0]) is None
    assert sec.document(c, 1692415, fs[1]) == DOC and sec.document(c, 1692415, fs[0]) is None
    assert seen[-1] == url


# ------------------------------------------------------------------ the script, end to end on stubs
_spec = importlib.util.spec_from_file_location("check_report_numbers", ROOT / "scripts" / "check_report_numbers.py")
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)  # type: ignore[union-attr]
AIRO_CIK = 1927958


def airo_report(**changes: object) -> dict:
    data = airo()  # generated 2026-10-08 01:25:35 UTC; evidence cutoff 2026-10-07 23:59:59 UTC
    data["market_snapshot"].update({"shares_basic": 31555917, "cash_and_investments": "26850000", "debt": None})
    data["fundamentals"]["revenue_ttm"] = 106643000
    data["capital_structure"]["atm_shelf"] = "$50M ATM launched Jan. 30, 2026"
    data.update(changes)
    return data


def airo_store() -> FundamentalsStore:
    return store(*(fact(c, s, e, v, "q2", EARLY, u, AIRO_CIK) for c, s, e, v, u in [
        (SHARES, None, D(2026, 8, 10), "31555917", "shares"),
        (CASH, None, D(2026, 6, 30), "25850000", "USD"),
        ("ShortTermInvestments", None, D(2026, 6, 30), "1000000", "USD"),
        ("LongTermDebtCurrent", None, D(2026, 6, 30), "1350000", "USD"),
        ("Revenues", D(2025, 1, 1), D(2025, 12, 31), "90900000", "USD"),
        ("Revenues", D(2026, 1, 1), D(2026, 6, 30), "70000000", "USD"),
        ("Revenues", D(2025, 1, 1), D(2025, 6, 30), "54257000", "USD")]))


AIRO_FILINGS = [filing("S-3", D(2025, 12, 1)), filing("424B5", D(2026, 1, 30)), filing("8-K", D(2026, 5, 5), ("2.03",)),
                filing("10-Q", D(2026, 8, 13), accepted=EARLY, doc="airo-20260630.htm"),
                filing("10-Q", D(2026, 11, 12), accepted=dt.datetime(2026, 11, 12, 21, tzinfo=UTC), doc="later.htm")]
COMPANIES = {"AIRO": sec.Company(AIRO_CIK, "AIRO Group Holdings, Inc.", "AIRO", "Nasdaq"),
             "CODX": sec.Company(1692415, "Co-Diagnostics, Inc.", "CODX", "Nasdaq")}


def nameless_codx() -> object:
    data = copy.deepcopy(airo_report())
    data["run"].update({"run_id": "20261007T042508Z_CODX_S2601", "generated_at_utc": "2026-10-07T04:25:08Z",
                        "source_cutoff_utc": "2026-10-06T23:59:59Z"})
    data["instrument"].update({"ticker": "CODX", "company_name": None, "isin": None, "cusip": None})
    return read(data, "BOT_DATA_CODX_S2601_v1.4.2_20261007T042508Z.json")


def run(runs: list[str] | None = None) -> tuple[str, list]:
    asked: list = []
    docs = {"airo-20260630.htm": DOC}
    text = script.build([read(airo_report()), nameless_codx()], airo_store(), COMPANIES,
                        lambda cik: AIRO_FILINGS if cik == AIRO_CIK else [],
                        lambda cik, f: (asked.append((cik, f.primary_document)), docs.get(f.primary_document))[1], runs)
    return text, asked


def test_the_script_shows_dates_reasons_kinds_and_language() -> None:
    text, asked = run()
    assert ("| AIRO | 2026-10-08 01:25 | 31,555,917 vs 31,555,917 at 2026-08-10 (+0.0%) | "
            'n/a (text "26850000") vs $26.85M at 2026-06-30 | $106.64M vs $106.64M to 2026-06-30 (+0.0%) | '
            "n/a (null) vs $1.35M at 2026-06-30 | sale 1 (latest 424B5 2026-01-30); registration 1 (latest S-3 "
            "2025-12-01); debt 1 (latest 8-K 2026-05-05) |") in text
    # the AIRO fixture says nothing of going concern or warrants; its ATM field does
    assert ("| AIRO | 10-Q 2026-08-13 `10-Q-2026-08-13-` | filing only, 1 match to read | neither | "
            "filing only, 1 match to read | both, 1 match to read |" in text)
    assert asked == [(AIRO_CIK, "airo-20260630.htm")]  # the November 10-Q was not public at the report: never read
    assert "evidence cutoff 2026-10-07 23:59 UTC" in text
    assert "| CODX | 2026-10-07 04:25 | no company name in the report: not compared | | | | |" in text


def test_the_script_checks_the_runs_it_is_given() -> None:
    text, _ = run(["20261008T012535Z_AIRO_S2601", "20261001T000000Z_NOPE_S2601"])
    assert "| AIRO | 2026-10-08 01:25 |" in text and "| CODX |" not in text
    assert "run `20261001T000000Z_NOPE_S2601` is not a usable report in the archive: not compared" in text


def test_the_script_never_overwrites_an_earlier_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "REPORT_NUMBERS_CHECK_2026-10-12.md"
    out.write_text("the 2026-10-12 note", encoding="utf-8")
    monkeypatch.setattr(script.sec, "SecClient", lambda *a, **k: pytest.fail("no SEC request before the check"))
    assert script.main(["--archive", str(tmp_path), "--out", str(out)]) == 1
    assert out.read_text(encoding="utf-8") == "the 2026-10-12 note"
