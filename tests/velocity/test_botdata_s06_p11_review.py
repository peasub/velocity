"""S06-P11, Juno's review (docs/reviews/S06-P11_REVIEW_2026-10-29.md).

1. Must-fix 1 (P2): the risk gate checks every fresh run of the security, not only its newest one (mutant G05), on a
   real ``FileResearchProvider`` (newest first) and on the test provider in either order.
2. Should-fix 1 (P2): a rerun whose wrong ISIN still passes the check digit (``US6H404D1081``) no longer leaves the
   replaced BUY FRESH: the older run reads AMBIGUOUS and the gate vetoes (cases X3, X4, X8c; the T3 control). The
   cost, pinned: an honest ISIN change blocks new entries until the older run is stale.
3. Should-fix 2 (P3): a company never holds two valid ISINs, directly or through a chain of links (X9), and another
   company's link cannot set aside the rerun that doubts an ISIN run of that name (X8b).
4. Should-fix 3 (P3): the ISIN join in ``_companies`` (mutant C01). Nit 5: both name directions (mutant R10). Nit 6:
   a score key with a zero-width space. Nit 7: ``check_report_numbers.py`` without an archive.
5. Round 2 (docs/reviews/S06-P11_REVIEW_ROUND2_2026-10-29.md), must-fix 1, option a: without a lookup name, a newer
   run with another valid ISIN counts whatever its name, so the lookup by ISIN alone and the gate fail closed on X5 and
   X6 (a wrong valid ISIN under "PacBio Inc."), on Juno's 8 two-run cases and on point 7's residuals (should-fix 1).
   T3 (Talanx with its own ISIN and name on Telix's "TLX") becomes a named gate cost.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import itertools
from pathlib import Path
from typing import Any

import pytest

from test_botdata import airo, codes, read
from test_botdata_s06_p07_review import IBKR_PACB, LONG, NOW, PACB_ISIN, SHORT, pacb, run_id
from test_botdata_s06_p11 import (AMBIGUOUS, BAD_PACB_ISIN, NONE, TALANX, TALANX_ISIN, TELIX, TELIX_IBKR, TELIX_ISIN,
                                  feed, lookups, report, run, tlx)
from test_risk_engine import (AAA, CAL, LOADED, SESSIONS, US, WHY, Fixed, Gate, Runs, buy, clock_at, flat, risk,
                              store)
from test_risk_engine import codes as verdict_codes
from velocity.data.bars import make_bar
from velocity.data.universe import name_key
from velocity.engine.fills import Kind, Side
from velocity.engine.view import ResearchView
from velocity.features.research import research_features_at
from velocity.orchestrator import Action, Leg, Proposal
from velocity.research import botdata as bd
from velocity.research.provider import FileResearchProvider, possible_replacements, securities_from_universe
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.sources import Contract, KnownContracts

UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[2]
PACB_LISTING = ("NASDAQ:PACB", "PACB", IBKR_PACB)
TLX_LISTING = ("NASDAQ:TLX", "TLX", TELIX_IBKR)
PACB_SID, TLX_SID = PACB_LISTING[0], TLX_LISTING[0]
WRONG_PACB_ISIN = "US6H404D1081"  # PACB's ISIN with one character changed: it still passes the check digit
NEW_PACB_ISIN = "US69404D2071"  # a made-up new PACB ISIN, as after a CUSIP change at a reverse split (valid)
OTHER_ISIN = "US69404D3053"  # a made-up valid ISIN of another company on the ticker PACB
OCT7, OCT16 = dt.date(2026, 10, 7), dt.date(2026, 10, 16)  # sessions; the runs are first seen 10-06
_n = itertools.count(1)


def real_gate(tmp_path: Path, runs: list[dict[str, Any]], listing: tuple[str, str, str] = PACB_LISTING,
              day: dt.date = OCT7) -> tuple[Gate, FileResearchProvider]:
    """The risk engine with a real research provider: the runs are archived (first seen 10-06), mapped to the listing
    by ``securities_from_universe`` (by ticker and company name, ADR-009), and read at the close of ``day``. An exit
    is reviewed on an account that holds 10 shares, an entry on a flat one (``Gate``; S12-P06, P1-1)."""
    sid, ticker, ibkr_name = listing
    folder = tmp_path / f"archive-{next(_n)}"
    feed(folder, runs)
    universe = [{"symbol": ticker, "status": "US", "ibkr_name": ibkr_name, "security_id": sid}]
    provider = FileResearchProvider(folder, securities=securities_from_universe(universe,
                                                                               FileResearchProvider(folder).scan()))
    clock = clock_at(day)
    bars = store()
    # bars to the decision session itself: an entry on a stale newest bar is vetoed (STALE_BARS, S12-P06)
    bars.add(make_bar(sid, ticker, d, "20", "20", "20", "20", 10**6, "test", LOADED) for d in CAL.sessions(SESSIONS[0],
                                                                                                          day))
    contracts = KnownContracts.of([*US.contracts.values(), Contract(sid, "STK", "USD", "NASDAQ", 99,
                                                                    industry="Test industry")])
    view = ResearchView(provider, clock)
    return Gate(*(risk(tmp_path, research=view, clock=clock, bars=bars, contracts=contracts,
                       exposure=Fixed(flat(day=day, holdings=held))) for held in ({}, {sid: 10}))), provider


def entry(sid: str = PACB_SID, day: dt.date = OCT7) -> Proposal:
    return buy(sid, limit="20", stop="19", session=day)


def exit_(sid: str = PACB_SID, day: dt.date = OCT7) -> Proposal:
    return Proposal(f"exit{next(_n)}", day, sid, Action.EXIT, WHY, legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10),))


def at_close(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(20), tzinfo=UTC)


def linked(data: dict[str, Any], to: str) -> dict[str, Any]:
    data["run"]["supersedes_run_id"] = to
    return data


def vetoed_for(verdict: Any) -> str:
    assert type(verdict) is Vetoed and verdict_codes(verdict) == {"RESEARCH_AMBIGUOUS"}, verdict
    return verdict.reasons[0].text


# --------------------------------------------------------------------------- must-fix 1: every run, not the newest


@pytest.mark.parametrize("rerun_isin", [None, BAD_PACB_ISIN], ids=["isin-dropped", "bad-check-digit"])
def test_the_gate_vetoes_a_buy_on_a_doubted_run_that_is_not_the_securitys_newest(tmp_path: Path,
                                                                                rerun_isin: str | None) -> None:
    """Juno's must-fix 1 (mutant G05): the ISIN BUY of 10-02 and an unlinked rerun of 10-05 under the same name that
    drops the ISIN or mistypes it. Both carry the PACB listing's id, and the real provider lists them newest first, so
    the doubted run is the second. A gate that checks only the security's first (newest) run approves the BUY."""
    gate, provider = real_gate(tmp_path, [pacb(2, LONG, isin=PACB_ISIN), pacb(5, LONG, "AVOID", 15, isin=rerun_isin)])
    runs = provider.candidates(at_close(OCT7))
    assert [(c.run_id, c.security_id) for c in runs] == [(run_id(5), PACB_SID), (run_id(2), PACB_SID)]  # the premise
    text = vetoed_for(gate.review(entry()))
    assert run_id(2) in text and run_id(5) not in text
    sold = gate.review(exit_())
    assert type(sold) is Approval and sold.verdict == "APPROVED"  # an exit is never blocked by research


