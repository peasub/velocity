"""S11-P07, task O3 (Juno's S06-P02 review, O3; carried in her round 2): every run a decision's research record names
carries its file's SHA-256 and first-seen ``known_at`` beside its ``run_id``, so the S17 replay (docs/PARITY.md) can
prove which bytes, and which first-seen time, the decision read, whatever later happens to the archive
(DATA_CONTRACTS §3, the ``decision`` record).

Each run here has its own file hash and is first seen 6 hours after its generation, so a record that names another
run's file, or its generation time as ``known_at``, fails. Hand-built cases only; nothing connects to anything.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
from pathlib import Path
from typing import Any, Iterator, Mapping

import pytest

from test_entry_s11_p03 import APPLE, MSFT, SID, codes, context, decide, run_of
from velocity.engine.runner import _decision_line
from velocity.engine.view import ResearchView
from velocity.ledger import AppendLog
from velocity.orchestrator.entry import EntryRules
from velocity.orchestrator.types import Action, Proposal
from velocity.research import botdata as bd
from velocity.research.provider import Candidate

UTC = dt.timezone.utc
HEX64 = re.compile(r"[0-9a-f]{64}")
# A run id in free text: the contract's form, <time>_<TICKER>_<FRAMEWORK>[_v<version>] (botdata._RUN_ID), unanchored.
# A report's file name (botdata._OLD_NAME, _NEW_NAME) never has this form, so NEWER_RUN_REJECTED's file names are not
# taken for run ids.
RUN_ID_TEXT = re.compile(bd._RUN_ID.pattern.removeprefix("^").removesuffix("$"))
SEEN = dt.timedelta(hours=6)  # first seen after generation, so known_at never equals generated_at here


def filed(run: Candidate, n: int) -> Candidate:
    """``run`` with its own file hash ``n`` and first seen 6 hours after its generation."""
    return dataclasses.replace(run, sha256=f"{n:064x}", known_at=run.generated_at + SEEN)


def ref(run: Candidate) -> dict[str, object]:
    """What a replay needs of a run: its id, its file's bytes (SHA-256) and its first-seen time."""
    return {"run_id": run.run_id, "sha256": run.sha256, "known_at": run.known_at.isoformat()}


