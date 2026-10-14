"""SEC EDGAR source and the point-in-time fundamentals store (S05-P07), on recorded responses."""

from __future__ import annotations

import datetime as dt
import io
import json
import urllib.error
from decimal import Decimal as D

import pytest

from velocity.data.fundamentals import FundamentalsStore
from velocity.data.sources import sec

UTC = dt.timezone.utc
SUB = {"cik": "202058", "name": "L3HARRIS", "filings": {"recent": {
    "accessionNumber": ["0001-26-000002", "0001-26-000001", "0001-25-000009", "0002-26-000003"],
    "filingDate": ["2026-07-29", "2026-04-30", "2026-02-20", "2026-08-01"],
    "acceptanceDateTime": ["2026-07-29T20:08:15.000Z", "2026-04-30T10:56:47.000Z", "", "2026-08-01T12:00:00.000Z"],
    "form": ["8-K", "8-K", "10-K", "25-NSE"], "items": ["2.02,9.01", "2.02,9.01", "", ""]}, "files": []}}
FACTS = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
    {"start": "2025-01-01", "end": "2025-12-31", "val": 21000000000, "accn": "0001-25-000009", "fy": 2025, "fp": "FY",
     "form": "10-K", "filed": "2026-02-20"},
    {"start": "2025-01-01", "end": "2025-12-31", "val": 21500000000, "accn": "0001-26-000001", "fy": 2025, "fp": "FY",
     "form": "8-K", "filed": "2026-04-30"}]}}}}}
TICKERS = {"fields": ["cik", "name", "ticker", "exchange"], "data": [[202058, "L3HARRIS TECHNOLOGIES", "LHX", "NYSE"]]}


class Resp(io.BytesIO):
    headers: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener(responses: dict, seen: list):
    def open_(req, timeout):
        seen.append((req.full_url, req.get_header("User-agent")))
        body = responses.get(req.full_url)
        if isinstance(body, int):
            raise urllib.error.HTTPError(req.full_url, body, "err", {}, None)
        return Resp(json.dumps(body).encode())
    return open_


def client(responses: dict, seen: list) -> sec.SecClient:
    return sec.SecClient("Velocity research test@example.org", opener=opener(responses, seen), sleep=lambda s: None)


def test_every_request_names_the_contact_and_backs_off_on_429() -> None:
    seen: list = []
    calls = iter([429, TICKERS])
    c = sec.SecClient("Velocity research test@example.org", sleep=lambda s: None,
                      opener=lambda req, t: opener({req.full_url: next(calls)}, seen)(req, t))
    assert sec.companies(c)["LHX"].cik == 202058
    assert len(seen) == 2 and all(ua == "Velocity research test@example.org" for _, ua in seen)


def test_the_contact_must_come_from_local_settings(tmp_path) -> None:
    path = tmp_path / "settings.toml"
    with pytest.raises(RuntimeError):
        sec.user_agent(path)
    path.write_text('[sec]\nuser_agent = "Velocity research someone@example.org"\n')
    assert sec.user_agent(path).endswith("someone@example.org")


def test_filings_events_and_facts_are_known_from_their_acceptance_time() -> None:
    seen: list = []
    c = client({sec.SUBMISSIONS_URL.format(name="CIK0000202058.json"): SUB,
                sec.FACTS_URL.format(cik=202058): FACTS}, seen)
    fs = sec.filings(c, 202058)
    assert [f.accepted.hour if f.accepted else None for f in sec.earnings_releases(fs)] == [10, 20]
    assert [f.form for f in sec.delistings(fs)] == ["25-NSE"]
    index = {f.accession: f for f in fs}
    facts = sec.facts(c, 202058, index)
    assert facts[0].known_at == dt.datetime(2026, 2, 21, 5, 0, tzinfo=UTC)  # no acceptance time: next NY midnight
    assert facts[1].known_at == dt.datetime(2026, 4, 30, 10, 56, 47, tzinfo=UTC)

    store = FundamentalsStore()
    assert store.add_facts(facts) == 2 and store.add_facts(facts) == 0  # append-only, never duplicated
    store.add_events(202058, "EARNINGS", sec.earnings_releases(fs))
    before = store.fact_history(202058, "Revenues", dt.datetime(2026, 3, 1, tzinfo=UTC))
    after = store.fact_history(202058, "Revenues", dt.datetime(2026, 5, 1, tzinfo=UTC))
    assert [r[2] for r in before] == [D("21000000000")]  # the restated value is not visible before it was filed
    assert [r[2] for r in after] == [D("21500000000")]
    assert store.fact_history(202058, "Revenues", dt.datetime(2026, 2, 20, 23, tzinfo=UTC)) == []
    assert len(store.events(202058, "EARNINGS", dt.datetime(2026, 5, 1, tzinfo=UTC))) == 1


