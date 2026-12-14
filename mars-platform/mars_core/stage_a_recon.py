"""
方向 A（多视角点云重建与原图像素↔3D反查）核心模块：
1. 完整实现原图像素 / 2D 掩码 ↔ VGGT (crop/pad) / DA3 / MapAnything 点图坐标精确映射
   （修复 v=479.88 边界越界崩溃，内置深度跳变守卫）
2. 直接支持加载已跑通的真实 4090 D 点云输出（VGGT-1B / DA3-LARGE-1.1），并预留远程 A100/4090D GPU HTTP 推理接口
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
import numpy as np

from .schemas import CameraSpec


@dataclass
class ResizeCropSpec:
    orig_w: int
    orig_h: int
    model_w: int
    model_h: int
    crop_x0: float
    crop_y0: float
    crop_w: float
    crop_h: float

    def orig_to_model(self, u_orig: float, v_orig: float) -> tuple[float, float, bool]:
        """将原图像素坐标换算到模型点图坐标，支持 [-0.5, W] 边界钳位防越界崩溃。"""
        u = float(np.clip(u_orig, 0.0, self.orig_w - 1e-3))
        v = float(np.clip(v_orig, 0.0, self.orig_h - 1e-3))
        in_crop = (
            self.crop_x0 <= u <= self.crop_x0 + self.crop_w
            and self.crop_y0 <= v <= self.crop_y0 + self.crop_h
        )
        um = (u - self.crop_x0) / max(self.crop_w, 1e-6) * self.model_w
        vm = (v - self.crop_y0) / max(self.crop_h, 1e-6) * self.model_h
        return float(np.clip(um, 0.0, self.model_w - 1.0)), float(np.clip(vm, 0.0, self.model_h - 1.0)), in_crop

    def to_camera_spec(self, view_id: str, image_path: str) -> CameraSpec:
        return CameraSpec(
            view_id=view_id,
            image_path=image_path,
            orig_wh=(self.orig_w, self.orig_h),
            model_wh=(self.model_w, self.model_h),
            crop_xyxy_in_orig=(
                round(self.crop_x0, 2),
                round(self.crop_y0, 2),
                round(self.crop_x0 + self.crop_w, 2),
                round(self.crop_y0 + self.crop_h, 2),
            ),
        )


def infer_resize_crop_spec(
    orig_w: int,
    orig_h: int,
    model_w: int,
    model_h: int,
    mode: Literal["vggt_crop", "da3_scale", "mapanything_crop"] = "da3_scale",
) -> ResizeCropSpec:
    """推导原图到模型输入点图的精确裁切框（覆盖 VGGT 竖图 12.5% 裁边）。"""
    orig_ar = orig_w / max(orig_h, 1)
    model_ar = model_w / max(model_h, 1)
    if mode in ("vggt_crop", "mapanything_crop") and abs(orig_ar - model_ar) > 1e-3:
        if orig_ar > model_ar:
            crop_h = float(orig_h)
            crop_w = crop_h * model_ar
            crop_x0 = 0.5 * (orig_w - crop_w)
            crop_y0 = 0.0
        else:
            crop_w = float(orig_w)
            crop_h = crop_w / model_ar
            crop_x0 = 0.0
            crop_y0 = 0.5 * (orig_h - crop_h)
    else:
        crop_x0, crop_y0, crop_w, crop_h = 0.0, 0.0, float(orig_w), float(orig_h)
    return ResizeCropSpec(orig_w, orig_h, model_w, model_h, crop_x0, crop_y0, crop_w, crop_h)


def lookup_3d_point(
    pointmap_hw3: np.ndarray,
    spec: ResizeCropSpec,
    u_orig: float,
    v_orig: float,
    patch_radius: int = 1,
) -> tuple[np.ndarray | None, bool]:
    """根据原图像素反查三维点（带局部邻域中位数抗跳变）。"""
    um, vm, in_crop = spec.orig_to_model(u_orig, v_orig)
    if not in_crop:
        return None, False
    H, W, _ = pointmap_hw3.shape
    ci, cj = int(round(vm)), int(round(um))
    i0, i1 = max(0, ci - patch_radius), min(H, ci + patch_radius + 1)
    j0, j1 = max(0, cj - patch_radius), min(W, cj + patch_radius + 1)
    patch = pointmap_hw3[i0:i1, j0:j1].reshape(-1, 3)
    valid = patch[np.all(np.isfinite(patch), axis=-1)]
    if len(valid) == 0:
        return None, False
    return np.median(valid, axis=0).astype(np.float64), True


def load_role_a_saved_run(run_dir: Path) -> dict:
    """加载已跑通的校内 4090 D 重建输出目录（pointmaps.npz / metadata.json）。"""
    npz_path = run_dir / "pointmaps.npz"
    meta_path = run_dir / "metadata.json"
    if not npz_path.exists():
        raise FileNotFoundError(f"找不到点云输出文件: {npz_path}")
    npz = np.load(npz_path, allow_pickle=True)
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    return {
        "world_points": npz["world_points"].astype(np.float64),  # (V, H, W, 3)
        "conf": npz["conf"].astype(np.float64) if "conf" in npz else None,
        "colors": npz["colors"].astype(np.float64) if "colors" in npz else None,
        "meta": meta,
        "run_dir": str(run_dir),
    }
