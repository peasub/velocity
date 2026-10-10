"""[S98 2026-07-26] PRE-SHIP REPLAY — the harness that would have caught V8.32.

Operator improvement #1: *"Replay BEFORE shipping, not after."*

WHY THIS EXISTS. On 2026-07-26 I shipped V8.32's exploration lane and the very next
audit+ proved it DEAD ON ARRIVAL: it fired by design in a quiet trend, OX09 stood
that exact state down in 12 of 12 replayed hours, the daily budget was spent at ARM,
and the telemetry would have looked healthy while the bot took zero trades. Every
one of those three defects was visible in data that already existed *before* the
commit. Nothing in the loop asked the question.

THE QUESTION THIS MODULE ASKS, BEFORE A LIVE CHANGE SHIPS:

    1. WOULD IT EVER FIRE?              -> arms on the real tape
    2. WOULD IT SURVIVE THE GATES?      -> the gate wall, replayed
    3. WOULD IT HAVE MADE MONEY?        -> the live ride contract
    4. IS THAT DIRECTION OR NOISE?      -> the OPPOSITE-SIDE CONTROL

A change that fails (1) or (2) is DEAD_ON_ARRIVAL and must not ship claiming it
trades. That verdict is the whole point of the module.

DESIGN NOTES, stated because they bound what this can prove:
  * The tape is the bot's own HB log (px every ~20s). Entry is at a REAL heartbeat
    the bot itself evaluated — not a hindsight-labelled window open — so the entry
    timestamp is legitimate. It is still a REPLAY: real fills, spread and latency
    are not modelled (the "implementation risk" gap in backtest literature), so a
    positive result is evidence to ship a bounded probe, never a promotion.
  * The gate wall replays the gates that PROVABLY blocked live candidates on this
    tape. It is a lower bound on blocking, never an upper bound: passing the wall
    does NOT mean "will trade", it means "these known gates would not have stopped
    it". Failing the wall DOES mean dead on arrival.
  * The OPPOSITE-SIDE CONTROL is compulsory and non-optional in the API. A 12h
    window on a whipsawing tape shows a large favourable excursion in BOTH
    directions; without the control, "we missed a 263bps move" is manufactured
    FOMO (the S82 trap). If the control does not separate, the signal is noise.

PURE OFFLINE / READ-ONLY: no engine import, no orders, no state edits, no knob flips.
"""

from __future__ import annotations

import collections
import csv
import datetime as _dt
import glob
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

PRL_ROOT = Path("PRL")

# The live ride contract, mirrored from audit_plus so this module can be imported
# and run standalone before a commit without dragging the full report in.
RIDE_TP1_BPS, RIDE_TP1_FRAC, RIDE_TP2_BPS = 55.0, 0.20, 100.0
RIDE_STALL_AGE_S, RIDE_STALL_GREEN_BPS = 900.0, 10.0
RIDE_HORIZON_S = 12 * 3600.0
RIDE_STOP_BPS = 110.0
try:  # [S190b] the same model cost as audit_plus (real fee + slippage buffer; 26 with the KCS discount)
    from sidecar.fee_defaults import default_effective_fee_bps_rt
    FEE_RT_BPS = default_effective_fee_bps_rt()
except Exception:  # pragma: no cover - defensive
    FEE_RT_BPS = 30.0

# Episode dedupe: two heartbeats 20s apart are the same opportunity, not two.
EPISODE_DEDUPE_S = 900.0

# A control must SEPARATE by this much for the signal to count as directional.
# Pre-registered, and deliberately coarse: this is a ship/don't-ship screen, not a
# calibrated estimator. The number is the fee itself — if the signal side does not
# beat its own mirror by at least one round trip, the "edge" cannot survive costs.
CONTROL_MIN_SEPARATION_BPS = FEE_RT_BPS

_KV_RX = re.compile(r"([a-z_0-9]+)=([^\s|]+)")


# ── tape ─────────────────────────────────────────────────────────────────────

