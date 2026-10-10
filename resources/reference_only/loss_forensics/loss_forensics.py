"""Beat-by-beat trade autopsy — the loss-forensics leg of the audit+ loop.

WHY THIS EXISTS (operator-directed 2026-07-29). The audit+ loop already dissects
the trades the bot did NOT take (`audit_plus` per-missed-window forensics) and
decomposes the P&L in the aggregate (`audit_discipline.exit_attribution` /
`disease_scoreboard`, both pooled over the canonical ledger join). What it had
NEVER done was walk a *taken* losing trade **beat by beat** — replay the actual
heartbeat stream from entry to exit and measure WHERE in the trade's life the
money left and, for the exit-capture family, HOW LATE the protective exit fired
relative to the favourable peak. The pooled studies (queue rows 3, 25) answered
"hold vs cut" and "break-even floor" — both REFUTED / inside-fee — but neither
carried the *latency* dimension, because a pooled net figure erases it.

This instrument is the symmetric partner of the missed-window forensics: one
autopsies what we skipped, this autopsies what we took and lost. Its output is a
standing section in every audit+, so the secretary (`brain_feed`) carries it into
the agents' meeting where the loss is discussed and a fix is proposed. Per the
FIX-AFTER-FINDING + PRE-SHIP-REPLAY doctrine, any fix it motivates ships ONLY
after (1) the senior manager approves it on the board, (2) `preship_replay`
returns a non-`DEAD_ON_ARRIVAL` verdict with the compulsory opposite-side
control, and (3) tests are green. This module never changes live behaviour and
never promotes: it locates and measures, it does not prescribe.

METHOD (named, so the reasoning is auditable):
  * EVENT STUDY (MacKinlay 1997). Each trade is aligned at t=0 = the entry beat;
    the "event window" is the hold; the path is measured in bps of favourable
    excursion so longs and shorts are on one axis.
  * MAE / MFE EXCURSION (Sweeney 1996). The peak favourable excursion (MFE) and
    its beat, then the retrace from that peak to the realised exit — the giveback
    fraction and the peak->exit latency.
  * CONTROL ARM (this project's own curriculum). Losers are read only AGAINST the
    winners of the SAME setup family (peaked, then gave back) — because on this
    tape almost everything loses, so only a DIFFERENCE means anything.
  * PRE-REGISTERED TAXONOMY. The beat-level cause of each loss is assigned from a
    fixed, pre-declared decision tree (below), never chosen after seeing the row.
  * CORRUPT-FIELD GUARD (queue row 26). The ledger's `best_excursion_bps` is
    known-corrupt when it reads BELOW realised gross (a heartbeat-sampling miss,
    only ever on winners). This module RECONSTRUCTS the peak from the heartbeat
    path itself, so it does not depend on that field; where the beat path is
    unavailable it falls back to the ledger field and flags the row untrusted.

Report-only. Fail-soft: any error yields a verdict, never an exception into the
report. Single-knob rollback is trivial — this file produces no live effect.
"""

from __future__ import annotations

import csv
import re
import glob
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from sidecar.trade_quality.evidence_time import input_epoch as _input_epoch

# Reuse the live heartbeat parser the miner and desk-review already trust, so the
# beats this instrument reads are byte-identical to the ones every other
# heartbeat-driven audit reads.
from sidecar.trade_quality.daily_opportunity_miner import (
    Heartbeat,
    _default_log_paths,
    _dec as _heartbeat_dec,
    _fill_dust_suppressed_side,
    _iso_local,
    _kv,
    _local_day,
    _position_side,
    _read_heartbeats,
)

# --- pre-registered thresholds (set BEFORE any row is seen) --------------------
GREEN_EPS_BPS = 10.0        # a trade "went green" only if MFE >= this
FEE_SCALE_BPS = 30.0        # the pinned round-trip fee; the noise floor for any claim
THIN_CAPTURE_FRAC = 0.50    # captured < half the peak -> thin capture
MAX_AUTOPSY_TRADES = 20     # cap the section; newest first

# The worker tags that HAVE a retrace-based giveback exit wired in the live path.
# MIRRORS `strategy.py:7553` (`entry_tag in ("MOMO","VBRK","SFOL","DIP")`) — a tag
# OUTSIDE this set (e.g. EXPL) has NO retrace protection, so once an OX07
# compass-ride arms (blanket trail suppressed, stop widened to 200bps) and while
# it stays green (SIDECAR can only fire underwater) it can round-trip a large
# favourable peak with nothing able to intervene. `test_loss_forensics` pins this
# constant against the live source so it alarms if the strategy list drifts.
RETRACE_GIVEBACK_TAGS = frozenset({"MOMO", "VBRK", "SFOL", "DIP"})


@dataclass(frozen=True)
class TradeRow:
    trade_id: str
    side: str
    entry_px: Decimal
    exit_px: Optional[Decimal]
    entry_ts: float
    exit_ts: Optional[float]
    best_bps: Optional[float]
    worst_bps: Optional[float]
    realized_bps: Optional[float]
    exit_reason: str
    worker: str
    had_tp_partial: bool
    net_bps: Optional[float] = None


def _f(value: object) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _dec(value: object) -> Optional[Decimal]:
    try:
        if value is None or value == "":
            return None
        return Decimal(str(value))
    except Exception:  # noqa: BLE001
        return None


