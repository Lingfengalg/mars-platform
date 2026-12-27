"""Optional P-only NumPy route. No later RGB/depth is available to propose()."""
import argparse
import csv
import os
from pathlib import Path

os.environ.update(CUDA_VISIBLE_DEVICES="-1", OPENBLAS_NUM_THREADS="1")
import numpy as np
from public_trial import ROOT, TABLES, decisions, read, require, score, totals


def propose(rig):
    """Example only: maximize the number of hidden centers projected into the frame."""
    h, w = rig["early_depth_mm"].shape[1:]
    values = []
    for i in range(3, len(rig["eye_mm"])):
        local = (rig["hidden_mm"] - rig["eye_mm"][i]) @ rig["axes"][i].T
        x, y, z = local.T
        fx, fy, cx, cy = rig["intrinsics"][i]
        d = np.maximum(z, 1e-6)
        u, v = x*fx/d + cx, y*fy/d + cy
        values.append(np.count_nonzero((z > 0) & (u >= 0) & (u <= w-1) & (v >= 0) & (v <= h-1)))
    return int(np.argmax(values)) + 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--out", type=Path, help="new output CSV file")
    a = ap.parse_args()
    locked = decisions("P", read(TABLES / "P_features.csv"))
    for (split, scene), choices in locked.items():
        with np.load(a.root/"inputs"/(scene+".npz"), allow_pickle=False) as f:
            rig = {k: f[k] for k in f.files}
        n = 8 if split == "r1" else 5
        require(len(rig["early_depth_mm"]) == 3 and len(rig["eye_mm"]) == n, "invalid rig")
        pick = propose(rig)
        require(isinstance(pick, (int, np.integer)) and 3 <= pick < n, "invalid view index")
        choices["custom3d"] = str(pick)
    rows = score("P", locked, read(TABLES / "P_scores.csv"))
    for key, counts in totals(rows).items():
        print(*key, dict(counts))
    if a.out:
        with a.out.open("x", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
