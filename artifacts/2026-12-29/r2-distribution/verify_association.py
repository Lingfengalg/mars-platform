"""Run the integrated #15 switch against an authorized R1-P replay, without a GPU."""
import argparse
import csv
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

os.environ.update(CUDA_VISIBLE_DEVICES="-1", OPENCV_OPENCL_RUNTIME="disabled",
                  OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT = ROOT / "artifacts/2026-12-24/r1-b"
sys.path[:0] = [str(ROOT/"mars-platform"), str(ROOT/"artifacts/2026-12-20/real-occlusion"),
                str(EXPERIMENT/"scripts")]
from cand_no_level19 import eval_maps
from geometry import from_da3, predictions
from mars_vision.identity import associate
from mars_vision.phone_geometry import segment


def check(value, name):
    if not value:
        raise ValueError(name)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("package", type=Path, help="unmodified R1-P directory")
    pkg = ap.parse_args().package
    hashes = json.loads((pkg/"package.json").read_text(encoding="utf-8"))

    def load(folder, scene):
        name = f"{folder}/{scene}.npz"
        with (pkg/name).open("rb") as f:
            check(hashlib.file_digest(f, "sha256").hexdigest() == hashes[name], name)
        with np.load(pkg/name, allow_pickle=False) as raw:
            return {k: raw[k] for k in raw.files}

    with (EXPERIMENT/"cand_no_level19_summary.csv").open(encoding="utf-8-sig", newline="") as f:
        cases = list(csv.DictReader(f))
    check(len({r["scene"] for r in cases}) == len(cases) == 19, "incomplete manifest")
    totals = Counter()
    for row in cases:
        scene = row["scene"]
        batch = load("pred", scene)
        try:
            cap, _ = from_da3(batch, load("reference", scene)["first_mm"], scene)
        except ValueError as exc:
            check(str(exc) == "no stable reference plane" and row["rejected_reason"], scene)
            totals["rejected"] += 1
            baseline = candidate = np.zeros_like(batch["depth"], dtype=np.int32)
        else:
            check(not row["rejected_reason"], scene)
            cap, _ = segment(cap, predictions(batch))
            original = associate(cap)
            trial = associate(cap, allow_cross_level=True)
            frozen = load("stages", scene)
            baseline, candidate = np.array(original.maps), np.array(trial.maps)
            check(np.array_equal(baseline, frozen["associate"]), scene + ": default ID drift")
            check(np.array_equal(original.core_maps, frozen["core"]), scene + ": core ID drift")
            for track in trial.tracks:
                mixed = len({node.level for node in track.nodes}) > 1
                check(mixed == ("mixed_level_unverified" in track.flags), scene + ": unguarded level")
                totals["mixed_flagged"] += int(mixed)
        # No annotation is available to either prediction path.
        labels = load("scoring_only", scene)
        for prefix, maps in [("base", baseline), ("cand", candidate)]:
            values = eval_maps(maps, labels)
            for key, value in zip(("hits", "heavy_hit", "heavy_total", "candidates"), values, strict=True):
                col = prefix + "_" + key
                check(value == int(row[col]), scene + ": " + col)
                totals[col] += value
        print(scene, "OK", flush=True)
    check(totals["rejected"] == 4, "changed refusal count")
    print(json.dumps(totals, sort_keys=True))


if __name__ == "__main__":
    main()