def test_the_gate_reads_every_run_of_the_security_in_either_order(tmp_path: Path) -> None:
    """The same rule on the test provider, with the runs given newest first, as the real provider lists them, and
    oldest first: the verdict never depends on the order."""
    old = run(1, key="", isin=PACB_ISIN, name=LONG, sid=AAA)
    rerun = run(2, key="TICKER:AAA:PACIFIC BIOSCIENCES CALIFORNIA", name=LONG, sid=AAA)  # the ISIN dropped
    for order in ((old, rerun), (rerun, old)):
        gate = risk(tmp_path, research=ResearchView(Runs(*order), clock_at()))  # flat: a held AAA is ALREADY_HELD
        assert old.run_id in vetoed_for(gate.review(buy(AAA, limit="20", stop="19")))


# --------------------------------------------------------------------------- should-fix 1: a wrong but valid ISIN


@pytest.mark.parametrize("link", [False, True], ids=["X3-no-link", "X4-linked"])
def test_a_rerun_with_a_wrong_isin_that_passes_the_check_digit_never_leaves_the_buy_fresh(tmp_path: Path,
                                                                                         link: bool) -> None:
    """Juno's X3 and X4: the 10-02 BUY at $12 carries PACB's ISIN; the 10-05 rerun says AVOID at $15 under the same
    name, with US6H404D1081. HEAD served the BUY as FRESH to the lookups by ISIN, and the gate approved it, with no
    warning on either run. The link between two valid ISINs still does not count (they never join)."""
    rerun = pacb(5, LONG, "AVOID", 15, isin=WRONG_PACB_ISIN)
    gate, provider = real_gate(tmp_path, [pacb(2, LONG, isin=PACB_ISIN), linked(rerun, run_id(2)) if link else rerun])
    assert lookups(provider) == [AMBIGUOUS, AMBIGUOUS, AMBIGUOUS]
    runs = provider.candidates(NOW)
    assert [c.run_id for c in runs] == [run_id(5), run_id(2)] and all("ISIN_CONFLICT" in c.warnings for c in runs)
    assert not any("TICKER_SHARED" in c.warnings for c in runs)
    assert ("SUPERSEDES_OTHER" in runs[0].warnings) is link
    text = vetoed_for(gate.review(entry()))
    assert run_id(2) in text and f"S2601: {PACB_ISIN}, {WRONG_PACB_ISIN}" in text
    assert type(gate.review(exit_())) is Approval


