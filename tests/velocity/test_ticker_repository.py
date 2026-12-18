"""The Ticker Repository watch-list reader (S06-P13, task 1). Made-up fixtures in tmp_path; no network, no real snapshot."""

from __future__ import annotations

import csv
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

from velocity.research import ticker_repository as tr

ROOT = Path(__file__).resolve().parents[2]
HEADER = list(tr.EXPECTED_HEADER)
FETCHED = "2026-12-09T06:23:33Z"


def row(ticker, company="Co", sector="Sec", d="1", w="0", first="2026-09-01", last="2026-12-01",
        fw="SF2601", st="LIMITED", aliases=None):
    return [ticker, company, sector, d, w, first, last, fw, st, ticker if aliases is None else aliases]


ROWS = [
    row("AAA", "Alpha Corp", d="3", w="2", aliases="AAA / NYSE | AAA"),
    row("BBB", "Beta ADR", d="0", aliases="BBB"),                                 # ADR
    row("DFLI", aliases="DFLI | DFLI01 | DFLI02"),                         # run copies fold
    row("DFLIW", aliases="DFLIW"),                                         # warrant: refused
    row("WELL.TO", aliases="WELL.TO"),                                     # canadian
    row("LYSDY", aliases="LYSDY"),                                         # otc_foreign
    row("UNG", "Gas fund", aliases="UNG"),                                 # ETF: not in the reference
    row("CCC", d="x"),                                                     # bad number
    row("EEE", first="2026-13-45"),                                        # bad date
    row("FFF", first="2026-12-05", last="2026-12-01"),                     # last before first
    row("", aliases=""),                                                   # empty ticker
]
REFERENCE = [("AAA", "COMMON"), ("BBB", "ADR"), ("DFLI", "COMMON"), ("CCC", "COMMON"), ("EEE", "COMMON"),
             ("FFF", "COMMON"), ("GGG", "REIT"), ("HHH", "COMMON"), ("III", "COMMON")]


def write_snapshot(tmp_path, rows=ROWS, **over):
    doc = {"source": {"tab": "Ticker Repository"}, "read_by": "test", "fetched_at": FETCHED,
           "header": HEADER, "rows": rows}
    doc.update(over)
    p = tmp_path / "snap.json"
    p.write_text(json.dumps(doc))
    return p


def write_reference(tmp_path, entries=REFERENCE, extra=()):
    p = tmp_path / "ref.csv"
    with p.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "status", "security_id", "con_id", "type", "ibkr_name", "reason"])
        for sym, typ in entries:
            w.writerow([sym, "US", f"NYSE:{sym}", str(1000 + len(sym) + ord(sym[0])), typ, f"{sym} INC", "x"])
        for r in extra:
            w.writerow(r)
    return p


def build(tmp_path, rows=ROWS, entries=REFERENCE, extra=()):
    snap = tr.read_snapshot(write_snapshot(tmp_path, rows))
    return tr.build_watchlist(snap, tr.load_reference(write_reference(tmp_path, entries, extra)))


def by_ticker(wl):
    return {e.ticker: e for e in wl.entries}


def reasons(wl):
    return {r.ticker: r.reason for r in wl.refused}


def test_admits_us_common_and_adr_with_reference_fields(tmp_path):
    wl = build(tmp_path)
    got = by_ticker(wl)
    assert {"AAA", "BBB", "DFLI"} <= set(got)
    a = got["AAA"]
    assert (a.company, a.sector, a.discovery_hits, a.weekly_hits, a.discovered) == ("Alpha Corp", "Sec", 3, 2, True)
    assert a.first_seen == dt.date(2026, 9, 1) and a.last_seen == dt.date(2026, 12, 1)
    assert (a.security_id, a.type, a.ibkr_name) == ("NYSE:AAA", "COMMON", "AAA INC")
    assert a.con_id.isdigit()
    assert got["BBB"].type == "ADR" and got["BBB"].discovered is False


