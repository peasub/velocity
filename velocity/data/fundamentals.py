"""Point-in-time store for SEC facts and events (S05-P07; ADR-001). Append-only DuckDB, outside git.

A read with ``as_of`` returns only what had been filed by then; a naive ``as_of`` is refused (ADR-008; Juno's
S05-P09 review, N1). For each period, it returns the newest
filing's value known at that moment, so a restatement appears only from the day it was filed.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Iterable

from velocity.data.bars import as_utc
from velocity.data.sources.sec import Fact, Filing

_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS sec_fact (
        cik BIGINT NOT NULL, taxonomy TEXT NOT NULL, concept TEXT NOT NULL, unit TEXT NOT NULL,
        period_start DATE, period_end DATE NOT NULL, value DECIMAL(38,6) NOT NULL, form TEXT NOT NULL,
        fiscal_year INTEGER, fiscal_period TEXT, accession TEXT NOT NULL, known_at TIMESTAMPTZ NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS sec_event (
        cik BIGINT NOT NULL, kind TEXT NOT NULL, form TEXT NOT NULL, accession TEXT NOT NULL,
        filed DATE NOT NULL, known_at TIMESTAMPTZ NOT NULL, PRIMARY KEY (cik, kind, accession))""",
    # Whether EDGAR's submissions JSON carries a filer's acceptance times shifted by the New York offset, measured
    # against its filing pages (S11-P05, Juno's review F1; scripts/sec_accept_check.py).
    """CREATE TABLE IF NOT EXISTS sec_time_shift (
        cik BIGINT PRIMARY KEY, shifted BOOLEAN NOT NULL, checked_at TIMESTAMPTZ NOT NULL, evidence TEXT NOT NULL)""",
]


