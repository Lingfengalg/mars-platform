"""Run all public experiments offline with Python 3.11+. No other packages required."""
import argparse
import csv
import math
from collections import Counter, defaultdict
from pathlib import Path

import strategy

ROOT = Path(__file__).resolve().parent
TABLES = ROOT / "tables"
OPTIONS = {"A": ("all", "veto", "confidence95"), "B": ("S0", "S2", "S3", "S0_grid"),
           "D": ("window", "near", "confidence"), "E": ("frozen", "S2", "S3", "T3")}
EXPECTED = {"A": {"dev": 10}, "B": {"dev": 10}, "D": {"dev": 10},
            "P": {"r1": 15, "dev": 10}, "E": {"r1": 19, "dev": 10, "icbin": 3, "lmo": 1}}
FEATURES = {
    "A": "valid_px depth50_mm spread_mm conf50 veto_px region_px",
    "B": "valid_px depth50_mm spread_mm conf50 S0_count S2_count S3_count grid_count",
    "D": "valid_px depth50_mm spread_mm conf50 budget_px",
    "P": "targets in_frame potential footprint unbounded closest_mm last_mm",
    "E": "raw_count segment_count visible tracks mixed refused",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(file):
    with file.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def options(role, split):
    if role == "P":
        return tuple(str(i) for i in range(3, 8 if split == "r1" else 5))
    return OPTIONS[role]


def decisions(role, rows):
    """Make all choices before opening the corresponding score file."""
    inputs = defaultdict(dict)
    expected = set(FEATURES[role].split())
    for row in rows:
        key = row["split"], row["scene"]
        option = row.get("option")
        data = {k: float(v) for k, v in row.items() if k not in ("scene", "split", "option")}
        require(set(data) == expected and all(map(math.isfinite, data.values())), "unexpected feature")
        require(option not in inputs[key], "duplicate feature")
        inputs[key][option] = data
    require(Counter(group for group, _ in inputs) == EXPECTED[role], "incomplete scene set")
    locked = {}
    for key, by_option in inputs.items():
        opts = options(role, key[0])
        require(set(by_option) == (set(opts) if role == "P" else {None}), "missing options")
        x = tuple(by_option[o] for o in opts) if role == "P" else (by_option[None],)
        if role == "P":
            pref = {"next": opts[0], "geometry": max(opts, key=lambda o: by_option[o]["potential"])}
        else:
            pref = {opt: opt for opt in opts}
        own = strategy.pick(role, x, opts)
        require(own in opts, "strategy must return an offered option string")
        locked[key] = {**pref, "custom": own}
    return locked


def score(role, locked, rows):
    archive = {}
    for row in rows:
        key = row["split"], row["scene"], row["option"]
        require(key not in archive, "duplicate metric")
        values = {k: int(v) for k, v in row.items() if k not in ("split", "scene", "option")}
        require(min(values.values()) >= 0, "negative metric")
        archive[key] = values
    require(set(archive) == {(g, s, o) for g, s in locked for o in options(role, g)}, "score set")
    result = []
    for (split, scene), choices in locked.items():
        for method, choice in choices.items():
            row = dict(split=split, scene=scene, method=method, option=choice,
                       **archive[split, scene, choice])
            if role == "P":
                delta = row["agreement_hits"] - archive[split, scene, "3"]["agreement_hits"]
                row.update(win=int(delta > 0), tie=int(delta == 0), loss=int(delta < 0))
            if role == "A":
                row["below95"] = int(100*row["retained"] < 95*row["comparable"])
            if role == "E":
                row["extra_pass"] = int(choice != "frozen")
            result.append(row)
    return result


def totals(rows):
    sums = defaultdict(Counter)
    for r in rows:
        item = {k: v for k, v in r.items() if k not in ("split", "scene", "method", "option")}
        sums[r["split"], r["method"]].update(item)
    return dict(sums)


def run(role, folder=TABLES):
    locked = decisions(role, read(folder / f"{role}_features.csv"))
    return score(role, locked, read(folder / f"{role}_scores.csv"))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--role", choices=list(EXPECTED))
    ap.add_argument("--out", type=Path, help="new folder for per-scene results")
    a = ap.parse_args()
    role_file = ROOT / "ROLE.txt"
    role = a.role or (role_file.read_text(encoding="utf-8").strip() if role_file.exists() else None)
    if a.out:
        a.out.mkdir(exist_ok=False, parents=True)
    for task in [role] if role else EXPECTED:
        rows = run(task)
        for (split, method), counts in totals(rows).items():
            print(task, split, method, " ".join(f"{k}={v}" for k, v in counts.items()))
        if a.out:
            with (a.out / f"{task}.csv").open("x", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
                w.writeheader()
                w.writerows(rows)


if __name__ == "__main__":
    main()