def _input_paths(parent: Path, pattern: str, evidence_view: Any = None) -> List[Path]:
    if evidence_view is not None:
        return list(evidence_view.glob(parent, pattern))
    return [Path(value) for value in sorted(glob.glob(str(parent / pattern)))]


def _input_csv(path: Path, evidence_view: Any = None) -> List[dict]:
    if evidence_view is not None:
        return list(evidence_view.read_csv(path, errors="ignore"))
    with path.open("r", newline="", encoding="utf-8", errors="ignore") as handle:
        return list(csv.DictReader(handle))


def _view_as_of_epoch(evidence_view: Any = None) -> Optional[float]:
    if evidence_view is None:
        return None
    try:
        value = float(evidence_view.as_of_epoch)
    except (AttributeError, TypeError, ValueError) as exc:
        raise RuntimeError("frozen_evidence_as_of_unavailable") from exc
    if not math.isfinite(value):
        raise RuntimeError("frozen_evidence_as_of_invalid")
    return value


def _row_at_or_before_as_of(row: dict, evidence_view: Any = None, *,
                            fields: tuple = ("ts", "iso")) -> bool:
    cutoff = _view_as_of_epoch(evidence_view)
    if cutoff is None:
        return True
    for field in fields:
        if row.get(field) in (None, ""):
            continue
        epoch = _input_epoch(row.get(field))
        return epoch is not None and epoch <= cutoff
    return False


def _window_observed_by_as_of(window: dict,
                              evidence_view: Any = None) -> bool:
    cutoff = _view_as_of_epoch(evidence_view)
    if cutoff is None:
        return True
    start = _input_epoch(window.get("start_ts") or window.get("start_iso"))
    if start is None:
        return False
    raw_end = window.get("end_ts") or window.get("end_iso")
    if raw_end not in (None, ""):
        explicit_end = _input_epoch(raw_end)
        return bool(
            explicit_end is not None
            and explicit_end >= start
            and explicit_end <= cutoff
        )
    try:
        duration = float(window.get("timeframe_min") or 15.0) * 60.0
    except (TypeError, ValueError):
        duration = 15.0 * 60.0
    return math.isfinite(duration) and duration >= 0 and start + duration <= cutoff


def _read_version_heartbeats(version_dir: Path,
                             evidence_view: Any = None) -> list:
    """Read heartbeats from disk or exclusively from a frozen manifest view."""
    if evidence_view is None:
        try:
            return _read_heartbeats(_default_log_paths(version_dir))
        except Exception:
            return []

    rows: List[Heartbeat] = []
    for path in _input_paths(version_dir, "kucoin_bot_*.csv", evidence_view):
        try:
            raw_rows = _input_csv(path, evidence_view)
        except (OSError, ValueError):
            continue
        for raw in raw_rows:
            if str(raw.get("code") or raw.get("event") or "") != "HB":
                continue
            ts = _input_epoch(raw.get("ts"))
            if ts is None:
                continue
            cutoff = _view_as_of_epoch(evidence_view)
            if cutoff is not None and ts > cutoff:
                continue
            detail = str(raw.get("detail") or "")
            fields = _kv(detail)
            px = _heartbeat_dec(fields.get("px"))
            if px is None or px <= 0:
                continue
            raw_ts = str(raw.get("ts") or "")
            rows.append(Heartbeat(
                ts=ts,
                iso=(raw_ts if not re.fullmatch(r"\d+(?:\.\d+)?", raw_ts)
                     else _iso_local(ts)),
                day=_local_day(ts),
                px=px,
                mode=str(fields.get("mode", "")),
                side=_position_side(fields),
                detail=detail,
            ))
    rows.sort(key=lambda heartbeat: heartbeat.ts)
    return _fill_dust_suppressed_side(rows)


