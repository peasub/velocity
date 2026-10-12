"""Point-in-time daily-bar store on DuckDB (ADR-001, S05-P05).

Append-only: a correction is a new row with a later `known_at`. A read with `as_of` returns, for each
session, the newest row known at that moment, so backtests replay exactly what Velocity could have seen.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Iterable

from velocity.data.bars import Bar

_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)  # times come back as epoch microseconds: no pytz needed

_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_bar (
    security_id TEXT NOT NULL, symbol TEXT NOT NULL, session DATE NOT NULL,
    open DECIMAL(18,6) NOT NULL, high DECIMAL(18,6) NOT NULL, low DECIMAL(18,6) NOT NULL, close DECIMAL(18,6) NOT NULL,
    volume BIGINT NOT NULL, source TEXT NOT NULL, known_at TIMESTAMPTZ NOT NULL, quality TEXT NOT NULL,
    PRIMARY KEY (security_id, session, known_at)
)"""


class BarStore:
    def __init__(self, path: str = ":memory:") -> None:
        import duckdb  # pinned in requirements/data.txt
        self._db = duckdb.connect(path)
        self._db.execute("SET TimeZone = 'UTC'")
        self._db.execute(_SCHEMA)

    def add(self, bars: Iterable[Bar]) -> int:
        """Appends bars; a row with the same security, session and known_at is rejected, never overwritten."""
        rows = [(b.security_id, b.symbol, b.session, b.open, b.high, b.low, b.close, b.volume, b.source,
                 b.known_at.astimezone(dt.timezone.utc), b.quality) for b in bars]
        if not rows:
            return 0
        for row in rows:
            if any(Decimal(price).as_tuple().exponent < -6 for price in row[3:7]):
                raise ValueError("more than 6 decimal places would be rounded by DECIMAL(18,6)")
        self._db.executemany("INSERT INTO daily_bar VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: dt.datetime) -> list[Bar]:
        """The newest version of each session's bar known at `as_of`, in session order."""
        result = self._db.execute(
            """SELECT security_id, symbol, session, open, high, low, close, volume, source, epoch_us(known_at), quality
               FROM daily_bar
               WHERE security_id = ? AND session BETWEEN ? AND ? AND known_at <= ?
               QUALIFY row_number() OVER (PARTITION BY session ORDER BY known_at DESC) = 1
               ORDER BY session""",
            [security_id, start, end, as_of.astimezone(dt.timezone.utc)]).fetchall()
        return [Bar(r[0], r[1], r[2], Decimal(r[3]), Decimal(r[4]), Decimal(r[5]), Decimal(r[6]), int(r[7]), r[8],
                    _EPOCH + dt.timedelta(microseconds=r[9]), r[10]) for r in result]

    def loaded_ids(self) -> set[str]:
        """Securities that already have at least one bar stored."""
        return {r[0] for r in self._db.execute("SELECT DISTINCT security_id FROM daily_bar").fetchall()}

    def close(self) -> None:
        self._db.close()