def test_x8c_a_wrong_but_valid_isin_cannot_set_aside_the_rerun_that_doubts_the_buy(tmp_path: Path) -> None:
    """A chain: the 10-02 ISIN BUY, an unlinked 10-03 rerun under the same name without the ISIN (it alone makes the
    BUY AMBIGUOUS), then a 10-05 rerun with the wrong but valid ISIN that names the 10-03 run. HEAD counted that link
    (SUPERSEDES_ISIN), set the 10-03 run aside, and served the BUY as FRESH. Now the link would make one company of
    two ISINs (the 10-03 run's name claims PACB's), so it is refused, and every lookup by ISIN fails closed."""
    gate, provider = real_gate(tmp_path, [pacb(2, LONG, isin=PACB_ISIN), pacb(3, LONG, "AVOID", 15),
                                          linked(pacb(5, LONG, "AVOID", 15, isin=WRONG_PACB_ISIN), run_id(3))])
    runs = {c.run_id: c for c in provider.candidates(NOW)}
    assert sorted(runs) == [run_id(2), run_id(3), run_id(5)] and provider.set_aside == []
    assert "SUPERSEDES_OTHER" in runs[run_id(5)].warnings and "SUPERSEDES_ISIN" not in runs[run_id(5)].warnings
    assert lookups(provider) == [AMBIGUOUS, AMBIGUOUS, AMBIGUOUS]
    assert run_id(2) in vetoed_for(gate.review(entry()))


def test_t3_another_company_with_its_own_isin_and_name_is_a_named_gate_cost(tmp_path: Path) -> None:
    """Juno's T3 control: Telix's ISIN run and a newer Talanx run with its own ISIN and name on "TLX". Until her round-2
    review the lookup by Telix's ISIN alone served Telix's run and the gate approved Telix's BUY. To Velocity, T3 looks
    exactly like X5 (PACB's rerun with a wrong but valid ISIN under "PacBio Inc."), so since option a of her must-fix 1
    the lookup by ISIN alone reads AMBIGUOUS and the gate vetoes Telix's BUY: a named cost (ADR-010 point 8), while
    Talanx's newer run is fresh. The lookup by Telix's ISIN and IBKR name still serves Telix's run, no run is warned,
    an exit is never blocked, and a newer Telix run ends the cost."""
    gate, provider = real_gate(tmp_path, [tlx(1, TELIX, TELIX_ISIN), tlx(3, TALANX, TALANX_ISIN)], TLX_LISTING)
    telix = run_id(1, "TLX")
    assert lookups(provider, "TLX", isin=TELIX_ISIN, name=TELIX_IBKR) == [("FRESH", telix), AMBIGUOUS, AMBIGUOUS]
    assert not any({"ISIN_CONFLICT", "TICKER_SHARED"} & set(c.warnings) for c in provider.candidates(NOW))
    text = vetoed_for(gate.review(entry(TLX_SID)))
    assert telix in text and "may be a rerun" in text and "different valid ISINs" not in text
    sold = gate.review(exit_(TLX_SID))
    assert type(sold) is Approval and sold.verdict == "APPROVED"
    newer = run_id(5, "TLX")  # Telix's own newer run replaces its older one, and Talanx's run is older than it
    gate, provider = real_gate(tmp_path, [tlx(1, TELIX, TELIX_ISIN), tlx(3, TALANX, TALANX_ISIN),
                                          tlx(5, TELIX, TELIX_ISIN)], TLX_LISTING)
    assert lookups(provider, "TLX", isin=TELIX_ISIN, name=TELIX_IBKR)[:2] == [("FRESH", newer)] * 2
    assert type(gate.review(entry(TLX_SID))) is Approval


def test_an_honest_isin_change_blocks_new_entries_only_until_the_older_run_is_stale(tmp_path: Path) -> None:
    """The named cost of should-fix 1: a new ISIN after a CUSIP change (a reverse split). The new run is served to a
    lookup by the new ISIN, which IBKR gives once the change is done; the old ISIN reads AMBIGUOUS. The gate vetoes
    every new entry, linked or not, until the 10-02 run is stale (14 days); an exit is never blocked."""
    for link in (False, True):
        new = pacb(5, LONG, "BUY", 10, isin=NEW_PACB_ISIN)
        runs = [pacb(2, LONG, isin=PACB_ISIN), linked(new, run_id(2)) if link else new]
        gate, provider = real_gate(tmp_path, runs)
        assert lookups(provider, isin=NEW_PACB_ISIN)[:2] == [("FRESH", run_id(5))] * 2
        assert lookups(provider)[:2] == [AMBIGUOUS, AMBIGUOUS]
        assert run_id(2) in vetoed_for(gate.review(entry()))
        assert type(gate.review(exit_())) is Approval
        later, _ = real_gate(tmp_path, runs, day=OCT16)  # 10-16 20:00: the 10-02 run is 14 days 20 hours old
        assert type(later.review(entry(day=OCT16))) is Approval