def _read_ledger_trades(version_dir: Path,
                        evidence_view: Any = None) -> List[TradeRow]:
    """[DAILY AUDIT FIX] Include TP-complete winners and weight every exit leg.

    The raw ledger field is GROSS for one leg, not a whole-trade net return.
    Group only exact identities, using the same TP-completion contract as the
    trade log, on rows already filtered to the frozen as-of time.
    """
    from sidecar.trade_quality.trade_log_agent import group_trades, _qty_from_notes
    from sidecar.fee_defaults import realized_fee_bps_rt_decimal
    path = version_dir / "trade_quality_ledger.csv"
    if evidence_view is not None:
        if not evidence_view.is_file(path):
            return []
    elif not path.exists():
        return []
    by_id: Dict[str, list] = {}
    try:
        for r in _input_csv(path, evidence_view):
            if not _row_at_or_before_as_of(r, evidence_view):
                continue
            tid = str(r.get("trade_id") or "").strip()
            if not tid:
                continue
            by_id.setdefault(tid, []).append(dict(r))
    except (OSError, ValueError):
        return []

    out: List[TradeRow] = []
    # [S177] Exact-fill gross already carries slippage; net it with the measured fee.
    fee = realized_fee_bps_rt_decimal()
    for tid, rows in by_id.items():
        episodes = group_trades(sorted(rows, key=lambda r: float(r.get("ts") or 0)))
        if len(episodes) > 1:
            raise ValueError("duplicate_entry_identity")
        if not episodes or not episodes[0].exit:
            continue
        trade = episodes[0]
        entry, terminal = trade.entry, trade.exit
        entry_ts, entry_px = _f(entry.get("ts")), _dec(entry.get("entry_px"))
        exit_ts = _f(terminal.get("ts"))
        if (entry_ts is None or entry_px is None or not entry_px.is_finite()
                or entry_px <= 0 or exit_ts is None or exit_ts < entry_ts):
            raise ValueError("invalid_trade_geometry")
        legs = [*trade.partials, terminal]
        weighted, used_qty = Decimal("0"), Decimal("0")
        for leg in legs:
            qty, gross = _qty_from_notes(leg.get("notes")), _dec(leg.get("realized_pnl_bps"))
            if gross is None or not gross.is_finite():
                raise ValueError("invalid_realized_leg")
            if qty <= 0 and len(legs) > 1:
                raise ValueError("partial_exit_quantity_missing")
            weighted += qty * gross
            used_qty += qty
        gross = weighted / used_qty if used_qty > 0 else _dec(terminal.get("realized_pnl_bps"))
        out.append(TradeRow(
            trade_id=tid,
            side=str(entry.get("side") or "").lower(), entry_px=entry_px,
            exit_px=_dec(terminal.get("exit_px")), entry_ts=entry_ts, exit_ts=exit_ts,
            best_bps=_f(terminal.get("best_excursion_bps")),
            worst_bps=_f(terminal.get("worst_excursion_bps")),
            realized_bps=float(gross), net_bps=float(gross - fee),
            exit_reason=str(terminal.get("exit_reason") or ""),
            worker=str(entry.get("worker_tag") or ""),
            had_tp_partial=bool(trade.partials),
        ))
    out.sort(key=lambda t: t.entry_ts)
    return out


def _unrealized_bps(side: str, entry_px: Decimal, px: Decimal) -> float:
    """Favourable excursion in bps for either side (long positive when price up)."""
    if entry_px <= 0:
        return 0.0
    move = (px - entry_px) / entry_px * Decimal(10000)
    if side == "sell":
        move = -move
    return float(move)


def _classify(peak_bps: float, realized_bps: float, exit_reason: str,
              *, green_eps: float, thin_frac: float) -> tuple[str, str]:
    """Pre-registered decision tree -> (beat_cause, plain-language 'where').

    Order is fixed and evaluated top-down; the FIRST matching branch wins, so the
    cause is single-valued and cannot be re-chosen after the fact.
    """
    reason = (exit_reason or "").upper()
    if peak_bps < green_eps:
        # never meaningfully green -> the money left at (or just after) the ENTRY
        if realized_bps > -green_eps:
            return ("NEVER_GREEN_CONTAINED",
                    "entry was wrong-side/exhausted but the stall/stop cut it small")
        return ("NEVER_GREEN_DEEP",
                "entry was wrong-side/exhausted and the cut came late")
    # it reached a real peak -> the entry caught the move; classify the EXIT
    if realized_bps < 0:
        return ("PEAK_THEN_LOSS",
                "reached a favourable peak, then the exit fired only after the "
                "move fully reversed — a winner turned into a loss (exit latency)")
    if realized_bps < thin_frac * peak_bps:
        return ("THIN_CAPTURE",
                "banked a profit but kept only a small fraction of the peak")
    return ("CAPTURED", "kept most of the peak")


def _autopsy(trade: TradeRow, beats: list, *, green_eps: float,
             thin_frac: float) -> dict:
    """Beat-resolve one trade into an event-study record."""
    row: dict = {
        "trade_id": trade.trade_id, "side": trade.side, "worker": trade.worker,
        "exit_reason": trade.exit_reason, "realized_bps": trade.realized_bps,
        "gross_bps": trade.realized_bps, "net_bps": trade.net_bps,
        "pnl_basis": "quantity_weighted_legs_less_fixed_round_trip_cost",
        "had_tp_partial": trade.had_tp_partial, "beats": 0,
        "peak_bps": None, "peak_min": None, "trough_bps": None,
        "peak_to_exit_min": None, "retrace_frac": None,
        "drawdown_from_peak_bps": None, "peak_source": "beats",
        "retrace_exit_covered": (trade.worker or "").upper() in RETRACE_GIVEBACK_TAGS,
        "beat_cause": "NO_BEATS", "where": "no heartbeats inside the trade window",
    }
    exit_ts = trade.exit_ts if trade.exit_ts is not None else (
        beats[-1].ts if beats else trade.entry_ts)
    inside = [hb for hb in beats
              if trade.entry_ts - 1.0 <= hb.ts <= float(exit_ts) + 1.0]
    row["beats"] = len(inside)

    peak_bps = trough_bps = None
    peak_ts = trade.entry_ts
    for hb in inside:
        u = _unrealized_bps(trade.side, trade.entry_px, hb.px)
        if peak_bps is None or u > peak_bps:
            peak_bps, peak_ts = u, hb.ts
        if trough_bps is None or u < trough_bps:
            trough_bps = u

    if peak_bps is None:
        # no usable beats -> fall back to the (possibly corrupt) ledger field
        lb = trade.best_bps
        if lb is not None and trade.realized_bps is not None and lb < trade.realized_bps:
            row["peak_source"] = "ledger_untrusted"  # corrupt MFE (queue row 26)
        else:
            row["peak_source"] = "ledger"
        peak_bps = lb if lb is not None else 0.0
        peak_ts = float(exit_ts)

    realized = trade.realized_bps if trade.realized_bps is not None else 0.0
    row["peak_bps"] = round(peak_bps, 1)
    row["trough_bps"] = None if trough_bps is None else round(trough_bps, 1)
    row["peak_min"] = round((peak_ts - trade.entry_ts) / 60.0, 1)
    row["peak_to_exit_min"] = round((float(exit_ts) - peak_ts) / 60.0, 1)
    if peak_bps > 0:
        row["drawdown_from_peak_bps"] = round(peak_bps - realized, 1)
        row["retrace_frac"] = round((peak_bps - realized) / peak_bps, 2)
    cause, where = _classify(peak_bps, trade.net_bps if trade.net_bps is not None else realized, trade.exit_reason,
                             green_eps=green_eps, thin_frac=thin_frac)
    row["beat_cause"], row["where"] = cause, where
    return row


