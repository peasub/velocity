"""S06-P11: Juno's S06-P07 round-2 review (docs/reviews/S06-P07_REVIEW_ROUND2_2026-10-29.md).

1. Finding 1 (P2): a rerun that drops or mistypes the ISIN. A link on one ticker and framework counts unless both runs
   carry valid ISINs that differ (SUPERSEDES_ISIN); without a link, a lookup by ISIN reads AMBIGUOUS while a run
   without a valid ISIN that may be the company's rerun is as new or newer (``provider.possible_replacements``).
2. Finding 2 (P3): a link counts only towards an older run (SUPERSEDES_LATER).
3. Finding 3 (P3): TICKER_SHARED only among fresh runs. Finding 4 (P3): a RUN_ID_CONFLICT pair never silences the
   "no new run" alarm.
5. Finding 5 (P3): one test for each surviving mutant (R04, R11, R16, R22, R31b), and the known-at boundary of the
   AMBIGUOUS rule.
6. Nits 6 and 7: a score key with a leading space; ß and ı in a ticker.
7. O1: the risk engine's research gate reads the same rule. O2: an archived ``__<sha8>`` copy gets the name checks.
   O3: the two scripts read the archive with arrival times.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import importlib.util
import json
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from test_botdata import AIRO_NAME, airo, arrive, codes, mirror_at, read
from test_botdata_s06_p07_review import (IBKR_PACB, LONG, MIRRORED, NOW, PACB_ISIN, SHORT, mirror_script, pacb,
                                         run_id, rows)
from test_risk_engine import AAA, LOADED, Fixed, Gate, Runs, buy, candidate, clock_at, flat, risk, sell
from test_risk_engine import codes as verdict_codes
from velocity.engine.view import ResearchView
from velocity.features.research import research_features_at
from velocity.research import archive
from velocity.research import botdata as bd
from velocity.research.provider import Candidate, FileResearchProvider, possible_replacements
from velocity.risk.approval import Approval

UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[2]
BAD_PACB_ISIN = "US69404D1082"  # PACB's ISIN with the last digit off by one: fails the check digit (BAD_ISIN)
TELIX_ISIN, TALANX_ISIN = "AU000000TLX2", "DE000TLX1005"
TELIX, TELIX_IBKR, TALANX = "Telix Pharmaceuticals Limited", "TELIX PHARMACEUTICALS LTD", "Talanx AG"


def name_of(data: dict[str, Any]) -> str:
    """A versioned file name that agrees with the run's ticker, framework, engine version and time."""
    run = data["run"]
    version = bd.engine_key(run["engine_version"]).partition(" v")[2]
    return f"BOT_DATA_{data['instrument']['ticker']}_{run['framework']}_v{version}_{run['run_id'].split('_')[0]}.json"


def report(data: dict[str, Any]) -> bd.Report:
    return read(data, name_of(data))


def feed(folder: Path, runs: list[dict[str, Any]], at: dt.datetime = dt.datetime(2026, 10, 6, tzinfo=UTC)) -> None:
    """Write the runs into ``folder`` and record that Velocity first had them at ``at`` (through the mirror)."""
    folder.mkdir(exist_ok=True)
    for data in runs:
        (folder / name_of(data)).write_text(json.dumps(data), encoding="utf-8")
    arrive(folder, at)


def provider(folder: Path, runs: list[dict[str, Any]]) -> FileResearchProvider:
    feed(folder, runs)
    return FileResearchProvider(folder)


def s2602(day: int, name: str | None, verdict: str = "BUY", entry: int = 12, **kw: Any) -> dict[str, Any]:
    data = pacb(day, name, verdict, entry, **kw)
    data["run"].update(run_id=f"2026100{day}T000000Z_PACB_S2602", framework="S2602",
                       engine_version="S2602 v1.0 | Math v1.2")
    return data


def tlx(day: int, name: str, isin: str | None) -> dict[str, Any]:
    data = airo()
    data["run"].update(run_id=run_id(day, "TLX"), generated_at_utc=f"2026-10-0{day}T00:00:00Z", source_cutoff_utc=None)
    data["instrument"].update(ticker="TLX", isin=isin, company_name=name)
    return data


def lookups(p: FileResearchProvider, ticker: str = "PACB", at: dt.datetime = NOW, isin: str = PACB_ISIN,
            name: str = IBKR_PACB) -> list[tuple[Any, Any]]:
    """(research_state, run_id) for a lookup by ISIN and the IBKR name, by ISIN alone, and by ticker alone."""
    out = []
    for call in ({"isin": isin, "company_name": name}, {"isin": isin}, {}):
        found = research_features_at(p, ticker, at, **call)
        out.append((found["research_state"], found["run_id"]))
    return out


