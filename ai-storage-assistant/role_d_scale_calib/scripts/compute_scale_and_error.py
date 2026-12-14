"""Role D Scale Calibration & Independent Verification Error Calculator.

Strictly separates:
1. Calibration edges (e.g. TriScale X/Y/Z arms measured by caliper `measured_gt`)
   -> Computes per-axis scale factors s_x, s_y, s_z + anisotropy check + fused scale `s`.
2. Verification edges (e.g. cabinet inner width/height or items — NEVER used in step 1!)
   -> Computes absolute error (mm) and relative error (%).

Usage:
    python scripts/compute_scale_and_error.py --input sample_calib_input.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def run_eval(spec: dict) -> dict:
    calib_results = []
    s_vals = []
    for e in spec["calibration_edges"]:
        gt_mm = float(e["measured_gt_mm"])
        cloud_len = float(e["cloud_length"])
        s_i = gt_mm / cloud_len
        s_vals.append(s_i)
        calib_results.append({
            "name": e["name"],
            "axis": e.get("axis", "?"),
            "measured_gt_mm": gt_mm,
            "cloud_length": cloud_len,
            "scale_mm_per_unit": round(s_i, 4),
        })

    s_arr = np.array(s_vals, dtype=np.float64)
    s_fused = float(np.median(s_arr))
    anisotropy_pct = float((s_arr.max() - s_arr.min()) / s_arr.mean() * 100.0) if len(s_arr) > 1 else 0.0

    verify_results = []
    for e in spec.get("verification_edges", []):
        gt_mm = float(e["measured_gt_mm"])
        cloud_len = float(e["cloud_length"])
        est_mm = cloud_len * s_fused
        abs_err = abs(est_mm - gt_mm)
        rel_err = abs_err / gt_mm * 100.0
        verify_results.append({
            "name": e["name"],
            "measured_gt_mm": gt_mm,
            "est_mm": round(est_mm, 2),
            "abs_err_mm": round(abs_err, 2),
            "rel_err_pct": round(rel_err, 2),
        })

    return {
        "exp_id": spec.get("exp_id", "unknown"),
        "calibration_edges": calib_results,
        "fused_scale_mm_per_unit": round(s_fused, 4),
        "axis_anisotropy_spread_pct": round(anisotropy_pct, 2),
        "anisotropy_warning": anisotropy_pct > 4.0,
        "verification_edges": verify_results,
        "mean_verify_rel_err_pct": round(
            float(np.mean([r["rel_err_pct"] for r in verify_results])), 2
        ) if verify_results else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="JSON with calibration_edges & verification_edges")
    args = ap.parse_args()
    spec = json.loads(Path(args.input).read_text(encoding="utf-8"))
    out = run_eval(spec)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