def _kv(detail: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for m in _KV_RX.finditer(detail or ""):
        out.setdefault(m.group(1), m.group(2))
    return out


def _epoch(ts: str) -> Optional[float]:
    try:
        return _dt.datetime.fromisoformat(ts).timestamp()
    except (TypeError, ValueError):
        return None


def _f(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def load_tape(version_dir: Path) -> List[dict]:
    """Every HEARTBEAT the bot logged, as a decision moment with its market state.

    One row per heartbeat: ts, px, reg, p_trend, p_chop, dir, adx, di_plus,
    di_minus, tp1_bps, vol_norm. These are the SAME fields the live gates read, so
    a gate replayed against them is replayed against what the bot actually saw.
    """
    rows: List[dict] = []
    for fn in sorted(glob.glob(str(version_dir / f"{version_dir.name}_*.csv"))):
        try:
            with open(fn, newline="", encoding="utf-8", errors="ignore") as fh:
                for r in csv.DictReader(fh):
                    if r.get("code") != "HB":
                        continue
                    t = _epoch(r.get("ts", ""))
                    if t is None:
                        continue
                    d = _kv(r.get("detail", ""))
                    px = _f(d.get("px"))
                    if not px or px <= 0:
                        continue
                    tp1 = d.get("tp1", "")
                    tp2 = d.get("tp2", "")
                    vol = _f(d.get("vol"))
                    rows.append({
                        "ts": t,
                        "px": px,
                        "reg": d.get("reg", ""),
                        "p_trend": _f(d.get("p"), 0.0) or 0.0,
                        "p_chop": _f(d.get("chop"), 0.0) or 0.0,
                        "dir": int(_f(d.get("dir"), 0) or 0),
                        "adx": _f(d.get("adx")),
                        "di_plus": _f(d.get("dip")),
                        "di_minus": _f(d.get("dim")),
                        "tp1_bps": (_f(tp1.rstrip("%")) * 100.0
                                    if tp1.endswith("%") else None),
                        # [S135, operator "find a way from the indicators to
                        # catch them faster — what's holding it back"] THE
                        # HARNESS WAS BLIND TO MOST OF THE INDICATOR SURFACE.
                        # The tape carried 6 usable fields, so three of five
                        # indicator detectors tested on 2026-08-03 returned
                        # NEVER_FIRES — not because the idea was wrong, but
                        # because RSI, order-book imbalance and breakout
                        # probability were never loaded. An entry idea that
                        # cannot be EXPRESSED cannot be tested, let alone
                        # shipped. Every one of these is already on the live HB
                        # line; they were simply dropped on the floor here.
                        "rsi": _f(d.get("rsi")),
                        "obi": _f(d.get("obi")),
                        "p_breakout": _f(d.get("pb")),
                        "vol_norm": _f(d.get("norm")),
                        # ATRP as a FRACTION on the wire. The HB line printed it
                        # at 2 decimals, so 0.0004 rendered as "0.00" and the
                        # number was DESTROYED IN THE LOG — not merely hard to
                        # read. S135 raised the live print to 6dp; tape written
                        # before that carries zeros and must be treated as
                        # ABSENT, never as "volatility was zero".
                        "atrp_bps": ((vol * 1e4) if (vol is not None and vol > 0)
                                     else None),
                        "spread": _f(d.get("sprd")),
                        "tp2_bps": (_f(tp2.rstrip("%")) * 100.0
                                    if tp2.endswith("%") else None),
                    })
        except OSError:
            continue
    rows.sort(key=lambda r: r["ts"])
    return rows


def load_mtf(version_dir: Path) -> List[dict]:
    """The 15m+1h compass reads, so a predicate can require independent agreement."""
    out: List[dict] = []
    for fn in sorted(glob.glob(str(version_dir / f"{version_dir.name}_*.csv"))):
        try:
            with open(fn, newline="", encoding="utf-8", errors="ignore") as fh:
                for r in csv.DictReader(fh):
                    if r.get("code") != "MTF_BIAS":
                        continue
                    t = _epoch(r.get("ts", ""))
                    if t is None:
                        continue
                    d = _kv(r.get("detail", ""))
                    out.append({
                        "ts": t,
                        "dir": int(_f(str(d.get("dir", "0")).replace("+", ""), 0) or 0),
                        "intensity": _f(d.get("int"), 0.0) or 0.0,
                        "agree": str(d.get("agree", "0")) == "1",
                        "fresh": str(d.get("fresh", "0")) == "1",
                    })
        except OSError:
            continue
    out.sort(key=lambda r: r["ts"])
    return out


def mtf_at(mtf: List[dict], ts: float, max_age_s: float = 300.0) -> Optional[dict]:
    best = None
    for m in mtf:
        if m["ts"] <= ts:
            best = m
        else:
            break
    if best is None or (ts - best["ts"]) > max_age_s:
        return None
    return best


def standdown_reasons(version_dir: Path) -> collections.Counter:
    """What the orchestrator ACTUALLY said when it refused, straight from the log."""
    c: collections.Counter = collections.Counter()
    for fn in sorted(glob.glob(str(version_dir / f"{version_dir.name}_*.csv"))):
        try:
            with open(fn, newline="", encoding="utf-8", errors="ignore") as fh:
                for r in csv.DictReader(fh):
                    if r.get("code") != "ORCH_STANDDOWN":
                        continue
                    m = re.search(r"reason=(\S+)", r.get("detail", "") or "")
                    if m:
                        c[m.group(1)] += 1
        except OSError:
            continue
    return c


# ── the ride contract ────────────────────────────────────────────────────────

def ride_net(tape: List[dict], i0: int, sign: float,
             stop_bps: float = RIDE_STOP_BPS) -> Optional[float]:
    """Net bps under the live exit contract (TP1 55/20% · TP2 100 · STALL 15m
    never-green<+10 · stop · 12h horizon · minus fee). None = no forward data
    or a right-censored path with neither a terminal event nor 12h coverage."""
    if not (0 <= i0 < len(tape)):
        return None
    entry_px = tape[i0]["px"]
    entry_ts = tape[i0]["ts"]
    if entry_px <= 0:
        return None
    banked, rem, tp1, best = 0.0, 1.0, False, 0.0
    g_last = None
    j = i0 + 1
    while j < len(tape) and tape[j]["ts"] <= entry_ts + RIDE_HORIZON_S:
        g = (tape[j]["px"] / entry_px - 1.0) * 1e4 * sign
        g_last = g
        best = max(best, g)
        if not tp1 and g >= RIDE_TP1_BPS:
            banked, rem, tp1 = RIDE_TP1_FRAC * RIDE_TP1_BPS, 1.0 - RIDE_TP1_FRAC, True
        if g >= RIDE_TP2_BPS:
            return banked + rem * RIDE_TP2_BPS - FEE_RT_BPS
        if g <= -abs(stop_bps):
            return banked + rem * g - FEE_RT_BPS
        if tape[j]["ts"] - entry_ts >= RIDE_STALL_AGE_S and best < RIDE_STALL_GREEN_BPS:
            return banked + rem * g - FEE_RT_BPS
        j += 1
    if g_last is None:
        return None
    # [DAILY AUDIT FIX S126] Collection stopping is not an exit. Preserve
    # ride-contract parity with Audit+ and wait for a terminal event/full horizon.
    if tape[-1]["ts"] < entry_ts + RIDE_HORIZON_S:
        return None
    return banked + rem * g_last - FEE_RT_BPS


def ride_tail_net(tape: List[dict], i0: int, sign: float,
                  stop_bps: float = RIDE_STOP_BPS) -> Optional[float]:
    """[S170 / RNA-M11] The parameter-free "ride past TP2" challenger exit.

    Identical to ``ride_net`` until TP2 is touched; there the live contract
    closes, while this challenger lets the remainder ride uncapped to the same
    stop or the 12h horizon (the Audit+ counterfactual lab's queue-row-1
    policy, ``audit_plus._ride_path(...)["tail_net"]``, proven equal by test).
    No new parameter: the cap is simply removed. None = right-censored — a
    TP2 runner is priced only at its stop or with full horizon coverage.
    """
    if not (0 <= i0 < len(tape)):
        return None
    entry_px = tape[i0]["px"]
    entry_ts = tape[i0]["ts"]
    if entry_px <= 0:
        return None
    banked, rem, tp1, best = 0.0, 1.0, False, 0.0
    tp2 = False
    g_last = None
    j = i0 + 1
    while j < len(tape) and tape[j]["ts"] <= entry_ts + RIDE_HORIZON_S:
        g = (tape[j]["px"] / entry_px - 1.0) * 1e4 * sign
        g_last = g
        best = max(best, g)
        if not tp1 and g >= RIDE_TP1_BPS:
            banked, rem, tp1 = RIDE_TP1_FRAC * RIDE_TP1_BPS, 1.0 - RIDE_TP1_FRAC, True
        if g >= RIDE_TP2_BPS:
            tp2 = True
        if g <= -abs(stop_bps):
            return banked + rem * g - FEE_RT_BPS
        if (not tp2 and tape[j]["ts"] - entry_ts >= RIDE_STALL_AGE_S
                and best < RIDE_STALL_GREEN_BPS):
            return banked + rem * g - FEE_RT_BPS
        j += 1
    if g_last is None:
        return None
    if tape[-1]["ts"] < entry_ts + RIDE_HORIZON_S:
        return None
    return banked + rem * g_last - FEE_RT_BPS


def mfe_bps(tape: List[dict], i0: int, sign: float) -> float:
    """Max favourable excursion inside the ride horizon. A HINDSIGHT CEILING —
    reported only alongside its control, never as a standalone opportunity claim."""
    entry_px, entry_ts = tape[i0]["px"], tape[i0]["ts"]
    best = 0.0
    for j in range(i0 + 1, len(tape)):
        if tape[j]["ts"] - entry_ts > RIDE_HORIZON_S:
            break
        best = max(best, (tape[j]["px"] / entry_px - 1.0) * 1e4 * sign)
    return best


# ── the gate wall ────────────────────────────────────────────────────────────

def _ewma_dir_vol_bps(closes: List[float], halflife: float = 4.0,
                      min_bars: int = 6) -> Optional[float]:
    """OX09 2.0's deploy signal: EWMA(|1h close-to-close move|) in bps."""
    if len(closes) < max(2, min_bars):
        return None
    lam = 0.5 ** (1.0 / max(halflife, 1e-9))
    num = den = 0.0
    w = 1.0
    for k in range(len(closes) - 1, 0, -1):
        if closes[k - 1] <= 0:
            continue
        num += w * abs((closes[k] / closes[k - 1] - 1.0) * 1e4)
        den += w
        w *= lam
    return (num / den) if den > 0 else None


def hourly_closes(tape: List[dict]) -> List[Tuple[float, float]]:
    """(hour_epoch, close) reconstructed from the heartbeat tape."""
    bars: "collections.OrderedDict[int, float]" = collections.OrderedDict()
    for r in tape:
        bars[int(r["ts"] // 3600)] = r["px"]
    return [(h * 3600.0, c) for h, c in bars.items()]


def gate_wall(tape: List[dict], i0: int, *,
              ox09_floor_bps: float = 45.0,
              fee_adx_min: float = 30.0,
              hidden_adx_min: float = 28.0,
              di_gap_min: float = 8.0,
              tp_reach_mult: float = 3.0,
              tp_reach_min_atrp_bps: float = 10.0,
              atrp_bps: Optional[float] = None,
              hours: Optional[List[Tuple[float, float]]] = None) -> List[str]:
    """Which of the KNOWN pre-rank gates would refuse this moment.

    Returns a list of blocker names (empty = the wall does not stop it). This is a
    LOWER BOUND on blocking — it replays the gates proven to fire on live tape, not
    every gate in the orchestrator. Empty does not promise a fill; non-empty DOES
    prove the change cannot trade in this state.
    """
    blockers: List[str] = []
    row = tape[i0]

    # OX09 2.0 — the deploy gate. This is the one that killed V8.32.
    hrs = hours if hours is not None else hourly_closes(tape)
    closes = [c for (h, c) in hrs if h <= row["ts"]]
    dv = _ewma_dir_vol_bps(closes)
    if dv is not None and dv < ox09_floor_bps:
        blockers.append("ox09_low_vol_regime")

    # Fee-clearance ADX gate, including the DI-direction exemption.
    adx = row.get("adx")
    if adx is None:
        blockers.append("fee_clearance_adx_unknown")
    elif adx < fee_adx_min:
        dip, dim = row.get("di_plus"), row.get("di_minus")
        gap = abs((dip or 0.0) - (dim or 0.0)) if (dip is not None and dim is not None) else 0.0
        if not (adx >= hidden_adx_min and gap >= di_gap_min):
            blockers.append("fee_clearance_low_adx")

    # tp_reach: a target further than mult x ATRP is not reachable. Advisory-class
    # (it demotes rather than filters under SBR-1.1), but it ARMS the V8.26 gate,
    # so a pre-ship replay must surface it.
    tp1 = row.get("tp1_bps")
    if tp1 and atrp_bps is not None:
        if tp1 > max(atrp_bps, tp_reach_min_atrp_bps) * tp_reach_mult:
            # [S134, operator "FIX IT ITS NOT TRADING"] REPORTED, NOT BLOCKING —
            # and the suffix says why. `proxy_atrp_bps` is a LOWER BOUND built
            # from ~3 heartbeat samples a minute, and its own docstring claimed
            # that under-stating volatility is "conservative, not alarmist."
            # THAT SIGN IS BACKWARDS: a smaller ATRP makes `max(atrp,10)*3`
            # smaller, so the block fires MORE often, not less.
            #
            # Measured over V8.35-V8.38 (34,036 tape rows): proxy ATRP median
            # 4.3bps (p90 8.9) against a threshold needing >=16.7bps at the
            # median tp1 of 50bps. The proxy NEVER reaches the operating range,
            # so this "gate" is a CONSTANT TRUE in replay — it fired on 100% of
            # episodes for all six entry detectors tested today. A constant
            # carries zero information and cannot discriminate anything; its
            # only effect was to render EVERY proposed entry change
            # DEAD_ON_ARRIVAL by construction, which is a mechanical reason the
            # loop could never ship an entry fix however good the idea was.
            #
            # The real `atrp_bps` IS computed live but is recorded on 8 of
            # ~14,000 bus rows (board row 34), so the honest state of this gate
            # in replay is UNKNOWN, not BLOCKED. It stays visible in the wall
            # census; `preship` excludes proxy-derived blockers from the
            # DEAD_ON_ARRIVAL verdict. When row 34 lands and a true ATRP is on
            # the tape, pass it as `atrp_bps` and it becomes a real blocker.
            blockers.append("tp_unreachable_low_atrp(proxy)")

    return blockers


# Blockers derived from a proxy whose measured range cannot reach its own
# threshold. They are REPORTED but may not condemn a change as DEAD_ON_ARRIVAL.
PROXY_BLOCKERS = frozenset({"tp_unreachable_low_atrp(proxy)"})


def proxy_atrp_bps(tape: List[dict], i0: int, bars: int = 14) -> Optional[float]:
    """A LOWER-BOUND ATR% from the heartbeat tape (1m true range from ~3 samples
    per minute). Lower bound is the honest direction: it under-states volatility, so
    a tp_reach block flagged from it is conservative, not alarmist."""
    minute: "collections.OrderedDict[int, List[float]]" = collections.OrderedDict()
    for r in tape[:i0 + 1]:
        b = minute.setdefault(int(r["ts"] // 60), [r["px"], r["px"], r["px"]])
        b[0] = max(b[0], r["px"])
        b[1] = min(b[1], r["px"])
        b[2] = r["px"]
    keys = list(minute)[-(bars + 1):]
    if len(keys) < 2:
        return None
    trs = []
    for k in range(1, len(keys)):
        hi, lo, cl = minute[keys[k]]
        pc = minute[keys[k - 1]][2]
        if cl <= 0:
            continue
        trs.append(max(hi - lo, abs(hi - pc), abs(lo - pc)) / cl * 1e4)
    return (sum(trs) / len(trs)) if trs else None


# ── grading, with the compulsory control ─────────────────────────────────────

def _stats(vals: List[float]) -> dict:
    if not vals:
        return {"n": 0, "pooled": 0.0, "mean": 0.0, "median": 0.0, "wins": 0}
    s = sorted(vals)
    return {
        "n": len(vals),
        "pooled": round(sum(vals), 1),
        "mean": round(sum(vals) / len(vals), 1),
        "median": round(s[len(s) // 2], 1),
        "wins": sum(1 for v in vals if v > 0),
    }


def grade_with_control(tape: List[dict], episodes: List[Tuple[int, int]]) -> dict:
    """Grade episodes on the SIGNAL side and its MIRROR, in one call.

    `episodes` is [(tape_index, sign)] where sign is +1 (buy) / -1 (sell).

    THE CONTROL IS NOT OPTIONAL. It is computed here, in the same function, from
    the same episodes, so no caller can report a signal-side number without it.
    That is deliberate mistake-proofing: the S82 near-miss happened because the
    favourable-excursion number was computed first and the control second.
    """
    sig, ctl, diffs, sig_mfe, ctl_mfe = [], [], [], [], []
    censored = 0
    for i0, sign in episodes:
        a = ride_net(tape, i0, float(sign))
        b = ride_net(tape, i0, float(-sign))
        # A control effect is paired by construction.  If either arm cannot be
        # priced, the episode is censored from BOTH arms rather than leaving
        # unequal denominators whose pooled totals have incompatible units.
        if a is None or b is None:
            censored += 1
            continue
        sig.append(a)
        ctl.append(b)
        diffs.append(a - b)
        sig_mfe.append(mfe_bps(tape, i0, float(sign)))
        ctl_mfe.append(mfe_bps(tape, i0, float(-sign)))

    s, c = _stats(sig), _stats(ctl)
    d = _stats(diffs)
    # Decision scale is bps PER paired episode.  The former pooled difference
    # grew linearly when identical episodes were duplicated, then was compared
    # with one per-trade 30bps margin — a dimensional error.
    sep = d["mean"]
    sig_mfe_med = round(sorted(sig_mfe)[len(sig_mfe) // 2], 1) if sig_mfe else 0.0
    ctl_mfe_med = round(sorted(ctl_mfe)[len(ctl_mfe) // 2], 1) if ctl_mfe else 0.0

    # Chronological halves — a sign that flips across time is not an edge.
    h1, h2 = diffs[:len(diffs) // 2], diffs[len(diffs) // 2:]
    return {
        "signal": s,
        "control": c,
        "paired_effect": d,
        "paired_n": len(diffs),
        "censored_pairs": censored,
        "separation_bps": sep,
        "separation_pooled_bps": d["pooled"],
        "separated": bool(sep >= CONTROL_MIN_SEPARATION_BPS),
        "signal_mfe_median": sig_mfe_med,
        "control_mfe_median": ctl_mfe_med,
        "mfe_is_directional": bool(ctl_mfe_med > 0 and sig_mfe_med >= 2.0 * ctl_mfe_med),
        "half1_pooled": round(sum(h1), 1),
        "half2_pooled": round(sum(h2), 1),
        "half1_mean_effect": round(sum(h1) / len(h1), 1) if h1 else 0.0,
        "half2_mean_effect": round(sum(h2) / len(h2), 1) if h2 else 0.0,
        "halves_agree": bool(h1 and h2 and (sum(h1) > 0) == (sum(h2) > 0)),
    }


# ── the pre-ship verdict ─────────────────────────────────────────────────────

VERDICTS = ("DEAD_ON_ARRIVAL", "NEVER_FIRES", "NO_SEPARATION", "UNDERPOWERED",
            "SHIP_AS_BOUNDED_PROBE")


def preship(name: str, version_dirs: List[Path],
            predicate: Callable[[dict, Optional[dict]], Optional[int]],
            *, min_episodes: int = 10,
            dedupe_s: float = EPISODE_DEDUPE_S) -> dict:
    """Answer the four pre-ship questions for a proposed live change.

    `predicate(hb_row, mtf_row) -> +1 / -1 / None` describes WHEN the change would
    fire and on which side. It is written by the author of the change, on the same
    conditions the code will use.

    THE VERDICT LADDER, checked in this order (the first failure wins, because a
    change that never fires cannot have an edge, and a change that never clears the
    gates cannot fire in practice):

      NEVER_FIRES           the predicate never matched -> untestable, do not ship
      DEAD_ON_ARRIVAL       it fires, but the gate wall blocks EVERY episode
                            -> exactly V8.32; shipping this is a silent no-op
      UNDERPOWERED          fewer than min_episodes survivors -> no verdict
      NO_SEPARATION         the mirror does as well -> it is 12h range, not signal
      SHIP_AS_BOUNDED_PROBE evidence to buy a CAPPED experiment. NOT a promotion.
                            There is deliberately NO "SHIP_AS_EDGE" verdict.
    """
    all_eps: List[Tuple[int, int]] = []
    fired = 0
    blocked_by: collections.Counter = collections.Counter()
    survivors: List[Tuple[int, int]] = []
    tape_used: List[dict] = []

    for vd in version_dirs:
        tape = load_tape(vd)
        if not tape:
            continue
        mtf = load_mtf(vd)
        hrs = hourly_closes(tape)
        last = 0.0
        offset = len(tape_used)
        for i, row in enumerate(tape):
            side = predicate(row, mtf_at(mtf, row["ts"]))
            if side not in (1, -1):
                continue
            fired += 1
            if row["ts"] - last < dedupe_s:
                continue
            last = row["ts"]
            all_eps.append((offset + i, int(side)))
            blk = gate_wall(tape, i, atrp_bps=proxy_atrp_bps(tape, i), hours=hrs)
            for b in blk:
                blocked_by[b] += 1
            # [S134] A PROXY-DERIVED blocker is reported but may not condemn.
            # See PROXY_BLOCKERS: `tp_unreachable_low_atrp(proxy)` fires on 100%
            # of episodes because its input never reaches its own threshold, so
            # counting it as a real block made every entry proposal
            # DEAD_ON_ARRIVAL by construction.
            if not [b for b in blk if b not in PROXY_BLOCKERS]:
                survivors.append((offset + i, int(side)))
        tape_used.extend(tape)

    out = {
        "name": name,
        "heartbeats_matched": fired,
        "episodes": len(all_eps),
        "survived_gate_wall": len(survivors),
        "blocked_by": dict(blocked_by),
        "min_episodes": min_episodes,
    }

    if not all_eps:
        out["verdict"] = "NEVER_FIRES"
        out["why"] = ("the predicate never matched a single heartbeat on this tape — "
                      "there is nothing to grade and nothing to ship")
        return out

    # Grade the FIRED population (what the change proposes) regardless of the wall,
    # so the report can separate "the idea is wrong" from "the gates block it".
    out["grade_all"] = grade_with_control(tape_used, all_eps)

    if not survivors:
        out["verdict"] = "DEAD_ON_ARRIVAL"
        top = blocked_by.most_common(1)
        out["why"] = (
            f"fires {len(all_eps)} times and the gate wall blocks EVERY ONE"
            + (f" (dominant blocker: {top[0][0]} x{top[0][1]})" if top else "")
            + " — shipping this produces a SILENT NO-OP: budget spent, zero trades, "
              "telemetry that looks healthy. Either exempt the blocking gate "
              "explicitly and say so, or do not ship."
        )
        return out

    out["grade_survivors"] = grade_with_control(tape_used, survivors)
    g = out["grade_survivors"]

    if len(survivors) < min_episodes:
        out["verdict"] = "UNDERPOWERED"
        out["why"] = (f"only {len(survivors)} episodes clear the wall "
                      f"(need {min_episodes}) — no verdict is available, however "
                      f"good the numbers look")
        return out
    if not g["separated"]:
        out["verdict"] = "NO_SEPARATION"
        out["why"] = (f"the OPPOSITE-side mirror does about as well "
                      f"(separation {g['separation_bps']:+.1f}bps < "
                      f"{CONTROL_MIN_SEPARATION_BPS}) — this is 12h RANGE, not "
                      f"direction. Shipping it would be manufactured FOMO.")
        return out

    out["verdict"] = "SHIP_AS_BOUNDED_PROBE"
    out["why"] = (
        f"fires {len(all_eps)}x, {len(survivors)} clear the gate wall, signal "
        f"{g['signal']['pooled']:+.1f} vs mirror {g['control']['pooled']:+.1f} "
        f"(separation {g['separation_bps']:+.1f}). This buys a CAPPED experiment "
        f"with a pre-registered grade — it is NOT a promotion and NOT an edge claim."
    )
    if not g["halves_agree"]:
        out["why"] += (" NOTE: the chronological halves DISAGREE "
                       f"({g['half1_pooled']:+.1f} / {g['half2_pooled']:+.1f}) — "
                       "lottery-shaped, size it accordingly.")
    return out


def render(result: dict) -> str:
    """One compact block, safe to paste into a work order or commit message."""
    v = result.get("verdict", "?")
    icon = {"SHIP_AS_BOUNDED_PROBE": "🟢", "DEAD_ON_ARRIVAL": "🔴",
            "NEVER_FIRES": "🔴", "NO_SEPARATION": "🟡", "UNDERPOWERED": "🟡"}.get(v, "⚪")
    L = [f"### {icon} PRE-SHIP REPLAY — `{result.get('name','?')}` → **{v}**", ""]
    L.append(f"- {result.get('why','')}")
    L.append(f"- heartbeats matched **{result.get('heartbeats_matched',0)}** · "
             f"episodes **{result.get('episodes',0)}** · "
             f"cleared the gate wall **{result.get('survived_gate_wall',0)}**")
    if result.get("blocked_by"):
        blk = ", ".join(f"`{k}` x{v2}" for k, v2 in
                        sorted(result["blocked_by"].items(), key=lambda kv: -kv[1]))
        L.append(f"- gate wall: {blk}")
    for key, label in (("grade_survivors", "survivors"), ("grade_all", "all episodes")):
        g = result.get(key)
        if not g:
            continue
        L.append(
            f"- **{label}** — signal pooled {g['signal']['pooled']:+.1f} "
            f"(n={g['signal']['n']}, {g['signal']['wins']} wins, "
            f"median {g['signal']['median']:+.1f}) vs "
            f"**control** {g['control']['pooled']:+.1f} · "
            f"separation **{g['separation_bps']:+.1f}** · "
            f"MFE {g['signal_mfe_median']:.1f} vs {g['control_mfe_median']:.1f} · "
            f"halves {g['half1_pooled']:+.1f}/{g['half2_pooled']:+.1f}")
    L.append("")
    L.append("> Replay only: real fills, spread and latency are not modelled. A pass "
             "buys a bounded probe with a pre-registered grade — never a promotion.")
    return "\n".join(L)