# --------------------------------------------------------------------------- finding 1: the six rows of Juno's table

FRESH5, AMBIGUOUS, NONE = ("FRESH", run_id(5)), ("AMBIGUOUS", None), ("NONE", None)


@pytest.mark.parametrize("old_isin, new_isin, new_name, linked, expect, warning", [
    (PACB_ISIN, None, LONG, True, [FRESH5, FRESH5, FRESH5], "SUPERSEDES_ISIN"),
    (PACB_ISIN, None, LONG, False, [AMBIGUOUS, AMBIGUOUS, AMBIGUOUS], "TICKER_SHARED"),
    (PACB_ISIN, None, SHORT, True, [NONE, FRESH5, FRESH5], "SUPERSEDES_ISIN"),  # the name lookup fails closed
    (PACB_ISIN, BAD_PACB_ISIN, LONG, True, [FRESH5, FRESH5, FRESH5], "SUPERSEDES_ISIN"),
    (PACB_ISIN, BAD_PACB_ISIN, LONG, False, [AMBIGUOUS, AMBIGUOUS, AMBIGUOUS], "TICKER_SHARED"),
    (None, PACB_ISIN, LONG, True, [FRESH5, FRESH5, FRESH5], "SUPERSEDES_ISIN"),  # Juno's control, now joined too
], ids=["no-isin-linked", "no-isin-unlinked", "pacbio-linked", "bad-isin-linked", "bad-isin-unlinked", "control"])
def test_a_rerun_that_drops_or_mistypes_the_isin_never_leaves_the_withdrawn_buy_fresh(
        tmp_path: Path, old_isin: str | None, new_isin: str | None, new_name: str, linked: bool,
        expect: list[tuple[Any, Any]], warning: str) -> None:
    """Juno's p1 table: the 10-02 BUY at $12 has the ISIN; the 10-05 rerun says AVOID at $15. In every row HEAD served
    the 10-02 BUY as FRESH to the lookup by ISIN (with or without the name). Now it is never served."""
    old = pacb(2, LONG, "BUY", 12, isin=old_isin)
    new = pacb(5, new_name, "AVOID", 15, supersedes=run_id(2) if linked else None, isin=new_isin)
    p = provider(tmp_path, [old, new])
    assert lookups(p) == expect
    assert all(found[1] != run_id(2) for found in lookups(p))  # the withdrawn BUY, never
    runs = p.candidates(NOW)
    rerun = next(c for c in runs if c.run_id == run_id(5))
    assert warning in rerun.warnings
    if linked:
        assert [c.run_id for c in runs] == [run_id(5)]  # the link counts: the older run is set aside
        assert [r.run_id for r in p.set_aside] == [run_id(2)] and "SUPERSEDED" in codes(p.set_aside[0])
    else:
        assert all("TICKER_SHARED" in c.warnings for c in runs) and len(runs) == 2  # warned on both runs
    if any(state == "AMBIGUOUS" for state, _ in lookups(p)):  # O1: the risk gate's rule (no name) flags it too
        assert any(possible_replacements(c, runs) for c in runs)


def test_the_supersedes_isin_warning_names_both_isins_and_both_names() -> None:
    old = report(pacb(2, LONG, isin=PACB_ISIN))
    new = report(pacb(5, SHORT, "AVOID", 15, supersedes=run_id(2), isin=BAD_PACB_ISIN))
    for order in ([old, new], [new, old]):
        active, aside = bd.active_runs(order)
        assert [r.run_id for r in active.values()] == [new.run_id] and [r.run_id for r in aside] == [old.run_id]
        winner = active[(new.company_key, "S2601")]
        detail = [i.detail for i in winner.issues if i.code == "SUPERSEDES_ISIN"]
        assert len(detail) == 1 and {"BAD_ISIN", "SUPERSEDES_ISIN"} <= codes(winner)
        assert PACB_ISIN in detail[0] and repr(BAD_PACB_ISIN) in detail[0]
        assert repr(LONG) in detail[0] and repr(SHORT) in detail[0]
        assert not {"SUPERSEDES_OTHER", "SUPERSEDES_NAME", "TICKER_SHARED"} & codes(winner)