def test_event_ciks_lets_a_long_load_resume() -> None:
    """S08-P09: the broad-universe event load (about 5,000 companies) skips companies already stored."""
    import datetime as dt
    from velocity.data.fundamentals import FundamentalsStore
    from velocity.data.sources.sec import Filing
    store = FundamentalsStore()
    assert store.event_ciks() == set()
    store.add_events(1927958, "EARNINGS", [Filing("a1", "8-K", dt.date(2026, 8, 13), None, ("2.02",))])
    assert store.event_ciks() == {1927958}


PAGE = """<div class="formGrouping"><div class="infoHead">Filing Date</div><div class="info">2026-07-30</div>
<div class="infoHead">Accepted</div>
<div class="info">2026-07-30 16:30:28</div></div>"""


def test_the_filing_page_gives_the_true_acceptance_time_in_new_york_time() -> None:
    """S11-P05 review, F1: Apple's page says 16:30:28 New York time (20:30:28 UTC in summer, 21:30:28 in winter);
    its submissions JSON says 00:30:28 UTC the next day, 4 hours late."""
    assert sec.page_accepted(PAGE) == dt.datetime(2026, 7, 30, 20, 30, 28, tzinfo=UTC)
    assert sec.page_accepted(PAGE.replace("2026-07-30 16:30:28", "2026-01-29 16:30:28")) == \
        dt.datetime(2026, 1, 29, 21, 30, 28, tzinfo=UTC)
    assert sec.page_accepted("<html>no time here</html>") is None
    seen: list = []
    url = sec.INDEX_URL.format(cik=320193, folder="000032019326000018", accession="0000320193-26-000018")
    c = sec.SecClient("Velocity research test@example.org", sleep=lambda s: None,
                      opener=lambda req, t: (seen.append(req.full_url), Resp(PAGE.encode()))[1])
    assert sec.index_accepted(c, 320193, "0000320193-26-000018") == dt.datetime(2026, 7, 30, 20, 30, 28, tzinfo=UTC)
    assert seen == [url]


def test_a_shifted_filers_times_are_corrected_and_publicity_stays_as_stored(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """S11-P05 F1: Apple's JSON says 00:30:28 UTC on 07-31 for a 16:30:28 New York acceptance on 07-30. The release time
    becomes 20:30:28 UTC on 07-30 (21:30 in winter); the event is still public only from the stored time."""
    stored = dt.datetime(2026, 7, 31, 0, 30, 28, tzinfo=UTC)
    assert sec.true_acceptance(stored, True) == dt.datetime(2026, 7, 30, 20, 30, 28, tzinfo=UTC)
    assert sec.true_acceptance(dt.datetime(2026, 1, 30, 2, 30, 28, tzinfo=UTC), True) == \
        dt.datetime(2026, 1, 29, 21, 30, 28, tzinfo=UTC)
    assert sec.true_acceptance(stored, False) == stored
    store = FundamentalsStore(str(tmp_path / "f.duckdb"))
    f = sec.Filing("0000320193-26-000018", "8-K", dt.date(2026, 7, 30), stored, ("2.02",))
    store.add_events(320193, "EARNINGS", [f])
    store.add_events(789019, "EARNINGS", [sec.Filing("0001193125-26-1", "8-K", dt.date(2026, 7, 29),
                                                     dt.datetime(2026, 7, 29, 20, 4, 53, tzinfo=UTC), ("2.02",))])
    assert store.release_times(320193, "EARNINGS", stored) == [stored]  # not checked yet: as stored
    store.set_time_shifts([(320193, True, stored, "page"), (789019, False, stored, "page")])
    assert store.release_times(320193, "EARNINGS", stored) == [dt.datetime(2026, 7, 30, 20, 30, 28, tzinfo=UTC)]
    assert store.release_times(320193, "EARNINGS", stored - dt.timedelta(seconds=1)) == []  # public from the stored time
    assert store.release_times(789019, "EARNINGS", stored) == [dt.datetime(2026, 7, 29, 20, 4, 53, tzinfo=UTC)]
    store.close()


def test_filers_are_classed_only_when_every_checked_filing_agrees() -> None:
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "sec_accept_check", Path(__file__).resolve().parents[2] / "scripts" / "sec_accept_check.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)  # type: ignore[union-attr]
    rows = [{"cik": "1", "accession": "a", "offset_minutes": "240"}, {"cik": "1", "accession": "b", "offset_minutes": "300"},
            {"cik": "2", "accession": "c", "offset_minutes": "0"}, {"cik": "3", "accession": "d", "offset_minutes": "0"},
            {"cik": "3", "accession": "e", "offset_minutes": "240"}, {"cik": "4", "accession": "f", "offset_minutes": ""}]
    classes, odd = script.classify(rows)
    assert {k: v[0] for k, v in classes.items()} == {1: True, 2: False} and sorted(odd) == [3, 4]
