"""Liveness results from the trials logged by `python -m ai_engine.attend --eval LABEL`.

    python -m ai_engine.liveness_eval
    python -m ai_engine.liveness_eval --csv other_trials.csv

Metrics (ISO/IEC 30107-3):
  APCER  attack trials wrongly ACCEPTED / attack trials, for each attack type (print,
         screen, video). The reported APCER is the WORST attack type, not the average.
  BPCER  genuine trials wrongly REJECTED / genuine trials.
  ACER   (APCER + BPCER) / 2.
Lower is better for all three. With few trials the numbers are rough: aim for at least
20-30 tries per type, by several people, in the real room lighting.
"""

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

from ai_engine.config import LIVENESS_TRIALS_CSV

ATTACK_LABELS = ("print", "screen", "video")


@dataclass(frozen=True)
class Rate:
    errors: int
    total: int

    @property
    def value(self) -> float | None:
        return self.errors / self.total if self.total else None


@dataclass(frozen=True)
class Metrics:
    apcer_by_attack: dict[str, Rate]
    bpcer: Rate

    @property
    def apcer(self) -> float | None:
        values = [r.value for r in self.apcer_by_attack.values() if r.value is not None]
        return max(values) if values else None

    @property
    def acer(self) -> float | None:
        if self.apcer is None or self.bpcer.value is None:
            return None
        return (self.apcer + self.bpcer.value) / 2


def compute_metrics(rows: list[dict]) -> Metrics:
    """rows: dicts with 'label' (genuine/print/screen/video) and 'result' (passed/failed)."""
    attacks = {}
    for label in ATTACK_LABELS:
        trials = [r for r in rows if r["label"] == label]
        attacks[label] = Rate(sum(r["result"] == "passed" for r in trials), len(trials))
    genuine = [r for r in rows if r["label"] == "genuine"]
    bpcer = Rate(sum(r["result"] != "passed" for r in genuine), len(genuine))
    return Metrics(attacks, bpcer)


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def main() -> int:
    parser = argparse.ArgumentParser(description="APCER / BPCER / ACER from logged trials.")
    parser.add_argument("--csv", type=Path, default=LIVENESS_TRIALS_CSV)
    args = parser.parse_args()
    if not args.csv.is_file():
        print(f"No trials yet: {args.csv}. Run: python -m ai_engine.attend --eval genuine")
        return 1
    with args.csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    m = compute_metrics(rows)
    print(f"Trials: {len(rows)}  ({args.csv})")
    for label, rate in m.apcer_by_attack.items():
        print(f"  APCER {label:<7} {rate.errors:>3} accepted / {rate.total:<3} -> {_pct(rate.value)}")
    print(f"  BPCER genuine {m.bpcer.errors:>3} rejected / {m.bpcer.total:<3} -> {_pct(m.bpcer.value)}")
    print(f"APCER (worst attack) = {_pct(m.apcer)}   BPCER = {_pct(m.bpcer.value)}   ACER = {_pct(m.acer)}")
    reasons: dict[str, int] = {}
    for r in rows:
        if r["label"] == "genuine" and r["result"] != "passed":
            reasons[r["reason"] or "?"] = reasons.get(r["reason"] or "?", 0) + 1
    if reasons:
        print("Why genuine tries failed:", ", ".join(f"{k}={v}" for k, v in sorted(reasons.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