def test_a_newer_isinless_run_of_another_named_company_leaves_the_isin_run_served(tmp_path: Path) -> None:
    """Juno's Talanx-style control: Telix's ISIN run stays served to a lookup by its ISIN and name while Talanx's newer
    run without an ISIN names another company. Without the name Velocity cannot tell: AMBIGUOUS. Both runs are warned."""
    p = provider(tmp_path, [tlx(1, TELIX, TELIX_ISIN), tlx(3, TALANX, None)])
    found = research_features_at(p, "TLX", NOW, isin=TELIX_ISIN, company_name=TELIX_IBKR)
    assert (found["research_state"], found["run_id"], found["match"]) == ("FRESH", run_id(1, "TLX"), "COMPANY")
    assert research_features_at(p, "TLX", NOW, isin=TELIX_ISIN)["research_state"] == "AMBIGUOUS"
    assert all("TICKER_SHARED" in c.warnings for c in p.candidates(NOW))


@pytest.mark.parametrize("new_name", [None, "  ", "The Group Inc"], ids=["none", "blank", "legal-words-only"])
def test_a_newer_isinless_run_that_names_no_company_makes_the_isin_lookup_ambiguous(tmp_path: Path,
                                                                                   new_name: str | None) -> None:
    p = provider(tmp_path, [pacb(2, LONG, isin=PACB_ISIN), pacb(5, new_name, "AVOID", 15)])
    assert lookups(p)[0] == AMBIGUOUS


def test_a_newer_isinless_run_under_the_isin_runs_own_name_is_ambiguous_whatever_the_lookups_name(
        tmp_path: Path) -> None:
    """The ISIN run says "PacBio Inc.", which IBKR's name does not match; the rerun without the ISIN says the same."""
    p = provider(tmp_path, [pacb(2, SHORT, isin=PACB_ISIN), pacb(5, SHORT, "AVOID", 15)])
    assert lookups(p)[0] == AMBIGUOUS


def test_an_older_isinless_run_leaves_the_newer_isin_run_served(tmp_path: Path) -> None:
    """A report that gained an ISIN on its rerun: the ISIN run is the newest, so nothing may have replaced it."""
    p = provider(tmp_path, [pacb(2, LONG), pacb(5, LONG, "AVOID", 15, isin=PACB_ISIN)])
    assert lookups(p) == [FRESH5, FRESH5, AMBIGUOUS]  # by ticker alone, two company keys: no guess
    assert all("TICKER_SHARED" in c.warnings for c in p.candidates(NOW))


def test_a_mistaken_link_sets_a_run_aside_and_never_serves_the_other_companys_levels(tmp_path: Path) -> None:
    """Talanx's run without an ISIN names Telix's ISIN run: the link counts (one ticker, one ISIN), so Telix's run is
    set aside, and a lookup by Telix's ISIN and name finds no run (fails closed)."""
    talanx = tlx(3, TALANX, None)
    talanx["run"]["supersedes_run_id"] = run_id(1, "TLX")
    p = provider(tmp_path, [tlx(1, TELIX, TELIX_ISIN), talanx])
    assert [c.run_id for c in p.candidates(NOW)] == [run_id(3, "TLX")]
    assert research_features_at(p, "TLX", NOW, isin=TELIX_ISIN, company_name=TELIX_IBKR)["research_state"] == "NONE"


def test_two_valid_isins_that_differ_never_join_or_doubt_each_other() -> None:
    talanx = tlx(3, TALANX, TALANX_ISIN)
    talanx["run"]["supersedes_run_id"] = run_id(1, "TLX")
    active, aside = bd.active_runs([report(tlx(1, TELIX, TELIX_ISIN)), report(talanx)])
    assert len(active) == 2 and aside == [] and "SUPERSEDES_OTHER" in codes(active[(TALANX_ISIN, "S2601")])


# --------------------------------------------------------------------------- finding 2: a link to a later run


def test_a_link_to_a_later_run_across_names_is_ignored_and_the_buy_is_not_served(tmp_path: Path) -> None:
    """Juno's p8: the 10-02 BUY names the later 10-05 AVOID run "PacBio Inc."; HEAD set the 10-05 run aside and
    served the 10-02 BUY as FRESH."""
    p = provider(tmp_path, [pacb(2, LONG, supersedes=run_id(5)), pacb(5, SHORT, "AVOID", 15)])
    runs = p.candidates(NOW)
    assert [c.run_id for c in runs] == [run_id(5), run_id(2)] and p.set_aside == []
    assert "SUPERSEDES_LATER" in runs[1].warnings and all("TICKER_SHARED" in c.warnings for c in runs)
    assert lookups(p)[0] == AMBIGUOUS