def named(value: Any) -> Iterator[Mapping[str, Any]]:
    """Every mapping in a record that names a research run by ``run_id``, at any depth."""
    if isinstance(value, Mapping):
        if value.get("run_id") is not None:
            yield value
        for v in value.values():
            yield from named(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from named(v)


TELIX = dict(isin=APPLE, company="Telix Pharmaceuticals")
SEP_1, SEP_10, SEP_12 = (dt.datetime(2026, 9, d, tzinfo=UTC) for d in (1, 10, 12))


def talanx(n: int, framework: str = "S2601") -> Candidate:
    """Talanx's newer run with its own ISIN on the security's ticker, unmatched to a US listing: the competing run."""
    return filed(run_of(isin=MSFT, company="Talanx", generated=SEP_12, security_id=None, framework=framework), n)


def cases() -> dict[str, tuple[Candidate, ...]]:
    """One case per path that names a run: a BUY, a WATCH and a NO TRADE on the served run, a run served for another
    security (RESEARCH_RUN_MISMATCH), the runs of an unmatched listing (NOT_US_LISTING), and a RESEARCH_AMBIGUOUS
    decision's competing runs and the security's own runs it doubts: with its ISIN, without one, and on two
    frameworks (Juno's S11-P07 round 8, R8-1)."""
    return {
        "buy": (filed(run_of(), 1),),
        "provisional": (filed(run_of(provisional=True), 2),),
        "avoid": (filed(run_of(verdict="AVOID"), 3),),
        "mismatch": (filed(run_of(isin=APPLE, generated=SEP_1), 4),
                     filed(run_of(isin=APPLE, generated=SEP_10, security_id=None), 5)),
        "unresolved": (filed(run_of(ticker="TLX", security_id=None, company="Talanx", generated=SEP_1), 6),
                       filed(run_of(ticker="TLX", security_id=None, company="Talanx", generated=SEP_10), 7)),
        "ambiguous": (filed(run_of(**TELIX), 8), talanx(9)),
        "ambiguous_isinless": (filed(run_of(), 10),
                               filed(run_of(company="Other Company", generated=SEP_12, security_id=None), 11)),
        "ambiguous_two_frameworks": (filed(run_of(**TELIX), 12), filed(run_of(**TELIX, framework="S2602"), 13),
                                     talanx(14), talanx(15, "S2602")),
    }


def decided(runs: tuple[Candidate, ...]) -> list[Proposal]:
    return EntryRules().decide(context(*runs))


def test_a_buy_names_its_run_with_the_files_hash_and_first_seen_time() -> None:
    run = filed(run_of(), 1)
    p = decide(run)[SID]
    assert p.action is Action.BUY and p.research is not None
    assert {k: p.research[k] for k in ref(run)} == ref(run)
    assert p.research["known_at"] != run.generated_at.isoformat()  # the first-seen time, not the generation


def test_a_run_served_for_another_security_is_named_with_its_file() -> None:
    """RESEARCH_RUN_MISMATCH used to keep only the run_id (O3): the NO TRADE now names the served run's bytes and
    first-seen time too."""
    older, newer = cases()["mismatch"]
    p = decide(older, newer)[SID]
    assert p.action is Action.NO_TRADE and "RESEARCH_RUN_MISMATCH" in codes(p)
    assert p.research == {"research_state": "FRESH", **ref(newer)}


def test_an_unmatched_listing_names_each_of_its_runs_with_its_file() -> None:
    """NOT_US_LISTING used to keep only the run ids (O3): each run is named with its bytes and first-seen time, in
    run_id order."""
    first, second = cases()["unresolved"]
    p = {x.security_id: x for x in decided((second, first))}["UNRESOLVED:TLX"]
    assert p.action is Action.NO_TRADE and codes(p) == {"NOT_US_LISTING"}
    assert p.research == {"runs": (ref(first), ref(second)), "company_key": first.company_key}


def test_a_competing_run_is_named_with_its_file() -> None:
    own, other = cases()["ambiguous"]
    p = decide(own, other)[SID]
    assert p.action is Action.NO_TRADE and codes(p) == {"RESEARCH_AMBIGUOUS"}
    assert [{k: c[k] for k in ref(other)} for c in p.research["competing_runs"]] == [ref(other)]  # type: ignore[index]


@pytest.mark.parametrize("case", ["ambiguous", "ambiguous_isinless", "ambiguous_two_frameworks"])
def test_an_ambiguous_decision_names_the_securitys_own_doubted_runs_with_their_files(case: str) -> None:
    """Juno's S11-P07 round 8, R8-1: the reason text names the security's own runs that may have been replaced, and
    the doubt is computed from their fields, so the record names each with its file (``doubted_runs``, run_id
    order), as the text names them."""
    runs = cases()[case]
    own = sorted((r for r in runs if r.security_id == SID), key=lambda r: r.run_id)
    p = {x.security_id: x for x in decided(runs)}[SID]
    assert p.action is Action.NO_TRADE and "RESEARCH_AMBIGUOUS" in codes(p) and not p.legs
    assert p.research is not None and p.research["doubted_runs"] == tuple(ref(r) for r in own)
    assert run_ids_in(p.reasons[0].text) == [r.run_id for r in own]  # the text names the same runs


def test_only_the_doubted_own_runs_are_named_as_doubted() -> None:
    """An own run on a framework no other company's run shares is not doubted: it is not in ``doubted_runs``."""
    doubted, clear = filed(run_of(**TELIX), 1), filed(run_of(**TELIX, framework="S2602"), 2)
    p = decide(doubted, clear, talanx(3))[SID]
    assert "RESEARCH_AMBIGUOUS" in codes(p)
    assert p.research is not None and p.research["doubted_runs"] == (ref(doubted),)


def test_a_decision_with_no_doubted_run_records_no_doubted_runs() -> None:
    p = decide(filed(run_of(**TELIX), 1), filed(run_of(**TELIX, framework="S2602"), 2))[SID]
    assert p.action is Action.BUY and p.research is not None and "doubted_runs" not in p.research


def run_ids_in(text: str) -> list[str]:
    """The run ids a text names, in order (``RUN_ID_TEXT``)."""
    return [m.group(0) for m in RUN_ID_TEXT.finditer(text)]


def text_run_ids(p: Proposal) -> set[str]:
    """Every run id a decision's reason texts name."""
    return {run_id for r in p.reasons for run_id in run_ids_in(r.text)}


class Ticking:
    """A clock whose now moves on every call, as ``RealClock``'s does: so ``ResearchView`` reads again each time."""

    def __init__(self, start: dt.datetime) -> None:
        self.at = start

    def now(self) -> dt.datetime:
        self.at += dt.timedelta(microseconds=1)
        return self.at


class Arriving:
    """A provider that lists ``late`` only from its second scan: a report the mirror records between the close's
    read and the research lookup."""

    def __init__(self, first: tuple[Candidate, ...], late: tuple[Candidate, ...]) -> None:
        self.first, self.late, self.scans = first, late, 0

    def candidates(self, as_of: dt.datetime) -> list[Candidate]:
        self.scans += 1
        runs = self.first if self.scans == 1 else self.first + self.late
        return sorted(runs, key=lambda c: (c.generated_at, c.run_id), reverse=True)


def test_on_a_moving_clock_a_run_the_closes_read_does_not_list_is_named_by_run_id_alone() -> None:
    """The one served run named without its file (DATA_CONTRACTS §3): on RealClock the lookup can serve a run that
    became known after the close's read, which holds no file for it. The decision fails closed
    (RESEARCH_RUN_MISMATCH) and names the run by run_id alone, until S17 fixes the decision time."""
    own = filed(run_of(isin=APPLE, generated=SEP_1), 1)
    late = filed(run_of(isin=APPLE, generated=SEP_10), 2)
    ctx = dataclasses.replace(context(), research=ResearchView(Arriving((own,), (late,)), Ticking(context().now)))
    p = {x.security_id: x for x in EntryRules().decide(ctx)}[SID]
    assert p.action is Action.NO_TRADE and "RESEARCH_RUN_MISMATCH" in codes(p) and not p.legs
    assert any(f"the served run {late.run_id} carries none" in r.text for r in p.reasons)  # not in the close's read
    assert p.research == {"research_state": "FRESH", "run_id": late.run_id}


@pytest.mark.parametrize("case", sorted(cases()))
def test_every_run_a_decision_names_carries_its_files_hash_and_first_seen_time(case: str) -> None:
    """The general rule, on every path that names a run: each mapping with a run_id carries that run's own SHA-256
    and first-seen known_at, and every run id a reason's text names has such a mapping in the record (Juno's
    S11-P07 round 8, R8-1), so a new path that names a run by run_id alone, in the record or in the text, fails here.
    The documented exceptions (DATA_CONTRACTS §3) are not among the cases: a rejected newer run is named by its file
    name, which has no run id's form, and the RealClock run has its own test above."""
    runs = cases()[case]
    by_id = {r.run_id: r for r in runs}
    proposals = decided(runs)
    found = [m for p in proposals for m in named(p.research)]
    assert found, f"{case}: no decision named a run"
    for m in found:
        assert HEX64.fullmatch(str(m.get("sha256"))), f"{case}: {m['run_id']} has no file hash"
        assert {k: m.get(k) for k in ref(by_id[m["run_id"]])} == ref(by_id[m["run_id"]]), case
    for p in proposals:
        missing = text_run_ids(p) - {m["run_id"] for m in named(p.research)}
        assert not missing, f"{case}: {p.security_id}'s reasons name {sorted(missing)} with no file in the record"


def ledger_decision(p: Proposal) -> dict[str, object]:
    """The journal's decision line with the ledger's other required fields (DATA_CONTRACTS §3), as S13 or S14's
    writer would complete it."""
    line = {k: v for k, v in _decision_line(p).items() if k != "kind"}
    return {**line, "as_of": p.session, "mode": "BACKTEST", "engine_version": "0.1", "config_hash": "c" * 64,
            "research_engine_key": None, "feature_snapshot_ref": "f" * 64, "strategy_version": "entry.v1",
            "regime": None, "portfolio_state_ref": "p", "risk_state_ref": "r", "model_id": None,
            "model_version": None, "prediction": None, "calibration": None}


def test_the_ledger_keeps_each_named_runs_hash_and_first_seen_time_across_a_reopen(tmp_path: Path) -> None:
    """The ledger takes the research record as the decision carries it, and gives back the same hashes and
    first-seen times after a reopen, which verifies the chain: what the S17 replay reads. One ledger per case: the
    cases decide the same close, so their decision ids repeat."""
    keys = ("run_id", "sha256", "known_at")
    for case, runs in sorted(cases().items()):
        path = tmp_path / f"{case}.jsonl"
        want: list[dict[str, object]] = []
        with AppendLog.open(path, mode="BACKTEST") as log:
            for p in decided(runs):
                log.append("decision", ledger_decision(p), now=dt.datetime(2026, 9, 15, 21, tzinfo=UTC))
                want += [{k: m[k] for k in keys} for m in named(p.research)]
        with AppendLog.open(path, mode="BACKTEST") as log:
            got = [{k: m[k] for k in keys} for r in log.records("decision") for m in named(r.get("research"))]
        assert got == want and want, case