def test_the_gate_vetoes_two_valid_isins_on_one_listing_for_both_reasons_when_the_names_differ(tmp_path: Path) -> None:
    """Both names agree with IBKR's "PACIFIC BIOSCIENCES OF CALIF", so both runs carry the listing's id, but not with
    each other. Until Juno's round-2 review ``possible_replacements`` without a name did not count the rerun, and only
    the gate's own ISIN rule vetoed. Since option a of her must-fix 1 it counts every newer run of another valid ISIN
    when no name is given, so the veto gives both reasons; the features, given IBKR's name, read AMBIGUOUS."""
    short = "Pacific Biosciences Calif"  # under IBKR's 28-character cut-off: no truncation rule
    gate, provider = real_gate(tmp_path, [pacb(2, short, isin=PACB_ISIN), pacb(5, LONG, "AVOID", 15,
                                                                              isin=WRONG_PACB_ISIN)])
    runs = provider.candidates(NOW)
    assert [c.security_id for c in runs] == [PACB_SID, PACB_SID] and possible_replacements(runs[1], runs) == (runs[0],)
    assert lookups(provider) == [AMBIGUOUS, AMBIGUOUS, AMBIGUOUS]
    text = vetoed_for(gate.review(entry()))
    assert "different valid ISINs" in text and "may be a rerun" in text and run_id(2) in text


# --------------------------------------------------------------------------- should-fix 2: no company of two ISINs


def x9(mistake_first: bool) -> list[dict[str, Any]]:
    """Telix's run without an ISIN (10-01), Telix's ISIN run naming it, and Talanx's ISIN run naming it by mistake:
    Telix's link at 10-02 and Talanx's at 10-03, or the other way round."""
    telix_day, talanx_day = (3, 2) if mistake_first else (2, 3)
    return [tlx(1, TELIX, None), linked(tlx(telix_day, TELIX, TELIX_ISIN), run_id(1, "TLX")),
            linked(tlx(talanx_day, TALANX, TALANX_ISIN), run_id(1, "TLX"))]


@pytest.mark.parametrize("mistake_first", [False, True], ids=["X9", "X9-mistake-first"])
def test_x9_a_chain_of_links_never_makes_one_company_of_two_valid_isins(tmp_path: Path, mistake_first: bool) -> None:
    """Juno's X9: each link was judged on its own, so the three runs became one company and Talanx's run set Telix's
    ISIN run aside: the lookup by Telix's ISIN read NONE and the lookup by ticker served Talanx's run. Now Talanx's
    link is refused (SUPERSEDES_OTHER), in every input order, whichever link came first: the run without an ISIN
    names Telix, so it holds Telix's ISIN."""
    runs = x9(mistake_first)
    for order in itertools.permutations(runs):
        active, aside = bd.active_runs([report(x) for x in order])
        assert sorted(active) == [(TELIX_ISIN, "S2601"), (TALANX_ISIN, "S2601")]
        assert [r.run_id for r in aside] == [run_id(1, "TLX")] and "SUPERSEDED" in codes(aside[0])
        talanx = active[(TALANX_ISIN, "S2601")]
        detail = [i.detail for i in talanx.issues if i.code == "SUPERSEDES_OTHER"]
        assert len(detail) == 1 and TELIX_ISIN in detail[0] and TALANX_ISIN in detail[0]
        assert "SUPERSEDES_ISIN" in codes(active[(TELIX_ISIN, "S2601")]) and "SUPERSEDES_ISIN" not in codes(talanx)
    feed(tmp_path, runs)
    p = FileResearchProvider(tmp_path)
    telix = ("FRESH", run_id(2 if not mistake_first else 3, "TLX"))
    # by Telix's ISIN alone: Talanx's ISIN run, when it is the newer one, may be Telix's rerun with a wrong ISIN under
    # another name (T3 since Juno's round-2 review, must-fix 1), so Telix's run fails closed there
    alone = AMBIGUOUS if not mistake_first else telix
    assert lookups(p, "TLX", isin=TELIX_ISIN, name=TELIX_IBKR) == [telix, alone, AMBIGUOUS]


def test_a_chain_carries_the_isin_it_joined_so_a_later_link_of_another_isin_is_refused(tmp_path: Path) -> None:
    """No name claim here: the run without an ISIN says "PacBio Inc.", which no ISIN run says. PACB's ISIN run names it
    first, so the company holds PACB's ISIN through that link, and another company's later link to the same run is
    refused. Counted, it set PACB's ISIN run aside, and the lookup by PACB's ISIN read NONE."""
    runs = [pacb(1, SHORT), linked(pacb(2, LONG, isin=PACB_ISIN), run_id(1)),
            linked(pacb(3, "Other Holdings Inc.", "AVOID", 15, isin=OTHER_ISIN), run_id(1))]
    for order in itertools.permutations(runs):
        active, aside = bd.active_runs([report(x) for x in order])
        assert sorted(active) == [(PACB_ISIN, "S2601"), (OTHER_ISIN, "S2601")]
        assert [r.run_id for r in aside] == [run_id(1)]
        assert "SUPERSEDES_OTHER" in codes(active[(OTHER_ISIN, "S2601")])
    feed(tmp_path, runs)
    # by PACB's ISIN alone the other company's newer ISIN run counts (Juno's round-2 review, must-fix 1, option a)
    assert lookups(FileResearchProvider(tmp_path))[:2] == [("FRESH", run_id(2)), AMBIGUOUS]


