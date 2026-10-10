#!/usr/bin/env python3
"""[S183] Audit+ loop census — the loop measuring its own steps (self-improvement leg).

Reads archived Audit+ runs (``PRL/REPORTS/audit_runs/audit_plus_<ts>_<id>.json``,
copied one-way from the iMac) and answers, per contract step and doctrine section:
does it pass, does its evidence ever change, and is it enforced? Flags (thresholds
fixed here, before any run is read):

* STRUCTURAL_RED — an automated step that never passes over >= MIN_RUNS non-empty
  runs: a plumbing defect to fix (step 6 was one until S129; the 10 judgment legs
  were read as this until S183 split EVIDENCE and REVIEW runs).
* FROZEN — passes in >= 90% of >= FROZEN_RUNS runs with <= 2 distinct evidence
  texts: it re-renders the same content; collapse it to "unchanged" or re-scope.
* FLAKY — passes in 20-80% of runs: an unstable leg worth a root cause.
* RECOVERED — was flaky overall but passed >= 95% of the last RECENT_RUNS runs.
* AWAITING_REVIEW — a judgment leg in evidence runs (informational).
* WASTED_RUNS — runs in which no contract step ran at all.

It also checks LOOP_LESSONS.json: every lesson from an escaped defect must be
enforced by an automated check whose output path appears in the latest run.
The census proposes; the senior manager decides; the next census re-measures.
Nothing here edits an agent, a step or a knob.

Run: python3 scripts/audit_loop_census.py --runs-dir DIR [--lessons LOOP_LESSONS.json] [--out-dir DIR]
"""
from __future__ import annotations

import argparse
import collections
import glob
import hashlib
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

MIN_RUNS = 10
FROZEN_RUNS = 20
RECENT_RUNS = 20
JUDGMENT_KEYS = {"synthesis", "causal_challenge", "study_contract", "verified", "queue",
                 "fwer", "inference_integrity", "teach", "skills_update", "reproduction"}