def test_a_link_to_a_later_run_of_the_same_isin_is_ignored_and_the_latest_run_wins(tmp_path: Path) -> None:
    p = provider(tmp_path, [pacb(2, LONG, isin=PACB_ISIN, supersedes=run_id(5)),
                            pacb(5, LONG, "AVOID", 15, isin=PACB_ISIN)])
    assert lookups(p) == [("FRESH", run_id(5))] * 3
    assert [r.run_id for r in p.set_aside] == [run_id(2)]
    assert {"SUPERSEDES_LATER", "SUPERSEDED"} <= codes(p.set_aside[0])
    detail = [i.detail for i in p.set_aside[0].issues if i.code == "SUPERSEDES_LATER"][0]
    assert "2026-10-05T00:00:00Z, not before this run (2026-10-02T00:00:00Z)" in detail


def test_a_link_to_a_run_of_the_same_moment_is_ignored_and_the_tie_rule_decides() -> None:
    """Without the time rule, the smaller run_id's link withdrew the run the TIE rule picks."""
    a = pacb(2, LONG, isin=PACB_ISIN)
    b = pacb(2, LONG, "AVOID", isin=PACB_ISIN)
    b["run"]["run_id"] = "20261002T000000Z_PACB_S2601_v1.4.2"  # the same moment; the larger run_id
    a["run"]["supersedes_run_id"] = b["run"]["run_id"]
    active, aside = bd.active_runs([report(a), report(b)])
    assert [r.run_id for r in active.values()] == [b["run"]["run_id"]] and [r.run_id for r in aside] == [run_id(2)]
    assert {"SUPERSEDES_LATER", "TIE", "SUPERSEDED"} <= codes(aside[0])


def test_a_chain_beside_a_forward_link_resolves_to_the_latest_run() -> None:
    """Three runs naming each other in a ring: the backward links count, the forward one is ignored; no cycle."""
    a, b, c = pacb(1, LONG, supersedes=run_id(3)), pacb(2, LONG, supersedes=run_id(1)), pacb(3, SHORT, supersedes=run_id(2))
    for order in ([a, b, c], [c, b, a], [b, c, a]):
        active, aside = bd.active_runs([report(x) for x in order])
        assert [r.run_id for r in active.values()] == [run_id(3)]
        assert sorted(r.run_id for r in aside) == [run_id(1), run_id(2)]
        assert "SUPERSEDES_LATER" in codes(next(r for r in aside if r.run_id == run_id(1)))
        assert not any("SUPERSEDES_CYCLE" in codes(r) for r in [*aside, *active.values()])


# --------------------------------------------------------------------------- finding 3: only fresh runs share a ticker


def test_a_stale_run_no_longer_marks_a_fresh_one_ticker_shared(tmp_path: Path) -> None:
    """Juno's p3 case 3: the stale run is no candidate, yet its name kept TICKER_SHARED on the fresh one for good."""
    p = provider(tmp_path, [pacb(1, LONG), pacb(5, SHORT, "AVOID", 15)])
    assert [("TICKER_SHARED" in c.warnings) for c in p.candidates(NOW)] == [True, True]  # 10-07: both fresh
    later = dt.datetime(2026, 10, 16, tzinfo=UTC)  # 10-01 is stale from 10-15 on (14 days)
    assert [(c.run_id, "TICKER_SHARED" in c.warnings) for c in p.candidates(later)] == [(run_id(5), False)]
    found = research_features_at(p, "PACB", later)
    assert (found["research_state"], found["run_id"]) == ("FRESH", run_id(5))
    reports = [report(pacb(1, LONG)), report(pacb(5, SHORT))]
    assert all("TICKER_SHARED" in codes(r) for r in bd.active_runs(reports)[0].values())  # the archive's view: all
    fresh = bd.active_runs(reports, fresh_at=later)[0]
    assert not any("TICKER_SHARED" in codes(r) for r in fresh.values()) and len(fresh) == 2  # stale runs kept


def test_the_staleness_of_the_shared_ticker_rule_is_the_providers_own(tmp_path: Path) -> None:
    feed(tmp_path, [pacb(1, LONG), pacb(5, SHORT, "AVOID", 15)])
    later = dt.datetime(2026, 10, 16, tzinfo=UTC)
    wide = FileResearchProvider(tmp_path, stale_days=30)
    assert [("TICKER_SHARED" in c.warnings) for c in wide.candidates(later)] == [True, True]


# --------------------------------------------------------------------------- finding 4: the "no new run" alarm