def test_links_are_taken_in_time_order_whatever_the_run_ids_say() -> None:
    """The chain above with PACB's rerun under a run_id of another shape ("PACB_S2601_rerun", RUN_ID_FORMAT), which
    sorts after the other company's run_id: PACB's link is still the earlier one, so it counts and the other is
    refused. Ordered by run_id, the other company's link came first and PACB's ISIN run lost its old run."""
    rerun = linked(pacb(2, LONG, isin=PACB_ISIN), run_id(1))
    rerun["run"]["run_id"] = "PACB_S2601_rerun"
    runs = [pacb(1, SHORT), rerun, linked(pacb(3, "Other Holdings Inc.", "AVOID", 15, isin=OTHER_ISIN), run_id(1))]
    for order in itertools.permutations(runs):
        active, aside = bd.active_runs([report(x) for x in order])
        assert "SUPERSEDES_ISIN" in codes(active[(PACB_ISIN, "S2601")]) and [r.run_id for r in aside] == [run_id(1)]
        assert "SUPERSEDES_OTHER" in codes(active[(OTHER_ISIN, "S2601")])


def test_two_valid_isins_where_one_run_names_no_company_are_an_isin_conflict() -> None:
    """Velocity cannot tell them apart by name, so both runs are warned, as the older one is doubted."""
    active = bd.active_runs([report(tlx(1, TELIX, TELIX_ISIN)), report(tlx(3, None, TALANX_ISIN))])[0]  # type: ignore[arg-type]
    assert len(active) == 2 and all("ISIN_CONFLICT" in codes(r) for r in active.values())
    assert not any("TICKER_SHARED" in codes(r) for r in active.values())


def test_x8b_another_companys_link_cannot_set_aside_the_rerun_that_doubts_the_buy(tmp_path: Path) -> None:
    """Juno's X8b: the 10-02 ISIN BUY, an unlinked 10-03 rerun under the same name without the ISIN, then another
    company's run on the ticker, with its own valid ISIN, naming the 10-03 run. HEAD counted that link, set the 10-03
    run aside, served the BUY as FRESH, and the gate approved. The 10-03 run's name claims PACB's ISIN, so the link is
    refused: the BUY reads AMBIGUOUS and the gate vetoes."""
    other = linked(pacb(5, "Other Holdings Inc.", "AVOID", 15, isin=OTHER_ISIN), run_id(3))
    gate, provider = real_gate(tmp_path, [pacb(2, LONG, isin=PACB_ISIN), pacb(3, LONG, "AVOID", 15), other])
    runs = {c.run_id: c for c in provider.candidates(NOW)}
    assert sorted(runs) == [run_id(2), run_id(3), run_id(5)] and "SUPERSEDES_OTHER" in runs[run_id(5)].warnings
    assert runs[run_id(5)].security_id is None  # another company: no PACB listing
    assert lookups(provider)[:2] == [AMBIGUOUS, AMBIGUOUS]
    assert run_id(2) in vetoed_for(gate.review(entry()))


def test_a_name_never_joins_two_keys_it_only_stops_a_link() -> None:
    """The claim by name works one way: an unlinked run without an ISIN under PACB's name stays its own company, and a
    link from PACB's own ISIN run to it still counts (the honest rerun that adds the ISIN)."""
    unlinked = bd.active_runs([report(pacb(2, LONG, isin=PACB_ISIN)), report(pacb(3, LONG, "AVOID"))])[0]
    assert len(unlinked) == 2
    joined, aside = bd.active_runs([report(pacb(2, LONG)), report(linked(pacb(3, LONG, isin=PACB_ISIN), run_id(2)))])
    assert list(joined) == [(PACB_ISIN, "S2601")] and [r.run_id for r in aside] == [run_id(2)]


# --------------------------------------------------------------------------- should-fix 3 and nits


def test_c01_a_link_from_a_run_without_an_isin_joins_the_isin_company_so_older_isin_runs_are_replaced_too(
        tmp_path: Path) -> None:
    """Juno's C01 scenario: two PACB ISIN runs (10-01 and 10-02, BUY), then a "PacBio Inc." rerun without an ISIN that
    names the 10-02 run. The link joins PACB's ISIN with the rerun's key, so the 10-01 BUY is replaced too. Without
    the join it was served as FRESH to the lookup by ISIN and name."""
    feed(tmp_path, [pacb(1, LONG, isin=PACB_ISIN), pacb(2, LONG, isin=PACB_ISIN),
                    linked(pacb(3, SHORT, "AVOID", 15), run_id(2))])
    p = FileResearchProvider(tmp_path)
    assert [c.run_id for c in p.candidates(NOW)] == [run_id(3)]
    assert sorted(r.run_id for r in p.set_aside) == [run_id(1), run_id(2)]
    assert lookups(p)[0] == NONE
    assert all(found[1] not in (run_id(1), run_id(2)) for found in lookups(p))


