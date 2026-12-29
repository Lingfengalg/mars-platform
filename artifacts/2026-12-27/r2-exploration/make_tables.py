"""Rebuild the aggregate-only R2 starter tables in an empty folder. Maintainers only."""
import argparse
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent
PILOT = HERE.parent / "r1-evidence-pilot" / "tables"


def read(p):
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def save(root, role, features, scores):
    for label, rows in (("features", features), ("scores", scores)):
        with (root / f"{role}_{label}.csv").open("x", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


def portfolio():
    entries, inputs = [], []
    for file, options in (("scale_results", {"frozen", "S2", "S3"}),
                          ("prompt_results", {"T3"}),
                          ("extra_results", {"frozen", "S2", "S3", "T3"})):
        for row in read(PILOT/(file+".csv")):
            if row["scene"] == "ALL" or row["variant"] not in options:
                continue
            key = {"split": row["split"], "scene": row["scene"]}
            if row["variant"] == "frozen":
                inputs.append(dict(**key, **{k: row[k] for k in (
                    "raw_count", "segment_count", "visible", "tracks", "mixed", "refused")}))
            names = ("eligible", "matched", "heavy", "heavy_hit", "visible", "gained",
                     "lost", "heavy_gained", "heavy_lost", "merge_flags", "refused")
            entries.append(dict(**key, option=row["variant"], **{k: row[k] for k in names}))
    return inputs, entries


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--checks", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    for role in "ABD":
        features = [dict(split="dev", **r) for r in read(args.checks/role/"features.csv")]
        scores = [dict(split="dev", **r) for r in read(args.checks/role/"scores.csv")
                  if r["option"] != "custom"]
        save(args.out, role, features, scores)
    features, scores = [], []
    for row in read(args.checks/"views.csv"):
        key = dict(split=row.pop("split"), scene=row.pop("scene"), option=row.pop("view0"))
        scores.append(dict(**key, agreement_hits=row.pop("agreement_hits"),
                           predicted_region_hits=row.pop("predicted_region_hits")))
        features.append(dict(**key, **row))
    save(args.out, "P", features, scores)
    save(args.out, "E", *portfolio())


if __name__ == "__main__":
    main()