def test_a_run_id_conflict_pair_never_silences_the_no_new_run_alarm(tmp_path: Path) -> None:
    """Juno's p5: each file of the pair passed alone, so newest_run was the pair's day though neither file is served."""
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    (src / AIRO_NAME).write_text(json.dumps(airo()), encoding="utf-8")
    for second, verdict in ((0, "BUY"), (1, "AVOID")):  # one run_id, two different files
        data = pacb(9, LONG, verdict)
        (src / f"BOT_DATA_PACB_S2601_v1.4.2_20261009T00000{second}Z.json").write_text(json.dumps(data), encoding="utf-8")
    result = mirror_at(src, arc, lambda: MIRRORED)
    assert result.newest_run == dt.datetime(2026, 10, 8, 1, 25, 35, 208360, tzinfo=UTC)  # the AIRO run, not 10-09
    assert FileResearchProvider(arc).candidates(MIRRORED)[0].generated_at == result.newest_run  # what is served


# --------------------------------------------------------------------------- finding 5: the surviving mutants


def test_r04_a_name_or_isin_link_across_frameworks_stays_supersedes_other() -> None:
    for old in (report(pacb(2, LONG)), report(pacb(2, LONG, isin=PACB_ISIN))):
        new = report(s2602(5, SHORT, "AVOID", supersedes=run_id(2)))
        active, aside = bd.active_runs([old, new])
        assert sorted(r.run_id for r in active.values()) == sorted([old.run_id, new.run_id]) and aside == []
        assert "SUPERSEDES_OTHER" in codes(active[(new.company_key, "S2602")])


def test_r11_a_four_name_chain_is_one_company() -> None:
    """Zeta <- Yankee <- Alpha <- Beta, then a newer "Zeta" with no link: the joined names need two steps to their root,
    so a root that takes one step splits them into two active runs."""
    chain = [pacb(1, "Zeta"), pacb(2, "Yankee", supersedes=run_id(1)), pacb(3, "Alpha", supersedes=run_id(2)),
             pacb(4, "Beta", supersedes=run_id(3)), pacb(5, "Zeta")]
    for order in (chain, chain[::-1]):
        active, aside = bd.active_runs([report(x) for x in order])
        assert [r.run_id for r in active.values()] == [run_id(5)]
        assert sorted(r.run_id for r in aside) == [run_id(d) for d in (1, 2, 3, 4)]


def test_r16_two_valid_isins_on_one_ticker_are_never_ticker_shared() -> None:
    both = bd.active_runs([report(tlx(1, TELIX, TELIX_ISIN)), report(tlx(3, TALANX, TALANX_ISIN))])[0]
    assert len(both) == 2 and not any("TICKER_SHARED" in codes(r) for r in both.values())
    one = bd.active_runs([report(tlx(1, TELIX, TELIX_ISIN)), report(tlx(3, TALANX, None))])[0]
    assert len(one) == 2 and all("TICKER_SHARED" in codes(r) for r in one.values())  # one side without: warned


def test_r22_the_ambiguous_rule_reads_the_run_it_would_serve(tmp_path: Path) -> None:
    """The agreeing name has runs in two frameworks; the newest is S2602's. Another name's S2602 run is older than it,
    and its S2601 run is newer than the agreeing S2601 run: neither touches the run served."""
    p = provider(tmp_path, [pacb(1, LONG), s2602(5, LONG, "AVOID", 15), s2602(3, SHORT), pacb(3, SHORT)])
    found = research_features_at(p, "PACB", NOW, isin=PACB_ISIN, company_name=IBKR_PACB)
    assert (found["research_state"], found["run_id"]) == ("FRESH", "20261005T000000Z_PACB_S2602")
    isin_runs = provider(tmp_path / "isin", [pacb(1, LONG, isin=PACB_ISIN), s2602(5, LONG, "AVOID", 15, isin=PACB_ISIN),
                                             s2602(3, SHORT), pacb(3, SHORT)])
    by_isin = research_features_at(isin_runs, "PACB", NOW, isin=PACB_ISIN, company_name=IBKR_PACB)
    assert (by_isin["research_state"], by_isin["run_id"]) == ("FRESH", "20261005T000000Z_PACB_S2602")


def test_r31b_the_validation_report_lists_a_file_that_cannot_be_read(tmp_path: Path) -> None:
    src, arc, out = tmp_path / "src", tmp_path / "arc", tmp_path / "VALIDATION.md"
    src.mkdir()
    (src / AIRO_NAME).write_text(json.dumps(airo()), encoding="utf-8")
    folder = "BOT_DATA_PACB_S2601_v1.4.2_20261002T000000Z.json"
    (tmp_path / "arc" / folder).mkdir(parents=True)  # a folder named like a report
    with mock.patch.object(archive, "utc_now", lambda: MIRRORED):
        assert mirror_script.main(["--source", str(src), "--archive", str(arc), "--report", str(out)]) == 0
    assert rows(out)[folder] == ["", "", "", "READ_ERROR", "none", "no", ""]
    text = out.read_text(encoding="utf-8")
    assert "**Result:** 1 of 2 runs pass the contract; 1 active runs" in text and "**Not seen by the provider:** 1" in text