def missed_window_forensics(version_dirs: List[Path], windows: List[dict], *,
                            max_windows: Optional[int] = None,
                            fee_scale_bps: float = FEE_SCALE_BPS,
                            evidence_view: Any = None) -> dict:
    """Dissect the MISSED windows beat-by-beat — the symmetric partner of the
    taken-loser autopsy.

    [S120 2026-07-30, operator: "the most important is checking the missed
    opportunities and trades beat by beat and find underlying issues ... agents
    will help in dissecting trades and opportunities and using their skills
    unwind and analyze each heartbeat piece of data."]

    THE ASYMMETRY THIS CLOSES. `beat_forensics` already replays every TAKEN loser
    heartbeat by heartbeat. The missed side had only a POOLED price — how much
    the window was worth — and no dissection of WHY the bot produced nothing at
    that moment. A pooled number tells you the size of a hole; it never tells you
    which beat dug it. Both halves of the loop now get the same treatment.

    For each missed window it walks the beats inside it and reports the STATE the
    bot was in beat by beat: which regime it read, whether any candidate existed,
    and which gate/stand-down reason was live. The output is the per-beat reason
    census, so "supply" stops being one word and becomes a distribution over the
    actual blocking causes at each heartbeat.

    LOCATES AND MEASURES; NEVER PROMOTES. Same gate as the loser autopsy: a fix
    it motivates ships only after senior-manager approval, a non-DEAD_ON_ARRIVAL
    pre-ship replay WITH the opposite-side control, and green tests.
    """
    out: dict = {"verdict": "", "why": "", "n_windows": 0, "dissected": 0,
                 "attempted": 0, "coverage_complete": False,
                 "coverage_pct": 0.0, "unaligned_windows": [], "windows": [],
                 "heartbeat_rows": 0, "decision_rows": 0,
                 "heartbeat_state_census": {}, "decision_reason_census": {},
                 # Backward-compatible alias consumed by the existing renderer.
                 "beat_reason_census": {},
                 "fee_scale_bps": float(fee_scale_bps)}
    try:
        import collections as _c
        # [S127] READ THE BEATS FROM EVERY SUPPLIED ERA, NOT JUST THE NEWEST ONE.
        # This used to `break` on the first dir holding heartbeat logs, so the
        # dissector could only ever align windows that fell inside ONE era. Paired
        # with a window list scoped to the live dir, that made CORE step 4
        # structurally unrunnable on the day of a version bump: the fresh era
        # holds no windows yet, so the protocol's most important step reported
        # NOTHING_TO_DISSECT and the whole audit rendered AUDIT_PLUS_INVALID —
        # by construction, exactly when the autopsy is most wanted. Measured
        # 2026-08-01: V8.37=0 windows, V8.36=4, V8.35=65, V8.34=0, V8.30=0.
        # Rules V2 already names the unit: "a version bump never resets the
        # evidence clock ... the independent evidence unit is the WINDOW, not the
        # day." Beats and decisions are flat time-sorted lists downstream, so
        # merging eras is a drop-in; the caller bounds how many eras it supplies.
        eras: list = []
        beats: list = []
        for cand in sorted(version_dirs, key=lambda p: str(p)):
            era_beats = _read_version_heartbeats(cand, evidence_view)
            if not era_beats:
                continue
            eras.append(cand)
            beats.extend(era_beats)
        if not eras:
            out["verdict"] = "NO_BEATS"
            out["why"] = "no era with heartbeat logs to reconstruct"
            return out
        if not beats:
            out["verdict"] = "NO_BEATS"
            out["why"] = (f"{', '.join(p.name for p in eras)} "
                          "has no readable heartbeats")
            return out
        # Era tapes can overlap at a bump boundary; one beat per timestamp.
        beats.sort(key=lambda b: float(getattr(b, "ts", 0.0) or 0.0))
        _dedup, _seen_ts = [], set()
        for b in beats:
            k = float(getattr(b, "ts", 0.0) or 0.0)
            if k in _seen_ts:
                continue
            _seen_ts.add(k)
            _dedup.append(b)
        beats = _dedup
        bts = [float(getattr(b, "ts", 0.0) or 0.0) for b in beats]
        out["eras"] = [p.name for p in eras]
        _era_label = (eras[0].name if len(eras) == 1
                      else f"{len(eras)} eras ({eras[0].name}..{eras[-1].name})")

        # collect the ORCH decision rows once, across the same eras: (ts, reason)
        decisions: list = []
        try:
            for vd in eras:
                for path in _input_paths(
                        vd, f"{vd.name}_*.csv", evidence_view):
                    for row in _input_csv(path, evidence_view):
                        if not _row_at_or_before_as_of(row, evidence_view):
                            continue
                        code = str(row.get("code") or "")
                        if code not in ("ORCH_NO_INTENT", "ORCH_STANDDOWN"):
                            continue
                        det = str(row.get("detail") or "")
                        m = re.search(r"(?:reason|standdown_reason)=(\S+)", det)
                        reason = m.group(1) if m else code.lower()
                        dts = _input_epoch(row.get("ts") or row.get("iso"))
                        if dts is None:
                            continue
                        decisions.append((dts, reason))
            decisions.sort(key=lambda d: d[0])
        except (OSError, ValueError):
            decisions = []

        rows = [w for w in (windows or [])
                if str(w.get("root_cause") or "") not in ("", "entered")
                and _window_observed_by_as_of(w, evidence_view)]
        out["n_windows"] = len(rows)
        heartbeat_census: _c.Counter = _c.Counter()
        decision_census: _c.Counter = _c.Counter()
        selected = rows
        if max_windows is not None:
            try:
                cap = max(0, int(max_windows))
            except (TypeError, ValueError):
                cap = len(rows)
            selected = rows[:cap]
            for w in rows[cap:]:
                out["unaligned_windows"].append({
                    "opportunity_id": str(w.get("opportunity_id") or ""),
                    "start_iso": str(w.get("start_iso") or ""),
                    "reason": "explicit_max_windows_limit",
                })
        out["attempted"] = len(selected)
        import bisect as _bi
        for w in selected:
            # Window rows carry `start_iso` (and not always a numeric ts or an
            # explicit timeframe), so parse the ISO and fall back to the miner's
            # default horizon rather than silently aligning nothing.
            start = 0.0
            raw_ts = w.get("start_ts")
            try:
                start = float(raw_ts) if raw_ts not in (None, "") else 0.0
            except (TypeError, ValueError):
                start = 0.0
            if start <= 0:
                parsed_start = _input_epoch(w.get("start_iso"))
                if parsed_start is None:
                    out["unaligned_windows"].append({
                        "opportunity_id": str(w.get("opportunity_id") or ""),
                        "start_iso": str(w.get("start_iso") or ""),
                        "reason": "invalid_window_start",
                    })
                    continue
                start = parsed_start
            try:
                dur = float(w.get("timeframe_min") or 15.0) * 60.0
            except (TypeError, ValueError):
                dur = 15.0 * 60.0
            if start <= 0:
                continue
            i = _bi.bisect_left(bts, start)
            j = _bi.bisect_right(bts, start + dur)
            span = beats[i:j]
            if not span:
                out["unaligned_windows"].append({
                    "opportunity_id": str(w.get("opportunity_id") or ""),
                    "start_iso": str(w.get("start_iso") or ""),
                    "reason": "no_heartbeat_coverage",
                })
                continue
            # [S123] DECISION rows carry the real blocking reason; heartbeat rows
            # carry only `mode=`. Reading beats alone made the census report
            # STATE ("the bot was FLAT") instead of CAUSE ("this gate refused"),
            # which is a shallower answer than this step is supposed to give.
            dec = _c.Counter()
            for d in decisions:
                dts = d[0]
                if start <= dts <= start + dur:
                    dec[d[1]] += 1

            per_heartbeat: _c.Counter = _c.Counter()
            for b in span:
                # Heartbeat is a frozen dataclass (ts/iso/day/px/mode/side/detail)
                # — count STATE only here. Decision reasons have their own rows
                # and denominator below; mixing them lets frequent FLAT beats
                # numerically drown the actual stand-down cause.
                mode = str(getattr(b, "mode", "") or "").strip().upper()
                state = f"mode={mode}" if mode else "mode=UNKNOWN"
                per_heartbeat[state] += 1
                heartbeat_census[state] += 1
            dominant = (per_heartbeat.most_common(1)[0]
                        if per_heartbeat else ("", 0))
            dec_top = dec.most_common(1)[0] if dec else ("", 0)
            for k, v in dec.items():
                decision_census[k] += v
            out["windows"].append({
                "decision_reasons": dict(dec.most_common(5)),
                "dominant_decision_reason": dec_top[0],
                "decision_rows": sum(dec.values()),
                "opportunity_id": str(w.get("opportunity_id") or ""),
                "start_iso": str(w.get("start_iso") or ""),
                "side": str(w.get("side") or ""),
                "move_bps": w.get("move_bps"),
                "labelled_root_cause": str(w.get("root_cause") or ""),
                "beats": len(span),
                "heartbeat_rows": len(span),
                "heartbeat_states": dict(per_heartbeat.most_common(5)),
                "dominant_heartbeat_state": dominant[0],
                # Backward-compatible names consumed by audit_discipline.
                "dominant_beat_reason": dominant[0],
                "dominant_share": (round(100.0 * dominant[1] / len(span), 1)
                                   if span else 0.0),
                "reason_census": dict(per_heartbeat.most_common(5)),
            })
            out["dissected"] += 1

        out["heartbeat_rows"] = sum(heartbeat_census.values())
        out["decision_rows"] = sum(decision_census.values())
        out["heartbeat_state_census"] = dict(heartbeat_census.most_common(8))
        out["decision_reason_census"] = dict(decision_census.most_common(8))
        out["beat_reason_census"] = dict(out["heartbeat_state_census"])
        out["coverage_complete"] = out["dissected"] == out["n_windows"]
        out["coverage_pct"] = (
            round(100.0 * out["dissected"] / out["n_windows"], 1)
            if out["n_windows"] else 100.0
        )
        if not out["n_windows"]:
            out["verdict"] = "NOTHING_TO_DISSECT"
            out["why"] = "no eligible missed windows were supplied"
        elif not out["coverage_complete"]:
            out["verdict"] = "PARTIAL_COVERAGE"
            out["why"] = (
                f"{out['dissected']} of {out['n_windows']} eligible missed window(s) "
                f"beat-aligned across {_era_label}; "
                f"{len(out['unaligned_windows'])} remain "
                "unaligned. This is incomplete evidence, not a successful dissection."
            )
        else:
            hb_top = next(iter(out["heartbeat_state_census"].items()), ("", 0))
            dec_top = next(iter(out["decision_reason_census"].items()), ("", 0))
            out["verdict"] = "DISSECTED"
            out["why"] = (
                f"{out['dissected']} of {out['n_windows']} missed window(s) "
                f"replayed beat-by-beat across {_era_label}. "
                "Dominant heartbeat state: "
                f"`{hb_top[0]}` ({hb_top[1]}/{out['heartbeat_rows']} heartbeat rows); "
                f"dominant decision reason: `{dec_top[0] or 'none_logged'}` "
                f"({dec_top[1]}/{out['decision_rows']} decision rows). The denominators "
                "are separate; the dissection LOCATES and MEASURES and never promotes a fix."
            )
    except Exception as exc:  # noqa: BLE001
        out["verdict"] = "ERROR"
        out["why"] = f"{type(exc).__name__}: {exc}"
    return out


