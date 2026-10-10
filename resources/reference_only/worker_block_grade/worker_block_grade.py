"""[S171 / board row 34] Grade the worker layer on what it REFUSED — report-only.

WHY. About 89% of the bot's decisions are ORCH_NO_INTENT: no worker proposed
anything. Audit+ grades the gate layer (OX09, EV floor) on what it refused,
but called worker declines "ungradeable" because a declined candidate has no
recorded outcome. That left the biggest filter in the bot — the rules inside
MOMO / TPB / DIP / VBRK plus the activity-shock guard — with no measurement
of whether it refuses losing trades (a useful brake) or the moves the miner
later calls missed (noise that costs money).

HOW. Every ORCH_NO_INTENT beat that carried a direction (dir=+1/-1) is a
real, timestamped moment where every worker declined that side. Each is
priced at that beat through the SAME live ride contract (and the ride-past-TP2
challenger), with its opposite-side mirror and the unconditional same-side
baseline from the family scoreboard (one moment per fixed 15-minute bucket).
Two lenses:
- RULE: every beat on which the rule appears (the tape the rule was refusing);
- SOLE: beats on which the rule was its worker's ONLY objection — the
  ablation unit: removing that one rule is what would have let the worker
  propose. Downstream gates (OX09, EV floor) are ignored, so a positive SOLE
  result is an UPPER BOUND that still needs a full pre-ship replay, while a
  negative one refutes loosening the rule outright.

THE BAR (registered at REGISTERED_UTC, before the first grade was read):
  REFUSALS_COST_MONEY  n >= 30 independent episodes (one per side per 15 min)
                       AND mean net > 0 AND both chronological halves > 0
                       AND beats its mirror AND beats the same-side baseline
  REFUSALS_EARN        n >= 30 AND mean net <= 0 in both halves AND not
                       better than the same-side baseline
  otherwise INCONCLUSIVE (n >= 30) or ACCRUING.
Graded on retrospective tape, every verdict is EXPLORATORY (Audit+ step 3B):
it can refute a loosening, and it can nominate one for a pre-ship replay and
a bounded probe; it never promotes a live change by itself.
"""
from __future__ import annotations

import bisect
import collections
import re
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

REGISTERED_UTC = "2026-09-26T17:45:00+00:00"
MIN_N = 30
EPISODE_DEDUPE_S = 900.0
TAPE_MATCH_S = 120.0
_DIR_RX = re.compile(r"\bdir=(-?\d)")
_WHY_RX = re.compile(r"\bwhy=(\S+)")
_WORKER_RULE_RX = re.compile(r"^([A-Z][A-Z0-9]{1,7}):([a-z][a-z0-9_]*)$")


def parse_reasons(detail: str) -> Dict[str, List[str]]:
    """Return {worker_or_guard: [rule, ...]} from an ORCH_NO_INTENT detail."""
    match = _WHY_RX.search(detail or "")
    out: Dict[str, List[str]] = collections.defaultdict(list)
    if not match:
        return {}
    for token in match.group(1).split(";"):
        token = token.strip()
        if not token or token == "neutral_no_side":
            continue
        worker_rule = _WORKER_RULE_RX.match(token)
        if worker_rule:
            out[worker_rule.group(1)].append(worker_rule.group(2))
            continue
        # guard tokens: "activity_shock_filtered=activity_shock_guard:tag=DIP:..."
        key = token.split("=", 1)[0]
        tag = re.search(r"\btag=([A-Z][A-Z0-9]{1,7})", token)
        out[f"GUARD[{tag.group(1)}]" if tag else "GUARD"].append(key)
    return dict(out)


def extract_refusals(version_dirs: List[Path], *,
                     evidence_view: Any = None) -> dict:
    """Price every directional worker refusal with its mirror and tail."""
    from sidecar.trade_quality import audit_discipline as ad
    from sidecar.trade_quality import preship_replay as pr

    rows: List[dict] = []
    censored = neutral = 0
    for vd in version_dirs:
        tape = ad._preship_tape(vd, evidence_view)
        tape.sort(key=lambda r: r["ts"])
        if not tape:
            continue
        stamps = [r["ts"] for r in tape]
        for record in ad._read_log_rows(vd, evidence_view):
            if record.get("code") != "ORCH_NO_INTENT":
                continue
            detail = str(record.get("detail") or "")
            dmatch = _DIR_RX.search(detail)
            direction = int(dmatch.group(1)) if dmatch else 0
            if direction == 0:
                neutral += 1
                continue
            reasons = parse_reasons(detail)
            if not reasons:
                continue
            ts = pr._epoch(record.get("ts", ""))
            if ts is None:
                continue
            index = bisect.bisect_left(stamps, ts)
            if index >= len(tape) or abs(stamps[index] - ts) > TAPE_MATCH_S:
                continue
            sign = 1.0 if direction > 0 else -1.0
            signal = pr.ride_net(tape, index, sign)
            mirror = pr.ride_net(tape, index, -sign)
            if signal is None or mirror is None:
                censored += 1
                continue
            row = {"version": Path(vd).name, "ts": float(ts),
                   "side": "buy" if sign > 0 else "sell",
                   "reasons": reasons,
                   "signal_net": round(float(signal), 4),
                   "mirror_net": round(float(mirror), 4)}
            tail = pr.ride_tail_net(tape, index, sign)
            if tail is not None:
                row["signal_tail_net"] = round(float(tail), 4)
            rows.append(row)
    rows.sort(key=lambda r: r["ts"])
    return {"rows": rows, "censored": censored, "neutral": neutral}


