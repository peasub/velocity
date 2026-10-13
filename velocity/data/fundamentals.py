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

    def events(self, cik: int, kind: str, as_of: dt.datetime) -> list[dt.datetime]:
        rows = self._db.execute("""SELECT epoch_us(known_at) FROM sec_event WHERE cik = ? AND kind = ? AND known_at <= ?
                                   ORDER BY known_at""", [cik, kind, as_utc(as_of, "as_of")]).fetchall()
        return [_EPOCH + dt.timedelta(microseconds=r[0]) for r in rows]

    def event_ciks(self) -> set[int]:
        """Companies with any event stored, so a long load can resume where it stopped (S08-P09)."""
        return {c for (c,) in self._db.execute("SELECT DISTINCT cik FROM sec_event").fetchall()}

    def counts(self) -> dict[str, int]:
        return {"facts": self._db.execute("SELECT count(*) FROM sec_fact").fetchone()[0],
                "events": self._db.execute("SELECT count(*) FROM sec_event").fetchone()[0]}

    def close(self) -> None:
        self._db.close()
