"""Canonical, immutable, human-readable sequence IDs.

STATUS: PROVEN in V1 -> PORTED+TESTED (generalised)

PROVENANCE
    V1 paths:  trade_identity.py (format/parse/short_trade_id: ``<namespace>-T003``) and
               opportunity_identity.py (normalize_opportunity_day, format/parse/
               short_opportunity_id: ``<namespace>-20260712-O002``)
    V1 commit: a454538f
    V1 tests:  tests/test_trade_identity.py (13 passed) and tests/test_opportunity_identity.py
               (12 passed) on unchanged code before extraction.
    V1 evidence: canonical IDs ended the renumbering of trades and opportunities across
               dashboards and reports (V1 lessons pack, section 6).

THE RULES
    * The FULL id is the authority (``ns-T003``); the short form (``T003``) is display only.
    * Sequences are positive and never reused; ``format_*`` returns ``""`` for invalid
      input (V1 contract) and ``parse_*`` returns ``None``.
    * Day-scoped ids use the MARKET-LOCAL calendar day in an explicit time zone. A
      timestamp without an offset is interpreted in that zone, never the host's.

CHANGES MADE IN EXTRACTION
    * Prefix and zero-padding width are parameters (V1 fixed ``T`` / ``O`` and 3 digits).
    * The time zone is an explicit argument (V1 hard-coded America/Los_Angeles).
    * Namespaces are restricted to ``[A-Za-z0-9][A-Za-z0-9._:-]*`` so every formatted id
      round-trips through ``parse`` and is safe in file names, CSV and URLs (V1 accepted
      any non-empty text; a namespace containing a newline produced an unparseable id).

KNOWN LIMITATIONS
    * ``normalize_day`` treats an 8-digit string as ``YYYYMMDD``, never as an epoch.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional, Tuple, Union
from zoneinfo import ZoneInfo

__all__ = [
    "valid_namespace",
    "format_sequence_id",
    "parse_sequence_id",
    "short_sequence_id",
    "normalize_day",
    "format_day_id",
    "parse_day_id",
    "short_day_id",
]

_NAMESPACE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
_PREFIX_RE = re.compile(r"^[A-Za-z]+$")

TzLike = Union[str, ZoneInfo]


def _zone(tz: TzLike) -> ZoneInfo:
    return tz if isinstance(tz, ZoneInfo) else ZoneInfo(str(tz))


def valid_namespace(namespace: object) -> bool:
    """True for ``[A-Za-z0-9][A-Za-z0-9._:-]*`` (no surrounding whitespace)."""
    return isinstance(namespace, str) and bool(_NAMESPACE_RE.fullmatch(namespace))


def _check_prefix(prefix: str) -> str:
    if not isinstance(prefix, str) or not _PREFIX_RE.match(prefix):
        raise ValueError("prefix must be letters only")
    return prefix


def _seq_re(prefix: str) -> "re.Pattern[str]":
    return re.compile(rf"^(?P<namespace>.+)-{re.escape(_check_prefix(prefix))}(?P<sequence>[0-9]+)$")


def format_sequence_id(namespace: str, sequence: int, *, prefix: str = "T", width: int = 3) -> str:
    """``f"{namespace}-{prefix}{sequence:0{width}d}"``; ``""`` for an invalid namespace or
    a sequence <= 0."""
    _check_prefix(prefix)
    ns = str(namespace or "").strip()
    if isinstance(sequence, bool) or not valid_namespace(ns):
        return ""
    try:
        seq = int(sequence)
    except (TypeError, ValueError):
        return ""
    if seq <= 0 or int(width) < 1:
        return ""
    return f"{ns}-{prefix}{seq:0{int(width)}d}"


def parse_sequence_id(value: object, namespace: Optional[str] = None, *, prefix: str = "T",
                      width: int = 3) -> Optional[int]:
    """Sequence of a canonical id (optionally requiring ``namespace``), else ``None``."""
    match = _seq_re(prefix).fullmatch(str(value or "").strip())
    if match is None or len(match.group("sequence")) < int(width):
        return None
    if namespace is not None and match.group("namespace") != str(namespace):
        return None
    if not valid_namespace(match.group("namespace")):
        return None
    sequence = int(match.group("sequence"))
    return sequence if sequence > 0 else None


def short_sequence_id(value: object, *, prefix: str = "T", width: int = 3) -> str:
    """``T003`` from ``ns-T003``; unknown values are returned unchanged (stripped)."""
    text = str(value or "").strip()
    seq = parse_sequence_id(text, prefix=prefix, width=width)
    return f"{prefix}{seq:0{int(width)}d}" if seq is not None else text


# ---------------------------------------------------------------- day-scoped ids


def normalize_day(value: object, *, tz: TzLike) -> str:
    """Return ``YYYYMMDD`` (market-local day in ``tz``) from a datetime, date, ``YYYYMMDD``,
    ``YYYY-MM-DD``, epoch seconds (number or numeric string) or ISO-8601 text; else ``""``.
    Naive datetimes and offset-less ISO text are interpreted in ``tz``."""
    zone = _zone(tz)
    if isinstance(value, bool):
        return ""
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=zone) if value.tzinfo is None else value.astimezone(zone)
        return dt.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    text = str(value if value is not None else "").strip()
    if not text:
        return ""
    if re.fullmatch(r"[0-9]{8}", text):
        try:
            return datetime.strptime(text, "%Y%m%d").strftime("%Y%m%d")
        except ValueError:
            return ""
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        try:
            return datetime.fromtimestamp(float(text), tz=zone).strftime("%Y%m%d")
        except (OverflowError, OSError, ValueError):
            return ""
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        try:
            return datetime.strptime(text, "%Y-%m-%d").strftime("%Y%m%d")
        except ValueError:
            return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    dt = dt.replace(tzinfo=zone) if dt.tzinfo is None else dt.astimezone(zone)
    return dt.strftime("%Y%m%d")


def _day_re(prefix: str) -> "re.Pattern[str]":
    return re.compile(rf"^(?P<namespace>.+)-(?P<day>[0-9]{{8}})-{re.escape(_check_prefix(prefix))}(?P<sequence>[0-9]+)$")


def format_day_id(namespace: str, day: object, sequence: int, *, tz: TzLike, prefix: str = "O",
                  width: int = 3) -> str:
    """``f"{namespace}-{YYYYMMDD}-{prefix}{sequence:03d}"``; ``""`` for invalid input."""
    _check_prefix(prefix)
    normalized = normalize_day(day, tz=tz)
    ns = str(namespace or "").strip()
    if isinstance(sequence, bool) or not valid_namespace(ns) or not normalized:
        return ""
    try:
        seq = int(sequence)
    except (TypeError, ValueError):
        return ""
    if seq <= 0 or int(width) < 1:
        return ""
    return f"{ns}-{normalized}-{prefix}{seq:0{int(width)}d}"


def parse_day_id(value: object, namespace: Optional[str] = None, *, prefix: str = "O",
                 width: int = 3) -> Optional[Tuple[str, int]]:
    """``(YYYYMMDD, sequence)`` for a canonical day-scoped id, else ``None``."""
    match = _day_re(prefix).fullmatch(str(value or "").strip())
    if match is None or len(match.group("sequence")) < int(width):
        return None
    if namespace is not None and match.group("namespace") != str(namespace):
        return None
    if not valid_namespace(match.group("namespace")):
        return None
    day = match.group("day")
    try:
        if datetime.strptime(day, "%Y%m%d").strftime("%Y%m%d") != day:
            return None
    except ValueError:
        return None
    sequence = int(match.group("sequence"))
    return (day, sequence) if sequence > 0 else None


def short_day_id(value: object, *, prefix: str = "O", width: int = 3) -> str:
    """``20260712-O002`` from a canonical day id; unknown values unchanged (stripped)."""
    text = str(value or "").strip()
    parsed = parse_day_id(text, prefix=prefix, width=width)
    if parsed is None:
        return text
    return f"{parsed[0]}-{prefix}{parsed[1]:0{int(width)}d}"