def _dedupe(rows: List[dict]) -> List[dict]:
    """One independent episode per side per 15 minutes (first beat wins)."""
    last: Dict[str, float] = {}
    kept: List[dict] = []
    for row in rows:
        if row["ts"] - last.get(row["side"], -1e18) < EPISODE_DEDUPE_S:
            continue
        last[row["side"]] = row["ts"]
        kept.append(row)
    return kept


def _baseline_mean(baseline: List[dict], side: str, start: float,
                   end: float, key: str = "contract_net") -> Optional[float]:
    values = [b[key] for b in baseline
              if b.get("side") == side and start <= b["ts"] <= end
              and isinstance(b.get(key), (int, float))]
    return round(statistics.fmean(values), 2) if values else None


def _cohort(rows: List[dict], baseline: List[dict]) -> dict:
    episodes = _dedupe(rows)
    if not episodes:
        return {"n": 0, "verdict": "ACCRUING"}
    by_side: Dict[str, List[dict]] = collections.defaultdict(list)
    for row in episodes:
        by_side[row["side"]].append(row)
    sig = [r["signal_net"] for r in episodes]
    mir = [r["mirror_net"] for r in episodes]
    half = len(episodes) // 2
    halves = [round(statistics.fmean(sig[:half]), 2) if half else None,
              round(statistics.fmean(sig[half:]), 2)]
    # the baseline is weighted by this cohort's own side mix and time span
    base_parts: List[float] = []
    for side, members in by_side.items():
        mean = _baseline_mean(baseline, side, members[0]["ts"],
                              members[-1]["ts"] + EPISODE_DEDUPE_S)
        if mean is not None:
            base_parts.extend([mean] * len(members))
    tails = [r["signal_tail_net"] for r in episodes if "signal_tail_net" in r]
    cohort = {
        "n": len(episodes), "rows": len(rows),
        "sides": {s: len(m) for s, m in sorted(by_side.items())},
        "signal": round(statistics.fmean(sig), 2),
        "mirror": round(statistics.fmean(mir), 2),
        "baseline": (round(statistics.fmean(base_parts), 2)
                     if len(base_parts) == len(episodes) else None),
        "halves": halves,
        "wins": sum(1 for v in sig if v > 0),
        "tail": round(statistics.fmean(tails), 2) if tails else None,
        "tail_n": len(tails),
        "days": len({datetime.fromtimestamp(r["ts"], timezone.utc).date()
                     for r in episodes}),
    }
    cohort["verdict"] = verdict(cohort)
    return cohort


def verdict(cohort: Mapping[str, Any]) -> str:
    n = int(cohort.get("n") or 0)
    if n < MIN_N:
        return "ACCRUING"
    halves = [h for h in (cohort.get("halves") or []) if h is not None]
    baseline = cohort.get("baseline")
    signal = float(cohort.get("signal") or 0.0)
    if (signal > 0 and len(halves) == 2 and all(h > 0 for h in halves)
            and signal > float(cohort.get("mirror") or 0.0)
            and baseline is not None and signal > baseline):
        return "REFUSALS_COST_MONEY"
    if (len(halves) == 2 and all(h <= 0 for h in halves) and signal <= 0
            and (baseline is None or signal <= baseline)):
        return "REFUSALS_EARN"
    return "INCONCLUSIVE"