TRUNCATED = "PACIFIC BIOSCIENCES OF CALIF"  # a report that names the company as IBKR does, cut at 28 characters


@pytest.mark.parametrize("served_name, rerun_name", [(TRUNCATED, LONG), (LONG, TRUNCATED)],
                         ids=["served-truncated", "rerun-truncated"])
def test_r10_the_served_runs_own_name_is_compared_both_ways(served_name: str, rerun_name: str) -> None:
    """Juno's nit 5 (mutant R10): ``_same_name`` reads IBKR's cut only in its second name, so the served run's own
    name must be compared both ways. The lookup's name ("PacBio Inc.") agrees with neither run."""
    served = run(1, key="", isin=PACB_ISIN, name=served_name, ticker="PACB")
    for rerun in (run(2, key="TICKER:PACB:X", name=rerun_name, ticker="PACB"),  # the ISIN dropped
                  run(2, key="", isin=WRONG_PACB_ISIN, name=rerun_name, ticker="PACB")):  # a wrong but valid ISIN
        assert possible_replacements(served, [rerun], SHORT) == (rerun,)
        assert possible_replacements(served, [rerun]) == (rerun,)


def test_the_two_isin_rule_counts_a_run_whose_name_agrees_or_is_unknown_and_every_run_without_a_lookup_name() -> None:
    """Given a lookup name, a run with another valid ISIN counts only when its name agrees with that name or with the
    served run's, or is missing. Without one it always counts (Juno's round-2 review, must-fix 1, option a): a wrong
    ISIN under a name written another way (X5) looks exactly like another company's run (T3)."""
    served = run(1, key="", isin=TELIX_ISIN, name=TELIX)
    talanx = run(2, key="", isin=TALANX_ISIN, name=TALANX)
    assert possible_replacements(served, [talanx]) == (talanx,)  # no lookup name: fails closed (it was (): T3)
    assert possible_replacements(served, [talanx], TELIX_IBKR) == ()  # the lookup's name tells them apart
    same = run(2, key="", isin=TALANX_ISIN, name=TELIX)
    assert possible_replacements(served, [same]) == (same,) and possible_replacements(served, [same], TELIX_IBKR) == (same,)
    nameless = run(2, key="", isin=TALANX_ISIN, name=None)
    assert possible_replacements(served, [nameless], TELIX_IBKR) == (nameless,)  # Velocity cannot tell: fails closed
    by_lookup = run(2, key="", isin=TALANX_ISIN, name="Telix")  # agrees with IBKR's name, and with the served name
    assert possible_replacements(served, [by_lookup], TELIX_IBKR) == (by_lookup,)
    unnamed = run(1, key="", isin=TELIX_ISIN, name=None)
    assert possible_replacements(unnamed, [talanx]) == (talanx,)  # neither name known: fails closed
    assert possible_replacements(unnamed, [talanx], TELIX_IBKR) == ()  # the lookup's name tells them apart
    older = run(0, key="", isin=TALANX_ISIN, name=TELIX)
    assert possible_replacements(served, [older]) == ()  # an older run never doubts a newer one


# --------------------------------------------------------------------------- round 2, must-fix 1 (option a)


@pytest.mark.parametrize("link", [False, True], ids=["X5-no-link", "X6-linked"])
def test_x5_x6_a_wrong_valid_isin_under_another_name_is_vetoed_at_the_gate(tmp_path: Path, link: bool) -> None:
    """Juno's round-2 X5 and X6: the 10-02 BUY at $12 carries PACB's ISIN and the long name; the 10-05 rerun says AVOID
    at $15 under "PacBio Inc." with US6H404D1081, a wrong ISIN that passes the check digit. Before option a both lookups
    by ISIN served the BUY as FRESH and the gate approved, with no warning on either run. The rerun looks to Velocity
    exactly like another company with its own ISIN and name (T3), so the lookup by ISIN and IBKR name still serves the
    BUY; the lookup by ISIN alone fails closed, and the gate, which compares with no name, vetoes the BUY."""
    rerun = pacb(5, SHORT, "AVOID", 15, isin=WRONG_PACB_ISIN)
    gate, provider = real_gate(tmp_path, [pacb(2, LONG, isin=PACB_ISIN), linked(rerun, run_id(2)) if link else rerun])
    assert lookups(provider) == [("FRESH", run_id(2)), AMBIGUOUS, AMBIGUOUS]
    runs = provider.candidates(NOW)
    assert [(c.run_id, c.security_id) for c in runs] == [(run_id(5), None), (run_id(2), PACB_SID)]  # "PacBio Inc.": no id
    assert not any({"ISIN_CONFLICT", "TICKER_SHARED"} & set(c.warnings) for c in runs)  # silent, like T3
    assert ("SUPERSEDES_OTHER" in runs[0].warnings) is link  # two valid ISINs never join (point 7)
    assert possible_replacements(runs[1], runs) == (runs[0],) and possible_replacements(runs[1], runs, IBKR_PACB) == ()
    text = vetoed_for(gate.review(entry()))
    assert run_id(2) in text and "may be a rerun" in text and "different valid ISINs" not in text
    sold = gate.review(exit_())
    assert type(sold) is Approval and sold.verdict == "APPROVED"  # an exit is never blocked by research