@pytest.mark.parametrize("old_isin, new_name", [(None, SHORT), (PACB_ISIN, LONG)], ids=["isinless", "isin"])
def test_the_ambiguous_rule_starts_at_the_instant_velocity_first_had_the_rerun(tmp_path: Path, old_isin: str | None,
                                                                             new_name: str) -> None:
    """Juno's p3 case 1: no look-ahead. The rerun generated 10-05 is first seen 10-09 12:00."""
    feed(tmp_path, [pacb(2, LONG, isin=old_isin)])
    seen = dt.datetime(2026, 10, 9, 12, tzinfo=UTC)
    feed(tmp_path, [pacb(5, new_name, "AVOID", 15)], at=seen)
    p = FileResearchProvider(tmp_path)
    before = research_features_at(p, "PACB", seen - dt.timedelta(microseconds=1), isin=PACB_ISIN, company_name=IBKR_PACB)
    assert (before["research_state"], before["run_id"]) == ("FRESH", run_id(2))
    assert research_features_at(p, "PACB", seen, isin=PACB_ISIN, company_name=IBKR_PACB)["research_state"] == "AMBIGUOUS"


# --------------------------------------------------------------------------- the shared rule, as a unit


def run(day: int, *, key: str, isin: str | None = None, name: str | None = "Test", framework: str = "S2601",
        ticker: str = "AAA", sid: str | None = None) -> Candidate:
    at = LOADED - dt.timedelta(days=10 - day)
    return dataclasses.replace(candidate(AAA), run_id=f"{at:%Y%m%dT%H%M%SZ}_{ticker}_{framework}", framework=framework,
                               ticker=ticker, isin=isin, company_key=isin or key, company_name=name, generated_at=at,
                               known_at=LOADED, security_id=sid)


def test_possible_replacements_follow_the_documented_rule() -> None:
    served = run(1, key="TICKER:AAA:TEST")
    assert possible_replacements(served, [served]) == ()
    newer_other = run(2, key="TICKER:AAA:OTHER", name="Other")
    same_moment = dataclasses.replace(newer_other, generated_at=served.generated_at, run_id="x")
    older_other = run(0, key="TICKER:AAA:OTHER", name="Other")
    assert possible_replacements(served, [newer_other, same_moment, older_other]) == (newer_other, same_moment)
    assert possible_replacements(served, [run(2, key="TICKER:AAA:OTHER", framework="S2602")]) == ()  # framework
    assert possible_replacements(served, [run(2, key="TICKER:BBB:OTHER", ticker="BBB")]) == ()  # ticker
    assert possible_replacements(served, [run(2, key="", isin=TELIX_ISIN)]) != ()  # served has no ISIN: any key
    with_isin = run(1, key="", isin=TELIX_ISIN, name=TELIX)
    other_isin = run(2, key="", isin=TALANX_ISIN)  # another valid ISIN, under the helper's name "Test"
    # two valid ISINs: with no name given every such run counts (Juno's S06-P11 round-2 review, must-fix 1, option a;
    # it was ()), and with a name only one that agrees
    assert possible_replacements(with_isin, [other_isin]) == (other_isin,)
    assert possible_replacements(with_isin, [other_isin], TELIX_IBKR) == ()
    talanx = run(2, key="TICKER:AAA:TALANX", name=TALANX)
    assert possible_replacements(with_isin, [talanx]) == (talanx,)  # no name given: fails closed
    assert possible_replacements(with_isin, [talanx], TELIX_IBKR) == ()  # names another company
    rerun = run(2, key="TICKER:AAA:TELIX PHARMACEUTICALS", name=TELIX)
    assert possible_replacements(with_isin, [rerun], TELIX_IBKR) == (rerun,)
    nameless = run(2, key="TICKER:AAA", name=None)
    assert possible_replacements(with_isin, [nameless], TELIX_IBKR) == (nameless,)


# --------------------------------------------------------------------------- O1: the risk engine's research gate


def gate(tmp_path: Path, *runs: Candidate) -> Any:
    """The research gate on the test provider: a BUY reviewed on a flat account, an exit on one holding 10 AAA
    (``Gate``: a held AAA's BUY is ALREADY_HELD since S12-P06, Juno's review P1-1)."""
    view = ResearchView(Runs(*runs), clock_at())
    return Gate(*(risk(tmp_path, research=view, exposure=Fixed(flat(holdings=held))) for held in ({}, {AAA: 10})))


