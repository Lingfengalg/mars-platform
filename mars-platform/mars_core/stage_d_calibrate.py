"""
方向 D（尺度标定）核心模块：
- 支持三臂不等长 3D 标定物（X=120 / Y=90 / Z=60 mm）与 A4/钢尺 2D 基线
- 强制分离标定边与独立验算边
- 检查三轴各向异性差异（> 2.5% 自动触发告警反馈 A）
"""

from __future__ import annotations

import math
import numpy as np
from .schemas import ScaleCalibration, VerificationEdge


def calibrate_from_tri_arm(
    measured_xyz_mm: tuple[float, float, float],
    cloud_xyz_units: tuple[float, float, float],
    independent_gt_edges: list[tuple[str, str, float, float]] | None = None,
    anisotropy_thr_pct: float = 2.5,
    pass_thr_pct: float = 2.0,
) -> ScaleCalibration:
    """
    measured_xyz_mm: 卡尺实测三臂长度 (M_X, M_Y, M_Z) mm
    cloud_xyz_units: 点云中量出的三臂相对长度 (C_X, C_Y, C_Z)
    independent_gt_edges: [(name, axis, gt_mm, pred_units_or_mm_if_scaled=False), ...]
    """
    sx = float(measured_xyz_mm[0]) / max(float(cloud_xyz_units[0]), 1e-9)
    sy = float(measured_xyz_mm[1]) / max(float(cloud_xyz_units[1]), 1e-9)
    sz = float(measured_xyz_mm[2]) / max(float(cloud_xyz_units[2]), 1e-9)
    s_main = float(np.median([sx, sy, sz]))
    aniso_pct = float((max(sx, sy, sz) - min(sx, sy, sz)) / max(s_main, 1e-9) * 100.0)

    checks: list[VerificationEdge] = []
    if independent_gt_edges:
        for name, axis, gt_mm, cloud_len in independent_gt_edges:
            pred_mm = float(cloud_len) * s_main
            abs_err = abs(pred_mm - float(gt_mm))
            rel_err = abs_err / max(float(gt_mm), 1e-9) * 100.0
            checks.append(
                VerificationEdge(
                    name=name,
                    axis=axis,  # type: ignore[arg-type]
                    gt_mm=round(float(gt_mm), 2),
                    pred_mm=round(pred_mm, 2),
                    abs_err_mm=round(abs_err, 2),
                    rel_err_pct=round(rel_err, 2),
                    passed=rel_err <= pass_thr_pct,
                )
            )

    return _finalize_calibration(
        method="tri_arm_3d",
        s_main=s_main,
        sx=sx,
        sy=sy,
        sz=sz,
        aniso_pct=aniso_pct,
        aniso_alert=aniso_pct > anisotropy_thr_pct,
        note="使用三臂 3D 标定物求 s；验算边全部为未参与标定的独立柜格/物品边",
        checks=checks,
    )


def calibrate_from_a4_baseline(
    a4_long_cloud: float,
    a4_short_cloud: float,
    a4_long_mm: float = 297.0,
    a4_short_mm: float = 210.0,
    independent_pred_gt_mm: list[tuple[str, str, float, float]] | None = None,
    pass_thr_pct: float = 2.0,
) -> ScaleCalibration:
    """
    A4 2D 基线标定（Z 轴未独立标定，显式在备注中注明）。
    independent_pred_gt_mm: [(name, axis, gt_mm, pred_mm_already_scaled), ...]
    """
    s_long = float(a4_long_mm) / max(float(a4_long_cloud), 1e-9)
    s_short = float(a4_short_mm) / max(float(a4_short_cloud), 1e-9)
    s_main = 0.5 * (s_long + s_short)
    aniso_pct = abs(s_long - s_short) / max(s_main, 1e-9) * 100.0

    checks: list[VerificationEdge] = []
    if independent_pred_gt_mm:
        for name, axis, gt_mm, pred_mm in independent_pred_gt_mm:
            abs_err = abs(float(pred_mm) - float(gt_mm))
            rel_err = abs_err / max(float(gt_mm), 1e-9) * 100.0
            checks.append(
                VerificationEdge(
                    name=name,
                    axis=axis,  # type: ignore[arg-type]
                    gt_mm=round(float(gt_mm), 2),
                    pred_mm=round(float(pred_mm), 2),
                    abs_err_mm=round(abs_err, 2),
                    rel_err_pct=round(rel_err, 2),
                    passed=rel_err <= pass_thr_pct,
                )
            )

    return _finalize_calibration(
        method="a4_2d",
        s_main=s_main,
        sx=s_long,
        sy=s_short,
        sz=s_main,
        aniso_pct=aniso_pct,
        aniso_alert=aniso_pct > 2.5,
        note="使用地面 A4 纸 (297×210 mm) 2D 基线换算，Z 轴未独立标定；验算边为独立柜格内径",
        checks=checks,
    )


def _finalize_calibration(
    method: str,
    s_main: float,
    sx: float,
    sy: float,
    sz: float,
    aniso_pct: float,
    aniso_alert: bool,
    note: str,
    checks: list[VerificationEdge],
) -> ScaleCalibration:
    mae = max_ae = rmse = mre = pass_rate = None
    if checks:
        abs_errs = [c.abs_err_mm for c in checks]
        rel_errs = [c.rel_err_pct for c in checks]
        mae = round(float(np.mean(abs_errs)), 2)
        max_ae = round(float(np.max(abs_errs)), 2)
        rmse = round(math.sqrt(float(np.mean([e * e for e in abs_errs]))), 2)
        mre = round(float(np.mean(rel_errs)), 2)
        pass_rate = round(sum(1 for c in checks if c.passed) / len(checks) * 100.0, 1)

    return ScaleCalibration(
        method=method,  # type: ignore[arg-type]
        scale_mm_per_unit=round(s_main, 4),
        s_x=round(sx, 4),
        s_y=round(sy, 4),
        s_z=round(sz, 4),
        anisotropy_pct=round(aniso_pct, 2),
        anisotropy_alert=aniso_alert,
        calibration_edges_note=note,
        mae_mm=mae,
        max_abs_err_mm=max_ae,
        rmse_mm=rmse,
        mre_pct=mre,
        pass_rate_2pct=pass_rate,
        independent_checks=checks,
    )