def test_refusals_carry_a_reason(tmp_path):
    r = reasons(build(tmp_path))
    assert r["WELL.TO"] == "canadian"
    assert r["LYSDY"] == "otc_foreign"
    assert r["UNG"] == "not_in_us_reference"
    assert r["CCC"] == "bad_row" and r["EEE"] == "bad_row" and r[""] == "bad_row"
    assert [x for x in build(tmp_path).refused if x.ticker == "FFF"][0].reason == "bad_row"


def test_warrant_label_when_not_in_reference(tmp_path):
    wl = build(tmp_path)
    assert reasons(wl)["DFLIW"] == "warrant"
    assert "DFLIW" not in by_ticker(wl)


def test_every_canadian_suffix_is_labelled(tmp_path):
    rows = [row(f"ZZZ{s}") for s in (".TO", ".V", ".VN", ".CN", ".NE")]
    wl = build(tmp_path, rows=rows)
    assert set(reasons(wl).values()) == {"canadian"} and len(wl.refused) == 5 and not wl.entries


def test_a_listed_ticker_never_admits_when_reference_lacks_it_even_if_it_looks_us(tmp_path):
    wl = build(tmp_path, rows=[row("ZZZZ")])
    assert reasons(wl) == {"ZZZZ": "not_in_us_reference"} and not wl.entries


def test_non_us_types_and_statuses_in_the_reference_do_not_admit(tmp_path):
    extra = [["ETFX", "US", "ARCA:ETFX", "5", "ETF", "FUND", "x"], ["FOO", "CA", "TSX:FOO", "6", "COMMON", "FOO", "x"]]
    wl = build(tmp_path, rows=[row("ETFX"), row("FOO")], extra=extra)
    assert not wl.entries and set(reasons(wl).values()) == {"not_in_us_reference"}


def test_alias_folding_run_copies_and_exchange_forms(tmp_path):
    got = by_ticker(build(tmp_path))
    assert got["DFLI"].aliases_folded == ("DFLI01", "DFLI02")
    assert got["AAA"].aliases_folded == ("AAA / NYSE",)
    assert "DFLIW" not in got["DFLI"].aliases_folded + got["DFLI"].merged_from


def test_a_warrant_alias_never_folds_or_merges(tmp_path):
    rows = [row("DFLI", aliases="DFLI | DFLIW | DFLI01"), row("DFLIW", aliases="DFLIW")]
    wl = build(tmp_path, rows=rows, entries=REFERENCE + [("DFLIW", "COMMON")])  # DFLIW listed, as a trap
    got = by_ticker(wl)
    assert got["DFLI"].aliases_folded == ("DFLI01",)
    assert got["DFLI"].aliases_unfolded == ("DFLIW",)
    assert got["DFLI"].merged_from == () and not wl.merges


def test_a_different_venue_alias_never_folds(tmp_path):
    rows = [row("AAA", aliases="AAA / TSX | AAA.TO | AAA / NASDAQ | AAAX")]
    e = by_ticker(build(tmp_path, rows=rows))["AAA"]
    assert e.aliases_folded == ("AAA / NASDAQ",)
    assert set(e.aliases_unfolded) == {"AAA / TSX", "AAA.TO", "AAAX"}


def test_a_ticker_that_is_its_own_word_ending_in_w_still_folds(tmp_path):
    rows = [row("C", aliases="C"), row("CW", aliases="CW / NYSE")]
    wl = build(tmp_path, rows=rows, entries=[("C", "COMMON"), ("CW", "COMMON")])
    assert by_ticker(wl)["CW"].aliases_folded == ("CW / NYSE",) and not wl.merges


