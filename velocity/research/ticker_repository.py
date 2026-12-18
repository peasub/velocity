"""A read-only US watch list from SI2601's "Ticker Repository" tab (S06-P13, task 1; ADR-010).

**What this is.** A local session reads the tab through the Google Sheets connector (the operator's own Google
sign-in, read-only) and saves a snapshot JSON outside the repo (``~/velocity-data/si2601/ticker_repository_<UTC
stamp>.json``). This module only parses that file: it never talks to Google or to any network, and it never writes
the snapshot. The tab's "Portfolio status" column (the operator's Questrade account) is deliberately not in the
snapshot and is never read or output here.

**What it is not.** A watch list only. It is never a source of trade levels, of holdings or of backtest picks:

- SI2601 never places an order, and its levels are advisory hints the Orchestrator re-checks against current data
  (ADR-010); this list carries none;
- IBKR is truth for holdings (AGENTS.md);
- the tab is rebuilt at each sync, so it is **not point-in-time**; VH-05 keeps its pre-registered source.

**known_at** (ADR-008) is the snapshot's ``fetched_at``, an aware UTC time: when Velocity's reader fetched the tab,
not when SI2601 learned of the stock. ``first_seen`` and ``last_seen`` are the tab's own record dates ("First dated
record", "Last dated record"), as the tab states them today; they are not Velocity's known_at and must not be used as
one.

**US-listed only, fail closed.** A stock is admitted only when its ticker is in the reference listing (status ``US``;
types ``COMMON``, ``ADR``, ``REIT``; ``docs/research/BROAD_UNIVERSE_2026-10-12.csv``). Every other row is refused
with a label for the report (``canadian``, ``warrant``, ``otc_foreign``, ``bad_row``, else ``not_in_us_reference``).
The label is for the report only: the rule is the reference. The reference's ``con_id`` comes from 2026-10-12 and is
not re-checked here (S13-P06 re-resolves it through IBKR, read-only).

**The reference is frozen at 2026-10-12.** A US stock listed since then is refused as ``not_in_us_reference`` (fail
closed, correct), but that label cannot tell a new listing from a name that is not a stock at all. S13-P06 refreshes
the reference; do not rely on the admitted count before it does (Juno's S06-P13 review, F7).

**Aliases fold or merge only under a US venue label** (``US_VENUES``; Juno's review, F1). An alias such as
"GGG / TSX VENTURE" names another venue's ticker: whatever the label (known or not), one outside the allow-list never
folds into a row and never merges two rows; it is listed as unfolded. A bare ticker with no label keeps the old rule.

The whole snapshot is refused (``SnapshotError``) when the header is not exactly the expected list (a Portfolio column
is named as such), ``fetched_at`` is missing, not ISO, has no zone or (``read_snapshot``) lies in the future of the
reader's clock, or a row is not ten strings. A reference file that cannot be decoded or parsed is refused the same way.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

EXPECTED_HEADER: tuple[str, ...] = (
    "Ticker",
    "Company",
    "Sector / industry",
    "Discovery hits",
    "Weekly hits",
    "First dated record",
    "Last dated record",
    "Latest score framework",
    "Latest score status",
    "Observed aliases",
)
REFERENCE_TYPES = frozenset({"COMMON", "ADR", "REIT"})
REFERENCE_COLUMNS = ("symbol", "status", "security_id", "con_id", "type", "ibkr_name")
CANADIAN_SUFFIXES = (".TO", ".V", ".VN", ".CN", ".NE")
# Venue labels in "X / EXCH" aliases that are US venues (upper case, spaces collapsed). An alias folds or merges only
# when its label is "" (a bare ticker) or one of these; any other label, known or not, never does (fail closed).
US_VENUES = frozenset(
    {"", "NYSE", "NASDAQ", "AMEX", "NYSE AMERICAN", "NYSE MKT", "NYSE ARCA", "ARCA", "BATS", "CBOE BZX", "IEX",
     "NASDAQ GLOBAL MARKET", "NASDAQ GLOBAL SELECT", "NASDAQ CAPITAL MARKET", "NASDAQ GS", "NASDAQ GM",
     "NASDAQ CM"}
)
FUTURE_SLACK = dt.timedelta(minutes=5)  # a snapshot may lead the reader's clock by this much, no more
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")
_RUN_COPY_RE = re.compile(r"^(?P<base>.+?)\d{2}$")

CANADIAN, WARRANT, OTC_FOREIGN, NOT_IN_US_REFERENCE, BAD_ROW = (
    "canadian", "warrant", "otc_foreign", "not_in_us_reference", "bad_row")

CSV_COLUMNS: tuple[str, ...] = (
    "ticker", "company", "sector", "discovery_hits", "weekly_hits", "discovered", "first_seen", "last_seen",
    "latest_framework", "latest_status", "aliases_folded", "aliases_unfolded", "merged_from", "security_id",
    "con_id", "type", "ibkr_name", "known_at", "snapshot_sha256",
)


class SnapshotError(ValueError):
    """The whole snapshot (or the reference listing) is refused: a clear reason, never a partial read."""


@dataclasses.dataclass(frozen=True)
class Snapshot:
    """A parsed snapshot: rows are ten stripped-free strings each, in the tab's order."""

    sha256: str
    fetched_at: dt.datetime  # aware UTC; becomes every entry's known_at
    rows: tuple[tuple[str, ...], ...]


