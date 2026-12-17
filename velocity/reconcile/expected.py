"""``expected`` per ``con_id`` (S14-P03 design §6.2; K4 builds it). K2 brings its first rule (round-2 P3-1):
``counted_fills``, the ledger's fills one row per ``exec_id_base``, through ``velocity.broker.types.newest_rows``, the
same rule as risk's exposure read (``velocity.engine.live_exposure._counted_fills``; a test keeps the two equal), so the
reconciler never imports the engine. Pure: no clock, no I/O.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from velocity.broker.types import exec_base, newest_rows


def counted_fills(fills: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The ledger's ``fill`` records, the newest row (highest suffix) of each ``exec_id_base``: a corrected execution
    counts once. A fill without a base, or with an id that has no suffix, is its own execution."""
    return newest_rows(fills, lambda f: str(f.get("exec_id")),
                       lambda f: f.get("exec_id_base") or exec_base(str(f.get("exec_id"))))