def test_alias_naming_another_row_merges_the_two(tmp_path):
    rows = [row("AAA", d="3", w="1", first="2026-09-10", last="2026-11-01", fw="S2601", st="OLD",
                aliases="AAA | GGG"),
            row("GGG", "Gee", d="5", w="0", first="2026-08-01", last="2026-12-02", fw="SF2601", st="NEW",
                aliases="GGG")]
    wl = build(tmp_path, rows=rows)
    assert [e.ticker for e in wl.entries] == ["AAA"]
    e = wl.entries[0]
    assert e.merged_from == ("GGG",)
    assert (e.discovery_hits, e.weekly_hits) == (5, 1)
    assert e.first_seen == dt.date(2026, 8, 1) and e.last_seen == dt.date(2026, 12, 2)
    assert (e.latest_framework, e.latest_status) == ("SF2601", "NEW")  # from the row seen last
    assert [(m.tickers, m.why) for m in wl.merges] == [(("AAA", "GGG"), "alias")]
    assert wl.warnings


def test_alias_to_a_refused_row_does_not_merge(tmp_path):
    rows = [row("AAA", aliases="AAA | UNG"), row("UNG")]
    wl = build(tmp_path, rows=rows)
    assert [e.ticker for e in wl.entries] == ["AAA"] and not wl.merges
    assert by_ticker(wl)["AAA"].aliases_unfolded == ("UNG",)


def test_duplicate_ticker_rows_merge_with_a_warning(tmp_path):
    rows = [row("AAA", d="1", w="4", first="2026-09-05", last="2026-10-01"),
            row("BBB"),
            row("AAA", d="2", w="1", first="2026-09-01", last="2026-11-01")]
    wl = build(tmp_path, rows=rows)
    assert [e.ticker for e in wl.entries] == ["AAA", "BBB"]
    a = wl.entries[0]
    assert (a.discovery_hits, a.weekly_hits, a.first_seen, a.last_seen) == (
        2, 4, dt.date(2026, 9, 1), dt.date(2026, 11, 1))
    assert a.merged_from == ()
    assert [(m.tickers, m.why) for m in wl.merges] == [(("AAA",), "duplicate")]
    assert any("duplicate ticker row AAA" in w for w in wl.warnings)


def test_each_us_ticker_appears_once(tmp_path):
    wl = build(tmp_path)
    tickers = [e.ticker for e in wl.entries]
    assert len(tickers) == len(set(tickers))
    assert len(wl.entries) + len(wl.refused) == len(ROWS)  # no duplicates here, so every row is accounted for


def test_known_at_is_fetched_at_aware_utc_with_the_snapshot_hash(tmp_path):
    path = write_snapshot(tmp_path, fetched_at="2026-12-08T22:23:33-08:00")
    snap = tr.read_snapshot(path)
    assert snap.fetched_at == dt.datetime(2026, 12, 9, 6, 23, 33, tzinfo=dt.timezone.utc)
    assert snap.fetched_at.utcoffset() == dt.timedelta(0)
    import hashlib
    assert snap.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    wl = tr.build_watchlist(snap, tr.load_reference(write_reference(tmp_path)))
    assert wl.entries and all(e.known_at == snap.fetched_at and e.snapshot_sha256 == snap.sha256 for e in wl.entries)
    assert all(e.known_at.tzinfo is not None for e in wl.entries)


@pytest.mark.parametrize("over", [
    {"header": HEADER[:-1]},
    {"header": HEADER[:3] + ["Portfolio status"] + HEADER[3:]},
    {"header": [h.lower() for h in HEADER]},
    {"fetched_at": None},
    {"fetched_at": ""},
    {"fetched_at": "yesterday"},
    {"fetched_at": "2026-12-09T06:23:33"},   # naive
    {"fetched_at": "2026-12-09"},            # a date, no zone
    {"rows": [row("AAA")[:9]]},              # short row
    {"rows": [row("AAA") + ["extra"]]},      # long row
    {"rows": [row("AAA")[:3] + [4] + row("AAA")[4:]]},  # a non-string cell
    {"rows": "nope"},
])
def test_whole_file_refusals(tmp_path, over):
    doc = {"fetched_at": FETCHED, "header": HEADER, "rows": [row("AAA")]}
    doc.update(over)
    if over.get("fetched_at", 1) is None:
        del doc["fetched_at"]
    p = tmp_path / "s.json"
    p.write_text(json.dumps(doc))
    with pytest.raises(tr.SnapshotError):
        tr.read_snapshot(p)