def grade(rows: List[dict], baseline: List[dict]) -> dict:
    by_rule: Dict[str, List[dict]] = collections.defaultdict(list)
    by_sole: Dict[str, List[dict]] = collections.defaultdict(list)
    for row in rows:
        for owner, rules in row["reasons"].items():
            for rule in set(rules):
                by_rule[f"{owner}:{rule}"].append(row)
            if len(set(rules)) == 1:
                by_sole[f"{owner}:{rules[0]}"].append(row)
    rules = {key: _cohort(members, baseline)
             for key, members in sorted(by_rule.items())}
    sole = {key: _cohort(members, baseline)
            for key, members in sorted(by_sole.items())}
    whole = _cohort(rows, baseline)
    costly = sorted(k for k, c in sole.items()
                    if c["verdict"] == "REFUSALS_COST_MONEY")
    earning = sorted(k for k, c in sole.items()
                     if c["verdict"] == "REFUSALS_EARN")
    return {"whole_layer": whole, "rules": rules, "sole": sole,
            "costly_sole_rules": costly, "earning_sole_rules": earning,
            "hypotheses": len(sole)}


def worker_block_grade(version_dirs: List[Path], *,
                       evidence_view: Any = None,
                       baseline: Optional[List[dict]] = None) -> dict:
    out: dict = {"registered_utc": REGISTERED_UTC, "min_n": MIN_N,
                 "verdict": "", "why": ""}
    try:
        from sidecar.trade_quality import family_scoreboard as fs
        refused = extract_refusals(version_dirs, evidence_view=evidence_view)
        if baseline is None:
            baseline = fs.extract_baseline(
                version_dirs, evidence_view=evidence_view)["rows"]
        graded = grade(refused["rows"], baseline)
        out.update(graded)
        out.update({"refusal_rows": len(refused["rows"]),
                    "neutral_beats": refused["neutral"],
                    "censored": refused["censored"]})
        whole = graded["whole_layer"]
        if graded["costly_sole_rules"]:
            out["verdict"] = "SOME_WORKER_RULES_COST_MONEY"
            out["why"] = ("sole-objection refusals met the registered bar for "
                          + ", ".join(graded["costly_sole_rules"])
                          + f" (one of {graded['hypotheses']} rules; upper bound "
                          "that ignores downstream gates): nominate for a full "
                          "pre-ship replay, never a direct loosen")
        elif whole.get("verdict") == "REFUSALS_EARN":
            out["verdict"] = "WORKER_LAYER_EARNING"
            out["why"] = (f"{whole['n']} independent refused episodes averaged "
                          f"{whole['signal']:+.1f} bps (halves {whole['halves']}, "
                          f"mirror {whole['mirror']:+.1f}, baseline "
                          f"{whole['baseline']}); no sole-objection rule meets "
                          "the cost bar, so loosening a worker rule would buy "
                          "more losing entries")
        else:
            out["verdict"] = "WORKER_LAYER_INCONCLUSIVE"
            out["why"] = (f"{whole.get('n', 0)} independent refused episodes, "
                          f"{whole.get('signal')} bps; no rule meets either bar")
    except Exception as exc:  # noqa: BLE001 — report-only
        out["verdict"] = "ERROR"
        out["why"] = f"{type(exc).__name__}: {exc}"
    return out


def render(report: Mapping[str, Any], *, top: int = 14) -> str:
    lines = ["### 🧱 WORKER-LAYER BLOCK GRADE (board row 34) — what each worker rule refused",
             f"**{report.get('verdict')}** — {report.get('why')}", "",
             f"_{report.get('refusal_rows', 0)} directional refusal beats "
             f"({report.get('neutral_beats', 0)} directionless beats excluded, "
             f"{report.get('censored', 0)} right-censored) priced through the live "
             f"ride contract with mirror and same-side baseline. Bar registered "
             f"{report.get('registered_utc')}: n≥{report.get('min_n')} episodes ∧ "
             "net>0 ∧ both halves>0 ∧ beats mirror ∧ beats baseline. SOLE = the "
             "rule was its worker's only objection (the ablation unit); it ignores "
             "downstream gates, so a pass is an upper bound. Exploratory; never "
             "promotes._", "",
             "| rule | lens | n | net | halves | mirror | baseline | tail | verdict |",
             "|---|---|---:|---:|---|---:|---:|---:|---|"]
    whole = report.get("whole_layer") or {}
    if whole.get("n"):
        lines.append(
            f"| **whole worker layer** | all | {whole['n']} | {whole['signal']} | "
            f"{whole['halves']} | {whole['mirror']} | {whole.get('baseline')} | "
            f"{whole.get('tail')} | {whole['verdict']} |")
    for lens in ("sole", "rules"):
        cohorts = sorted((report.get(lens) or {}).items(),
                         key=lambda kv: -int(kv[1].get("n") or 0))[:top]
        for key, c in cohorts:
            if not c.get("n"):
                continue
            lines.append(
                f"| `{key}` | {lens} | {c['n']} | {c['signal']} | {c['halves']} | "
                f"{c['mirror']} | {c.get('baseline')} | {c.get('tail')} | "
                f"{c['verdict']} |")
    return "\n".join(lines) + "\n"
