"""Research fields as features (S09-P05): invisible before the run's known time, explicit when missing."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D
from pathlib import Path

from test_botdata import airo, listed
from velocity.features.research import research_features_at
from velocity.research.provider import FileResearchProvider

UTC = dt.timezone.utc
NAME = "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json"
UPLOADED = dt.datetime(2026, 10, 8, 1, 28, 29, tzinfo=UTC)


def provider(tmp_path: Path, change=None) -> FileResearchProvider:
    data = airo()
    if change:
        change(data)
    (tmp_path / NAME).write_text(json.dumps(data), encoding="utf-8")
    return FileResearchProvider(tmp_path, published=listed(tmp_path, {NAME: UPLOADED}))


def test_fields_appear_only_after_the_run_was_known(tmp_path: Path) -> None:
    p = provider(tmp_path)
    before = research_features_at(p, "AIRO", UPLOADED - dt.timedelta(minutes=1))
    assert before["research_state"] == "NONE" and before["gem_10"] is None
    after = research_features_at(p, "AIRO", UPLOADED + dt.timedelta(hours=2))
    assert after["research_state"] == "FRESH" and after["gem_10"] == D("6.285") and after["verdict"] == "WATCH"
    assert (after["entry_low"], after["entry_high"], after["entry_certain"]) == (D("5.72"), D("6.35"), True)
    assert after["stop"] == D("5.70") and after["engine_key"] == "S2601 v1.4.2"
    assert abs(after["age_days"] - 2 / 24) < 1e-9


def test_stale_and_provisional_runs_are_explicit(tmp_path: Path) -> None:
    p = provider(tmp_path)
    assert research_features_at(p, "AIRO", UPLOADED + dt.timedelta(days=30))["research_state"] == "NONE"
    other = tmp_path / "provisional"
    other.mkdir()
    q = provider(other, change=lambda d: d["run"].update(analysis_status="PROVISIONAL"))
    assert research_features_at(q, "AIRO", UPLOADED + dt.timedelta(hours=1))["research_state"] == "PROVISIONAL"
    assert research_features_at(p, "PACB", UPLOADED + dt.timedelta(hours=1))["research_state"] == "NONE"


def tlx_provider(tmp_path: Path) -> FileResearchProvider:
    """Two companies trade as "TLX": Talanx (older run) and Telix (newer run)."""
    published = {}
    for name, isin, hour in (("Talanx AG", "DE000TLX1005", 1), ("Telix Pharmaceuticals", "AU000000TLX2", 2)):
        stamp = f"20261008T0{hour}0000Z"
        data = airo()
        data["run"].update(run_id=f"{stamp}_TLX_S2601", generated_at_utc=f"2026-10-08T0{hour}:00:00Z",
                           source_cutoff_utc=None)
        data["instrument"].update(ticker="TLX", isin=isin, company_name=name)
        file_name = f"BOT_DATA_TLX_S2601_v1.4.2_{stamp}.json"
        (tmp_path / file_name).write_text(json.dumps(data), encoding="utf-8")
        published[file_name] = UPLOADED + dt.timedelta(hours=hour)
    return FileResearchProvider(tmp_path, published=listed(tmp_path, published))


def test_a_shared_ticker_is_never_matched_silently_across_companies(tmp_path: Path) -> None:
    """Juno's S05-P09 review, N6: by ticker alone, the newest TLX run (Telix) used to win for Talanx too."""
    p = tlx_provider(tmp_path)
    now = UPLOADED + dt.timedelta(hours=3)
    by_ticker = research_features_at(p, "TLX", now)
    assert by_ticker["research_state"] == "AMBIGUOUS" and by_ticker["run_id"] is None and by_ticker["gem_10"] is None
    talanx = research_features_at(p, "TLX", now, isin=" de000tlx1005 ", company_name="TALANX AG")
    telix = research_features_at(p, "TLX", now, isin="AU000000TLX2", company_name="TELIX PHARMACEUTICALS LTD")
    assert (talanx["run_id"], talanx["match"]) == ("20261008T010000Z_TLX_S2601", "COMPANY")
    assert (telix["run_id"], telix["match"]) == ("20261008T020000Z_TLX_S2601", "COMPANY")
    # by ISIN alone (research.v6; Juno's S06-P11 round-2 review, must-fix 1): Telix's newer ISIN run may be Talanx's
    # rerun with a wrong ISIN under another name, so Talanx's older run fails closed; Telix's, the newest, is served
    assert research_features_at(p, "TLX", now, isin=" de000tlx1005 ")["research_state"] == "AMBIGUOUS"
    assert research_features_at(p, "TLX", now, isin="AU000000TLX2")["run_id"] == "20261008T020000Z_TLX_S2601"


def test_a_ticker_only_match_is_flagged_and_a_bad_isin_is_refused(tmp_path: Path) -> None:
    import pytest

    p = provider(tmp_path)
    found = research_features_at(p, "AIRO", UPLOADED + dt.timedelta(hours=1))
    # research.v5 since Juno's S06-P11 review, should-fix 1, and research.v6 since her round-2 review, must-fix 1: the
    # same inputs can give another answer (a lookup by ISIN with no name)
    assert found["research_state"] == "FRESH" and found["match"] == "TICKER" and found["version"] == "research.v6"
    with pytest.raises(ValueError, match="not a valid ISIN"):
        research_features_at(p, "AIRO", UPLOADED + dt.timedelta(hours=1), isin="N/A")