@dataclasses.dataclass(frozen=True)
class RefEntry:
    symbol: str
    security_id: str
    con_id: str
    type: str
    ibkr_name: str


@dataclasses.dataclass(frozen=True)
class WatchEntry:
    ticker: str
    company: str
    sector: str
    discovery_hits: int
    weekly_hits: int
    discovered: bool  # discovery_hits > 0
    first_seen: dt.date  # the tab's "First dated record" (not Velocity's known_at)
    last_seen: dt.date  # the tab's "Last dated record" (not Velocity's known_at)
    latest_framework: str
    latest_status: str
    aliases_folded: tuple[str, ...]
    aliases_unfolded: tuple[str, ...]
    merged_from: tuple[str, ...]  # other tickers merged into this entry (by alias), empty when none
    security_id: str
    con_id: str  # from the reference (2026-10-12), not re-checked here
    type: str
    ibkr_name: str
    known_at: dt.datetime
    snapshot_sha256: str


@dataclasses.dataclass(frozen=True)
class Refusal:
    ticker: str
    reason: str
    detail: str = ""


@dataclasses.dataclass(frozen=True)
class Merge:
    tickers: tuple[str, ...]  # canonical first
    why: str  # "alias" or "duplicate"


@dataclasses.dataclass(frozen=True)
class WatchList:
    entries: tuple[WatchEntry, ...]
    refused: tuple[Refusal, ...]
    merges: tuple[Merge, ...]
    warnings: tuple[str, ...]
    snapshot_sha256: str
    known_at: dt.datetime

    @property
    def folded_aliases(self) -> int:
        return sum(len(e.aliases_folded) for e in self.entries)

    def refused_by_reason(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for r in self.refused:
            out.setdefault(r.reason, []).append(r.ticker)
        return out


# ---------------------------------------------------------------- the snapshot file


def parse_fetched_at(value: Any) -> dt.datetime:
    if not isinstance(value, str) or not value.strip():
        raise SnapshotError("fetched_at is missing")
    try:
        at = dt.datetime.fromisoformat(value.strip())
    except ValueError as e:
        raise SnapshotError(f"fetched_at is not an ISO time: {value!r}") from e
    if at.tzinfo is None or at.utcoffset() is None:
        raise SnapshotError(f"fetched_at has no zone (a time must be aware UTC, ADR-008): {value!r}")
    return at.astimezone(dt.timezone.utc)


def parse_snapshot(raw: bytes) -> Snapshot:
    """Parse snapshot bytes; refuse the whole file on any structural fault."""
    try:
        doc = json.loads(raw)
    except ValueError as e:
        raise SnapshotError(f"the snapshot is not JSON: {e}") from e
    if not isinstance(doc, dict):
        raise SnapshotError("the snapshot is not a JSON object")
    fetched_at = parse_fetched_at(doc.get("fetched_at"))
    header = doc.get("header")
    if not isinstance(header, list) or not all(isinstance(h, str) for h in header):
        raise SnapshotError("the snapshot has no header list")
    if any("portfolio" in h.lower() for h in header):
        raise SnapshotError("the snapshot carries a Portfolio status column: it is the operator's Questrade "
                            "account and is never read here")
    if tuple(header) != EXPECTED_HEADER:
        raise SnapshotError(f"the header is not the expected {len(EXPECTED_HEADER)} columns: {header!r}")
    rows = doc.get("rows")
    if not isinstance(rows, list):
        raise SnapshotError("the snapshot has no rows list")
    parsed: list[tuple[str, ...]] = []
    for i, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != len(EXPECTED_HEADER) or not all(isinstance(c, str) for c in row):
            raise SnapshotError(f"row {i} is not {len(EXPECTED_HEADER)} strings")
        parsed.append(tuple(row))
    return Snapshot(sha256=hashlib.sha256(raw).hexdigest(), fetched_at=fetched_at, rows=tuple(parsed))


def _wall_clock() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def read_snapshot(path: Path, clock: Callable[[], dt.datetime] = _wall_clock) -> Snapshot:
    """Read and parse a snapshot file. Refused when ``fetched_at`` is more than ``FUTURE_SLACK`` ahead of ``clock``
    (a time that has not happened would become every entry's known_at; Juno's review, F6)."""
    snap = parse_snapshot(Path(path).read_bytes())
    now = clock()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("the clock must be timezone-aware (ADR-008)")
    if snap.fetched_at > now.astimezone(dt.timezone.utc) + FUTURE_SLACK:
        raise SnapshotError(f"fetched_at {snap.fetched_at.isoformat()} is in the future of the clock "
                            f"{now.astimezone(dt.timezone.utc).isoformat()}")
    return snap


# ---------------------------------------------------------------- the reference listing


def load_reference(path: Path) -> dict[str, RefEntry]:
    """US-listed COMMON, ADR and REIT symbols from the broad-universe CSV. A symbol listed twice is dropped (fail closed)."""
    out: dict[str, RefEntry] = {}
    seen: set[str] = set()
    dup: set[str] = set()
    try:
        with Path(path).open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            missing = [c for c in REFERENCE_COLUMNS if c not in (reader.fieldnames or [])]
            if missing:
                raise SnapshotError(f"the reference listing lacks columns {missing}")
            for row in reader:
                sym = (row["symbol"] or "").strip().upper()
                if not sym:
                    continue
                if sym in seen:
                    dup.add(sym)
                seen.add(sym)
                if (row["status"] or "").strip() == "US" and (row["type"] or "").strip() in REFERENCE_TYPES:
                    out[sym] = RefEntry(sym, row["security_id"], row["con_id"], row["type"], row["ibkr_name"])
    except (UnicodeDecodeError, csv.Error) as e:  # not a SnapshotError or OSError by itself: refuse it as one
        raise SnapshotError(f"the reference listing cannot be read: {type(e).__name__}") from e
    for sym in dup:
        out.pop(sym, None)
    return out


# ---------------------------------------------------------------- reading the rows


def _label(ticker: str, row_tickers: frozenset[str], reference: Mapping[str, RefEntry]) -> str:
    """The report label for a refused row. The rule is the reference; the label only says why it looks refused."""
    if ticker.endswith(CANADIAN_SUFFIXES):
        return CANADIAN
    if ticker.endswith("W") and len(ticker) > 1 and (ticker[:-1] in row_tickers or ticker[:-1] in reference):
        return WARRANT
    if len(ticker) == 5 and ticker.isalpha() and ticker[-1] in "FY":
        return OTC_FOREIGN
    return NOT_IN_US_REFERENCE


def _looks_like_warrant(sym: str, known: frozenset[str]) -> bool:
    return sym.endswith("W") and len(sym) > 1 and sym[:-1] in known


@dataclasses.dataclass
class _Row:
    index: int
    ticker: str
    company: str
    sector: str
    discovery_hits: int
    weekly_hits: int
    first_seen: dt.date
    last_seen: dt.date
    framework: str
    status: str
    aliases: str


def _parse_row(index: int, raw: Sequence[str], ticker: str) -> _Row:
    """Raise ValueError on a bad number or date (the caller refuses the row as ``bad_row``)."""
    company, sector, d_hits, w_hits, first, last, framework, status, aliases = (c.strip() for c in raw[1:])
    for name, text in (("Discovery hits", d_hits), ("Weekly hits", w_hits)):
        if not re.fullmatch(r"\d{1,9}", text):
            raise ValueError(f"{name} is not a whole number: {text!r}")
    if not _DATE_RE.fullmatch(first) or not _DATE_RE.fullmatch(last):  # not an ISO week or ordinal form either
        raise ValueError("a record date is not YYYY-MM-DD")
    first_d = dt.date.fromisoformat(first)  # raises ValueError on a bad calendar date
    last_d = dt.date.fromisoformat(last)
    if last_d < first_d:
        raise ValueError("Last dated record is before First dated record")
    return _Row(index, ticker, company, sector, int(d_hits), int(w_hits), first_d, last_d, framework, status, aliases)


def _alias_parts(aliases: str) -> list[tuple[str, str, str]]:
    """(stripped text, ticker upper, exchange upper or "") for each non-empty ``|`` part; "X / EXCH" is X on EXCH."""
    out = []
    for part in aliases.split("|"):
        text = part.strip()
        if not text:
            continue
        sym, _, exch = text.partition("/")
        out.append((text, sym.strip().upper(), " ".join(exch.upper().split())))
    return out


def _is_run_copy(sym: str, ticker: str) -> bool:
    m = _RUN_COPY_RE.match(sym)
    return bool(m) and m.group("base") == ticker


def _classify_alias(sym: str, exch: str, row: _Row, admissible: Mapping[str, _Row], known: frozenset[str]) -> str:
    """``self`` (folds into the row), ``other`` (names another admitted row: merge) or ``none`` (neither)."""
    if exch not in US_VENUES:  # an allow-list: an unknown label is another venue until proven US
        return "none"
    if sym == row.ticker or _is_run_copy(sym, row.ticker):
        return "self"  # first, so CW's own alias "CW" is not mistaken for a warrant of C
    if sym in admissible and not _looks_like_warrant(sym, known):
        return "other"
    return "none"


def build_watchlist(snapshot: Snapshot, reference: Mapping[str, RefEntry]) -> WatchList:
    """Admit each US-listed stock once; refuse every other row with a reason; fold aliases; merge duplicates."""
    refused: list[Refusal] = []
    warnings: list[str] = []
    row_tickers: list[str] = []
    for raw in snapshot.rows:
        row_tickers.append(raw[0].strip().upper())
    row_ticker_set = frozenset(t for t in row_tickers if t)
    known = row_ticker_set | frozenset(reference)

    admitted: list[_Row] = []
    for index, (raw, ticker) in enumerate(zip(snapshot.rows, row_tickers)):
        if not _TICKER_RE.match(ticker):
            refused.append(Refusal(ticker, BAD_ROW, "the ticker is empty or malformed"))
            continue
        if ticker not in reference:
            refused.append(Refusal(ticker, _label(ticker, row_ticker_set, reference)))
            continue
        try:
            admitted.append(_parse_row(index, raw, ticker))
        except ValueError as e:
            refused.append(Refusal(ticker, BAD_ROW, str(e)))

    # Group rows: a duplicate ticker, or an alias that names another admitted row, joins one entry.
    parent = list(range(len(admitted)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        a, b = find(i), find(j)
        if a != b:
            parent[max(a, b)] = min(a, b)  # the earlier row in the tab leads

    first_pos: dict[str, int] = {}
    edges: list[tuple[int, str]] = []  # (a member row, why it was joined)
    for pos, row in enumerate(admitted):
        if row.ticker in first_pos:
            warnings.append(f"duplicate ticker row {row.ticker}: merged")
            union(first_pos[row.ticker], pos)
            edges.append((pos, "duplicate"))
        else:
            first_pos[row.ticker] = pos
    by_ticker = {t: admitted[p] for t, p in first_pos.items()}
    for pos, row in enumerate(admitted):
        for _text, sym, exch in _alias_parts(row.aliases):
            if _classify_alias(sym, exch, row, by_ticker, known) == "other":
                union(pos, first_pos[sym])
                edges.append((pos, "alias"))

    groups: dict[int, list[int]] = {}
    for pos in range(len(admitted)):
        groups.setdefault(find(pos), []).append(pos)
    why: dict[int, set[str]] = {}
    for pos, kind in edges:
        why.setdefault(find(pos), set()).add(kind)

    entries: list[WatchEntry] = []
    merges: list[Merge] = []
    for lead in sorted(groups):
        members = [admitted[p] for p in groups[lead]]
        head = members[0]
        tickers = tuple(dict.fromkeys(r.ticker for r in members))
        if len(members) > 1:
            reasons = sorted(why.get(lead, {"alias"}))
            merges.append(Merge(tickers, "+".join(reasons)))
            warnings.append(f"merged {', '.join(tickers)} ({'+'.join(reasons)})")
        newest = max(members, key=lambda r: (r.last_seen, -r.index))
        folded: dict[str, None] = {}
        unfolded: dict[str, None] = {}
        for r in members:
            for text, sym, exch in _alias_parts(r.aliases):
                kind = _classify_alias(sym, exch, r, by_ticker, known)
                if kind == "self" and text.upper() != r.ticker:
                    folded[text] = None
                elif kind == "none":
                    unfolded[text] = None
        ref = reference[head.ticker]
        entries.append(WatchEntry(
            ticker=head.ticker,
            company=next((r.company for r in members if r.company), ""),
            sector=next((r.sector for r in members if r.sector), ""),
            discovery_hits=max(r.discovery_hits for r in members),
            weekly_hits=max(r.weekly_hits for r in members),
            discovered=max(r.discovery_hits for r in members) > 0,
            first_seen=min(r.first_seen for r in members),
            last_seen=max(r.last_seen for r in members),
            latest_framework=newest.framework,
            latest_status=newest.status,
            aliases_folded=tuple(folded),
            aliases_unfolded=tuple(unfolded),
            merged_from=tickers[1:],
            security_id=ref.security_id,
            con_id=ref.con_id,
            type=ref.type,
            ibkr_name=ref.ibkr_name,
            known_at=snapshot.fetched_at,
            snapshot_sha256=snapshot.sha256,
        ))
    return WatchList(tuple(entries), tuple(refused), tuple(merges), tuple(warnings), snapshot.sha256,
                     snapshot.fetched_at)


def entry_row(e: WatchEntry) -> dict[str, str]:
    """One CSV line: text only, ``known_at`` as ISO UTC with a Z. No Portfolio status exists to carry."""
    return {
        "ticker": e.ticker, "company": e.company, "sector": e.sector,
        "discovery_hits": str(e.discovery_hits), "weekly_hits": str(e.weekly_hits),
        "discovered": "true" if e.discovered else "false",
        "first_seen": e.first_seen.isoformat(), "last_seen": e.last_seen.isoformat(),
        "latest_framework": e.latest_framework, "latest_status": e.latest_status,
        "aliases_folded": "|".join(e.aliases_folded), "aliases_unfolded": "|".join(e.aliases_unfolded),
        "merged_from": "|".join(e.merged_from),
        "security_id": e.security_id, "con_id": e.con_id, "type": e.type, "ibkr_name": e.ibkr_name,
        "known_at": e.known_at.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "snapshot_sha256": e.snapshot_sha256,
    }