LINK_CASES = {"no-link": (False, False), "rerun-names-buy": (True, False), "buy-names-rerun": (False, True),
              "both-links": (True, True)}


@pytest.mark.parametrize("buy_name, rerun_name", [(LONG, SHORT), (SHORT, LONG)], ids=["long-first", "pacbio-first"])
@pytest.mark.parametrize("back, forward", list(LINK_CASES.values()), ids=list(LINK_CASES))
def test_junos_eight_two_run_cases_never_serve_the_old_buy_beside_an_approved_entry(
        tmp_path: Path, buy_name: str, rerun_name: str, back: bool, forward: bool) -> None:
    """The 8 class-A scenarios of Juno's round-2 two-run grid: PACB's right ISIN, then a wrong valid one, under the long
    name and "PacBio Inc." in either order, with every link case (a link between two valid ISINs never counts; a link to
    a later run is SUPERSEDES_LATER). Each served the 10-02 BUY as FRESH to a lookup by ISIN while the gate approved.
    - The long name first: the lookup by ISIN and IBKR name still serves the BUY (to Velocity, T3), and the gate vetoes.
    - "PacBio Inc." first: that BUY run carries no id, and every lookup by ISIN reads AMBIGUOUS. The gate approves on the
      security's only run with the id, the newest (Juno's should-fix 2: S11-P03 builds a BUY only on a served run whose
      security_id is the proposal's)."""
    buy_run, rerun = pacb(2, buy_name, isin=PACB_ISIN), pacb(5, rerun_name, "AVOID", 15, isin=WRONG_PACB_ISIN)
    if back:
        linked(rerun, run_id(2))
    if forward:
        linked(buy_run, run_id(5))
    gate, provider = real_gate(tmp_path, [buy_run, rerun])
    with_name, alone, _ = lookups(provider)
    verdict = gate.review(entry())
    if buy_name == LONG:
        assert (with_name, alone) == (("FRESH", run_id(2)), AMBIGUOUS) and run_id(2) in vetoed_for(verdict)
    else:
        assert (with_name, alone) == (AMBIGUOUS, AMBIGUOUS) and type(verdict) is Approval
    assert type(gate.review(exit_())) is Approval


@pytest.mark.parametrize("back, forward", list(LINK_CASES.values()), ids=list(LINK_CASES))
def test_p14_a_nameless_buy_run_is_doubted_by_a_rerun_whose_name_agrees_with_the_lookups(
        tmp_path: Path, back: bool, forward: bool) -> None:
    """Juno's round-3 must-fix 2 (mutant P14: ``company_name is None or (agrees and own is not None)`` survived every
    test and reopened these 4 class-A scenarios). The 10-02 BUY carries PACB's ISIN and no name; the 10-05 rerun says
    AVOID under the long name with a wrong valid ISIN. The rerun's name agrees with IBKR's, so it counts for the lookup
    by ISIN and IBKR name even though the served run names no company: every lookup by ISIN reads AMBIGUOUS.
    Here the features are the only guard: the nameless BUY run carries no id, so the gate never sees it and approves
    on the rerun, the security's only run with the id (Juno's round-2 should-fix 2, closed only by S11-P03)."""
    buy_run, rerun = pacb(2, None, isin=PACB_ISIN), pacb(5, LONG, "AVOID", 15, isin=WRONG_PACB_ISIN)
    if back:
        linked(rerun, run_id(2))
    if forward:
        linked(buy_run, run_id(5))
    gate, provider = real_gate(tmp_path, [buy_run, rerun])
    runs = provider.candidates(NOW)
    assert [(c.run_id, c.security_id) for c in runs] == [(run_id(5), PACB_SID), (run_id(2), None)]
    assert all("ISIN_CONFLICT" in c.warnings for c in runs)  # one name missing: Velocity cannot tell them apart
    assert possible_replacements(runs[1], runs, IBKR_PACB) == (runs[0],)
    assert lookups(provider) == [AMBIGUOUS, AMBIGUOUS, AMBIGUOUS]  # the old BUY is never served
    assert type(gate.review(entry())) is Approval  # on the rerun, not the BUY run (should-fix 2, S11-P03)
    assert type(gate.review(exit_())) is Approval