def _dig(obj: object, dotted: str) -> object:
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def load_runs(runs_dir: Path) -> List[dict]:
    files = sorted(p for p in glob.glob(str(Path(runs_dir) / "audit_plus_*.json"))
                   if not p.endswith((".run.json", ".manifest.json")))
    runs = []
    for f in files:
        try:
            runs.append(json.loads(Path(f).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return runs


def census(runs: List[dict], lessons: Optional[List[dict]] = None) -> dict:
    steps: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    ev: Dict[str, set] = collections.defaultdict(set)
    keys: Dict[str, str] = {}
    order: List[str] = []
    doctrine: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    recent: Dict[str, List[int]] = collections.defaultdict(list)
    verdicts: collections.Counter = collections.Counter()
    wasted = 0
    for run in runs:
        ad = run.get("audit_discipline") or {}
        c = ad.get("audit_plus_contract") or {}
        st = c.get("steps") or []
        verdicts[str(c.get("verdict"))] += 1
        if not any(s.get("ran") or s.get("passed") for s in st):
            wasted += 1
            continue
        for s in st:
            name = str(s.get("step") or s.get("key"))
            if name not in order:
                order.append(name)
            keys[name] = str(s.get("key") or "")
            state = ("PASS" if s.get("passed") else "AWAITING_REVIEW" if s.get("awaiting_review")
                     else "RAN_BLOCKED" if s.get("ran") else "SKIPPED")
            steps[name][state] += 1
            recent[name].append(1 if state == "PASS" else 0)
            ev[name].add(hashlib.sha1(str(s.get("evidence")).encode()).hexdigest()[:10])
        for r in (ad.get("audit_core_doctrine") or {}).get("rows") or []:
            doctrine[str(r.get("section"))]["MET" if r.get("met") else "NOT_MET"] += 1
    rows = []
    for name in order:
        cnt = steps[name]
        n = sum(cnt.values())
        rate = cnt["PASS"] / n if n else 0.0
        hist = recent[name][-RECENT_RUNS:]
        recent_rate = (sum(hist) / len(hist)) if hist else 0.0
        distinct = len(ev[name])
        judgment = keys[name] in JUDGMENT_KEYS
        if n >= MIN_RUNS and rate == 0.0 and not judgment:
            flag = "STRUCTURAL_RED"
        elif n >= MIN_RUNS and rate == 0.0 and judgment:
            flag = "AWAITING_REVIEW"
        elif n >= FROZEN_RUNS and rate >= 0.9 and distinct <= 2:
            flag = "FROZEN"
        elif n >= MIN_RUNS and 0.2 <= rate <= 0.8 and len(hist) >= MIN_RUNS and recent_rate >= 0.95:
            flag = "RECOVERED"
        elif n >= MIN_RUNS and 0.2 <= rate <= 0.8:
            flag = "FLAKY"
        else:
            flag = "HEALTHY"
        rows.append({"step": name, "key": keys[name], "runs": n, "pass_rate": round(rate, 2),
                     "recent_pass_rate": round(recent_rate, 2),
                     "distinct_evidence": distinct, "counts": dict(cnt), "flag": flag})
    never_met = sorted((k for k, v in doctrine.items() if v["MET"] == 0),
                       key=lambda x: int(x) if x.isdigit() else 99)
    latest = runs[-1] if runs else {}
    lesson_rows = []
    for L in lessons or []:
        path = str(L.get("check_path") or "")
        present = _dig(latest, path) is not None if path else False
        lesson_rows.append({"id": L.get("id"), "founding_case": L.get("founding_case"),
                            "check_path": path, "enforced": bool(present)})
    flags = collections.Counter(r["flag"] for r in rows)
    return {"runs": len(runs), "wasted_runs": wasted, "verdicts": dict(verdicts), "steps": rows,
            "flags": dict(flags), "doctrine_never_met": never_met, "lessons": lesson_rows,
            "lessons_unenforced": [r["id"] for r in lesson_rows if not r["enforced"]]}


def render(out: dict) -> str:
    L = ["# Audit+ loop census (S183 self-improvement leg)", "",
         f"Runs read: {out['runs']} · wasted (no step ran): {out['wasted_runs']} · verdicts: {out['verdicts']}",
         f"Flags: {out['flags']}", ""]
    L.append("| step | runs | pass rate | last 20 | distinct evidence | flag |")
    L.append("|---|---:|---:|---:|---:|---|")
    for r in out["steps"]:
        L.append(f"| {r['step'][:48]} | {r['runs']} | {r['pass_rate']:.2f} | {r['recent_pass_rate']:.2f} | "
                 f"{r['distinct_evidence']} | {r['flag']} |")
    L.append("")
    L.append("Doctrine sections never met: " + (", ".join("§" + s for s in out["doctrine_never_met"]) or "none"))
    if out["lessons"]:
        L.append("")
        L.append("Lessons (escaped defect -> automated check):")
        for r in out["lessons"]:
            L.append(f"- {'✅' if r['enforced'] else '❌ NOT ENFORCED'} `{r['id']}` — {r['founding_case']} (`{r['check_path']}`)")
    L.append("")
    L.append("_The census proposes; the senior manager decides; the next census re-measures. "
             "STRUCTURAL_RED = fix the plumbing; FROZEN = collapse or re-scope; FLAKY = find the root cause._")
    return "\n".join(L) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs-dir", required=True)
    ap.add_argument("--lessons", default="LOOP_LESSONS.json")
    ap.add_argument("--out-dir", default="")
    a = ap.parse_args(argv)
    lessons = []
    if Path(a.lessons).is_file():
        lessons = (json.loads(Path(a.lessons).read_text(encoding="utf-8")) or {}).get("lessons") or []
    out = census(load_runs(Path(a.runs_dir)), lessons)
    md = render(out)
    if a.out_dir:
        d = Path(a.out_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / "audit_loop_census.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
        (d / "audit_loop_census.md").write_text(md, encoding="utf-8")
    sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