def beat_forensics(version_dirs: List[Path], *, green_eps_bps: float = GREEN_EPS_BPS,
                   fee_scale_bps: float = FEE_SCALE_BPS,
                   thin_frac: float = THIN_CAPTURE_FRAC,
                   max_trades: int = MAX_AUTOPSY_TRADES,
                   evidence_view: Any = None) -> dict:
    """Autopsy supplied history with explicit per-version provenance.

    Each closed trade uses only its own version's heartbeat stream. Returns
    closed trades' event-study records, then
    the loser-vs-winner control comparison on the exit-latency dimension and a
    PROPOSED (never promoted) hypothesis gated on senior-manager approval.
    """
    out: dict = {
        "verdict": "", "why": "", "n_closed": 0, "n_losers": 0,
        "autopsies": [], "control": {}, "hypothesis": {},
        "senior_manager_gate": {}, "fee_scale_bps": float(fee_scale_bps),
        "green_eps_bps": float(green_eps_bps),
        "scope": "pooled_version_history", "era_counts": {},
    }
    try:
        # [S129] MERGE EVERY SUPPLIED ERA — the symmetric half of the S127 fix.
        # This took the FIRST era holding a ledger and `break`ed, so on the day
        # of a version bump the fresh era has no closed trades and CORE step 5
        # rendered NO_CLOSED_TRADES -> AUDIT_PLUS_INVALID. That is door 4 of the
        # cause S127 named: the loop scoping its own evidence to one era where
        # Rules V2 requires pooling. S127 fixed the MISSED side and left the
        # TAKEN side — the two are supposed to be symmetric, and an autopsy that
        # disappears because a version number changed is not an autopsy.
        # Measured 2026-08-02: V8.37 held 0 closed trades while V8.35 held many.
        eras: list = []
        trades: List[TradeRow] = []
        autopsies: list = []
        for vd in sorted(version_dirs, key=lambda p: str(p)):
            t = _read_ledger_trades(vd, evidence_view)
            if not t:
                continue
            b = _read_version_heartbeats(vd, evidence_view)
            eras.append(vd)
            trades.extend(t)
            # [DAILY AUDIT FIX] An overlapping version's prices must never
            # replace this trade's own observed heartbeat stream.
            # [DAILY AUDIT FIX][RNA-M08] Preserve scope all the way to the
            # meeting; pooled history must never masquerade as one session.
            era_rows = [dict(_autopsy(trade, b, green_eps=green_eps_bps,
                                     thin_frac=thin_frac), version_dir=vd.name,
                             entry_ts=trade.entry_ts, exit_ts=trade.exit_ts)
                        for trade in t]
            autopsies.extend(era_rows)
            out["era_counts"][vd.name] = {
                "n_closed": len(era_rows),
                "n_losers": sum(a["net_bps"] is not None and a["net_bps"] < 0 for a in era_rows),
                "n_winners": sum(a["net_bps"] is not None and a["net_bps"] > 0 for a in era_rows),
            }
        if not trades:
            out["verdict"] = "NO_CLOSED_TRADES"
            out["why"] = "no closed trades with a ledger in the beat-readable eras"
            return out
        # Compatibility pointer means latest observed close, not lexical V9.9
        # versus V9.20 ordering and not the scope of the pooled totals.
        out["version_dir"] = max(autopsies, key=lambda a: a["exit_ts"])["version_dir"]
        out["eras"] = [p.name for p in eras]
        scope_label = (f"in {eras[0].name}" if len(eras) == 1 else
                       "across " + str(len(eras)) + " versions (" + "; ".join(
                           f"{name}: {counts['n_closed']} closed/{counts['n_losers']} losing"
                           for name, counts in out["era_counts"].items()) + ")")

        autopsies.sort(key=lambda a: (a["exit_ts"], a["trade_id"]), reverse=True)
        out["autopsies"] = autopsies[:max_trades]
        out["n_closed"] = len(autopsies)
        # [S183] Every closed trade's net (not only the displayed 20) feeds the
        # anytime-valid sequential ship monitor (study_stats.sequential_ship_monitor).
        out["closed_nets"] = [
            {"trade_id": a["trade_id"], "version_dir": a["version_dir"],
             "exit_ts": a["exit_ts"], "net_bps": a["net_bps"]}
            for a in sorted(autopsies, key=lambda a: (a["exit_ts"], a["trade_id"]))
            if a.get("net_bps") is not None
        ]

        losers = [a for a in autopsies if a["net_bps"] is not None and a["net_bps"] < 0]
        winners = [a for a in autopsies if a["net_bps"] is not None and a["net_bps"] > 0]
        out["n_losers"] = len(losers)
        out["n_winners"] = len(winners)
        out["pnl_basis"] = "quantity_weighted_legs_less_fixed_round_trip_cost"
        out["pooled_net_bps"] = sum(a["net_bps"] for a in autopsies)

        # The control comparison lives on the exit-capture family: trades that
        # reached a real peak. Among them, do the LOSERS give back more of the
        # peak than the WINNERS? That is the exit-latency signal, measured.
        peaked_losers = [a for a in losers if (a["peak_bps"] or 0) >= green_eps_bps
                         and a["drawdown_from_peak_bps"] is not None]
        peaked_winners = [a for a in winners if (a["peak_bps"] or 0) >= green_eps_bps
                          and a["drawdown_from_peak_bps"] is not None]

        def _mean(xs):
            return round(sum(xs) / len(xs), 1) if xs else None

        loser_dd = _mean([a["drawdown_from_peak_bps"] for a in peaked_losers])
        winner_dd = _mean([a["drawdown_from_peak_bps"] for a in peaked_winners])
        loser_lat = _mean([a["peak_to_exit_min"] for a in peaked_losers
                           if a["peak_to_exit_min"] is not None])
        winner_lat = _mean([a["peak_to_exit_min"] for a in peaked_winners
                            if a["peak_to_exit_min"] is not None])
        out["control"] = {
            "peaked_losers_n": len(peaked_losers),
            "peaked_winners_n": len(peaked_winners),
            # PRIMARY, non-circular signal: how long after the favourable peak the
            # protective exit actually fired. A fast exit vs a slow one is a
            # mechanism variable, not a consequence of the win/loss label.
            "loser_peak_to_exit_min": loser_lat,
            "winner_peak_to_exit_min": winner_lat,
            "latency_separation_min": (round(loser_lat - winner_lat, 1)
                                       if loser_lat is not None
                                       and winner_lat is not None else None),
            # SECONDARY, PARTLY DEFINITIONAL: a loser (realised<0) must by
            # arithmetic give back MORE than its peak and a winner (realised>0)
            # less, so this gap is inflated by the labelling. Reported for scale,
            # never as the finding. The latency above is the honest one.
            "loser_drawdown_from_peak_bps": loser_dd,
            "winner_drawdown_from_peak_bps": winner_dd,
            "drawdown_separation_bps_PARTLY_DEFINITIONAL": (
                round(loser_dd - winner_dd, 1)
                if loser_dd is not None and winner_dd is not None else None),
        }

        # Beat-cause histogram across losers -> the dominant place the money left.
        hist: Dict[str, int] = {}
        for a in losers:
            hist[a["beat_cause"]] = hist.get(a["beat_cause"], 0) + 1
        out["loser_cause_hist"] = hist
        dominant = max(hist, key=hist.get) if hist else None
        out["dominant_cause"] = dominant

        # COVERAGE GAP (verified in strategy.py:7553, S115 agent dig): how many of
        # the peak-then-loss givebacks were on a worker tag that has NO retrace
        # exit wired at all — the code-level mechanism behind the latency symptom.
        uncovered = [a for a in peaked_losers
                     if a["beat_cause"] == "PEAK_THEN_LOSS"
                     and not a["retrace_exit_covered"]]
        out["uncovered_peak_losses"] = len(uncovered)
        out["uncovered_tags"] = sorted({(a["worker"] or "?") for a in uncovered})

        # PROPOSED hypothesis — explicitly distinct from the REFUTED rows so the
        # loop cannot mistake it for a re-run of a dead question.
        lat_sep = out["control"].get("latency_separation_min")
        out["hypothesis"] = {
            "label": "PROPOSED",
            "claim": (
                "test whether a causal, decision-time exit reduces loss and "
                "exit LATENCY without damaging matched winners. Grouping by "
                "eventual exit or win/loss does not establish a policy effect; "
                "peak-to-exit time is descriptive and can depend on the exit itself"),
            "distinct_from_refuted": (
                "NOT queue row 3 (BE-floor after TP1 — REFUTED, structurally -19bps "
                "under a 30bps fee) and NOT queue row 1 (hold PAST the cap — "
                "lottery-shaped). This is a peak-anchored FASTER protective cut on "
                "the SLOW reversal exits, measured by peak->exit latency, a "
                "dimension the pooled net erased"),
            "latency_separation_min": lat_sep,
            "n_note": (f"n={len(peaked_losers)} losers / {len(peaked_winners)} "
                       "winners — refute-only power; cannot promote"),
        }

        # SENIOR-MANAGER GATE — the fix loop, encoded. Nothing here ships without
        # all three, in order. Report-only until the manager records approval.
        out["senior_manager_gate"] = {
            "status": "AWAITING_SENIOR_MANAGER",
            "requires": [
                "senior_manager_approval_recorded_on_board",
                "preship_replay_verdict_not_DEAD_ON_ARRIVAL_with_opposite_side_control",
                "tests_green_single_knob_rollback",
            ],
            "note": ("this instrument LOCATES and MEASURES; it never promotes. A "
                     "fix ships only after the senior manager approves it, "
                     "preship_replay passes with the compulsory opposite-side "
                     "control, and tests are green."),
        }

        # Verdict + honest headline.
        n_l = len(losers)
        if not losers:
            out["verdict"] = "NO_LOSERS"
            out["why"] = (f"{out['n_closed']} closed trade(s) {scope_label}, "
                          "none lost in this supplied history")
            return out
        out["verdict"] = "LEAK_LOCATED" if dominant else "AUTOPSIED"
        pieces = [f"{out['n_closed']} closed / {n_l} losing trade(s) "
                  f"{scope_label}, autopsied beat-by-beat."]
        if dominant:
            pieces.append(
                f"Dominant beat-cause: **{dominant}** "
                f"(×{hist.get(dominant, 0)} of {n_l}).")
        if loser_lat is not None and winner_lat is not None:
            pieces.append(
                f"Descriptive exit-LATENCY comparison: peaked LOSERS "
                f"exit {loser_lat:.0f}m after their peak vs peaked WINNERS "
                f"{winner_lat:.0f}m (gap {lat_sep:+.0f}m; "
                f"n={len(peaked_losers)}/{len(peaked_winners)}). "
                "This is not a causal estimate of changing the exit policy.")
        if out.get("uncovered_peak_losses"):
            pieces.append(
                f"MECHANISM (code, strategy.py:7553): {out['uncovered_peak_losses']} "
                f"of these were on tag(s) {','.join(out['uncovered_tags'])} with NO "
                f"retrace-giveback exit wired — a compass-ride there has only a TP, "
                f"a full reversal, or a 200bps stop between green and deep-red.")
        pieces.append(
            "n is tiny — this LOCATES the leak and carries it to the meeting; it "
            "promotes nothing. Any fix needs senior-manager approval + preship "
            "replay + tests.")
        out["why"] = " ".join(pieces)
    except Exception as exc:  # noqa: BLE001
        out["verdict"] = "ERROR"
        out["why"] = f"{type(exc).__name__}: {exc}"
    return out