def test_not_json_and_not_an_object_are_refused(tmp_path):
    for text in ("{not json", "[1, 2]"):
        p = tmp_path / "s.json"
        p.write_text(text)
        with pytest.raises(tr.SnapshotError):
            tr.read_snapshot(p)


def test_reference_without_columns_or_with_a_duplicate_symbol(tmp_path):
    p = tmp_path / "ref.csv"
    p.write_text("symbol,status\nAAA,US\n")
    with pytest.raises(tr.SnapshotError):
        tr.load_reference(p)
    ref = tr.load_reference(write_reference(tmp_path, [("AAA", "COMMON"), ("AAA", "COMMON"), ("BBB", "ADR")]))
    assert set(ref) == {"BBB"}  # a symbol listed twice is ambiguous: dropped, fail closed


def test_cli_counts_and_csv_header(tmp_path):
    snap, ref, out = write_snapshot(tmp_path), write_reference(tmp_path), tmp_path / "wl.csv"
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "si2601_watchlist.py"), "--snapshot", str(snap),
                           "--reference", str(ref), "--out", str(out)], capture_output=True, text=True, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    text = done.stdout
    assert "admitted: 3" in text and "refused: 8" in text
    assert "canadian: 1 (WELL.TO)" in text and "otc_foreign: 1 (LYSDY)" in text and "bad_row: 4" in text
    assert "folded aliases: 3" in text and "merges: 0" in text and "snapshot_sha256: " in text
    lines = list(csv.reader(out.open()))
    assert tuple(lines[0]) == tr.CSV_COLUMNS
    assert sorted(l[0] for l in lines[1:]) == ["AAA", "BBB", "DFLI"]


def test_cli_stdout_csv_and_refusal_exit_code(tmp_path):
    snap, ref = write_snapshot(tmp_path), write_reference(tmp_path)
    cmd = [sys.executable, str(ROOT / "scripts" / "si2601_watchlist.py"), "--reference", str(ref)]
    ok = subprocess.run(cmd + ["--snapshot", str(snap)], capture_output=True, text=True, cwd=tmp_path)
    assert ok.returncode == 0 and ok.stdout.splitlines()[0] == ",".join(tr.CSV_COLUMNS)
    bad = write_snapshot(tmp_path, fetched_at="2026-12-09T06:23:33")
    no = subprocess.run(cmd + ["--snapshot", str(bad)], capture_output=True, text=True, cwd=tmp_path)
    assert no.returncode == 2 and "REFUSED" in no.stderr and not no.stdout


def test_csv_never_carries_a_portfolio_status_column(tmp_path):
    assert not any("portfolio" in c.lower() for c in tr.CSV_COLUMNS)
    assert not any("portfolio" in c.lower() for c in tr.EXPECTED_HEADER)
    wl = build(tmp_path)
    for e in wl.entries:
        assert set(tr.entry_row(e)) == set(tr.CSV_COLUMNS)


# ---- Juno's round 1 (S06-P13): F1, F4-F8 --------------------------------------------------------------------------


def test_f1_an_alias_on_a_venue_outside_the_allow_list_never_merges(tmp_path):
    """Juno's probe: a US stock's name must not be lost because another row mentions it on a Canadian venue."""
    rows = [row("AAA", aliases="AAA | GGG / TSX VENTURE"), row("GGG", "Gee", aliases="GGG")]
    wl = build(tmp_path, rows=rows)
    assert [e.ticker for e in wl.entries] == ["AAA", "GGG"] and not wl.merges
    assert by_ticker(wl)["AAA"].merged_from == () and by_ticker(wl)["AAA"].aliases_unfolded == ("GGG / TSX VENTURE",)