class FundamentalsStore:
    def __init__(self, path: str = ":memory:", read_only: bool = False) -> None:
        """``read_only`` opens an existing store for reading only, so a report can run beside a long load (S11-P05
        review, F9)."""
        import duckdb
        self._db = duckdb.connect(path, read_only=read_only)
        self._db.execute("SET TimeZone = 'UTC'")
        if not read_only:
            for ddl in _SCHEMA:
                self._db.execute(ddl)

    def add_facts(self, facts: Iterable[Fact]) -> int:
        """Append facts not stored yet (same company, concept, unit, period and filing are kept once)."""
        rows = [(f.cik, f.taxonomy, f.concept, f.unit, f.period_start, f.period_end, f.value, f.form, f.fiscal_year,
                 f.fiscal_period, f.accession, f.known_at) for f in facts]
        if not rows:
            return 0
        self._db.execute("CREATE TEMP TABLE IF NOT EXISTS incoming AS SELECT * FROM sec_fact LIMIT 0")
        self._db.execute("DELETE FROM incoming")
        self._db.executemany("INSERT INTO incoming VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        before = self._db.execute("SELECT count(*) FROM sec_fact").fetchone()[0]
        self._db.execute("""INSERT INTO sec_fact SELECT DISTINCT i.* FROM incoming i WHERE NOT EXISTS (
            SELECT 1 FROM sec_fact s WHERE s.cik = i.cik AND s.concept = i.concept AND s.unit = i.unit
            AND s.period_end = i.period_end AND s.period_start IS NOT DISTINCT FROM i.period_start
            AND s.accession = i.accession)""")
        return self._db.execute("SELECT count(*) FROM sec_fact").fetchone()[0] - before

    def add_events(self, cik: int, kind: str, filings: Iterable[Filing]) -> int:
        from velocity.data.sources.sec import known_at
        rows = [(cik, kind, f.form, f.accession, f.filed, known_at(f.filed, f.accepted)) for f in filings]
        before = self._db.execute("SELECT count(*) FROM sec_event").fetchone()[0]
        if rows:
            self._db.executemany("INSERT OR IGNORE INTO sec_event VALUES (?,?,?,?,?,?)", rows)
        return self._db.execute("SELECT count(*) FROM sec_event").fetchone()[0] - before

    def fact_history(self, cik: int, concept: str, as_of: dt.datetime, unit: str | None = None) -> list[tuple]:
        """(period_start, period_end, value, form, accession, known_at) per period, newest version known at as_of."""
        rows = self._db.execute(
            """SELECT period_start, period_end, value, form, accession, epoch_us(known_at) FROM sec_fact
               WHERE cik = ? AND concept = ? AND (? IS NULL OR unit = ?) AND known_at <= ?
               QUALIFY row_number() OVER (PARTITION BY period_start, period_end ORDER BY known_at DESC, accession DESC) = 1
               ORDER BY period_end, period_start""",
            [cik, concept, unit, unit, as_utc(as_of, "as_of")]).fetchall()
        return [(r[0], r[1], Decimal(r[2]), r[3], r[4], _EPOCH + dt.timedelta(microseconds=r[5])) for r in rows]

    def fact_values(self, cik: int, concept: str, as_of: dt.datetime, unit: str | None,
                    period_start: dt.date | None, period_end: dt.date) -> list[Decimal]:
        """Every distinct value that the newest filing known at ``as_of`` gives one period, smallest first.

        ``fact_history`` returns one row per period. When one filing gives a period two values (two share classes on
        one cover date: EDGAR's company facts drop the class), it keeps one of them, picked by load order. This read
        shows that there were several (Juno's S06-P08 review, should-fix 7)."""
        rows = self._db.execute(
            """SELECT DISTINCT value FROM (
                   SELECT value, rank() OVER (ORDER BY known_at DESC, accession DESC) AS newest FROM sec_fact
                   WHERE cik = ? AND concept = ? AND (? IS NULL OR unit = ?) AND known_at <= ?
                   AND period_end = ? AND period_start IS NOT DISTINCT FROM ?)
               WHERE newest = 1 ORDER BY value""",
            [cik, concept, unit, unit, as_utc(as_of, "as_of"), period_end, period_start]).fetchall()
        return [Decimal(r[0]) for r in rows]

    def events(self, cik: int, kind: str, as_of: dt.datetime) -> list[dt.datetime]:
        rows = self._db.execute("""SELECT epoch_us(known_at) FROM sec_event WHERE cik = ? AND kind = ? AND known_at <= ?
                                   ORDER BY known_at""", [cik, kind, as_utc(as_of, "as_of")]).fetchall()
        return [_EPOCH + dt.timedelta(microseconds=r[0]) for r in rows]

    def release_times(self, cik: int, kind: str, as_of: dt.datetime) -> list[dt.datetime]:
        """When each event known by ``as_of`` really happened, for reaction sessions and release days (S11-P05 F1).

        Publicity still counts from the stored ``known_at`` (late is safe), so the set of events is the same as
        ``events``. For a filer whose EDGAR JSON is shifted, the stored time is the true time plus the New York
        offset (4 hours in summer, 5 in winter), so the true UTC time is the stored time's New York wall clock.
        A filer not checked yet keeps its stored time."""
        import duckdb

        from velocity.data.sources.sec import true_acceptance
        try:
            shifted = self._db.execute("SELECT shifted FROM sec_time_shift WHERE cik = ?", [cik]).fetchone()
        except duckdb.CatalogException:  # an older store opened read-only has no such table yet: nothing checked
            shifted = None
        return [true_acceptance(t, bool(shifted and shifted[0])) for t in self.events(cik, kind, as_of)]

    def set_time_shifts(self, rows: Iterable[tuple[int, bool, dt.datetime, str]]) -> int:
        """Record (cik, shifted, checked_at, evidence) per filer; a later check replaces an earlier one."""
        rows = [(c, s, as_utc(t, "checked_at"), e) for c, s, t, e in rows]
        if rows:
            self._db.executemany("INSERT OR REPLACE INTO sec_time_shift VALUES (?,?,?,?)", rows)
        return len(rows)

    def time_shift_ciks(self) -> set[int]:
        """Filers whose EDGAR time shift has been checked (VH-06 refuses a verdict run with releases from any other)."""
        import duckdb
        try:
            return {c for (c,) in self._db.execute("SELECT cik FROM sec_time_shift").fetchall()}
        except duckdb.CatalogException:  # an older store opened read-only has no such table: nothing checked
            return set()

    def event_ciks(self) -> set[int]:
        """Companies with any event stored, so a long load can resume where it stopped (S08-P09)."""
        return {c for (c,) in self._db.execute("SELECT DISTINCT cik FROM sec_event").fetchall()}

    def counts(self) -> dict[str, int]:
        return {"facts": self._db.execute("SELECT count(*) FROM sec_fact").fetchone()[0],
                "events": self._db.execute("SELECT count(*) FROM sec_event").fetchone()[0]}

    def close(self) -> None:
        self._db.close()
