"""S05-P11: Juno's S05-P10 leftovers: exchange-clock split side, ticker fallback, naive times, security ids."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pytest

from test_botdata import airo
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.corporate import CorporateAction, adjusted_closes, pull_side
from velocity.data.store import BarStore
from velocity.features.research import research_features_at
from velocity.research import botdata as bd
from velocity.research.provider import FileResearchProvider, securities_from_universe

UTC = dt.timezone.utc
EX = dt.date(2026, 6, 8)  # a Monday ex-date


@pytest.mark.parametrize("when, side", [
    (dt.datetime(2026, 6, 5, 18, 0, tzinfo=UTC), "before"),     # Friday 14:00 New York, before the close
    (dt.datetime(2026, 6, 8, 2, 0, tzinfo=UTC), "ambiguous"),   # Sunday 22:00 New York: the UTC date is the ex-date
    (dt.datetime(2026, 6, 8, 14, 0, tzinfo=UTC), "after"),      # Monday 10:00 New York, after the open
])
def test_split_side_is_read_on_the_exchange_clock(when: dt.datetime, side: str) -> None:
    assert pull_side(when, EX) == side


def test_a_pull_in_the_ambiguous_window_fails_closed() -> None:
    split = CorporateAction("NYSE:X", "SPLIT", EX, Decimal("2"), dt.datetime(2026, 5, 1, tzinfo=UTC))
    pulled = dt.datetime(2026, 6, 8, 2, 0, tzinfo=UTC)
    bars = [make_bar("NYSE:X", "X", dt.date(2026, 6, 5), "100", "100", "100", "100", 1, "IBKR:TRADES", pulled)]
    with pytest.raises(ValueError):
        adjusted_closes(bars, [split], as_of=pulled)


def _provider(tmp_path: Path, runs: list[dict]) -> FileResearchProvider:
    for n, data in enumerate(runs):
        (tmp_path / f"BOT_DATA_TLX_S2601_v1.4.2_2026100{n + 1}T000000Z.json").write_text(json.dumps(data))
    return FileResearchProvider(tmp_path, clock=lambda: dt.datetime(2026, 10, 2, tzinfo=UTC))


def _run(day: int, isin: str | None, name: str) -> dict:
    d = airo()
    d["run"].update(run_id=f"2026100{day}T000000Z_TLX_S2601", generated_at_utc=f"2026-10-0{day}T00:00:00Z", source_cutoff_utc=None)
    d["instrument"].update(ticker="TLX", isin=isin, company_name=name)
    return d


def test_isin_given_but_runs_without_one_fall_back_to_a_flagged_ticker_match(tmp_path: Path) -> None:
    p = _provider(tmp_path, [_run(1, None, "Telix Pharmaceuticals Limited")])
    f = research_features_at(p, "TLX", dt.datetime(2026, 10, 3, tzinfo=UTC), isin="AU000000TLX2")
    assert f["research_state"] == "FRESH" and f["match"] == "TICKER"


def test_naive_times_are_refused_at_every_point_in_time_entry(tmp_path: Path) -> None:
    p = _provider(tmp_path, [_run(1, None, "Telix Pharmaceuticals Limited")])
    naive = dt.datetime(2026, 10, 3)
    for call in (lambda: p.candidates(naive), lambda: research_features_at(p, "TLX", naive),
                 lambda: MarketCalendar("XNYS").last_closed_session(naive)):
        with pytest.raises(ValueError):
            call()


def test_security_ids_come_from_the_universe_only_when_the_company_names_agree(tmp_path: Path) -> None:
    telix, talanx = _run(1, "AU000000TLX2", "Telix Pharmaceuticals Limited"), _run(2, "DE000TLX1005", "Talanx AG")
    reports = [bd.read(json.dumps(x).encode(), f"r{i}.json") for i, x in enumerate((telix, talanx))]
    rows = [{"symbol": "TLX", "status": "US", "security_id": "NASDAQ:TLX", "ibkr_name": "TELIX PHARMACEUTICALS LTD"}]
    mapping = securities_from_universe(rows, reports)
    assert mapping == {"AU000000TLX2": "NASDAQ:TLX"}  # Talanx is never mapped onto Telix's US listing
    p = FileResearchProvider(_provider(tmp_path, [telix, talanx]).folder,
                             clock=lambda: dt.datetime(2026, 10, 2, tzinfo=UTC), securities=mapping)
    found = {c.isin: c.security_id for c in p.candidates(dt.datetime(2026, 10, 3, tzinfo=UTC))}
    assert found == {"AU000000TLX2": "NASDAQ:TLX", "DE000TLX1005": None}


def test_the_security_map_is_append_only_and_point_in_time() -> None:
    store = BarStore()
    t1, t2 = dt.datetime(2026, 1, 1, tzinfo=UTC), dt.datetime(2026, 6, 1, tzinfo=UTC)
    assert store.add_mapping("NASDAQ:FB", 107113386, "universe", t1)
    assert not store.add_mapping("NASDAQ:FB", 107113386, "universe", t2)  # already current: nothing written
    assert store.con_id("NASDAQ:FB", t2) == 107113386 and store.con_id("NASDAQ:FB", dt.datetime(2025, 1, 1, tzinfo=UTC)) is None


# ---------------------------------------------------------------- Juno's S05-P11 review, findings 1 to 3

TELIX_ISIN, TALANX_ISIN = "AU000000TLX2", "DE000TLX1005"
LATER = dt.datetime(2026, 10, 3, tzinfo=UTC)


def test_vh_report_headers_carry_the_real_sha256_of_the_studies() -> None:
    """Finding 1: run_vh_studies.py called an undefined sha(), so every run crashed while writing its headers."""
    import hashlib
    import importlib.util

    import pandas as pd

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("run_vh_studies_hdr", root / "scripts" / "run_vh_studies.py")
    vh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vh)
    common = hashlib.sha256((root / "docs/studies/VH_COMMON.md").read_bytes()).hexdigest()
    prereg = hashlib.sha256((root / "docs/studies/VH01_PREREG.md").read_bytes()).hexdigest()
    assert vh.sha("VH_COMMON.md") == common
    sig = pd.DataFrame({"security_id": ["A", "B"], "week": [1, 1], "up": [True, False]})
    text = "\n".join(vh.header("VH-01 trend permission", "VH01_PREREG.md", "design", sig, "Provenance: test."))
    assert f"SHA-256 {prereg}" in text and f"SHA-256 {common}" in text and vh.CAVEAT in text


def test_ticker_fallback_never_hands_back_an_isinless_run_of_another_named_company(tmp_path: Path) -> None:
    """Finding 2(a): asked for Telix by ISIN, with only an ISIN-less Talanx run on TLX: no research, not Talanx's."""
    p = _provider(tmp_path, [_run(1, None, "Talanx AG")])
    f = research_features_at(p, "TLX", LATER, isin=TELIX_ISIN, company_name="Telix Pharmaceuticals Limited")
    assert f["research_state"] == "NONE" and f["run_id"] is None
    ok = research_features_at(p, "TLX", LATER, isin=TALANX_ISIN, company_name="Talanx AG")
    assert ok["research_state"] == "FRESH" and ok["match"] == "TICKER"