def test_the_risk_gate_vetoes_a_buy_on_a_run_that_another_run_may_have_replaced(tmp_path: Path) -> None:
    """Juno's O1: in the unlinked rename case the older BUY run carries the security's id, so the gate passed while the
    features read AMBIGUOUS. Now it vetoes, and an exit still passes (ADR-013)."""
    old = run(1, key="", isin=PACB_ISIN, name=LONG, sid=AAA)
    rerun = run(2, key="TICKER:AAA:PACIFIC BIOSCIENCES CALIFORNIA", name=LONG, sid=AAA)  # the ISIN dropped
    renamed = run(2, key="TICKER:AAA:PACBIO", name=SHORT)  # another name: no security id
    for runs in ((old, rerun), (old, renamed), (run(1, key="TICKER:AAA:TEST", sid=AAA), renamed)):
        r = gate(tmp_path, *runs)
        verdict = r.review(buy(AAA, limit="20", stop="19"))
        assert verdict_codes(verdict) == {"RESEARCH_AMBIGUOUS"}
        assert runs[0].run_id in verdict.reasons[0].text
        exit_ = r.review(sell(AAA, qty=10))
        assert type(exit_) is Approval and exit_.verdict == "APPROVED"


def test_the_risk_gate_passes_when_nothing_newer_can_be_the_securitys_rerun(tmp_path: Path) -> None:
    telix = run(2, key="TICKER:AAA:TELIX", name=TELIX, sid=AAA)
    # two valid ISINs: each run names its own company. Until Juno's S06-P11 review both kept the helper's name "Test";
    # since should-fix 1, two valid ISINs under one name are one company with a wrong or changed ISIN, and the gate
    # vetoes (test_botdata_s06_p11_review.py). Since her round-2 review (must-fix 1, option a) a newer run of another
    # valid ISIN vetoes whatever its name (T3), so here the other company's ISIN run is the older one
    for runs in ((telix, run(1, key="TICKER:AAA:TALANX", name=TALANX)),  # the other company's run is older
                 (run(2, key="", isin=TELIX_ISIN, name=TELIX, sid=AAA), run(1, key="", isin=TALANX_ISIN, name=TALANX)),
                 (telix, run(3, key="TICKER:AAA:TALANX", name=TALANX, framework="S2602")),  # another framework
                 (run(1, key="", isin=PACB_ISIN, sid=AAA), run(2, key="", isin=PACB_ISIN, sid=AAA))):  # one ISIN
        assert type(gate(tmp_path, *runs).review(buy(AAA, limit="20", stop="19"))) is Approval


def test_the_risk_gate_reports_a_provisional_and_ambiguous_run_with_both_reasons(tmp_path: Path) -> None:
    old = dataclasses.replace(run(1, key="TICKER:AAA:TEST", sid=AAA), provisional=True)
    r = gate(tmp_path, old, run(2, key="TICKER:AAA:OTHER", name="Other"))
    assert verdict_codes(r.review(buy(AAA, limit="20", stop="19"))) == {"RESEARCH_PROVISIONAL", "RESEARCH_AMBIGUOUS"}


def test_the_risk_gate_fails_closed_on_runs_it_cannot_compare(tmp_path: Path) -> None:
    broken = dataclasses.replace(run(2, key="TICKER:AAA:OTHER", name="Other"), generated_at=None)
    r = gate(tmp_path, run(1, key="TICKER:AAA:TEST", sid=AAA), broken)
    assert verdict_codes(r.review(buy(AAA, limit="20", stop="19"))) == {"RESEARCH_UNREADABLE"}


# --------------------------------------------------------------------------- nits 6 and 7


def test_a_score_key_with_a_leading_space_is_flagged_and_not_read_under_another_name() -> None:
    """Nit 6: " gem_score_0_100" was read as the score "scores. gem_score", so gem_10 was empty with no warning."""
    data = airo()
    data["scores"][" gem_score_0_100"] = data["scores"].pop("gem_score_0_100")
    data["framework_specific"]["\tproof_0_10"] = data["framework_specific"].pop("proof_0_10")
    report = read(data)
    assert report.ok and [i.where for i in report.issues if i.code == "SCORE_KEY"] == [
        "scores.gem_score_0_100", "framework_specific.proof_0_10"]
    names = {s.name for s in report.scores()}
    assert not {"scores. gem_score", "scores.gem_score", "framework_specific.\tproof",
                "framework_specific.proof"} & names
    assert "framework_specific.entry_quality" in names  # the rest is read