@pytest.mark.parametrize("rerun_name", [SHORT, None], ids=["pacbio-rerun", "nameless-rerun"])
def test_point_7_residuals_are_vetoed_at_the_gate(tmp_path: Path, rerun_name: str | None) -> None:
    """Point 7's residual and Juno's round-2 should-fix 1: the 10-02 ISIN BUY, an unlinked 10-03 rerun without an ISIN
    under "PacBio Inc." or no name, then another company's ISIN run naming the 10-03 run. That rerun's name claims no
    ISIN, so the link counts and sets it aside, and the lookup by ISIN and IBKR name serves the BUY as FRESH. Since
    option a the other company's newer ISIN run counts for the lookup by ISIN alone and for the gate: the gate vetoes.
    Without that link, the nameless rerun alone makes every lookup AMBIGUOUS."""
    other = linked(pacb(5, "Other Holdings Inc.", "AVOID", 15, isin=OTHER_ISIN), run_id(3))
    gate, provider = real_gate(tmp_path, [pacb(2, LONG, isin=PACB_ISIN), pacb(3, rerun_name, "AVOID", 15), other])
    assert [c.run_id for c in provider.candidates(NOW)] == [run_id(5), run_id(2)]
    assert [r.run_id for r in provider.set_aside] == [run_id(3)]  # the other company's link counted
    assert lookups(provider) == [("FRESH", run_id(2)), AMBIGUOUS, AMBIGUOUS]
    assert run_id(2) in vetoed_for(gate.review(entry()))
    assert type(gate.review(exit_())) is Approval
    if rerun_name is None:
        unlinked, provider = real_gate(tmp_path, [pacb(2, LONG, isin=PACB_ISIN), pacb(3, None, "AVOID", 15)])
        assert lookups(provider) == [AMBIGUOUS, AMBIGUOUS, AMBIGUOUS]
        assert run_id(2) in vetoed_for(unlinked.review(entry()))


def test_without_a_lookup_name_the_rule_counts_every_run_it_counts_with_one() -> None:
    """Option a makes the gate, run by run, at least as strict as a lookup with any name: for every served run, the
    replacements found without a ``company_name`` include those found with one. Before option a, PACB's ISIN run under
    "PacBio Inc." broke it: a rerun with a wrong valid ISIN under the long name counted for the lookup with IBKR's name,
    not for the gate (Juno's round-2 should-fix 2, the 4 two-run cases)."""
    def every(day: int) -> list[Any]:
        return [run(day, key=f"TICKER:PACB:{name_key(name) if name else ''}", isin=isin, name=name, ticker="PACB")
                for isin in (PACB_ISIN, WRONG_PACB_ISIN, OTHER_ISIN, None)  # a bad check digit reads as None
                for name in (LONG, SHORT, TRUNCATED, "Other Holdings Inc.", None)]
    runs = every(1) + every(2)
    checked = 0
    for served in every(1):
        without = set(possible_replacements(served, runs))
        for name in (IBKR_PACB, LONG, SHORT, "Other Holdings Inc.", TELIX_IBKR):
            assert set(possible_replacements(served, runs, name)) <= without, (served, name)
            checked += 1
    assert checked == 100


@pytest.mark.parametrize("key",["\u200bgem_score_0_100", "gem_score_0_100\u200b", "gem_score_0_１００",
                                 "\ufeffgem_score_0_100", "gem\u200d_score_0_100"],
                         ids=["zero-width-lead", "zero-width-tail", "full-width-digits", "bom", "zero-width-joiner"])
def test_a_score_key_with_a_character_outside_ascii_is_flagged_and_not_read(key: str) -> None:
    """Juno's nit 6: "\\u200bgem_score_0_100" was read as the score "scores.\\u200bgem_score", so gem_10 was empty with
    no warning (``str.strip`` keeps a zero-width space)."""
    data = airo()
    data["scores"][key] = data["scores"].pop("gem_score_0_100")
    found = read(data)
    assert found.ok and [i.where for i in found.issues if i.code == "SCORE_KEY"] == ["scores.gem_score_0_100"]
    assert not any(s.name.startswith("scores.") and "gem" in s.name for s in found.scores())
    assert "framework_specific.entry_quality" in {s.name for s in found.scores()}  # the rest is read


def test_check_report_numbers_without_an_archive_says_so_in_one_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    """Juno's nit 7: it stopped with FileNotFoundError from ``scan()``. Nothing reaches the SEC."""
    spec = importlib.util.spec_from_file_location("check_report_numbers_s06_p11_review",
                                                  ROOT / "scripts" / "check_report_numbers.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]

    def no_sec(*_: Any) -> None:
        raise AssertionError("no SEC call without an archive")

    monkeypatch.setattr(module.sec, "SecClient", no_sec)
    assert module.main(["--archive", str(tmp_path / "missing")]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert err == [f"no BOT DATA archive at {tmp_path / 'missing'}: nothing to check"]