def test_ticker_fallback_fails_closed_when_another_isin_shares_the_ticker(tmp_path: Path) -> None:
    """Finding 2(b): a TLX run with Talanx's ISIN proves the ticker is shared, so the ISIN-less run is not used."""
    p = _provider(tmp_path, [_run(1, None, "Telix Pharmaceuticals Limited"), _run(2, TALANX_ISIN, "Talanx AG")])
    for name in (None, "Telix Pharmaceuticals Limited"):
        f = research_features_at(p, "TLX", LATER, isin=TELIX_ISIN, company_name=name)
        assert f["research_state"] == "NONE" and f["run_id"] is None
    assert research_features_at(p, "TLX", LATER, isin=TALANX_ISIN)["match"] == "COMPANY"  # the exact match still works


def test_isinless_telix_and_talanx_do_not_share_a_security_id(tmp_path: Path) -> None:
    """Finding 3: the name check decides per run, so Telix's run maps to NASDAQ:TLX and Talanx's gets no security_id.
    Since Juno's S06-P01 review (finding 7) the company name is in an ISIN-less run's key, so both runs stay active:
    Talanx's newer run no longer replaces Telix's."""
    telix, talanx = _run(1, None, "Telix Pharmaceuticals Limited"), _run(2, None, "Talanx AG")
    reports = [bd.read(json.dumps(x).encode(), f"r{i}.json") for i, x in enumerate((telix, talanx))]
    rows = [{"symbol": "TLX", "status": "US", "security_id": "NASDAQ:TLX", "ibkr_name": "TELIX PHARMACEUTICALS LTD"}]
    mapping = securities_from_universe(rows, reports)
    assert mapping == {"20261001T000000Z_TLX_S2601": "NASDAQ:TLX"}
    clock = lambda: dt.datetime(2026, 10, 2, tzinfo=UTC)  # noqa: E731
    (tmp_path / "both").mkdir(), (tmp_path / "telix").mkdir()
    both = FileResearchProvider(_provider(tmp_path / "both", [telix, talanx]).folder, clock=clock, securities=mapping)
    assert [(c.company_name, c.security_id) for c in both.candidates(LATER)] == [
        ("Talanx AG", None), ("Telix Pharmaceuticals Limited", "NASDAQ:TLX")]  # newest first
    only = FileResearchProvider(_provider(tmp_path / "telix", [telix]).folder, clock=clock, securities=mapping)
    assert [(c.company_name, c.security_id) for c in only.candidates(LATER)] == [
        ("Telix Pharmaceuticals Limited", "NASDAQ:TLX")]
