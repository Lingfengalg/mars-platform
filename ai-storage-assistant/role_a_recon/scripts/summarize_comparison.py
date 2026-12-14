"""Compare all Role A reconstruction runs side-by-side on the synthetic 8-view cabinet benchmark.

Strictly separates:
- Calibration edges: A4 sheet edges (210 mm x 297 mm) -> computes scale factor `s`
- Verification edges (NEVER used to compute `s`):
    * cabinet inner width (top-left <-> top-right): true = 880.0 mm
    * cabinet front height (top-left <-> bottom-left): true = 710.0 mm
Also measures:
- Cross-view pixel<->3D corner consistency (img_001 vs img_002)
- Raw zero-calibration metric accuracy for metric models (e.g. MapAnything)
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
ROLE_A_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from common_io import lookup_3d_point, orig_pixel_to_model_pixel


def eval_run(run_dir: Path, gt: dict) -> dict:
    npz = np.load(run_dir / "pointmaps.npz", allow_pickle=False)
    wp = npz["world_points"]
    conf = npz["conf"]
    prep = json.loads((run_dir / "preprocess_meta.json").read_text(encoding="utf-8"))
    meta = json.loads((run_dir / "run_meta.json").read_text(encoding="utf-8"))
    img_idx = {r["filename"]: (i, r) for i, r in enumerate(prep["images"])}
    proj = gt["projections_px"]

    def pt_from_views(landmark: str, view_names: list[str]) -> tuple[np.ndarray, list[np.ndarray]]:
        pts = []
        for vn in view_names:
            if vn not in img_idx:
                continue
            uv = proj[vn].get(landmark)
            if uv is None:
                continue
            idx, rec = img_idx[vn]
            um, vm = orig_pixel_to_model_pixel(uv[0], uv[1], rec)
            p3, _, _ = lookup_3d_point(wp[idx], conf[idx], um, vm, patch_radius=1)
            pts.append(p3)
        arr = np.stack(pts, axis=0)
        return arr.mean(axis=0), pts

    use_views = [r["filename"] for r in prep["images"][: min(3, len(prep["images"]))]]

    # 1. Cross-view consistency on two top corners (img_001 vs img_002)
    tl_mean, tl_pts = pt_from_views("cabinet_front_top_left", ["img_001.jpg", "img_002.jpg"])
    tr_mean, tr_pts = pt_from_views("cabinet_front_top_right", ["img_001.jpg", "img_002.jpg"])
    bl_mean, _ = pt_from_views("cabinet_front_bottom_left", use_views)

    corner_dist_tl = float(np.linalg.norm(tl_pts[0] - tl_pts[1]))
    corner_dist_tr = float(np.linalg.norm(tr_pts[0] - tr_pts[1]))
    cab_w_cloud = float(np.linalg.norm(tl_mean - tr_mean))
    cab_h_cloud = float(np.linalg.norm(tl_mean - bl_mean))

    corner_pct_w = max(corner_dist_tl, corner_dist_tr) / max(cab_w_cloud, 1e-9) * 100.0

    # 2. A4 calibration edges (calibration ONLY)
    a0, _ = pt_from_views("a4_corner_0_back_left", use_views)
    a1, _ = pt_from_views("a4_corner_1_back_right", use_views)
    a2, _ = pt_from_views("a4_corner_2_front_right", use_views)
    a3, _ = pt_from_views("a4_corner_3_front_left", use_views)

    short_cloud = 0.5 * (float(np.linalg.norm(a0 - a1)) + float(np.linalg.norm(a2 - a3)))
    long_cloud = 0.5 * (float(np.linalg.norm(a1 - a2)) + float(np.linalg.norm(a3 - a0)))
    a4_ratio = long_cloud / max(short_cloud, 1e-9)
    a4_ratio_err_pct = abs(a4_ratio - (297.0 / 210.0)) / (297.0 / 210.0) * 100.0

    scale_mm = 0.5 * (210.0 / short_cloud + 297.0 / long_cloud)

    # 3. Verification edges (strictly separate from A4!)
    est_w_mm = cab_w_cloud * scale_mm
    est_h_mm = cab_h_cloud * scale_mm
    w_err_mm = abs(est_w_mm - 880.0)
    w_err_pct = w_err_mm / 880.0 * 100.0
    h_err_mm = abs(est_h_mm - 710.0)
    h_err_pct = h_err_mm / 710.0 * 100.0

    # 4. Raw metric error (if model outputs meters)
    units = meta.get("units", "relative")
    if units == "metric_est_m":
        raw_w_mm = cab_w_cloud * 1000.0
        raw_w_err_pct = abs(raw_w_mm - 880.0) / 880.0 * 100.0
        raw_metric_note = f"{raw_w_mm:.1f}mm ({raw_w_err_pct:.1f}%)"
    elif units == "mm":
        raw_metric_note = f"{cab_w_cloud:.1f}mm (GT)"
    else:
        raw_metric_note = "N/A (相对尺度)"

    return {
        "exp_id": meta.get("exp_id", run_dir.name),
        "method": meta.get("method", "?"),
        "weights": meta.get("weights", "?"),
        "num_views": meta.get("num_views", len(prep["images"])),
        "elapsed_sec": meta.get("elapsed_sec", 0.0),
        "peak_vram_gb": meta.get("peak_vram_gb", 0.0),
        "pointmap_hw": f"{wp.shape[1]}x{wp.shape[2]}",
        "corner_max_err_pct_of_width": round(corner_pct_w, 3),
        "corner_pass_lt_1pct": corner_pct_w < 1.0,
        "a4_aspect_ratio": round(a4_ratio, 4),
        "a4_aspect_err_pct": round(a4_ratio_err_pct, 2),
        "verify_width_est_mm": round(est_w_mm, 1),
        "verify_width_err_mm": round(w_err_mm, 1),
        "verify_width_err_pct": round(w_err_pct, 2),
        "verify_height_est_mm": round(est_h_mm, 1),
        "verify_height_err_mm": round(h_err_mm, 1),
        "verify_height_err_pct": round(h_err_pct, 2),
        "raw_metric_width": raw_metric_note,
    }


def main():
    gt = json.loads((ROLE_A_ROOT / "data" / "dev_synthetic_cabinet" / "gt_landmarks.json").read_text(encoding="utf-8"))
    out_root = ROLE_A_ROOT / "outputs"
    run_dirs = sorted(d for d in out_root.iterdir() if d.is_dir() and (d / "pointmaps.npz").exists())

    rows = []
    for d in run_dirs:
        try:
            rows.append(eval_run(d, gt))
        except Exception as e:
            print(f"[SKIP] {d.name}: {e}")

    csv_path = ROLE_A_ROOT / "logs" / "synthetic_benchmark_summary.csv"
    if rows:
        with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    print(f"{'Exp ID':<26} {'Method':<16} {'Views':>5} {'Time(s)':>7} {'VRAM':>6} {'Corner%':>8} {'A4比例误%':>9} {'验算宽880mm':>13} {'验算高710mm':>13} {'裸度量宽':>16}")
    print("-" * 130)
    for r in rows:
        print(
            f"{r['exp_id']:<26} {r['method']:<16} {r['num_views']:>5} {r['elapsed_sec']:>7} {r['peak_vram_gb']:>6} "
            f"{r['corner_max_err_pct_of_width']:>7.3f}% {r['a4_aspect_err_pct']:>8.2f}% "
            f"{r['verify_width_est_mm']:>6.1f}({r['verify_width_err_pct']:>4.1f}%) "
            f"{r['verify_height_est_mm']:>6.1f}({r['verify_height_err_pct']:>4.1f}%) "
            f"{r['raw_metric_width']:>16}"
        )
    print(f"\nSaved summary CSV -> {csv_path}")


if __name__ == "__main__":
    main()
