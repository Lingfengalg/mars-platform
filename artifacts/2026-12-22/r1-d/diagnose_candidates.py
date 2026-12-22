# -*- coding: utf-8 -*-
"""R1-D #10 first-round candidate diagnostics (aggregate output only).

Usage:
  python r1d_diagnose.py --package <path-to-R1-D-package> --out <new-directory>

This imports the package's frozen code and data. It does not modify the package
and does not export RGB images, masks, point maps, or raw source data.
"""
import argparse
import csv
import math
import os
import sys
from pathlib import Path

import numpy as np

DEFAULT_KEYS = [
    "hope_000043", "hope_000044", "hope_000045", "ycbv_000052",
    "hope_000042", "ycbv_000051",
]


def capture_inputs(pkg, key, run, geometry):
    batch = run.npz("pred", key)
    first = run.npz("reference", key)["first_mm"]
    inputs = []
    original = geometry.table

    def tap(eyes, axes, points):
        inputs.append((eyes, axes, points))
        return original(eyes, axes, points)

    geometry.table = tap
    try:
        geometry.from_da3(batch, first, key)
    except ValueError:
        pass
    finally:
        geometry.table = original
    return inputs[0]


def gates(n, offset, eyes, axes):
    size = np.linalg.norm(n, axis=1)
    n = n / np.maximum(size[:, None], 1e-8)
    offset = offset / np.maximum(size, 1e-8)
    sign = np.where(n @ eyes.mean(0) - offset >= 0, 1, -1)
    n = n * sign[:, None]
    offset = offset * sign
    minheight = (n @ eyes.T - offset[:, None]).min(1)
    align = n @ (-axes[:, 1].mean(0))
    legal = (size > 1500) & (minheight > 45) & (align > -0.1)
    return n, offset, legal, minheight, align


def score_candidates(pts, n, offset, legal):
    rows = []
    for i in np.flatnonzero(legal):
        z = pts @ n[i] - offset[i]
        near = int((np.abs(z) < 9).sum())
        below = int((z < -35).sum())
        rows.append((near - .22 * below, i, near, below))
    rows.sort(reverse=True)
    return rows


def baseline(pts_full, eyes, axes):
    rng = np.random.default_rng(2416)
    pts = pts_full[rng.choice(len(pts_full), min(len(pts_full), 12000), replace=False)]
    a, b, c = pts[rng.integers(0, len(pts), (3, 512))]
    n = np.cross(a - b, a - c)
    off = (n * a).sum(1)
    n, off, legal, mh, al = gates(n, off, eyes, axes)
    rows = score_candidates(pts, n, off, legal)
    return pts, n, off, legal, rows, mh, al


def local_proposals(pts, eyes, axes, n=512, seed=2416, k=150):
    rng = np.random.default_rng(seed)
    idxs = rng.integers(0, len(pts), n)
    triples = []
    for idx in idxs:
        d = np.einsum("ij,ij->i", pts - pts[idx], pts - pts[idx])
        nn = np.argpartition(d, min(k, len(pts) - 1))[: min(k, len(pts))]
        pick = rng.choice(nn, 3, replace=False)
        triples.append(pts[pick])
    triples = np.asarray(triples)
    a, b, c = triples[:, 0], triples[:, 1], triples[:, 2]
    nvec = np.cross(a - b, a - c)
    off = (nvec * a).sum(1)
    nvec, off, legal, mh, al = gates(nvec, off, eyes, axes)
    rows = score_candidates(pts, nvec, off, legal)
    return nvec, off, legal, rows, mh, al


def top_info(rows, n, off, mh, al, pts):
    if not rows:
        return None
    score, i, near, below = rows[0]
    return {
        "score": score, "candidate": i, "inliers9": near, "below35": below,
        "inlier_fraction": near / len(pts), "below_fraction": below / len(pts),
        "axis_dot": float(al[i]), "eye_height_mm": float(mh[i]),
        "nx": float(n[i][0]), "ny": float(n[i][1]), "nz": float(n[i][2]),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", required=True, help="extracted R1-D package directory")
    ap.add_argument("--out", required=True, help="new output directory (must not exist)")
    ap.add_argument("--keys", nargs="*", default=DEFAULT_KEYS)
    args = ap.parse_args()

    pkg = Path(args.package).resolve()
    out = Path(args.out).resolve()
    if out.exists():
        raise SystemExit(f"output already exists: {out}")
    out.mkdir(parents=True)

    sys.path.insert(0, str(pkg))
    os.chdir(pkg)
    import run
    import geometry

    rows = []
    for key in args.keys:
        eyes, axes, full = capture_inputs(pkg, key, run, geometry)
        pts, bn, bo, blegal, brows, bmh, bal = baseline(full, eyes, axes)
        b = top_info(brows, bn, bo, bmh, bal, pts)
        ln, lo, llegal, lrows, lmh, lal = local_proposals(pts, eyes, axes)
        l = top_info(lrows, ln, lo, lmh, lal, pts)
        threshold = 0.055 * len(pts)
        row = {
            "scene": key,
            "sample": len(pts),
            "threshold": threshold,
            "baseline_legal": int(blegal.sum()),
            "baseline_score": round(b["score"], 2) if b else "",
            "baseline_inliers9": b["inliers9"] if b else "",
            "baseline_below35": b["below35"] if b else "",
            "baseline_inlier_fraction": round(b["inlier_fraction"], 4) if b else "",
            "baseline_below_fraction": round(b["below_fraction"], 4) if b else "",
            "baseline_axis_dot": round(b["axis_dot"], 3) if b else "",
            "baseline_eye_height_mm": round(b["eye_height_mm"], 1) if b else "",
            "baseline_pass": int(bool(b and b["score"] >= threshold)),
            "local_legal": int(llegal.sum()),
            "local_score": round(l["score"], 2) if l else "",
            "local_inliers9": l["inliers9"] if l else "",
            "local_below35": l["below35"] if l else "",
            "local_inlier_fraction": round(l["inlier_fraction"], 4) if l else "",
            "local_below_fraction": round(l["below_fraction"], 4) if l else "",
            "local_axis_dot": round(l["axis_dot"], 3) if l else "",
            "local_eye_height_mm": round(l["eye_height_mm"], 1) if l else "",
            "local_pass": int(bool(l and l["score"] >= threshold)),
        }
        rows.append(row)
        print(key, "baseline", row["baseline_score"], "local", row["local_score"])

    out_file = out / "candidate_diagnostics.csv"
    with out_file.open("x", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("wrote", out_file)


if __name__ == "__main__":
    main()
