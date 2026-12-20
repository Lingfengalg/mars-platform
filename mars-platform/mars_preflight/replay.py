"""合成柜 D07 对照。只接受两个已核对的八视角包，绝不把合成 A4 坐标套到用户照片上。"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from mars_core.stage_geom_l2_l25 import fit_item_l2_obb
from mars_core.synthetic_bundle import (
    A4_HASH, BUNDLES, CAPTURE, ROLE_A, RUNS, registered_samples, verify_bundle,
)

from .evidence import AXES, Calibration, Prediction, freeze


def fit_envelope(points_mm: np.ndarray, fit: str, bridge) -> tuple[list, list, dict]:
    """对齐评审 D07 口径，按柜轴包络而非局部 OBB 直接比。退化轴不采用 5 mm 显示厚度。"""
    if len(points_mm) < 25 or not np.isfinite(points_mm).all():
        return [None] * 3, list(AXES), {"reason": "insufficient_points"}
    # 拒绝单面及极薄的点集（含与柜轴斜交的正面）。16 mm = 应用版两端各 8 mm 最小带宽。
    _, directions = np.linalg.eigh(np.cov(points_mm.T))
    depth = points_mm @ directions[:, 0]
    if np.ptp(np.percentile(depth, [1.5, 98.5])) <= 16:
        return [None] * 3, list(AXES), {"reason": "degenerate_or_thin"}
    # 四只盒子均未拍背面，换拟合器也不能解除人工核验。
    review = {"Y"}
    if fit == "app":
        result = fit_item_l2_obb(points_mm, shape_hint="长方体")
        if not result["ok"] or min(result["dims_mm"]) <= 5:
            return [None] * 3, list(AXES), {"reason": "fit_failed_or_display_floor"}
        w, d, h = result["dims_mm"]
        theta = math.radians(result["yaw_deg"])
        c, s = abs(math.cos(theta)), abs(math.sin(theta))
        envelope = np.array([w * c + d * s, w * s + d * c, h])
        review.update(result["unreliable_axes"])
        if s > 1e-6 and review & {"X", "Y"}:
            review.update("XY")
        details = {"local_mm": list(result["dims_mm"]), "fit_points": result["point_count"],
                   "flagged_local_axes": result["unreliable_axes"]}
    elif fit == "lab":
        result = bridge.robust_fit_obb_fixed(points_mm.copy(), voxel_mm=4, sor_voxel_mm=16, sor_min_nb=8)
        if not result.get("ok"):
            return [None] * 3, list(AXES), {"reason": "fit_failed"}
        envelope = np.ptp(result["corners"], axis=0)
        details = {"fit_points": result["n_after_pre_voxel"]}
    else:
        raise ValueError("未知拟合器")
    # 联调版吸附到柜轴后不定义单一水平角；不伪造 0° 观测。
    details["snapped"] = bool(result["snapped"])
    details["yaw_deg"] = None if result["yaw_deg"] is None else float(result["yaw_deg"])
    return envelope.round(1).tolist(), sorted(review), details


def replay(run_dir: Path, *, fit: str = "app", erode_px: int = 2) -> dict:
    meta, result, samples, shift, bridge = registered_samples(run_dir, erode_px)
    scale = result["scale_mm_per_unit"]
    cabinet = result["cab_fit_raw"]
    dim = cabinet["dimensions_mm"]
    rotation = cabinet["R_to_cab"]
    boxes = {"cabinet": [round(float(dim[f]), 1) for f in ("inner_width_X", "inner_depth_Y", "inner_height_Z")]}
    review, evidence = {}, {}
    for key, (xyz, stats) in samples.items():
        boxes[key], review[key], details = fit_envelope(xyz, fit, bridge)
        evidence[key] = {"views": stats, "points": len(xyz), **details}
    run_id = meta["exp_id"]
    prediction = Prediction(
        capture_id=CAPTURE, run_id=f"{run_id}_{fit}_e{erode_px}", units="mm", boxes=boxes, review_axes=review,
        calibration=Calibration(method="a4_2d", scale_mm_per_unit=scale, edge_ids=["a4.X", "a4.Y"]),
    )
    return freeze(prediction, replay={
        "bundle": run_id, "weights": meta["weights"], "use_ray_pose": meta.get("use_ray_pose"),
        "sha256": {**BUNDLES[run_id], "a4_endpoints_spec.json": A4_HASH},
        "mask": "raycast_GT", "identity": "known", "fit": fit, "erode_px": erode_px,
        "conf_quantile": 0.2, "jump_mm": 28.0, "items": evidence,
        "R_to_cab": rotation.tolist(), "t_to_cab_mm": cabinet["t_to_cab"].tolist(), "shift_mm": shift.tolist(),
    })
