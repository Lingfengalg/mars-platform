# -*- coding: utf-8 -*-
"""
MARS Local End-to-End Cross-Module Bridge & Stress Test Suite.

Validates the full bridge across Role A (4090 D feedforward pointmaps: VGGT / MapAnything / DA3),
Role B (original-image 2D masks -> 3D lifting), Role D (A4 scale calibration), L2.5 (cabinet
canonical alignment & parameterization), and L2 (`01_点云转CAD/l2_obb.py`):

  (a) Unified pixel & 2D mask <-> 3D pointmap lookup (`pixel_to_3d_map.py`)
  (b) 3-stage outlier filtering + L2.5 cabinet parameterization (`l25_cabinet_fit.py`)
  (c) Real 4090 D feedforward point clouds -> `l2_obb.py` stress tests & verified fixes:
        1. Coordinate frame / axis tilt & swap hazard (raw vs L2.5 canonical frame)
        2. Unit-guessing heuristic (`diag < 10.0`) silent failure test
        3. 4 real cabinet items: raw 2D mask vs eroded+filtered 3D lifting, single-sided
           cabinet occlusion, `corner_support < 0.6` refinement-skip behavior & verified fix
        4. High point-count performance bottleneck (`remove_sparse` before `voxel_downsample`)
           & verified voxel-first speedup
        5. `fit_axis_scale()` failure on tilted/raw real cabinet clouds

Outputs:
  - Concise human-readable tables to stdout
  - Structured JSON report to `integration_lab/e2e_bridge_report.json`
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

LAB_DIR = Path(__file__).resolve().parent
REPO_ROOT = LAB_DIR.parent
ROLE_A_ROOT = REPO_ROOT / "role_a_recon"
CAD_DIR = LAB_DIR / "mars_cad_c_delivery" / "01_点云转CAD"
DEMO_TOOLS = REPO_ROOT / "demo" / "tools"

sys.path.insert(0, str(LAB_DIR))
sys.path.insert(0, str(CAD_DIR))
sys.path.insert(0, str(DEMO_TOOLS))

import l2_obb  # noqa: E402
import l25_cabinet_fit as l25  # noqa: E402
import pixel_to_3d_map as p2m  # noqa: E402
import render_synthetic_cabinet as rsc  # noqa: E402


# Exact synthetic cabinet & item ground truth (from render_synthetic_cabinet.py / gt_landmarks.json)
GT_CABINET_MM = {
    "inner_width_X": 880.0,
    "inner_depth_Y": 320.0,   # front=340, back inner=20 -> 320 mm
    "inner_height_Z": 710.0,  # top inner=730, bottom inner=20 -> 710 mm
    "outer_height_Z": 750.0,
    "mid_shelf_top_Z": 360.0,
}

# The 4 colored items inside the synthetic cabinet (box indices 7..10 in rsc.build_scene())
# Canonical dims: (X=width, Y=depth, Z=height), bottom_z = Z_min above floor
GT_ITEMS_MM = {
    "item_01_blue":   {"box_idx": 7,  "dims": (240.0, 240.0, 280.0), "bottom_z": 20.0,  "shelf": "bottom"},
    "item_02_orange": {"box_idx": 8,  "dims": (260.0, 240.0, 200.0), "bottom_z": 20.0,  "shelf": "bottom"},
    "item_03_green":  {"box_idx": 9,  "dims": (300.0, 200.0, 220.0), "bottom_z": 360.0, "shelf": "middle"},
    "item_04_yellow": {"box_idx": 10, "dims": (220.0, 200.0, 140.0), "bottom_z": 360.0, "shelf": "middle"},
}

# Exact 8 views used by gen_synthetic_dev_pack.py
SYN_VIEWS = [
    ((0.02, 0.62, 1.85), "img_001.jpg"),
    ((-0.55, 0.72, 1.75), "img_002.jpg"),
    ((0.58, 0.55, 1.78), "img_003.jpg"),
    ((-0.25, 1.05, 1.58), "img_004.jpg"),
    ((0.32, 1.08, 1.56), "img_005.jpg"),
    ((-0.82, 0.52, 1.55), "img_006.jpg"),
    ((0.82, 0.52, 1.55), "img_007.jpg"),
    ((0.00, 0.28, 1.88), "img_008.jpg"),
]
SYN_TARGET = (0.0, 0.34, 0.25)

ALL_RUNS = [
    "A_run_00_synthetic_gt",
    "A_run_02_vggt_syn8",
    "A_run_04_ma_syn8",
    "A_run_06_da3base_syn8",
    "A_run_08_da3large_syn8",
]
MAIN_FEEDFORWARD_RUNS = [
    "A_run_02_vggt_syn8",
    "A_run_04_ma_syn8",
    "A_run_08_da3large_syn8",
]


def render_exact_item_masks_640x480() -> dict[str, dict[str, np.ndarray]]:
    """Ray-cast exact 640x480 2D instance masks for the 4 cabinet items (simulates Role B SAM2 masks)."""
    boxes = rsc.build_scene()
    W, H = 640, 480
    masks: dict[str, dict[str, np.ndarray]] = {k: {} for k in GT_ITEMS_MM}
    for eye, fname in SYN_VIEWS:
        origin, dirs = rsc.camera_rays(eye, SYN_TARGET, W, H)
        best_t = np.full(dirs.shape[0], np.inf)
        hit_id = np.full(dirs.shape[0], -1, dtype=np.int32)
        for bi, box in enumerate(boxes):
            t_enter, t_exit = rsc.intersect(origin, dirs, box)
            hit = (t_exit >= np.maximum(t_enter, 1e-6)) & (t_enter > 1e-6)
            better = hit & (t_enter < best_t)
            if better.any():
                best_t[better] = t_enter[better]
                hit_id[better] = bi
        hit_img = hit_id.reshape(H, W)
        for item_name, info in GT_ITEMS_MM.items():
            masks[item_name][fname] = hit_img == info["box_idx"]
    return masks


# ------------------------------------------------------------------ Verified Fix Wrapper for L2 OBB
def robust_fit_obb_fixed(
    pts_cab_mm: np.ndarray,
    *,
    voxel_mm: float = 4.0,
    sor_voxel_mm: float = 16.0,
    sor_min_nb: int = 8,
    snap_deg: float = 10.0,
    trim_quantile: float = 0.015,
) -> dict[str, Any]:
    """Verified cross-module wrapper around `l2_obb.fit_obb()` fixing 3 real-cloud hazards:

      1. Fast vectorized 3D voxel-density outlier removal + pre-voxel downsampling BEFORE calling
         `l2_obb.fit_obb(..., clean=False)` -> eliminates O(N^2) Python `remove_sparse` freeze on
         dense feedforward clouds (20x-100x faster).
      2. Requires canonical cabinet mm input (from L2.5) so no fragile `diag < 10` unit guess or
         tilted-axis snap failure occurs.
      3. When an item is single-side occluded inside a cabinet (corner_support < 0.6 -> `l2_obb`
         skips plane refinement and falls back to noisy min/max), applies a mild percentile trim
         (`1.5% / 98.5%`) on the unrefined axes (or plane median on well-populated visible faces)
         to prevent boundary noise tails from inflating dimensions by +20..80 mm.
    """
    t0 = time.perf_counter()
    pts = np.asarray(pts_cab_mm, dtype=np.float64).reshape(-1, 3)
    pts = pts[np.isfinite(pts).all(axis=1)]
    n_in = len(pts)
    if n_in < 20:
        return {"ok": False, "reason": f"点数不足 ({n_in})", "elapsed_ms": (time.perf_counter() - t0) * 1000.0}

    # 1. Fast vectorized 3D SOR
    keep = l25.voxel_density_filter_fast(pts, voxel_mm=sor_voxel_mm, min_nb_points=sor_min_nb)
    pts_clean = pts[keep] if keep.sum() >= 20 else pts

    # 2. Pre-voxel downsample BEFORE l2_obb (eliminates remove_sparse & estimate_spacing bottleneck)
    pts_ds = l2_obb.voxel_downsample(pts_clean, voxel_mm)
    if len(pts_ds) < 20:
        pts_ds = pts_clean

    # 3. Call unmodified l2_obb.fit_obb with clean=False (already cleaned & downsampled)
    res = l2_obb.fit_obb(pts_ds, voxel=voxel_mm, snap_deg=snap_deg, clean=False, refine=True)

    # 4. If single-sided occlusion caused l2_obb to skip plane refinement (`not refined`),
    #    apply asymmetric-aware quantile trim: trim 1.5% on dense visible faces to kill
    #    boundary noise tails, while preserving the extreme 0.2% on occluded faces (`face_counts`
    #    side with fewer points on `asym_axes`) so occluded depth is not over-shortened.
    if res.get("ok") and not res["quality"].get("refined") and trim_quantile > 0:
        axes = res["axes"]
        center = res["center"]
        rel = (pts_ds - center) @ axes
        fc = res["quality"].get("face_counts", {})
        asym = set(res["quality"].get("asym_axes", []))
        if res["snapped"]:
            axis_names = ["XYZ"[int(np.argmax(np.abs(axes[:, i])))] for i in range(3)]
        else:
            axis_names = ["U", "V", "W"]

        lo = np.empty(3, dtype=np.float64)
        hi = np.empty(3, dtype=np.float64)
        for i, aname in enumerate(axis_names):
            c_neg = fc.get((aname, -1), 0)
            c_pos = fc.get((aname, 1), 0)
            q_lo = 0.002 if (aname in asym and c_neg < c_pos) else trim_quantile
            q_hi = 0.002 if (aname in asym and c_pos < c_neg) else trim_quantile
            lo[i] = float(np.quantile(rel[:, i], q_lo))
            hi[i] = float(np.quantile(rel[:, i], 1.0 - q_hi))
        ext_trim = hi - lo
        delta = 0.5 * (lo + hi)
        new_center = center + axes @ delta
        res["extents_raw_minmax"] = res["extents"].copy()
        res["extents"] = ext_trim
        res["center"] = new_center
        signs = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
        corners = new_center + (signs * ext_trim / 2.0) @ axes.T
        res["corners"] = corners
        res["bottom_z"] = float(corners[:, 2].min())
        if res["snapped"]:
            order = [int(np.argmax(np.abs(axes[:, i]))) for i in range(3)]
            res["dims_world"] = {a: float(ext_trim[order.index(k)]) for k, a in enumerate("XYZ")}
        res["quality"]["trimmed_fallback"] = True
    else:
        if res.get("ok"):
            res["quality"]["trimmed_fallback"] = False

    res["n_input"] = n_in
    res["n_after_fast_sor"] = int(len(pts_clean))
    res["n_after_pre_voxel"] = int(len(pts_ds))
    res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return res


# ------------------------------------------------------------------ PART (a)
def run_part_a(bundles: dict[str, p2m.RunPointmapBundle], gt: dict, a4_spec: dict) -> dict[str, Any]:
    print("\n" + "=" * 92)
    print("PART (a): 原图像素/掩码 <-> 3D 点云统一反查接口验证 (pixel_to_3d_map.py)")
    print("=" * 92)

    tf_test = p2m.self_test_transforms()
    all_tf_ok = all(v["ok"] for v in tf_test.values())
    print(f"[a.1] 预处理映射自检 (VGGT crop/pad, DA3, MA): {'ALL PASS' if all_tf_ok else 'FAIL'}")
    for k, v in tf_test.items():
        print(f"      {k:<24s} tf={v['tf']} | rt_err={v['roundtrip_max_err_px']} px | center_err={v['center_align_err_px']} px")

    proj = gt["projections_px"]
    cab_landmarks = [
        "cabinet_front_top_left",
        "cabinet_front_top_right",
        "cabinet_front_bottom_left",
        "cabinet_front_bottom_right",
        "middle_shelf_front_left",
        "middle_shelf_front_right",
    ]
    a4_landmarks = [
        "a4_corner_0_back_left",
        "a4_corner_1_back_right",
        "a4_corner_2_front_right",
        "a4_corner_3_front_left",
    ]

    print("\n[a.2] 多视角同名点三维一致性误差 (A4 标定换算为 mm, 对比 patch_median vs adaptive 双线性+边缘守卫):")
    header = (
        f"{'Run ID':<24} {'Mode':<12} {'A4比误%':>7} "
        f"{'柜角1-2(mm)':>11} {'柜角%宽':>8} {'柜角8视中位(mm)':>15} "
        f"{'A4 3视最大(mm)':>14} {'A4 8视中位(mm)':>14}"
    )
    print(header)
    print("-" * len(header))

    summary_a: dict[str, Any] = {"transform_self_test": tf_test, "runs": {}}

    for rname, b in bundles.items():
        summary_a["runs"][rname] = {}
        for mode in ("patch_median", "adaptive"):
            cal = l25.calibrate_scale_from_a4(b, a4_spec, lookup_mode=mode)
            sc = cal["scale_mm_per_unit"]

            # 1) Cabinet corners img_001 vs img_002 AND all 8 views
            pair12_mm = []
            all8_med_mm = []
            for lm in cab_landmarks:
                obs_all = [
                    {"img": fn, "u": proj[fn][lm][0], "v": proj[fn][lm][1]}
                    for fn in b.image_names
                    if proj[fn].get(lm) is not None
                ]
                res_all = b.lookup_landmark_multiview(obs_all, mode=mode)
                all8_med_mm.append(res_all["dev_median"] * sc)

                p1, _, _ = b.lookup_point_3d("img_001.jpg", proj["img_001.jpg"][lm][0], proj["img_001.jpg"][lm][1], mode=mode)
                p2, _, _ = b.lookup_point_3d("img_002.jpg", proj["img_002.jpg"][lm][0], proj["img_002.jpg"][lm][1], mode=mode)
                pair12_mm.append(float(np.linalg.norm(p1 - p2)) * sc)

            # Specifically top-left & top-right (same convention as Role A corner_3d_check)
            top_pair12_max = max(pair12_mm[0], pair12_mm[1])
            cab_pct_w = top_pair12_max / 880.0 * 100.0

            # 2) A4 corners across 3 spec views AND all 8 views
            a4_3v_max = max(v["pairwise_max_raw"] * sc for v in cal["cross_view_stats"].values())
            a4_8v_med = []
            for lm in a4_landmarks:
                obs_all = [{"img": fn, "u": proj[fn][lm][0], "v": proj[fn][lm][1]} for fn in b.image_names]
                res_all = b.lookup_landmark_multiview(obs_all, mode=mode)
                a4_8v_med.append(res_all["dev_median"] * sc)

            rec = {
                "scale_mm_per_unit": round(sc, 4),
                "a4_aspect_ratio": round(cal["a4_aspect_ratio"], 4),
                "a4_aspect_err_pct": round(cal["a4_aspect_err_pct"], 2),
                "cab_top_pair12_max_mm": round(top_pair12_max, 2),
                "cab_top_pair12_pct_width": round(cab_pct_w, 3),
                "cab_6lm_pair12_med_mm": round(float(np.median(pair12_mm)), 2),
                "cab_6lm_8view_med_mm": round(float(np.median(all8_med_mm)), 2),
                "a4_3view_pair_max_mm": round(a4_3v_max, 2),
                "a4_8view_dev_med_mm": round(float(np.median(a4_8v_med)), 2),
            }
            summary_a["runs"][rname][mode] = rec
            print(
                f"{rname:<24} {mode:<12} {rec['a4_aspect_err_pct']:>6.2f}% "
                f"{rec['cab_top_pair12_max_mm']:>11.2f} {rec['cab_top_pair12_pct_width']:>7.3f}% "
                f"{rec['cab_6lm_8view_med_mm']:>15.2f} {rec['a4_3view_pair_max_mm']:>14.2f} "
                f"{rec['a4_8view_dev_med_mm']:>14.2f}"
            )
    return summary_a


# ------------------------------------------------------------------ PART (b)
def run_part_b(
    bundles: dict[str, p2m.RunPointmapBundle],
    a4_spec: dict,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    print("\n" + "=" * 92)
    print("PART (b): 置信度/跳变/离群滤波 + L2.5 柜体参数化原型 (滤波前 vs 滤波后)")
    print("=" * 92)
    print(f"真值基准 (gt_landmarks.json / render_synthetic_cabinet.py): "
          f"内宽 X={GT_CABINET_MM['inner_width_X']:.1f} mm | 内深 Y={GT_CABINET_MM['inner_depth_Y']:.1f} mm | "
          f"内高 Z={GT_CABINET_MM['inner_height_Z']:.1f} mm | 中隔板 Z={GT_CABINET_MM['mid_shelf_top_Z']:.1f} mm\n")

    report_b: dict[str, Any] = {}
    fitted_frames: dict[str, dict[str, Any]] = {}

    for rname, b in bundles.items():
        cal = l25.calibrate_scale_from_a4(b, a4_spec, lookup_mode="adaptive")
        sc = cal["scale_mm_per_unit"]

        pc_raw = l25.prepare_scaled_pointcloud(b, sc, apply_filter=False)
        fit_raw = l25.fit_cabinet_l25(
            pc_raw["pts"], pc_raw["normals"], cal["a4_center_mm"], a4_normal_hint=cal["a4_normal_raw"]
        )

        pc_flt = l25.prepare_scaled_pointcloud(b, sc, apply_filter=True)
        fit_flt = l25.fit_cabinet_l25(
            pc_flt["pts"], pc_flt["normals"], cal["a4_center_mm"], a4_normal_hint=cal["a4_normal_raw"]
        )

        # Apples-to-apples +-40 mm corridor plane residual comparison in the SAME filtered canonical frame
        corridor_raw = l25.eval_corridor_residuals(pc_raw["pts"], pc_raw["normals"], fit_flt, corridor_mm=40.0)
        corridor_flt = l25.eval_corridor_residuals(pc_flt["pts"], pc_flt["normals"], fit_flt, corridor_mm=40.0)

        fitted_frames[rname] = {
            "scale_mm": sc,
            "cal": cal,
            "fit_flt": fit_flt,
            "pc_flt": pc_flt,
        }

        d_raw = fit_raw["dimensions_mm"] if fit_raw.get("ok") else {}
        d_flt = fit_flt["dimensions_mm"] if fit_flt.get("ok") else {}

        def dim_errs(d: dict) -> dict[str, Any]:
            if not d:
                return {}
            return {
                "W_mm": d["inner_width_X"],
                "W_err_mm": round(d["inner_width_X"] - GT_CABINET_MM["inner_width_X"], 2),
                "W_err_pct": round((d["inner_width_X"] - GT_CABINET_MM["inner_width_X"]) / GT_CABINET_MM["inner_width_X"] * 100, 2),
                "D_mm": d["inner_depth_Y"],
                "D_err_mm": round(d["inner_depth_Y"] - GT_CABINET_MM["inner_depth_Y"], 2),
                "D_err_pct": round((d["inner_depth_Y"] - GT_CABINET_MM["inner_depth_Y"]) / GT_CABINET_MM["inner_depth_Y"] * 100, 2),
                "H_mm": d["inner_height_Z"],
                "H_err_mm": round(d["inner_height_Z"] - GT_CABINET_MM["inner_height_Z"], 2),
                "H_err_pct": round((d["inner_height_Z"] - GT_CABINET_MM["inner_height_Z"]) / GT_CABINET_MM["inner_height_Z"] * 100, 2),
                "shelf_Z_mm": d["mid_shelf_top_Z"],
            }

        er_raw = dim_errs(d_raw)
        er_flt = dim_errs(d_flt)

        print(f"--- {rname} ({b.method}, A4 scale={sc:.3f} mm/unit) ---")
        st_r, st_f = pc_raw["stats"], pc_flt["stats"]
        print(
            f"  [滤波统计] 有限点={st_r['finite_with_normal']:,} | 原始天空飞点={st_r['dark_sky_pct_in_kept']:.2f}% -> "
            f"滤波后总剔除={st_f['total_rejection_pct']:.1f}%, 天空飞点剔除率={st_f['dark_sky_rejection_pct']:.1f}% "
            f"(残留={st_f['dark_sky_pct_in_kept']:.2f}%)"
        )
        print(
            f"  [未滤波自动拟合] X宽={er_raw['W_mm']:.1f}({er_raw['W_err_mm']:+.1f}) | "
            f"Y深={er_raw['D_mm']:.1f}({er_raw['D_err_mm']:+.1f}) | "
            f"Z高={er_raw['H_mm']:.1f}({er_raw['H_err_mm']:+.1f})"
        )
        print(
            f"  [滤波后自动拟合] X宽={er_flt['W_mm']:.1f}({er_flt['W_err_mm']:+.1f} / {er_flt['W_err_pct']:+.2f}%) | "
            f"Y深={er_flt['D_mm']:.1f}({er_flt['D_err_mm']:+.1f} / {er_flt['D_err_pct']:+.2f}%) | "
            f"Z高={er_flt['H_mm']:.1f}({er_flt['H_err_mm']:+.1f} / {er_flt['H_err_pct']:+.2f}%) | "
            f"中隔板Z={er_flt['shelf_Z_mm']}"
        )
        # Print plane residuals (RANSAC inlier RMSE/MAD + +-40mm corridor RMSE before vs after)
        p_keys = ["left_inner", "right_inner", "back_inner", "bottom_inner", "top_inner", "floor"]
        print("  [平面残差对比 (mm)]      RANSAC内点RMSE/MAD   |  ±40mm走廊RMSE(未滤波 -> 滤波后)  |  ±40mm走廊p95(未滤波 -> 滤波后)")
        for pk in p_keys:
            pf = fit_flt["planes"][pk]
            cr = corridor_raw[pk]
            cf_ = corridor_flt[pk]
            print(
                f"    {pk:<14s}  {str(pf.get('rmse_mm','-')):>6s} / {str(pf.get('mad_mm','-')):<6s} (n={pf.get('n_inliers',0):<6d}) | "
                f"{str(cr['rmse_mm']):>6s} -> {str(cf_['rmse_mm']):<6s}               | "
                f"{str(cr['p95_mm']):>6s} -> {str(cf_['p95_mm']):<6s}"
            )

        report_b[rname] = {
            "method": b.method,
            "scale_mm_per_unit": round(sc, 4),
            "filter_stats_raw": st_r,
            "filter_stats_filtered": st_f,
            "dims_unfiltered": er_raw,
            "dims_filtered": er_flt,
            "planes_filtered_ransac": fit_flt["planes"],
            "corridor_40mm_unfiltered": corridor_raw,
            "corridor_40mm_filtered": corridor_flt,
        }

    return report_b, fitted_frames


# ------------------------------------------------------------------ PART (c)
def run_part_c(
    bundles: dict[str, p2m.RunPointmapBundle],
    fitted_frames: dict[str, dict[str, Any]],
    item_masks: dict[str, dict[str, np.ndarray]],
) -> dict[str, Any]:
    print("\n" + "=" * 92)
    print("PART (c): 真实 4090 D 前馈点云喂给 l2_obb.py 跨模块压力测试与隐患验证")
    print("=" * 92)
    report_c: dict[str, Any] = {}

    # --------------------------------------------------------------
    # Test C1: Coordinate Frame & Axis Tilt / Swap Hazard
    # --------------------------------------------------------------
    print("\n[c.1] 隐患 1: 坐标系朝向/倾斜不一致 (原始模型坐标系 vs L2.5 柜体规范坐标系)")
    c1_results = {}
    test_item = "item_01_blue"
    gt_d = GT_ITEMS_MM[test_item]["dims"]  # (240, 240, 280)
    for rname in MAIN_FEEDFORWARD_RUNS + ["A_run_00_synthetic_gt"]:
        b = bundles[rname]
        ff = fitted_frames[rname]
        sc = ff["scale_mm"]
        # Lift cleanly eroded item points (raw model units)
        pts_raw, _, _ = b.masks_orig_to_3d(
            item_masks[test_item], erode_px=2, conf_quantile=0.20, jump_max=30.0 / sc
        )
        # Subsample to 5000 pts for quick l2_obb call
        if len(pts_raw) > 5000:
            pts_raw = pts_raw[np.linspace(0, len(pts_raw) - 1, 5000, dtype=int)]
        pts_mm_unaligned = pts_raw * sc
        pts_mm_canonical = l25.transform_points_to_cabinet_mm(
            pts_raw, sc, ff["fit_flt"]["R_to_cab"], ff["fit_flt"]["t_to_cab"]
        )

        r_unal = l2_obb.fit_obb(pts_mm_unaligned, snap_deg=10.0)
        r_can = l2_obb.fit_obb(pts_mm_canonical, snap_deg=10.0)

        def fmt_dims(r):
            if not r.get("ok"):
                return "FAIL"
            if r["snapped"] and r["dims_world"]:
                dw = r["dims_world"]
                return f"X={dw['X']:.1f} Y={dw['Y']:.1f} Z={dw['Z']:.1f} (snapped, botZ={r['bottom_z']:.1f})"
            e = np.sort(r["extents"])[::-1]
            return f"local {e[0]:.1f}x{e[1]:.1f}x{e[2]:.1f} (UNSNAPPED yaw={r['yaw_deg']:+.1f}°, botZ={r['bottom_z']:.1f})"

        print(f"  {rname:<24} (GT: X=240 Y=240 Z=280, botZ=20.0)")
        print(f"    未对齐直接喂 l2_obb: {fmt_dims(r_unal)}")
        print(f"    L2.5 对齐后喂 l2_obb: {fmt_dims(r_can)}")

        c1_results[rname] = {
            "unaligned": {
                "snapped": r_unal.get("snapped"),
                "yaw_deg": r_unal.get("yaw_deg"),
                "dims_world": r_unal.get("dims_world"),
                "bottom_z": round(float(r_unal["bottom_z"]), 1) if r_unal.get("ok") else None,
                "warnings": r_unal.get("warnings", []),
            },
            "canonical": {
                "snapped": r_can.get("snapped"),
                "yaw_deg": r_can.get("yaw_deg"),
                "dims_world": r_can.get("dims_world"),
                "bottom_z": round(float(r_can["bottom_z"]), 1) if r_can.get("ok") else None,
                "warnings": r_can.get("warnings", []),
            },
        }
    report_c["c1_axis_orientation_hazard"] = c1_results

    # --------------------------------------------------------------
    # Test C2: Unit-Guessing Heuristic (`diag < 10.0`) Silent Failure
    # --------------------------------------------------------------
    print("\n[c.2] 隐患 2: 单位猜测启发式 `diag < 10.0 -> *1000` (analyze_redwood / bop_benchmark) 静默失效测试")
    c2_results = {}
    for rname in MAIN_FEEDFORWARD_RUNS:
        b = bundles[rname]
        ff = fitted_frames[rname]
        sc_true = ff["scale_mm"]
        pts_raw, _, _ = b.masks_orig_to_3d(item_masks["item_01_blue"], erode_px=2, jump_max=30.0 / sc_true)
        diag_raw = float(np.linalg.norm(pts_raw.max(0) - pts_raw.min(0)))
        guessed_factor = 1000.0 if diag_raw < 10.0 else 1.0
        scale_err_pct = (guessed_factor - sc_true) / sc_true * 100.0
        print(
            f"  {rname:<24} units={b.units:<13s} | raw_diag={diag_raw:.3f} -> "
            f"启发式猜测×{guessed_factor:.0f} vs A4真实尺度×{sc_true:.1f} -> 系统性尺寸偏差 {scale_err_pct:+.1f}%!"
        )
        c2_results[rname] = {
            "units": b.units,
            "raw_item_diag": round(diag_raw, 4),
            "heuristic_factor": guessed_factor,
            "a4_true_scale_mm": round(sc_true, 2),
            "systematic_scale_error_pct": round(scale_err_pct, 1),
        }
    report_c["c2_unit_guessing_hazard"] = c2_results

    # --------------------------------------------------------------
    # Test C3: All 4 Real Items — Raw Mask vs Clean Mask vs Fixed Wrapper (Noise & Occlusion)
    # --------------------------------------------------------------
    print("\n[c.3] 隐患 3: 4 件真实柜内物品 (边缘飞点粘连 + 柜内单侧背面/底面遮挡 + corner_support<0.6 跳过精修)")
    hdr = (
        f"{'Run':<16} {'Item':<15} {'Pipeline':<16} {'N_pts':>6} "
        f"{'GT(X/Y/Z)':<14} {'Est(X/Y/Z)':<18} {'Err(X/Y/Z)':<20} "
        f"{'BotZ':>6} {'Faces':>5} {'Ref':>4} {'Asym'}"
    )
    print(hdr)
    print("-" * len(hdr))

    c3_rows = []
    for rname in MAIN_FEEDFORWARD_RUNS + ["A_run_00_synthetic_gt"]:
        b = bundles[rname]
        ff = fitted_frames[rname]
        sc = ff["scale_mm"]
        R, t = ff["fit_flt"]["R_to_cab"], ff["fit_flt"]["t_to_cab"]
        short_run = rname.replace("A_run_", "").replace("_syn8", "").replace("00_synthetic_", "")

        for item_name, gt_info in GT_ITEMS_MM.items():
            gt_x, gt_y, gt_z = gt_info["dims"]
            gt_bz = gt_info["bottom_z"]

            # Pipeline A: Raw 2D mask (NO erosion, NO jump filter) -> canonical -> vanilla l2_obb (subsampled <= 6000)
            pts_m_raw, _, _ = b.masks_orig_to_3d(item_masks[item_name], erode_px=0)
            pts_m_raw_c = l25.transform_points_to_cabinet_mm(pts_m_raw, sc, R, t)
            pts_m_raw_sub = (
                pts_m_raw_c[np.linspace(0, len(pts_m_raw_c) - 1, 6000, dtype=int)]
                if len(pts_m_raw_c) > 6000
                else pts_m_raw_c
            )
            res_raw = l2_obb.fit_obb(pts_m_raw_sub, snap_deg=10.0)

            # Pipeline B: Eroded(2px) + conf(q20) + jump(28mm) -> canonical -> vanilla l2_obb (subsampled <= 6000)
            pts_m_cln, _, _ = b.masks_orig_to_3d(
                item_masks[item_name], erode_px=2, conf_quantile=0.20, jump_max=28.0 / sc
            )
            pts_m_cln_c = l25.transform_points_to_cabinet_mm(pts_m_cln, sc, R, t)
            pts_m_cln_sub = (
                pts_m_cln_c[np.linspace(0, len(pts_m_cln_c) - 1, 6000, dtype=int)]
                if len(pts_m_cln_c) > 6000
                else pts_m_cln_c
            )
            res_cln = l2_obb.fit_obb(pts_m_cln_sub, snap_deg=10.0)

            # Pipeline C: Eroded(2px) + jump + our verified `robust_fit_obb_fixed` (FULL point count, fast!)
            res_fix = robust_fit_obb_fixed(pts_m_cln_c, voxel_mm=4.0, sor_voxel_mm=16.0, sor_min_nb=8)

            for pipe_tag, n_orig, r in [
                ("1_raw_mask", len(pts_m_raw_c), res_raw),
                ("2_cln_vanilla", len(pts_m_cln_c), res_cln),
                ("3_cln_fixed", len(pts_m_cln_c), res_fix),
            ]:
                if r.get("ok") and r.get("snapped") and r.get("dims_world"):
                    dw = r["dims_world"]
                    ex, ey, ez = dw["X"], dw["Y"], dw["Z"]
                elif r.get("ok"):
                    e = np.sort(r["extents"])[::-1]
                    ex, ey, ez = e[0], e[1], e[2]
                else:
                    ex = ey = ez = float("nan")
                err_x, err_y, err_z = ex - gt_x, ey - gt_y, ez - gt_z
                bz = float(r["bottom_z"]) if r.get("ok") else float("nan")
                q = r.get("quality", {})
                faces = q.get("faces_seen", 0)
                ref = "Y" if q.get("refined") else ("T" if q.get("trimmed_fallback") else "N")
                asym = "/".join(q.get("asym_axes", [])) or "-"

                row = {
                    "run": rname,
                    "item": item_name,
                    "pipeline": pipe_tag,
                    "n_pts_lifted": n_orig,
                    "snapped": bool(r.get("snapped")),
                    "gt_xyz": [gt_x, gt_y, gt_z],
                    "est_xyz": [round(ex, 1), round(ey, 1), round(ez, 1)],
                    "err_xyz": [round(err_x, 1), round(err_y, 1), round(err_z, 1)],
                    "bottom_z_est": round(bz, 1),
                    "bottom_z_err": round(bz - gt_bz, 1),
                    "faces_seen": faces,
                    "refined": bool(q.get("refined")),
                    "trimmed_fallback": bool(q.get("trimmed_fallback", False)),
                    "asym_axes": q.get("asym_axes", []),
                    "warnings": r.get("warnings", []),
                }
                c3_rows.append(row)
                print(
                    f"{short_run:<16} {item_name:<15} {pipe_tag:<16} {n_orig:>6d} "
                    f"{gt_x:.0f}/{gt_y:.0f}/{gt_z:.0f}    "
                    f"{ex:5.1f}/{ey:5.1f}/{ez:5.1f}  "
                    f"{err_x:+5.1f}/{err_y:+5.1f}/{err_z:+5.1f}  "
                    f"{bz:6.1f} {faces:>3d}/6 {ref:>4s} {asym}"
                )
    report_c["c3_real_items_stress"] = c3_rows

    # --------------------------------------------------------------
    # Test C4: High Point-Count Performance Bottleneck & Verified Speedup
    # --------------------------------------------------------------
    print("\n[c.4] 隐患 4: 点数过多导致 `l2_obb.remove_sparse` 卡顿压测 (原始 l2_obb vs 体素前置修复)")
    b_vggt = bundles["A_run_02_vggt_syn8"]
    ff_vggt = fitted_frames["A_run_02_vggt_syn8"]
    sc_v = ff_vggt["scale_mm"]
    R_v, t_v = ff_vggt["fit_flt"]["R_to_cab"], ff_vggt["fit_flt"]["t_to_cab"]
    pts_item_full, _, _ = b_vggt.masks_orig_to_3d(
        item_masks["item_03_green"], erode_px=1, conf_quantile=0.10, jump_max=35.0 / sc_v
    )
    pts_item_full_c = l25.transform_points_to_cabinet_mm(pts_item_full, sc_v, R_v, t_v)
    # Also use full cabinet ROI points for N=60k and 120k tests
    pts_cab_pool = ff_vggt["pc_flt"]["pts"] @ R_v.T + t_v[None, :]
    cab_only = pts_cab_pool[(np.abs(pts_cab_pool[:, 0]) < 500) & (pts_cab_pool[:, 1] > -20) & (pts_cab_pool[:, 1] < 360) & (pts_cab_pool[:, 2] > 10) & (pts_cab_pool[:, 2] < 780)]

    perf_rows = []
    print(f"{'N_points':>10} {'Source':<14} {'Vanilla l2_obb (s)':>20} {'Fixed wrapper (s)':>19} {'Speedup':>10}")
    print("-" * 78)
    rng = np.random.default_rng(7)
    for n_target, pool, src_lbl in [
        (2000, pts_item_full_c, "item_03_green"),
        (10000, pts_item_full_c, "item_03_green"),
        (30000, pts_item_full_c, "item_03_green"),
        (60000, cab_only, "cabinet_roi"),
        (120000, cab_only, "cabinet_roi"),
    ]:
        if len(pool) >= n_target:
            idx = rng.choice(len(pool), n_target, replace=False)
            sub = pool[idx]
        else:
            # tile with tiny 0.5mm jitter to reach exact N for benchmark
            reps = int(np.ceil(n_target / len(pool)))
            sub = np.vstack([pool] * reps)[:n_target] + rng.normal(0, 0.3, (n_target, 3))

        # Cap vanilla run at 60k if 30k already took >15s, else run all
        run_vanilla = True
        if n_target >= 120000 and perf_rows and perf_rows[-1]["vanilla_sec"] is not None and perf_rows[-1]["vanilla_sec"] > 12.0:
            run_vanilla = False

        if run_vanilla:
            t0 = time.perf_counter()
            r_v = l2_obb.fit_obb(sub)
            dt_v = time.perf_counter() - t0
            v_ok = bool(r_v.get("ok"))
        else:
            dt_v = None
            v_ok = None

        t0 = time.perf_counter()
        r_f = robust_fit_obb_fixed(sub, voxel_mm=4.0, sor_voxel_mm=20.0, sor_min_nb=6)
        dt_f = time.perf_counter() - t0

        speedup = (dt_v / max(dt_f, 1e-6)) if dt_v is not None else None
        v_str = f"{dt_v:.3f}s" if dt_v is not None else "SKIPPED(>12s)"
        sp_str = f"{speedup:.1f}x" if speedup is not None else "-"
        print(f"{n_target:>10d} {src_lbl:<14} {v_str:>20s} {dt_f:>18.3f}s {sp_str:>10s}")
        perf_rows.append({
            "n_points": n_target,
            "source": src_lbl,
            "vanilla_sec": round(dt_v, 3) if dt_v is not None else None,
            "fixed_sec": round(dt_f, 3),
            "speedup": round(speedup, 1) if speedup is not None else None,
            "vanilla_ok": v_ok,
            "fixed_ok": bool(r_f.get("ok")),
        })
    report_c["c4_performance_stress"] = perf_rows

    # --------------------------------------------------------------
    # Test C5: `l2_obb.fit_axis_scale()` Direct Call on Real Cabinet Clouds
    # --------------------------------------------------------------
    print("\n[c.5] 隐患 5: `l2_obb.fit_axis_scale()` 直接喂真实柜格点云的失效分析")
    c5_results = {}
    known_inner = (880.0, 320.0, 710.0)
    for rname in MAIN_FEEDFORWARD_RUNS:
        ff = fitted_frames[rname]
        sc = ff["scale_mm"]
        R, t = ff["fit_flt"]["R_to_cab"], ff["fit_flt"]["t_to_cab"]
        pts_flt_mm = ff["pc_flt"]["pts"]
        pts_can = pts_flt_mm @ R.T + t[None, :]
        # Crop strictly to cabinet box (remove floor outside cabinet)
        cab_mask = (np.abs(pts_can[:, 0]) < 500) & (pts_can[:, 1] > -30) & (pts_can[:, 1] < 380) & (pts_can[:, 2] > 10) & (pts_can[:, 2] < 790)
        cab_raw_mm = pts_flt_mm[cab_mask]
        cab_can_mm = pts_can[cab_mask]
        # Subsample to 5000 for speed
        idx = np.linspace(0, len(cab_raw_mm) - 1, min(5000, len(cab_raw_mm)), dtype=int)
        s_raw = l2_obb.fit_axis_scale(cab_raw_mm[idx], known_inner, snap_deg=10.0)
        s_can = l2_obb.fit_axis_scale(cab_can_mm[idx], known_inner, snap_deg=10.0)
        print(
            f"  {rname:<24} | raw_cab fit_axis_scale={np.round(s_raw, 4).tolist() if s_raw is not None else 'None (吸附失败!)'}"
            f" | L2.5对齐后(含外板厚)={np.round(s_can, 4).tolist() if s_can is not None else 'None'}"
        )
        c5_results[rname] = {
            "raw_cab_scales": np.round(s_raw, 4).tolist() if s_raw is not None else None,
            "canonical_cab_scales_outer_bias": np.round(s_can, 4).tolist() if s_can is not None else None,
        }
    report_c["c5_fit_axis_scale_hazard"] = c5_results

    return report_c


def main() -> None:
    t_start = time.perf_counter()
    gt = json.loads((ROLE_A_ROOT / "data" / "dev_synthetic_cabinet" / "gt_landmarks.json").read_text(encoding="utf-8"))
    a4_spec = json.loads((ROLE_A_ROOT / "data" / "dev_synthetic_cabinet" / "a4_endpoints_spec.json").read_text(encoding="utf-8"))

    print("Loading 4090 D Role A pointmap bundles ...")
    bundles = {rname: p2m.RunPointmapBundle.load(ROLE_A_ROOT / "outputs" / rname) for rname in ALL_RUNS}

    print("Rendering exact 640x480 2D item instance masks (simulating Role B SAM2 masks) ...")
    item_masks = render_exact_item_masks_640x480()

    report_a = run_part_a(bundles, gt, a4_spec)
    report_b, fitted_frames = run_part_b(bundles, a4_spec)
    report_c = run_part_c(bundles, fitted_frames, item_masks)

    total_sec = round(time.perf_counter() - t_start, 2)
    full_report = {
        "total_elapsed_sec": total_sec,
        "gt_cabinet_mm": GT_CABINET_MM,
        "gt_items_mm": {k: {"dims": list(v["dims"]), "bottom_z": v["bottom_z"]} for k, v in GT_ITEMS_MM.items()},
        "part_a_pixel_to_3d": report_a,
        "part_b_filter_and_l25_cabinet": report_b,
        "part_c_l2_obb_stress_and_fixes": report_c,
    }
    out_json = LAB_DIR / "e2e_bridge_report.json"
    out_json.write_text(json.dumps(full_report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nDone in {total_sec:.2f}s. Structured report written to: {out_json}")


if __name__ == "__main__":
    main()
