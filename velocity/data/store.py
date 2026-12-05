"""Point-in-time daily-bar store on DuckDB (ADR-001, S05-P05).

Append-only: a correction is a new row with a later `known_at`. A read with `as_of` returns, for each
session, the newest row known at that moment, so backtests replay exactly what Velocity could have seen.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Iterable

from velocity.data.bars import PRICE_MAX, Bar, as_utc
from velocity.data.universe import ticker_of

_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)  # times come back as epoch microseconds: no pytz needed
BIGINT_LIMIT = 2**63  # DuckDB BIGINT holds up to 2**63 - 1 (security_map.con_id)
# security_map.source of IBKR's own answers (`velocity.broker.contracts.record`: ``IBKR:<id type>:<id>``), and of the
# ones IBKR qualified by an ISIN or a CUSIP, the only rows risk's paper and live contract source reads (S13-P06)
IBKR_SOURCE = "IBKR:"
QUALIFIED_SOURCES = ("IBKR:ISIN:", "IBKR:CUSIP:")


class SupersededByIbkr(ValueError):
    """A mapping without ``reassert`` that disagrees with IBKR's newest answer in the map (Juno's S13-P06 round 1,
    P2-2): a replayed file never renames a conId IBKR named, nor moves a name to another conId than IBKR gave it."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_bar (
    security_id TEXT NOT NULL, symbol TEXT NOT NULL, session DATE NOT NULL,
    open DECIMAL(18,6) NOT NULL, high DECIMAL(18,6) NOT NULL, low DECIMAL(18,6) NOT NULL, close DECIMAL(18,6) NOT NULL,
    volume BIGINT NOT NULL, source TEXT NOT NULL, known_at TIMESTAMPTZ NOT NULL, quality TEXT NOT NULL,
    con_id BIGINT,
    PRIMARY KEY (security_id, session, known_at)
)"""
# A pull that stored no bar: IBKR could not qualify the conId, or answered with no bars (S08-P06, Juno's R4-1). Bars
# record their own pulls (``known_at``); without this table such a pull leaves no trace in the store.
UNKNOWN_CONTRACT, EMPTY = "unknown_contract", "empty"
_PULL_LOG = """
CREATE TABLE IF NOT EXISTS pull_log (
    security_id TEXT NOT NULL, con_id BIGINT, answer TEXT NOT NULL, known_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (security_id, known_at)
)"""


class BarStore:
    def __init__(self, path: str = ":memory:") -> None:
        import duckdb  # pinned in requirements/data.txt
        self._db = duckdb.connect(path)
        self._db.execute("SET TimeZone = 'UTC'")
        self._db.execute(_SCHEMA)
        self._db.execute("ALTER TABLE daily_bar ADD COLUMN IF NOT EXISTS con_id BIGINT")  # stores made before con_id
        self.duplicates_dropped: list[tuple[str, dt.date]] = []
        self._db.execute("""CREATE TABLE IF NOT EXISTS security_map (security_id TEXT NOT NULL, con_id BIGINT NOT NULL,
            source TEXT NOT NULL, known_at TIMESTAMPTZ NOT NULL, PRIMARY KEY (security_id, con_id, known_at))""")
        self._db.execute(_PULL_LOG)

    def add(self, bars: Iterable[Bar]) -> int:
        """Appends one batch atomically: all of it or none of it. A row with the same security, session and known_at
        as a stored row fails the whole batch; never overwritten. A session repeated inside one batch (one pull) keeps
        its first row; the others are listed in ``duplicates_dropped`` for the coverage report."""
        rows, seen = [], set()
        self.duplicates_dropped = []
        for b in bars:
            key = (b.security_id, b.session, b.known_at)
            if key in seen:
                self.duplicates_dropped.append((b.security_id, b.session))
                continue
            seen.add(key)
            rows.append((b.security_id, b.symbol, b.session, b.open, b.high, b.low, b.close, b.volume, b.source,
                         b.known_at.astimezone(dt.timezone.utc), b.quality, b.con_id))
        if not rows:
            return 0
        for row in rows:
            if any(Decimal(price).as_tuple().exponent < -6 for price in row[3:7]):
                raise ValueError("more than 6 decimal places would be rounded by DECIMAL(18,6)")
            if any(Decimal(price) > PRICE_MAX for price in row[3:7]):
                raise ValueError(f"{row[0]} {row[2]}: a price above {PRICE_MAX} does not fit DECIMAL(18,6) "
                                 "(drop it with quality.storable first)")
        self._db.execute("BEGIN TRANSACTION")
        try:
            self._db.executemany(
                "INSERT INTO daily_bar (security_id, symbol, session, open, high, low, close, volume, source, known_at, "
                "quality, con_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        except Exception:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")
        return len(rows)

    def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: dt.datetime) -> list[Bar]:
        """The newest version of each session's bar known at `as_of`, in session order."""
        result = self._db.execute(
            """SELECT security_id, symbol, session, open, high, low, close, volume, source, epoch_us(known_at), quality,
                      con_id
               FROM daily_bar
               WHERE security_id = ? AND session BETWEEN ? AND ? AND known_at <= ?
               QUALIFY row_number() OVER (PARTITION BY session ORDER BY known_at DESC) = 1
               ORDER BY session""",
            [security_id, start, end, as_utc(as_of, "as_of")]).fetchall()
        return [Bar(r[0], r[1], r[2], Decimal(r[3]), Decimal(r[4]), Decimal(r[5]), Decimal(r[6]), int(r[7]), r[8],
                    _EPOCH + dt.timedelta(microseconds=r[9]), r[10], r[11]) for r in result]

    def loaded_ids(self) -> set[str]:
        """Securities that already have at least one bar stored."""
        return {r[0] for r in self._db.execute("SELECT DISTINCT security_id FROM daily_bar").fetchall()}

    def add_mapping(self, security_id: str, con_id: int, source: str, known_at: dt.datetime, *,
                    reassert: bool = False) -> bool:
        """Record that ``security_id`` is IBKR contract ``con_id`` (ADR-009). Append-only: bars are never rewritten;
        a later mapping (a ticker change) is a new row. Returns False when that mapping is already the current one:
        the security's newest conId is ``con_id``. With ``reassert`` (IBKR's own answer, read now:
        `velocity.broker.contracts.record`), it must also be the conId's newest name in the map, so a ticker that
        changes back is recorded again (S13-P06).

        Only ``reassert`` may go against IBKR (Juno's S13-P06 round 1, P2-2): without it, a mapping whose conId IBKR
        last named otherwise, or whose name IBKR last gave another conId, is refused with `SupersededByIbkr`. IBKR's
        answer is its newest rows whose source starts ``IBKR:``, whenever recorded, and only while it still stands:
        a name IBKR last gave conId A no longer blocks the name when IBKR has since named A otherwise (a ticker taken
        over by another company). So a replayed universe file (``scripts/backfill_con_ids.py``) never undoes a rename
        IBKR answered, in either order: file first or IBKR first.

        Values are checked where they enter the store (S13-P06): a US security id (``VENUE:TICKER``, `ticker_of`), a
        conId from 1 that fits BIGINT, a source text, a UTC-aware time. One name per conId and one conId per name at a
        time: a second at the same ``known_at`` is refused (ValueError), so `con_id` and `security_id` never pick."""
        ticker_of(security_id)
        if isinstance(con_id, bool) or not isinstance(con_id, int) or not 1 <= con_id < BIGINT_LIMIT:
            raise ValueError(f"a conId is a whole number from 1 that fits BIGINT, not {con_id!r}")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("a mapping names its source")
        known_at = as_utc(known_at, "known_at")
        if self.con_id(security_id, known_at) == con_id and (
                not reassert or self.security_id(con_id, known_at) == security_id):
            return False
        if not reassert:  # IBKR's answers that still stand: a later IBKR row has not moved them on (self-review)
            names = {n for n in self._ibkr_answer("con_id", con_id) - {security_id}
                     if con_id in self._ibkr_answer("security_id", n)}
            con_ids = {c for c in self._ibkr_answer("security_id", security_id) - {con_id}
                       if security_id in self._ibkr_answer("con_id", c)}
            said = [f"{n} is conId {con_id}" for n in names] + [f"{security_id} is conId {c}" for c in con_ids]
            if said:
                raise SupersededByIbkr(f"{security_id} as conId {con_id} is not recorded: IBKR's newest answer says "
                                       f"{'; '.join(sorted(said))}, and only IBKR's own answer (reassert) changes that")
        clash = self._db.execute(
            """SELECT security_id, con_id FROM security_map WHERE known_at = ?
               AND ((con_id = ? AND security_id <> ?) OR (security_id = ? AND con_id <> ?))""",
            [known_at, con_id, security_id, security_id, con_id]).fetchone()
        if clash:
            raise ValueError(f"{clash[0]} is already conId {clash[1]} at {known_at.isoformat()}: one name per conId "
                             "and one conId per name at a time")
        self._db.execute("INSERT INTO security_map VALUES (?,?,?,?)", [security_id, con_id, source, known_at])
        return True

    def _ibkr_answer(self, by: str, value: object) -> set[object]:
        """IBKR's newest answer in the map for ``by`` = ``value`` (rows whose source starts ``IBKR:``, recorded at any
        time): the names IBKR last gave a conId (``by="con_id"``), or the conIds it last gave a name."""
        other = {"con_id": "security_id", "security_id": "con_id"}[by]
        rows = self._db.execute(
            f"""SELECT {other} FROM (SELECT {other}, known_at, max(known_at) OVER () AS newest FROM security_map
                                     WHERE {by} = ? AND starts_with(source, ?))
                WHERE known_at = newest""", [value, IBKR_SOURCE]).fetchall()
        return {r[0] for r in rows}

    def security_ids(self, con_id: int, as_of: dt.datetime) -> list[tuple[str, dt.datetime]]:
        """Every name the conId map gave ``con_id`` by ``as_of``, each with the newest time it was recorded, oldest
        first: a ticker change reads as a second name for the same conId (ADR-009; S13-P06). The map only, never the
        bars: ``daily_bar.security_id`` is the universe row a pull was filed under, not IBKR's name for the conId."""
        rows = self._db.execute(
            """SELECT security_id, epoch_us(MAX(known_at)) AS newest FROM security_map
               WHERE con_id = ? AND known_at <= ? GROUP BY security_id ORDER BY newest, security_id""",
            [con_id, as_utc(as_of, "as_of")]).fetchall()
        return [(r[0], _EPOCH + dt.timedelta(microseconds=r[1])) for r in rows]

    def security_id(self, con_id: int, as_of: dt.datetime) -> str | None:
        """The newest name the conId map gives ``con_id`` at ``as_of`` (to follow a ticker change, ADR-009), or None
        when it gives none. Two names recorded at the same newest time raise LookupError: never a pick (fails closed;
        `add_mapping` refuses to write such a pair, which an older store may still hold)."""
        names = self.security_ids(con_id, as_of)
        if not names:
            return None
        if len(names) > 1 and names[-1][1] == names[-2][1]:
            raise LookupError(f"conId {con_id} has two names at {names[-1][1].isoformat()}")
        return names[-1][0]

    def current_security_id(self, security_id: str, as_of: dt.datetime) -> str:
        """The name the security has at ``as_of``, following a ticker change through its conId (ADR-009): the conId's
        newest name in the map, or ``security_id`` itself when it has no conId or the map names none for it."""
        con_id = self.con_id(security_id, as_of)
        return (self.security_id(con_id, as_of) if con_id is not None else None) or security_id

    def add_answer(self, security_id: str, con_id: int | None, answer: str, known_at: dt.datetime) -> None:
        """Record a pull that stored no bar, at the time its answer came back: ``UNKNOWN_CONTRACT`` (IBKR could not
        qualify the conId) or ``EMPTY`` (no bars, after the loader's retry). Append-only, as the bars are: a row with the
        same security and time fails; nothing is updated or deleted."""
        if answer not in (UNKNOWN_CONTRACT, EMPTY):
            raise ValueError(f"a pull log answer is {UNKNOWN_CONTRACT!r} or {EMPTY!r}, not {answer!r}")
        self._db.execute("INSERT INTO pull_log VALUES (?,?,?,?)",
                         [security_id, con_id, answer, as_utc(known_at, "known_at")])

    def answers(self, security_id: str, as_of: dt.datetime) -> list[tuple[str, dt.datetime]]:
        """The answers without bars recorded for ``security_id`` and known at ``as_of``, oldest first."""
        rows = self._db.execute(
            "SELECT answer, epoch_us(known_at) FROM pull_log WHERE security_id = ? AND known_at <= ? ORDER BY known_at",
            [security_id, as_utc(as_of, "as_of")]).fetchall()
        return [(r[0], _EPOCH + dt.timedelta(microseconds=r[1])) for r in rows]

    def con_id(self, security_id: str, as_of: dt.datetime) -> int | None:
        """The IBKR contract id known for ``security_id`` at ``as_of``: the newest from the bars or the map, whatever
        its source. Two conIds at the same newest time raise LookupError: never a pick (S13-P06). Risk's paper and live
        contract source reads `qualified_con_id` instead (Juno's S13-P06 round 1, P2-3)."""
        rows = self._db.execute(
            """SELECT DISTINCT con_id FROM (
                   SELECT con_id, known_at, max(known_at) OVER () AS newest FROM (
                       SELECT con_id, known_at FROM daily_bar WHERE security_id = ? AND con_id IS NOT NULL
                       UNION ALL SELECT con_id, known_at FROM security_map WHERE security_id = ?)
                   WHERE known_at <= ?)
               WHERE known_at = newest""",
            [security_id, security_id, as_utc(as_of, "as_of")]).fetchall()
        if len(rows) > 1:
            raise LookupError(f"{security_id} has {len(rows)} conIds at one time: never a pick")
        return int(rows[0][0]) if rows else None

    def qualified_con_id(self, security_id: str, as_of: dt.datetime) -> int | None:
        """The conId IBKR qualified for ``security_id`` by its ISIN or CUSIP, the newest known at ``as_of``: map rows
        whose source starts with one of `QUALIFIED_SOURCES` (`velocity.broker.contracts.record`) only, never a bar's
        conId or a universe file's (resolved by symbol and company name). Risk's paper and live contract source reads
        this (`velocity.engine.wiring.qualified_contracts`; Juno's S13-P06 round 1, P2-3), so a security not yet
        qualified is None, its ``CONTRACT_UNKNOWN`` veto (fails closed). Two conIds at the same newest time raise
        LookupError (``CONTRACT_UNREADABLE``): never a pick."""
        rows = self._db.execute(
            """SELECT DISTINCT con_id FROM (
                   SELECT con_id, known_at, max(known_at) OVER () AS newest FROM security_map
                   WHERE security_id = ? AND known_at <= ? AND (starts_with(source, ?) OR starts_with(source, ?)))
               WHERE known_at = newest""",
            [security_id, as_utc(as_of, "as_of"), *QUALIFIED_SOURCES]).fetchall()
        if len(rows) > 1:
            raise LookupError(f"{security_id} has {len(rows)} qualified conIds at one time: never a pick")
        return int(rows[0][0]) if rows else None

    def close(self) -> None:
        self._db.close()