def forensics_lines(out: Optional[dict]) -> List[str]:
    """Render the audit+ section. Kept here so audit_discipline.render stays thin."""
    if not out or out.get("verdict") in (None, "", "NO_CLOSED_TRADES"):
        return []
    icon = {"LEAK_LOCATED": "🔬", "AUTOPSIED": "🔬",
            "NO_LOSERS": "🟢", "ERROR": "🟡"}.get(out["verdict"], "🔬")
    L: List[str] = [
        "**Where in each losing trade did the money leave? (beat-by-beat autopsy)**",
        f"- {icon} **{out['verdict']}** — {out.get('why','')}",
    ]
    for a in out.get("autopsies", []):
        if a.get("net_bps") is None or a["net_bps"] >= 0:
            continue  # the losers get the detail line; winners are the control
        peak = a.get("peak_bps")
        dd = a.get("drawdown_from_peak_bps")
        lat = a.get("peak_to_exit_min")
        seg = (f"peak +{peak:.0f}bps @{a.get('peak_min')}m → gave back "
               f"{dd:+.0f} over {lat}m → exit {a.get('exit_reason')}"
               if peak is not None and dd is not None
               else f"exit {a.get('exit_reason')}")
        uncov = (a.get("beat_cause") == "PEAK_THEN_LOSS"
                 and not a.get("retrace_exit_covered"))
        L.append(
            f"  - `{a['trade_id']}` [{a.get('version_dir', 'era unverified')}] {a['side']}/{a['worker']} "
            f"**{a['beat_cause']}** (gross {a.get('gross_bps',0.0):+.0f}bps / "
            f"net {a['net_bps']:+.0f}bps) — {seg}"
            + ("  ⚠️NO retrace exit wired for this tag (strategy.py:7553)"
               if uncov else "")
            + ("  ⚠️MFE from untrusted ledger field"
               if a.get("peak_source") == "ledger_untrusted" else ""))
    hyp = out.get("hypothesis") or {}
    if hyp:
        L.append(f"  - 💡 PROPOSED (not promoted): {hyp.get('claim','')}")
        L.append(f"  - ↳ {hyp.get('distinct_from_refuted','')}")
    gate = out.get("senior_manager_gate") or {}
    if gate:
        L.append(f"  - 🔒 SENIOR-MANAGER GATE — **{gate.get('status','')}**: "
                 + " · ".join(gate.get("requires", [])))
    return L