@pytest.mark.parametrize("label", ["TSX VENTURE", "XTSE", "CBOE CANADA", "NEO EXCHANGE", "TSX", "LSE", "OTC",
                                   "SOMETHING NEW", "NYSE-CANADA", "NASDAQ.TO"])
def test_f1_any_label_outside_the_allow_list_neither_merges_nor_folds(tmp_path, label):
    rows = [row("AAA", aliases=f"AAA | GGG / {label} | AAA / {label}"), row("GGG")]
    wl = build(tmp_path, rows=rows)
    e = by_ticker(wl)["AAA"]
    assert [x.ticker for x in wl.entries] == ["AAA", "GGG"] and not wl.merges and not e.aliases_folded
    assert set(e.aliases_unfolded) == {f"GGG / {label}", f"AAA / {label}"}


@pytest.mark.parametrize("label", sorted(tr.US_VENUES - {""}) + ["nyse", " NYSE  American "])
def test_f1_a_us_venue_label_still_folds_and_merges(tmp_path, label):
    rows = [row("AAA", aliases=f"AAA / {label} | GGG / {label}"), row("GGG")]
    wl = build(tmp_path, rows=rows)
    assert [e.ticker for e in wl.entries] == ["AAA"] and by_ticker(wl)["AAA"].merged_from == ("GGG",)
    assert by_ticker(wl)["AAA"].aliases_folded == (f"AAA / {label}".strip(),)


def test_f1_a_bare_ticker_alias_keeps_the_old_rule(tmp_path):
    wl = build(tmp_path, rows=[row("AAA", aliases="AAA | GGG"), row("GGG")])
    assert [e.ticker for e in wl.entries] == ["AAA"] and wl.entries[0].merged_from == ("GGG",)


@pytest.mark.parametrize("bad", ["2026-W01-1", "2026W011", "2026-001", "20260901", "2026-9-01", "2026-09-1",
                                 "２０２６-09-01", " ", "2026-09-01T00:00"])
def test_f4_only_strict_yyyy_mm_dd_dates_are_read(tmp_path, bad):
    for kw in ({"first": bad}, {"last": bad}):
        wl = build(tmp_path, rows=[row("AAA", **kw)])
        assert not wl.entries and reasons(wl) == {"AAA": "bad_row"}


def test_f4_a_good_date_is_still_read(tmp_path):
    assert by_ticker(build(tmp_path, rows=[row("AAA", first="2026-09-01", last="2026-09-01")]))["AAA"].first_seen == \
        dt.date(2026, 9, 1)


def test_f5_a_portfolio_column_is_refused_by_name(tmp_path):
    for header in (HEADER[:3] + ["Portfolio status"] + HEADER[3:],          # an extra column
                   HEADER[:-1] + ["Portfolio status"],                       # replaces a column: still ten
                   HEADER[:-1] + ["my PORTFOLIO"]):
        p = write_snapshot(tmp_path, header=header)
        with pytest.raises(tr.SnapshotError, match="Portfolio"):
            tr.read_snapshot(p)
    with pytest.raises(tr.SnapshotError, match="not the expected"):  # another wrong header is refused, not by that name
        tr.read_snapshot(write_snapshot(tmp_path, header=HEADER[:-1]))


def test_f8_a_chain_of_aliases_merges_into_the_earliest_row(tmp_path):
    rows = [row("AAA", aliases="AAA | GGG"), row("GGG", d="7", aliases="GGG | HHH"), row("HHH", aliases="HHH")]
    wl = build(tmp_path, rows=rows)
    assert [e.ticker for e in wl.entries] == ["AAA"]
    e = wl.entries[0]
    assert e.merged_from == ("GGG", "HHH") and e.discovery_hits == 7
    assert [(m.tickers, m.why) for m in wl.merges] == [(("AAA", "GGG", "HHH"), "alias")]