@pytest.mark.parametrize("given, read_as", [("AıRO", "AIRO"), ("AßRO", "ASSRO"), ("aıro", "AIRO")])
def test_a_ticker_that_upper_case_changes_outside_ascii_is_flagged(given: str, read_as: str) -> None:
    """Nit 7: NFKC leaves ß and ı as they are, and upper() makes them "SS" and "I", with no TICKER_TEXT."""
    data = airo()
    data["instrument"]["ticker"] = given
    report = read(data)
    assert report.ticker == read_as
    flagged = [i.detail for i in report.issues if i.code == "TICKER_TEXT"]
    assert flagged == [f"{given!r} is read as {read_as!r} (Unicode NFKC, then upper case)"]


# --------------------------------------------------------------------------- O2: an archived copy's name


COPY_NAME = "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z__0123abcd.json"


def later_airo() -> dict[str, Any]:
    data = airo()
    data["run"].update(run_id="20261009T000000Z_AIRO_S2601", generated_at_utc="2026-10-09T00:00:00Z")
    return data


def test_an_archived_copy_is_checked_under_its_source_name() -> None:
    assert "UNKNOWN_NAME" not in codes(read(airo(), COPY_NAME)) and "NAME_MISMATCH" not in codes(read(airo(), COPY_NAME))
    mismatch = read(later_airo(), COPY_NAME)  # the copy's source name says 10-08 01:25:35; the content 10-09
    assert "NAME_MISMATCH" in codes(mismatch) and "UNKNOWN_NAME" not in codes(mismatch)
    assert "UNKNOWN_NAME" in codes(read(airo(), "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z__b.json"))  # no copy


def test_the_provider_and_the_validation_report_check_a_copys_name(tmp_path: Path) -> None:
    """Juno's p4: a renamed copy got UNKNOWN_NAME and skipped the checks of name against content."""
    src, arc, out = tmp_path / "src", tmp_path / "arc", tmp_path / "VALIDATION.md"
    src.mkdir()
    (src / AIRO_NAME).write_text(json.dumps(airo()), encoding="utf-8")
    mirror_at(src, arc, lambda: MIRRORED)
    (src / AIRO_NAME).write_text(json.dumps(later_airo()), encoding="utf-8")  # another file under the same name
    later = MIRRORED + dt.timedelta(hours=1)
    with mock.patch.object(archive, "utc_now", lambda: later):
        assert mirror_script.main(["--source", str(src), "--archive", str(arc), "--report", str(out)]) == 0
    copy = next(name for name in (p.name for p in arc.glob("*.json")) if "__" in name)
    served = FileResearchProvider(arc).candidates(later)
    assert [(c.file_name, "NAME_MISMATCH" in c.warnings, "UNKNOWN_NAME" in c.warnings) for c in served] == [
        (copy, True, False)]
    assert "NAME_MISMATCH" in rows(out)[copy][4] and "UNKNOWN_NAME" not in rows(out)[copy][4]


# --------------------------------------------------------------------------- O3: the scripts read arrival times


def velo(ticker: str, generated: str = "2026-10-08T01:25:35Z") -> dict[str, Any]:
    data = airo()
    stamp = generated.replace("-", "").replace(":", "")
    data["run"].update(run_id=f"{stamp}_{ticker}_S2601", generated_at_utc=generated, source_cutoff_utc=None)
    data["instrument"].update(ticker=ticker, isin=None, company_name=f"{ticker.title()} Holdings")
    return data


def velo_archive(arc: Path) -> None:
    """VELQ: recorded and valid; VELF: recorded, dated 2030 (BAD_TIME); VELZ: put there after the mirror ran."""
    feed(arc, [velo("VELQ"), velo("VELF", "2030-01-01T00:00:00Z")], at=MIRRORED)
    (arc / name_of(velo("VELZ"))).write_text(json.dumps(velo("VELZ")), encoding="utf-8")


def load(script: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"{script}_s06_p11", ROOT / "scripts" / f"{script}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_check_report_numbers_reads_the_archive_with_arrival_times(tmp_path: Path,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    velo_archive(tmp_path)
    reports = load("check_report_numbers").archived_reports(tmp_path)
    assert sorted((r.ticker, r.ok) for r in reports) == [("VELF", False), ("VELQ", True)]
    assert "BAD_TIME" in codes(next(r for r in reports if r.ticker == "VELF"))
    assert "VELZ" in capsys.readouterr().err  # named, not read


def test_the_earnings_calendar_reads_the_archive_with_arrival_times(tmp_path: Path) -> None:
    velo_archive(tmp_path)
    found = load("earnings_calendar").tickers(tmp_path)
    assert "VELQ" in found and not {"VELF", "VELZ"} & set(found)
    assert "PACB" in found  # the SI2601 names still show
    assert "PACB" in load("earnings_calendar").tickers(tmp_path / "missing")  # no archive: the names alone
