"""File-based ResearchProvider (S06-P02): point in time, reruns, stale and rejected files, report requests."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from test_botdata import TEMPLATE, airo
from velocity.research.provider import FileResearchProvider, price_basis

UTC = dt.timezone.utc


class Clock:
    def __init__(self, at: dt.datetime) -> None:
        self.at = at

    def __call__(self) -> dt.datetime:
        return self.at


def write(folder: Path, ticker: str, generated: str, *, supersedes: str | None = None,
          change: Any = None) -> str:
    data = airo()
    stamp = generated.replace("-", "").replace(":", "")
    run_id = f"{stamp}_{ticker}_S2601"
    data["run"].update(run_id=run_id, generated_at_utc=generated, source_cutoff_utc=None, supersedes_run_id=supersedes)
    data["instrument"].update(ticker=ticker, isin=None)
    data["market_snapshot"]["price_basis"] = "Full-market Oct 7 closing price"
    if change:
        change(data)
    (folder / f"BOT_DATA_{ticker}_S2601_v1.4.2_{stamp}.json").write_text(json.dumps(data), encoding="utf-8")
    return run_id


def test_candidates_are_the_active_fresh_runs_velocity_knew_at_the_time(tmp_path: Path) -> None:
    clock = Clock(dt.datetime(2026, 10, 8, 2, 0, tzinfo=UTC))
    provider = FileResearchProvider(tmp_path, clock=clock)
    (tmp_path / TEMPLATE.name).write_bytes(TEMPLATE.read_bytes())  # templates are not reports
    airo_id = write(tmp_path, "AIRO", "2026-10-08T01:25:35Z")
    first = provider.candidates(clock.at)
    assert [c.run_id for c in first] == [airo_id]
    c = first[0]
    assert c.gem_10 == Decimal("6.285") and c.verdict == "WATCH" and c.price_basis == "CLOSE"
    assert c.operator_selected and not c.provisional and c.known_at == clock.at
    assert any(lvl.name == "preferred_entry" and lvl.low == Decimal("5.72") for lvl in c.levels)

    clock.at = dt.datetime(2026, 10, 9, 12, 0, tzinfo=UTC)
    pacb_id = write(tmp_path, "PACB", "2026-10-09T11:00:00Z")
    assert provider.candidates(dt.datetime(2026, 10, 9, 0, 0, tzinfo=UTC))[0].run_id == airo_id  # PACB unknown then
    now = provider.candidates(clock.at)
    assert [c.run_id for c in now] == [pacb_id, airo_id]  # newest first
    assert now[1].known_at == dt.datetime(2026, 10, 8, 2, 0, tzinfo=UTC)  # first-seen time never moves
    assert provider.candidates(dt.datetime(2026, 10, 30, tzinfo=UTC)) == []  # both stale by then


def test_reruns_and_bad_files_are_set_aside_with_reasons(tmp_path: Path) -> None:
    clock = Clock(dt.datetime(2026, 10, 6, tzinfo=UTC))
    provider = FileResearchProvider(tmp_path, clock=clock)
    early = write(tmp_path, "PACB", "2026-10-05T00:13:36Z")
    late = write(tmp_path, "PACB", "2026-10-05T03:14:16Z")
    write(tmp_path, "DFLI", "2026-10-05T18:55:00Z",
          change=lambda d: d["run"].update(do_not_treat_as_direct_order=False))
    (tmp_path / "BOT_DATA_UMAC_S2601_v1.4.2_20261005T010105Z.json").write_text("{broken", encoding="utf-8")
    found = provider.candidates(clock.at)
    assert [c.run_id for c in found] == [late]
    assert [r.run_id for r in provider.set_aside] == [early]
    assert sorted({i.code for r in provider.rejected for i in r.issues if i.error}) == ["MALFORMED", "NOT_REFERENCE_ONLY"]


def test_provisional_runs_are_marked(tmp_path: Path) -> None:
    clock = Clock(dt.datetime(2026, 10, 6, tzinfo=UTC))
    write(tmp_path, "ATLX", "2026-10-05T16:41:14Z", change=lambda d: d["run"].update(analysis_status="PROVISIONAL"))
    found = FileResearchProvider(tmp_path, clock=clock).candidates(clock.at)
    assert found[0].provisional and "PROVISIONAL" in found[0].warnings


def test_report_requests_are_recorded_once_a_day(tmp_path: Path) -> None:
    clock = Clock(dt.datetime(2026, 10, 12, 14, 0, tzinfo=UTC))
    provider = FileResearchProvider(tmp_path, clock=clock)
    first = provider.request_report("PACB", "report is 7 days old and price is near the entry zone")
    again = provider.request_report("PACB", "same")
    assert not first.repeated and again.repeated
    clock.at += dt.timedelta(hours=25)
    assert not provider.request_report("PACB", "still needed").repeated
    lines = (tmp_path / "requests.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["status"] for line in lines] == ["OPEN", "OPEN"]


def test_price_basis_is_read_from_the_reports_wording() -> None:
    assert price_basis("Full-market Oct 7 closing price via FMP") == "CLOSE"
    assert price_basis("Live intraday quote 11:42 ET") == "INTRADAY"
    assert price_basis(None) is None and price_basis("provider snapshot") is None