def test_f8_a_duplicate_row_whose_second_copy_is_bad_leaves_the_first_alone(tmp_path):
    wl = build(tmp_path, rows=[row("AAA", d="2"), row("AAA", d="x")])
    assert [e.ticker for e in wl.entries] == ["AAA"] and wl.entries[0].discovery_hits == 2
    assert not wl.merges and [(r.ticker, r.reason) for r in wl.refused] == [("AAA", "bad_row")]
    wl = build(tmp_path, rows=[row("AAA", d="x"), row("AAA", d="2")])  # and the other way round
    assert wl.entries[0].discovery_hits == 2 and not wl.merges and len(wl.refused) == 1


def test_f8_an_entry_carries_no_level_price_quantity_or_holding_field():
    names = {f.name for f in tr.WatchEntry.__dataclass_fields__.values()} | set(tr.CSV_COLUMNS)
    banned = ("price", "level", "entry_", "stop", "target", "exit", "quantity", "shares", "holding", "position",
              "portfolio", "cost", "weight", "size", "buy", "sell")
    assert not [n for n in names for b in banned if b in n.lower()]


def test_f8_a_reference_with_an_encoding_error_is_refused_not_a_traceback(tmp_path):
    ref = tmp_path / "ref.csv"
    ref.write_bytes(b"symbol,status,security_id,con_id,type,ibkr_name\nAAA,US,NYSE:AAA,1,COMMON,\xff\xfe bad\n")
    with pytest.raises(tr.SnapshotError):
        tr.load_reference(ref)
    snap = write_snapshot(tmp_path)
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "si2601_watchlist.py"), "--snapshot", str(snap),
                           "--reference", str(ref)], capture_output=True, text=True, cwd=tmp_path)
    assert done.returncode == 2 and "REFUSED:" in done.stderr and "Traceback" not in done.stderr and not done.stdout


def test_f6_a_snapshot_from_the_future_is_refused_and_the_clock_is_passed_in(tmp_path):
    p = write_snapshot(tmp_path, fetched_at="2026-12-09T06:23:33Z")
    at = dt.datetime(2026, 12, 9, 6, 23, 33, tzinfo=dt.timezone.utc)
    assert tr.read_snapshot(p, clock=lambda: at).fetched_at == at                      # now: fine
    assert tr.read_snapshot(p, clock=lambda: at - dt.timedelta(minutes=4)).fetched_at == at  # inside the slack
    with pytest.raises(tr.SnapshotError, match="future"):
        tr.read_snapshot(p, clock=lambda: at - dt.timedelta(minutes=6))
    with pytest.raises(tr.SnapshotError, match="future"):
        tr.read_snapshot(write_snapshot(tmp_path, fetched_at="2099-01-01T00:00:00Z"))   # the wall clock by default
    with pytest.raises(ValueError):
        tr.read_snapshot(p, clock=lambda: dt.datetime(2026, 12, 10))  # a naive clock (ADR-008)
    future = write_snapshot(tmp_path, fetched_at="2099-01-01T00:00:00Z")
    assert tr.parse_snapshot(future.read_bytes()).fetched_at.year == 2099  # the pure parser stays clock-free


def test_f6_f7_the_cli_prints_the_snapshot_age_and_the_frozen_reference_note(tmp_path):
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "si2601_watchlist.py"), "--snapshot",
                           str(write_snapshot(tmp_path)), "--reference", str(write_reference(tmp_path)), "--out",
                           str(tmp_path / "o.csv")], capture_output=True, text=True, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert "snapshot age: " in done.stdout and " days" in done.stdout
    assert "may include names listed after the 2026-10-12 reference; S13-P06 refreshes it" in done.stdout
    none = subprocess.run([sys.executable, str(ROOT / "scripts" / "si2601_watchlist.py"), "--snapshot",
                           str(write_snapshot(tmp_path, rows=[row("AAA")])), "--reference",
                           str(write_reference(tmp_path)), "--out", str(tmp_path / "o.csv")],
                          capture_output=True, text=True, cwd=tmp_path)
    assert "2026-10-12 reference" not in none.stdout  # said only when there is such a refusal
