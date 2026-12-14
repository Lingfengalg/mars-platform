#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""01_colab_recon_stress_test.py — MARS Colab GPU Multi-Model 3D Reconstruction Stress Test.

Batch-evaluates 3D reconstruction candidates across standardized multi-view scenes on Colab GPU:
  - vggt_crop          : facebook/VGGT-1B (mode="crop")
  - da3_large          : depth-anything/DA3-LARGE-1.1 (default camera decoder)
  - da3_large_raypose  : depth-anything/DA3-LARGE-1.1 (use_ray_pose=True, reuses loaded weights)
  - da3_giant          : depth-anything/DA3-GIANT-1.1 (--include-giant, or auto-enabled if VRAM >= 22GB)
  - mapanything        : facebook/map-anything-apache (metric estimation)

Per (scene, model), computes and logs:
  1. Inference latency, peak VRAM (GB), raw & filtered point counts.
  2. Flying-point & side-view curtain artifact ratios BEFORE and AFTER confidence quantile filtering.
  3. Sim(3) alignment against GT point cloud/depth -> Chamfer Distance (mm), RMSE (mm), RANSAC plane residual.
  4. 120x90x60 mm Tri-Arm Calibration Rig per-axis scale consistency (s_X, s_Y, s_Z, anisotropy %)
     and strictly independent cabinet verification edge errors (width / height / depth).
  5. End-to-end CAD OBB fitting via `l2_obb.py` (pure numpy) on extracted per-item clouds.
  6. Exports PLY / NPZ + summary CSV/JSON + per-scene 3-view orthographic comparison PNGs.

Any single-model or single-scene failure is isolated and recorded without interrupting the batch.

Examples:
    python 01_colab_recon_stress_test.py --bench-dir ./benchmarks --out-dir ./results_recon
    python 01_colab_recon_stress_test.py --bench-dir ./benchmarks --out-dir ./results_recon --include-giant
    python 01_colab_recon_stress_test.py --bench-dir ./benchmarks_smoke --out-dir ./results_smoke --dry-run-gt
"""

from __future__ import annotations

import argparse
import csv
import gc
import importlib.util
import inspect
import json
import os
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import numpy as np
from PIL import Image, ImageDraw, ImageOps

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


# ---------------------------------------------------------------------------
# Dynamic `l2_obb.py` Loader (with Faithful Pure-NumPy Fallback)
# ---------------------------------------------------------------------------
def _load_l2_obb_module(explicit_path: str = ""):
    """Load the team's pure-numpy `l2_obb.py` if present; otherwise return embedded fallback."""
    here = Path(__file__).resolve().parent
    candidates = []
    if explicit_path:
        candidates.append(Path(explicit_path))
    candidates.extend([
        here / "l2_obb.py",
        here.parent / "mars_cad_c_delivery" / "01_点云转CAD" / "l2_obb.py",
        here.parent.parent / "integration_lab" / "mars_cad_c_delivery" / "01_点云转CAD" / "l2_obb.py",
    ])
    for cand in candidates:
        if cand.is_file():
            spec = importlib.util.spec_from_file_location("mars_l2_obb", str(cand))
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                print(f"[INFO] Loaded live l2_obb.py from: {cand}")
                return mod
    print("[INFO] External l2_obb.py not found; using embedded pure-numpy fallback (identical API).")
    return _FallbackL2OBB()


class _FallbackL2OBB:
    """Faithful minimal pure-numpy mirror of `l2_obb.fit_obb` for standalone Colab uploads."""

    @staticmethod
    def _voxel_downsample(pts: np.ndarray, voxel: float) -> np.ndarray:
        keys = np.floor(pts / voxel).astype(np.int64)
        uniq, inv = np.unique(keys, axis=0, return_inverse=True)
        sums = np.zeros((len(uniq), 3), dtype=np.float64)
        np.add.at(sums, inv, pts)
        counts = np.bincount(inv, minlength=len(uniq)).astype(np.float64)
        return sums / counts[:, None]

    @staticmethod
    def _pca_axes(pts: np.ndarray):
        c = pts.mean(axis=0)
        X = pts - c
        cov = X.T @ X / max(len(X) - 1, 1)
        w, V = np.linalg.eigh(cov)
        order = np.argsort(w)[::-1]
        return c, V[:, order], w[order]

    @staticmethod
    def _snap_to_world(axes: np.ndarray, tol_deg: float = 10.0):
        tol = np.cos(np.deg2rad(tol_deg))
        out = axes.copy()
        used, devs = set(), []
        for i in range(3):
            v = axes[:, i]
            j = int(np.argmax(np.abs(v)))
            cos_dev = abs(v[j])
            devs.append(float(np.degrees(np.arccos(np.clip(cos_dev, -1.0, 1.0)))))
            if cos_dev < tol or j in used:
                return axes, False, devs
            e = np.zeros(3)
            e[j] = 1.0 if v[j] >= 0 else -1.0
            out[:, i] = e
            used.add(j)
        if np.linalg.det(out) < 0:
            out[:, 2] *= -1
        return out, True, devs

    def fit_obb(self, points, voxel=None, snap_deg=10.0, min_points=20, unit_name="mm", clean=True, refine=True):
        pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        pts = pts[np.isfinite(pts).all(axis=1)]
        res: dict[str, Any] = {"ok": False, "reason": "", "warnings": [], "unit": unit_name, "quality": {}}
        if len(pts) < min_points:
            res["reason"] = f"点数不足（{len(pts)} < {min_points}）"
            return res
        diag = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
        if diag <= 0:
            res["reason"] = "所有点重合"
            return res
        if voxel is None:
            voxel = max(diag / 200.0, 1e-6)
        work = pts
        if clean and len(work) > min_points * 2:
            # Fast statistical radial trim
            med = np.median(work, axis=0)
            mad = np.median(np.abs(work - med), axis=0) + 1e-6
            keep = np.all(np.abs(work - med) <= 4.5 * mad, axis=1)
            if keep.sum() >= min_points:
                work = work[keep]
        work_ds = self._voxel_downsample(work, voxel)
        center, axes, _ = self._pca_axes(work_ds)
        axes_s, snapped, devs = self._snap_to_world(axes, snap_deg)

        def ext_along(ax):
            pr = (work_ds - center) @ ax
            lo, hi = pr.min(axis=0), pr.max(axis=0)
            return hi - lo, center + ax @ ((lo + hi) / 2.0)

        ext_p, c_p = ext_along(axes_s)
        ext_w, c_w = ext_along(np.eye(3))
        if np.prod(ext_w) < np.prod(ext_p) * 0.98:
            axes_s, extents, new_center = np.eye(3), ext_w, c_w
            snapped = True
        else:
            extents, new_center = ext_p, c_p

        refined = False
        if refine:
            rel = (work - new_center) @ axes_s
            lo_q = np.quantile(rel, 0.02, axis=0)
            hi_q = np.quantile(rel, 0.98, axis=0)
            extents = hi_q - lo_q
            new_center = new_center + axes_s @ ((hi_q + lo_q) / 2.0)
            refined = True

        dims_world = None
        if snapped:
            order = [int(np.argmax(np.abs(axes_s[:, i]))) for i in range(3)]
            dims_world = {a: float(extents[order.index(k)]) for k, a in enumerate("XYZ")}

        res.update({
            "ok": True,
            "center": new_center,
            "axes": axes_s,
            "extents": extents,
            "dims_world": dims_world,
            "snapped": snapped,
            "quality": {"n_points": int(len(pts)), "n_used": int(len(work)), "refined": refined, "axis_dev_deg": devs},
        })
        return res


# ---------------------------------------------------------------------------
# IO & Pixel <-> 3D Mapping Helpers (aligned with Role A `common_io.py`)
# ---------------------------------------------------------------------------
def load_exif_rgb(path: Path) -> tuple[Image.Image, dict[str, Any]]:
    with Image.open(path) as raw:
        raw_w, raw_h = raw.size
        exif = raw.getexif()
        orientation = int(exif.get(274, 1)) if exif else 1
        img = ImageOps.exif_transpose(raw).convert("RGB")
    orig_w, orig_h = img.size
    return img, {
        "filename": path.name,
        "path": str(path.resolve()),
        "raw_w": raw_w,
        "raw_h": raw_h,
        "exif_orientation": orientation,
        "orig_w": orig_w,
        "orig_h": orig_h,
    }


def orig_pixel_to_model_pixel(u_orig: float, v_orig: float, img_meta: dict[str, Any]) -> tuple[float, float]:
    u_m = u_orig * float(img_meta["scale_x"]) - float(img_meta.get("crop_x", 0.0))
    v_m = v_orig * float(img_meta["scale_y"]) - float(img_meta.get("crop_y", 0.0))
    return u_m, v_m


def lookup_3d_point(
    world_points_view: np.ndarray,
    conf_view: np.ndarray,
    u_model: float,
    v_model: float,
    patch_radius: int = 1,
) -> tuple[np.ndarray, float] | None:
    h, w, _ = world_points_view.shape
    cx, cy = int(round(u_model)), int(round(v_model))
    if not (0 <= cx < w and 0 <= cy < h):
        return None
    x0, x1 = max(0, cx - patch_radius), min(w, cx + patch_radius + 1)
    y0, y1 = max(0, cy - patch_radius), min(h, cy + patch_radius + 1)
    pts_patch = world_points_view[y0:y1, x0:x1].reshape(-1, 3)
    conf_patch = conf_view[y0:y1, x0:x1].reshape(-1)
    valid = np.isfinite(pts_patch).all(axis=1) & np.isfinite(conf_patch)
    if not valid.any():
        return None
    pts_v = pts_patch[valid]
    conf_v = conf_patch[valid]
    med_c = float(np.median(conf_v))
    top = conf_v >= med_c
    return np.median(pts_v[top], axis=0).astype(np.float64), float(np.mean(conf_v[top]))


def write_ply_ascii(path: Path, xyz: np.ndarray, rgb: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    xyz = np.asarray(xyz, dtype=np.float32).reshape(-1, 3)
    rgb = np.clip(np.asarray(rgb, dtype=np.int32).reshape(-1, 3), 0, 255)
    n = len(xyz)
    with path.open("w", encoding="utf-8") as f:
        f.write(
            "ply\nformat ascii 1.0\n"
            f"element vertex {n}\n"
            "property float x\nproperty float y\nproperty float z\n"
            "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        )
        for (x, y, z), (r, g, b) in zip(xyz, rgb):
            f.write(f"{x:.6f} {y:.6f} {z:.6f} {r} {g} {b}\n")


def read_ply_xyz(path: Path, max_points: int = 80000) -> np.ndarray:
    """Minimal ASCII/binary PLY vertex reader."""
    with path.open("rb") as f:
        fmt = "ascii"
        n_verts = 0
        props: list[tuple[str, str]] = []
        in_v = False
        while True:
            raw = f.readline()
            if not raw:
                break
            line = raw.decode("ascii", errors="ignore").strip()
            if line.startswith("format "):
                fmt = line.split()[1]
            elif line.startswith("element "):
                parts = line.split()
                in_v = parts[1] == "vertex"
                if in_v:
                    n_verts = int(parts[2])
            elif line.startswith("property ") and in_v:
                parts = line.split()
                if parts[1] != "list":
                    props.append((parts[1], parts[2]))
            elif line == "end_header":
                break
        if n_verts <= 0:
            return np.zeros((0, 3), dtype=np.float64)
        if fmt == "ascii":
            pts = np.empty((n_verts, 3), dtype=np.float64)
            names = [p[1] for p in props]
            ix = names.index("x") if "x" in names else 0
            iy = names.index("y") if "y" in names else 1
            iz = names.index("z") if "z" in names else 2
            for i in range(n_verts):
                toks = f.readline().decode("ascii", errors="ignore").split()
                pts[i] = (float(toks[ix]), float(toks[iy]), float(toks[iz]))
        else:
            tmap = {
                "char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1",
                "short": "<i2", "int16": "<i2", "ushort": "<u2", "uint16": "<u2",
                "int": "<i4", "int32": "<i4", "uint": "<u4", "uint32": "<u4",
                "float": "<f4", "float32": "<f4", "double": "<f8", "float64": "<f8",
            }
            dt = np.dtype([(nm, tmap.get(tp, "<f4")) for tp, nm in props])
            arr = np.frombuffer(f.read(n_verts * dt.itemsize), dtype=dt, count=n_verts)
            pts = np.stack([arr["x"], arr["y"], arr["z"]], axis=-1).astype(np.float64)
    pts = pts[np.isfinite(pts).all(axis=1)]
    if len(pts) > max_points:
        pts = pts[np.linspace(0, len(pts) - 1, max_points, dtype=int)]
    return pts


def infer_vggt_transform(orig_w: int, orig_h: int, model_w: int, model_h: int, mode: str = "crop") -> dict[str, float]:
    if mode == "pad":
        s = min(model_w / orig_w, model_h / orig_h)
        return {"scale_x": s, "scale_y": s, "crop_x": -(model_w - orig_w * s) / 2.0, "crop_y": -(model_h - orig_h * s) / 2.0}
    scale_x = model_w / orig_w
    unclipped_h = round(orig_h * scale_x / 14.0) * 14.0
    scale_y = unclipped_h / orig_h
    crop_y = max(0.0, (unclipped_h - model_h) / 2.0)
    return {"scale_x": scale_x, "scale_y": scale_y, "crop_x": 0.0, "crop_y": crop_y}


def infer_resize_or_crop(orig_w: int, orig_h: int, model_w: int, model_h: int) -> dict[str, float]:
    ar_orig = orig_w / orig_h
    ar_model = model_w / model_h
    if abs(ar_orig - ar_model) / ar_orig < 0.03:
        return {"scale_x": model_w / orig_w, "scale_y": model_h / orig_h, "crop_x": 0.0, "crop_y": 0.0}
    if ar_orig > ar_model:
        s = model_h / orig_h
        return {"scale_x": s, "scale_y": s, "crop_x": max(0.0, (orig_w * s - model_w) / 2.0), "crop_y": 0.0}
    s = model_w / orig_w
    return {"scale_x": s, "scale_y": s, "crop_x": 0.0, "crop_y": max(0.0, (orig_h * s - model_h) / 2.0)}


def unproject_da3_to_world(depth: np.ndarray, intrinsics: np.ndarray, extrinsics: np.ndarray) -> np.ndarray:
    """Identical to role_a_recon/scripts/run_da3_full.py."""
    n, h, w = depth.shape
    uu, vv = np.meshgrid(np.arange(w, dtype=np.float64), np.arange(h, dtype=np.float64))
    pix_hom = np.stack([uu, vv, np.ones_like(uu)], axis=-1).reshape(-1, 3)
    world_pts = np.empty((n, h, w, 3), dtype=np.float32)
    for i in range(n):
        K_inv = np.linalg.inv(intrinsics[i].astype(np.float64))
        d_flat = depth[i].reshape(-1, 1).astype(np.float64)
        cam_pts = (pix_hom @ K_inv.T) * d_flat
        ext = extrinsics[i].astype(np.float64)
        R, t = ext[:3, :3], ext[:3, 3]
        w_pts = (cam_pts - t[None, :]) @ R
        world_pts[i] = w_pts.reshape(h, w, 3).astype(np.float32)
    return world_pts


# ---------------------------------------------------------------------------
# Geometry & Quality Metrics: Flyers/Curtains, Sim(3), Plane Residual, Tri-Arm
# ---------------------------------------------------------------------------
def compute_curtain_and_flyer_ratios(
    world_points: np.ndarray,
    valid_mask: np.ndarray,
    rng: np.random.Generator,
) -> dict[str, float]:
    """Quantify side-view curtain smears (depth-jump webs) & isolated 3D flying points."""
    n_valid = int(valid_mask.sum())
    if n_valid < 50:
        return {"curtain_pct": 100.0, "flyer_pct": 100.0, "artifact_total_pct": 100.0}

    pts = world_points[valid_mask].astype(np.float64)
    q05 = np.quantile(pts, 0.05, axis=0)
    q95 = np.quantile(pts, 0.95, axis=0)
    robust_diag = float(np.linalg.norm(q95 - q05))
    if robust_diag <= 1e-9:
        return {"curtain_pct": 0.0, "flyer_pct": 0.0, "artifact_total_pct": 0.0}

    # 1. Curtain / stretched depth-discontinuity pixels in per-view image grid
    curtain_mask = np.zeros_like(valid_mask, dtype=bool)
    step_samples = []
    for v in range(world_points.shape[0]):
        wp_v = world_points[v].astype(np.float64)
        vm_v = valid_mask[v]
        dx = np.linalg.norm(wp_v[:, 1:] - wp_v[:, :-1], axis=-1)
        dy = np.linalg.norm(wp_v[1:, :] - wp_v[:-1, :], axis=-1)
        mx = vm_v[:, 1:] & vm_v[:, :-1]
        my = vm_v[1:, :] & vm_v[:-1, :]
        if mx.any():
            step_samples.append(dx[mx][::max(1, int(mx.sum()) // 2000)])
        if my.any():
            step_samples.append(dy[my][::max(1, int(my.sum()) // 2000)])

    if step_samples:
        med_step = float(np.median(np.concatenate(step_samples)))
    else:
        med_step = robust_diag / 200.0
    jump_thr = max(6.5 * med_step, 0.035 * robust_diag)

    for v in range(world_points.shape[0]):
        wp_v = world_points[v].astype(np.float64)
        vm_v = valid_mask[v]
        dx = np.linalg.norm(wp_v[:, 1:] - wp_v[:, :-1], axis=-1)
        dy = np.linalg.norm(wp_v[1:, :] - wp_v[:-1, :], axis=-1)
        mx = vm_v[:, 1:] & vm_v[:, :-1] & (dx > jump_thr)
        my = vm_v[1:, :] & vm_v[:-1, :] & (dy > jump_thr)
        curtain_mask[v, :, 1:] |= mx
        curtain_mask[v, :, :-1] |= mx
        curtain_mask[v, 1:, :] |= my
        curtain_mask[v, :-1, :] |= my
    curtain_mask &= valid_mask
    curtain_pct = float(curtain_mask.sum()) / n_valid * 100.0

    # 2. Spatial flying points (far IQR outliers + low-density isolated voxels on a 25k subsample)
    q01 = np.quantile(pts, 0.01, axis=0)
    q99 = np.quantile(pts, 0.99, axis=0)
    iqr = np.maximum(q95 - q05, 1e-6)
    out_bbox = np.any((pts < (q01 - 0.6 * iqr)) | (pts > (q99 + 0.6 * iqr)), axis=1)

    sub_n = min(len(pts), 25000)
    sub_idx = rng.choice(len(pts), sub_n, replace=False) if len(pts) > sub_n else np.arange(len(pts))
    sub_pts = pts[sub_idx]
    voxel = max(robust_diag / 45.0, 1e-6)
    keys = np.floor(sub_pts / voxel).astype(np.int64)
    _, inv, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    isolated = counts[inv] <= 2
    flyer_sub = out_bbox[sub_idx] | isolated
    flyer_pct = float(flyer_sub.mean()) * 100.0

    # Union estimate on subsample
    curt_sub = curtain_mask[valid_mask][sub_idx]
    total_pct = float((flyer_sub | curt_sub).mean()) * 100.0
    return {
        "curtain_pct": round(curtain_pct, 3),
        "flyer_pct": round(flyer_pct, 3),
        "artifact_total_pct": round(total_pct, 3),
    }


def umeyama_sim3(src: np.ndarray, dst: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
    """Closed-form Umeyama Sim(3): dst ~= s * (src @ R.T) + t."""
    src = np.asarray(src, dtype=np.float64)
    dst = np.asarray(dst, dtype=np.float64)
    mu_s = src.mean(axis=0)
    mu_d = dst.mean(axis=0)
    X = src - mu_s
    Y = dst - mu_d
    var_s = float((X * X).sum() / len(src))
    if var_s < 1e-12:
        return 1.0, np.eye(3), mu_d - mu_s
    cov = (Y.T @ X) / len(src)
    U, D, Vt = np.linalg.svd(cov)
    S = np.eye(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        S[2, 2] = -1.0
    R = U @ S @ Vt
    scale = float(np.trace(np.diag(D) @ S) / var_s)
    t = mu_d - scale * (R @ mu_s)
    return scale, R, t


def apply_sim3(pts: np.ndarray, s: float, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    return (s * (pts @ R.T)) + t[None, :]


def robust_sim3_correspondences(src: np.ndarray, dst: np.ndarray, iters: int = 4) -> tuple[float, np.ndarray, np.ndarray]:
    """Iteratively trimmed Umeyama Sim(3) rejecting top outlier residuals."""
    s, R, t = umeyama_sim3(src, dst)
    for frac in (0.90, 0.80, 0.75, 0.75)[:iters]:
        pred = apply_sim3(src, s, R, t)
        err = np.linalg.norm(pred - dst, axis=1)
        thr = float(np.quantile(err, frac))
        keep = err <= max(thr, 1e-6)
        if keep.sum() >= 30:
            s, R, t = umeyama_sim3(src[keep], dst[keep])
    return s, R, t


def chunked_nn_distances(a: np.ndarray, b: np.ndarray, chunk: int = 512) -> tuple[np.ndarray, np.ndarray]:
    """Compute nearest-neighbor Euclidean distances and indices from a -> b in pure numpy."""
    dists = np.empty(len(a), dtype=np.float64)
    idxs = np.empty(len(a), dtype=np.int64)
    b_norm2 = np.sum(b * b, axis=1)[None, :]
    for i in range(0, len(a), chunk):
        ac = a[i:i + chunk]
        ac_norm2 = np.sum(ac * ac, axis=1)[:, None]
        d2 = np.maximum(ac_norm2 + b_norm2 - 2.0 * (ac @ b.T), 0.0)
        j = np.argmin(d2, axis=1)
        idxs[i:i + chunk] = j
        dists[i:i + chunk] = np.sqrt(d2[np.arange(len(ac)), j])
    return dists, idxs


def sim3_icp_unaligned(src: np.ndarray, dst: np.ndarray, rng: np.random.Generator, iters: int = 12) -> tuple[float, np.ndarray, np.ndarray]:
    """Coarse PCA + trimmed Sim(3)-ICP for unaligned GT laser scans (e.g., ETH3D)."""
    s_sub = src[rng.choice(len(src), min(len(src), 3000), replace=False)]
    d_sub = dst[rng.choice(len(dst), min(len(dst), 4000), replace=False)]

    # Initial scale from robust bounding extents + PCA orientation tests (8 sign flips)
    s0 = float(np.linalg.norm(np.quantile(d_sub, 0.95, 0) - np.quantile(d_sub, 0.05, 0))) / max(
        float(np.linalg.norm(np.quantile(s_sub, 0.95, 0) - np.quantile(s_sub, 0.05, 0))), 1e-6
    )
    mu_s, mu_d = np.median(s_sub, axis=0), np.median(d_sub, axis=0)
    _, Vs = np.linalg.eigh(np.cov((s_sub - mu_s).T))
    _, Vd = np.linalg.eigh(np.cov((d_sub - mu_d).T))
    Vs, Vd = Vs[:, ::-1], Vd[:, ::-1]

    best_score = np.inf
    best_pose = (s0, np.eye(3), mu_d - s0 * mu_s)
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            for sz in (-1.0, 1.0):
                S = np.diag([sx, sy, sz])
                R0 = Vd @ S @ Vs.T
                if np.linalg.det(R0) < 0:
                    continue
                t0 = mu_d - s0 * (R0 @ mu_s)
                aligned = apply_sim3(s_sub[:800], s0, R0, t0)
                dist, _ = chunked_nn_distances(aligned, d_sub[:2000])
                sc = float(np.median(dist))
                if sc < best_score:
                    best_score = sc
                    best_pose = (s0, R0, t0)

    s, R, t = best_pose
    for _ in range(iters):
        cur = apply_sim3(s_sub, s, R, t)
        dist, idx = chunked_nn_distances(cur, d_sub)
        thr = float(np.quantile(dist, 0.75))
        keep = dist <= max(thr, 1e-6)
        if keep.sum() < 40:
            break
        s, R, t = umeyama_sim3(s_sub[keep], d_sub[idx[keep]])
    return s, R, t


def compute_chamfer_and_rmse(pred_mm: np.ndarray, gt_mm: np.ndarray, rng: np.random.Generator, n_sample: int = 4000) -> dict[str, float]:
    """Symmetric Chamfer Distance (mean p->g + g->p) and RMSE in mm within GT ROI bounds."""
    # Crop predicted points to GT bounding box padded by 10% (min 50mm) for fair partial-scan eval (e.g. ETH3D)
    g_lo = gt_mm.min(axis=0)
    g_hi = gt_mm.max(axis=0)
    pad = np.maximum(0.10 * (g_hi - g_lo), 50.0)
    in_roi = np.all((pred_mm >= g_lo - pad) & (pred_mm <= g_hi + pad), axis=1)
    pred_eval = pred_mm[in_roi] if in_roi.sum() >= 100 else pred_mm

    p = pred_eval[rng.choice(len(pred_eval), min(len(pred_eval), n_sample), replace=False)]
    g = gt_mm[rng.choice(len(gt_mm), min(len(gt_mm), n_sample), replace=False)]
    d_p2g, _ = chunked_nn_distances(p, g)
    d_g2p, _ = chunked_nn_distances(g, p)
    p2g_mean = float(d_p2g.mean())
    g2p_mean = float(d_g2p.mean())
    p2g_rmse = float(np.sqrt(np.mean(d_p2g ** 2)))
    g2p_rmse = float(np.sqrt(np.mean(d_g2p ** 2)))
    return {
        "pred2gt_mean_mm": round(p2g_mean, 2),
        "gt2pred_mean_mm": round(g2p_mean, 2),
        "sim3_chamfer_mm": round(0.5 * (p2g_mean + g2p_mean), 2),
        "sim3_rmse_mm": round(0.5 * (p2g_rmse + g2p_rmse), 2),
    }


def compute_plane_residuals(pts: np.ndarray, rng: np.random.Generator, max_planes: int = 6) -> dict[str, float]:
    """Greedy RANSAC plane residual analysis (aligned with demo/tools/plane_consistency.py)."""
    if len(pts) < 300:
        return {"plane_count": 0, "plane_resid_mm": np.nan, "plane_resid_ratio_pct": np.nan}
    sub = pts[rng.choice(len(pts), min(len(pts), 15000), replace=False)]
    scale = float(np.ptp(sub, axis=0).max())
    if scale <= 1e-9:
        return {"plane_count": 0, "plane_resid_mm": np.nan, "plane_resid_ratio_pct": np.nan}
    thresh = 0.012 * scale
    rem = sub.copy()
    resids = []
    for _ in range(max_planes):
        if len(rem) < max(200, int(0.04 * len(sub))):
            break
        best = None
        for _ in range(250):
            p = rem[rng.choice(len(rem), 3, replace=False)]
            n = np.cross(p[1] - p[0], p[2] - p[0])
            norm = float(np.linalg.norm(n))
            if norm < 1e-12:
                continue
            n /= norm
            d = -float(n @ p[0])
            m = np.abs(rem @ n + d) < thresh
            cnt = int(m.sum())
            if best is None or cnt > best[0]:
                best = (cnt, m)
        if best is None or best[0] < max(100, int(0.03 * len(sub))):
            break
        inliers = rem[best[1]]
        c = inliers.mean(axis=0)
        _, _, vt = np.linalg.svd(inliers - c, full_matrices=False)
        n_fit = vt[-1]
        resid = float(((inliers - c) @ n_fit).std())
        resids.append(resid)
        rem = rem[~best[1]]
    if not resids:
        return {"plane_count": 0, "plane_resid_mm": np.nan, "plane_resid_ratio_pct": np.nan}
    med_r = float(np.median(resids))
    return {
        "plane_count": len(resids),
        "plane_resid_mm": round(med_r, 3),
        "plane_resid_ratio_pct": round(med_r / scale * 100.0, 4),
    }


def evaluate_tri_calib_and_verify_edges(
    wp: np.ndarray,
    conf: np.ndarray,
    preprocess_records: list[dict[str, Any]],
    gt_meta: dict[str, Any],
    units: str,
) -> dict[str, Any]:
    """Evaluate 120x90x60 mm tri-arm per-axis scale consistency & independent cabinet edges."""
    out: dict[str, Any] = {
        "tri_s_x": "", "tri_s_y": "", "tri_s_z": "", "tri_s_fused": "",
        "tri_anisotropy_pct": "", "corner_crossview_err_pct": "",
        "verify_width_err_mm": "", "verify_width_err_pct": "",
        "verify_height_err_mm": "", "verify_height_err_pct": "",
        "verify_depth_err_mm": "", "verify_depth_err_pct": "",
        "verify_mean_err_pct": "", "raw_metric_width_err_pct": "",
    }
    if not gt_meta.get("has_tri_calib") or "projections_px" not in gt_meta:
        return out

    img_idx = {r["filename"]: (i, r) for i, r in enumerate(preprocess_records)}
    proj = gt_meta["projections_px"]
    tri_gt = gt_meta["tri_calib_gt_mm"]
    ver_gt = gt_meta["verification_edges_gt_mm"]

    def fuse_landmark(name: str) -> tuple[np.ndarray | None, list[np.ndarray]]:
        pts = []
        for fn, (idx, rec) in img_idx.items():
            entry = proj.get(fn, {}).get(name)
            if not entry or entry.get("uv") is None or not entry.get("visible", True):
                continue
            u, v = entry["uv"]
            um, vm = orig_pixel_to_model_pixel(u, v, rec)
            hit = lookup_3d_point(wp[idx], conf[idx], um, vm, patch_radius=1)
            if hit is not None:
                pts.append(hit[0])
        if not pts:
            return None, []
        arr = np.stack(pts, axis=0)
        return np.median(arr, axis=0), pts

    p_o, _ = fuse_landmark("tri_origin")
    arm_pairs = [
        ("X", "tri_x_start", "tri_x_tip"),
        ("Y", "tri_y_start", "tri_y_tip"),
        ("Z", "tri_z_start", "tri_z_tip"),
    ]
    s_vals = {}
    for axis_key, start_name, tip_name in arm_pairs:
        p_start, _ = fuse_landmark(start_name)
        if p_start is None:
            p_start = p_o
        p_tip, _ = fuse_landmark(tip_name)
        if p_start is not None and p_tip is not None:
            dist = float(np.linalg.norm(p_tip - p_start))
            if dist > 1e-6:
                s_vals[axis_key] = float(tri_gt[axis_key]) / dist

    if len(s_vals) < 2:
        return out

    s_arr = np.array(list(s_vals.values()), dtype=np.float64)
    s_fused = float(np.median(s_arr))
    aniso = float((s_arr.max() - s_arr.min()) / s_arr.mean() * 100.0)
    out["tri_s_x"] = round(s_vals["X"], 4) if "X" in s_vals else ""
    out["tri_s_y"] = round(s_vals["Y"], 4) if "Y" in s_vals else ""
    out["tri_s_z"] = round(s_vals["Z"], 4) if "Z" in s_vals else ""
    out["tri_s_fused"] = round(s_fused, 4)
    out["tri_anisotropy_pct"] = round(aniso, 2)

    # Strictly independent cabinet verification edges
    tl, tl_pts = fuse_landmark("cab_front_top_left")
    tr, tr_pts = fuse_landmark("cab_front_top_right")
    bl, _ = fuse_landmark("cab_front_bottom_left")
    btl, _ = fuse_landmark("cab_back_top_left")
    btr, _ = fuse_landmark("cab_back_top_right")
    msfl, _ = fuse_landmark("mid_shelf_front_left")
    msbl, _ = fuse_landmark("mid_shelf_back_left")
    msfr, _ = fuse_landmark("mid_shelf_front_right")
    msbr, _ = fuse_landmark("mid_shelf_back_right")

    rel_errs = []
    if tl is not None and tr is not None:
        w_cloud = float(np.linalg.norm(tl - tr))
        est_w = w_cloud * s_fused
        err_w = abs(est_w - ver_gt["cabinet_width"])
        err_w_pct = err_w / ver_gt["cabinet_width"] * 100.0
        out["verify_width_err_mm"] = round(err_w, 2)
        out["verify_width_err_pct"] = round(err_w_pct, 2)
        rel_errs.append(err_w_pct)

        # Cross-view corner consistency
        spreads = []
        for pts_list in (tl_pts, tr_pts):
            if len(pts_list) >= 2:
                spreads.append(float(np.linalg.norm(pts_list[0] - pts_list[1])))
        if spreads and w_cloud > 1e-6:
            out["corner_crossview_err_pct"] = round(max(spreads) / w_cloud * 100.0, 3)

        if units == "metric_est_m":
            raw_w_mm = w_cloud * 1000.0
            out["raw_metric_width_err_pct"] = round(abs(raw_w_mm - ver_gt["cabinet_width"]) / ver_gt["cabinet_width"] * 100.0, 2)

    if tl is not None and bl is not None:
        est_h = float(np.linalg.norm(tl - bl)) * s_fused
        err_h = abs(est_h - ver_gt["cabinet_height"])
        err_h_pct = err_h / ver_gt["cabinet_height"] * 100.0
        out["verify_height_err_mm"] = round(err_h, 2)
        out["verify_height_err_pct"] = round(err_h_pct, 2)
        rel_errs.append(err_h_pct)

    depth_pairs = [(tl, btl), (tr, btr), (msfl, msbl), (msfr, msbr)]
    depth_ests = [float(np.linalg.norm(a - b)) * s_fused for a, b in depth_pairs if a is not None and b is not None]
    if depth_ests:
        est_d = float(np.median(depth_ests))
        err_d = abs(est_d - ver_gt["cabinet_depth"])
        err_d_pct = err_d / ver_gt["cabinet_depth"] * 100.0
        out["verify_depth_err_mm"] = round(err_d, 2)
        out["verify_depth_err_pct"] = round(err_d_pct, 2)
        rel_errs.append(err_d_pct)

    if rel_errs:
        out["verify_mean_err_pct"] = round(float(np.mean(rel_errs)), 2)
    return out


# ---------------------------------------------------------------------------
# End-to-End `l2_obb.py` Verification on Reconstructed Item Clouds
# ---------------------------------------------------------------------------
def evaluate_l2_obb_end2end(
    l2_obb_mod,
    scene_id: str,
    model_tag: str,
    wp_aligned_mm: np.ndarray,
    valid_mask: np.ndarray,
    preprocess_records: list[dict[str, Any]],
    gt_npz: Any,
    gt_meta: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Lift each GT item's mask onto the reconstructed pointmap and fit OBB via l2_obb.py."""
    item_rows: list[dict[str, Any]] = []
    if gt_npz is None or "instance_masks" not in gt_npz or not gt_meta.get("instances"):
        return {
            "l2_obb_items_ok": "",
            "l2_obb_mean_rel_err_pct": "",
            "l2_obb_max_abs_err_mm": "",
            "l2_obb_refined_pct": "",
        }, item_rows

    inst_masks = gt_npz["instance_masks"]  # (N_gt, H_gt, W_gt)
    gt_names = [str(x) for x in gt_npz["image_names"]]
    gt_name_to_idx = {nm: i for i, nm in enumerate(gt_names)}

    n_views, hm, wm, _ = wp_aligned_mm.shape
    # Map each model pixel (u_m, v_m) back to original GT pixel to inherit exact GT instance label
    mapped_masks = np.zeros((n_views, hm, wm), dtype=np.int32)
    uu_m, vv_m = np.meshgrid(np.arange(wm, dtype=np.float64), np.arange(hm, dtype=np.float64))
    for vi, rec in enumerate(preprocess_records):
        g_idx = gt_name_to_idx.get(rec["filename"])
        if g_idx is None:
            continue
        gm = inst_masks[g_idx]
        hg, wg = gm.shape
        u_orig = np.round((uu_m + float(rec.get("crop_x", 0.0))) / max(float(rec["scale_x"]), 1e-9)).astype(np.int32)
        v_orig = np.round((vv_m + float(rec.get("crop_y", 0.0))) / max(float(rec["scale_y"]), 1e-9)).astype(np.int32)
        inside = (u_orig >= 0) & (u_orig < wg) & (v_orig >= 0) & (v_orig < hg)
        out_m = np.zeros((hm, wm), dtype=np.int32)
        out_m[inside] = gm[v_orig[inside], u_orig[inside]]
        mapped_masks[vi] = out_m

    rel_errs = []
    max_abs_errs = []
    ok_cnt = 0
    ref_cnt = 0
    total_items = len(gt_meta["instances"])

    for item in gt_meta["instances"]:
        iid = int(item["instance_id"])
        gt_dims = np.sort(np.asarray(item["gt_dims_mm"], dtype=np.float64))[::-1]
        if np.any(gt_dims <= 0):
            continue
        sel = (mapped_masks == iid) & valid_mask
        pts = wp_aligned_mm[sel].astype(np.float64)
        if len(pts) > 8000:
            pts = pts[np.linspace(0, len(pts) - 1, 8000, dtype=int)]

        res = l2_obb_mod.fit_obb(pts, unit_name="mm") if len(pts) >= 20 else {"ok": False, "reason": f"pts={len(pts)}"}
        if res.get("ok"):
            ok_cnt += 1
            if res.get("snapped") and res.get("dims_world"):
                d = res["dims_world"]
                est = np.sort([d["X"], d["Y"], d["Z"]])[::-1]
            else:
                est = np.sort(res["extents"])[::-1]
            err = est - gt_dims
            mean_rel = float(np.abs(err / gt_dims).mean() * 100.0)
            max_abs = float(np.abs(err).max())
            is_ref = bool(res.get("quality", {}).get("refined", False))
            if is_ref:
                ref_cnt += 1
            rel_errs.append(mean_rel)
            max_abs_errs.append(max_abs)
            item_rows.append({
                "scene_id": scene_id,
                "model": model_tag,
                "instance_id": iid,
                "name": item.get("name", ""),
                "shape": item.get("shape", ""),
                "n_pts": int(len(pts)),
                "ok": True,
                "refined": is_ref,
                "gt_lms_mm": f"{gt_dims[0]:.1f}x{gt_dims[1]:.1f}x{gt_dims[2]:.1f}",
                "est_lms_mm": f"{est[0]:.1f}x{est[1]:.1f}x{est[2]:.1f}",
                "mean_rel_err_pct": round(mean_rel, 2),
                "max_abs_err_mm": round(max_abs, 2),
                "reason": "",
            })
        else:
            item_rows.append({
                "scene_id": scene_id,
                "model": model_tag,
                "instance_id": iid,
                "name": item.get("name", ""),
                "shape": item.get("shape", ""),
                "n_pts": int(len(pts)),
                "ok": False,
                "refined": False,
                "gt_lms_mm": f"{gt_dims[0]:.1f}x{gt_dims[1]:.1f}x{gt_dims[2]:.1f}",
                "est_lms_mm": "",
                "mean_rel_err_pct": "",
                "max_abs_err_mm": "",
                "reason": res.get("reason", "fit_failed"),
            })

    summary = {
        "l2_obb_items_ok": f"{ok_cnt}/{total_items}",
        "l2_obb_mean_rel_err_pct": round(float(np.mean(rel_errs)), 2) if rel_errs else "",
        "l2_obb_max_abs_err_mm": round(float(np.max(max_abs_errs)), 2) if max_abs_errs else "",
        "l2_obb_refined_pct": round(ref_cnt / max(ok_cnt, 1) * 100.0, 1) if ok_cnt else "",
    }
    return summary, item_rows


# ---------------------------------------------------------------------------
# 3-View Orthographic Point Cloud Comparison Montage (Pure PIL + NumPy)
# ---------------------------------------------------------------------------
def render_ortho_panel(
    pts: np.ndarray,
    cols: np.ndarray,
    axes: tuple[int, int, int],
    size: int = 340,
    pad: int = 16,
) -> Image.Image:
    """Orthographic projection onto (axes[0], axes[1]) painter-sorted by axes[2]."""
    img = np.full((size, size, 3), 20, dtype=np.uint8)
    if len(pts) == 0:
        return Image.fromarray(img)
    if len(pts) > 35000:
        idx = np.linspace(0, len(pts) - 1, 35000, dtype=int)
        pts = pts[idx]
        cols = cols[idx]

    a, b, depth = axes
    x = pts[:, a]
    y = -pts[:, b]
    # Robust 1%-99% viewport so one rogue flyer doesn't collapse the whole projection!
    x0, x1 = float(np.quantile(x, 0.01)), float(np.quantile(x, 0.99))
    y0, y1 = float(np.quantile(y, 0.01)), float(np.quantile(y, 0.99))
    span_x = max(x1 - x0, 1e-6)
    span_y = max(y1 - y0, 1e-6)
    s = min((size - 2 * pad) / span_x, (size - 2 * pad) / span_y)
    ox = pad + (size - 2 * pad - span_x * s) / 2.0
    oy = pad + (size - 2 * pad - span_y * s) / 2.0
    px = np.round((x - x0) * s + ox).astype(np.int32)
    py = np.round((y - y0) * s + oy).astype(np.int32)
    order = np.argsort(pts[:, depth])
    px, py, cs = px[order], py[order], cols[order]
    ok = (px >= 0) & (px < size) & (py >= 0) & (py < size)
    img[py[ok], px[ok]] = cs[ok]
    return Image.fromarray(img)


def save_scene_3view_montage(
    scene_id: str,
    rows_data: list[tuple[str, str, np.ndarray, np.ndarray]],
    out_path: Path,
) -> None:
    """Build a multi-row (GT + models) x 3-col (Front X-Y, Side Z-Y, Top X-Z) PNG."""
    if not rows_data:
        return
    panel_sz = 320
    header_h = 30
    pad = 8
    cols_spec = [("Front (X-Y)", (0, 1, 2)), ("Side (Z-Y) [Curtain Check]", (2, 1, 0)), ("Top (X-Z)", (0, 2, 1))]
    canvas_w = 3 * (panel_sz + pad) + pad
    canvas_h = 36 + len(rows_data) * (panel_sz + header_h + pad) + pad
    canvas = Image.new("RGB", (canvas_w, canvas_h), (15, 18, 24))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, canvas_w, 34), fill=(30, 41, 59))
    draw.text((12, 10), f"MARS 3D Recon Stress Comparison — Scene: {scene_id}", fill=(248, 250, 252))

    y_cur = 38
    for label, subtitle, pts, cols in rows_data:
        draw.rectangle((pad, y_cur, canvas_w - pad, y_cur + header_h), fill=(38, 46, 62))
        draw.text((pad + 8, y_cur + 7), f"{label}  |  {subtitle}"[:125], fill=(226, 232, 240))
        y_img = y_cur + header_h
        for ci, (cname, ax) in enumerate(cols_spec):
            x0 = pad + ci * (panel_sz + pad)
            panel = render_ortho_panel(pts, cols, ax, size=panel_sz)
            pd = ImageDraw.Draw(panel)
            pd.rectangle((0, 0, 185, 18), fill=(15, 23, 42))
            pd.text((4, 3), cname, fill=(148, 163, 184))
            canvas.paste(panel, (x0, y_img))
        y_cur += panel_sz + header_h + pad

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


# ---------------------------------------------------------------------------
# Model Runners (One Loaded Model per Pass to Prevent Colab OOM)
# ---------------------------------------------------------------------------
class BaseReconRunner:
    tag: str = "base"
    weights: str = ""
    units: str = "relative"

    def load(self, device: str) -> None:
        raise NotImplementedError

    def infer(self, image_paths: list[Path], device: str) -> dict[str, Any]:
        raise NotImplementedError

    def unload(self) -> None:
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass


class VGGTCropRunner(BaseReconRunner):
    def __init__(self, model_id: str = "facebook/VGGT-1B", mode: str = "crop", vggt_repo: str = ""):
        self.tag = f"vggt_{mode}"
        self.weights = model_id
        self.mode = mode
        self.vggt_repo = vggt_repo
        self.units = "relative"
        self.model = None
        self._load_fn = None

    def load(self, device: str) -> None:
        if self.vggt_repo:
            sys.path.insert(0, self.vggt_repo)
        from vggt.models.vggt import VGGT  # type: ignore
        from vggt.utils.load_fn import load_and_preprocess_images  # type: ignore

        self._load_fn = load_and_preprocess_images
        self.model = VGGT.from_pretrained(self.weights).to(device).eval()

    def infer(self, image_paths: list[Path], device: str) -> dict[str, Any]:
        import torch
        t0 = time.perf_counter()
        exif_metas = []
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_paths = []
            for idx, f in enumerate(image_paths):
                img, meta = load_exif_rgb(f)
                tp = Path(tmpdir) / f"{idx:03d}_{f.stem}.png"
                img.save(tp)
                tmp_paths.append(str(tp))
                exif_metas.append(meta)

            images = self._load_fn(tmp_paths, mode=self.mode).to(device)
            _, _, model_h, model_w = images.shape
            if device == "cuda":
                torch.cuda.reset_peak_memory_stats()
                dtype = torch.bfloat16 if torch.cuda.get_device_capability()[0] >= 8 else torch.float16
                with torch.inference_mode(), torch.autocast("cuda", dtype=dtype):
                    pred = self.model(images)
                peak_vram = round(torch.cuda.max_memory_allocated() / (1024**3), 2)
            else:
                with torch.inference_mode():
                    pred = self.model(images)
                peak_vram = 0.0

        elapsed = round(time.perf_counter() - t0, 2)
        wp = pred["world_points"][0].float().cpu().numpy()
        conf = pred["world_points_conf"][0].float().cpu().numpy()
        colors = np.clip(images.permute(0, 2, 3, 1).float().cpu().numpy() * 255.0, 0, 255).astype(np.uint8)
        prep = [{**m, "model_w": int(model_w), "model_h": int(model_h),
                 **infer_vggt_transform(m["orig_w"], m["orig_h"], model_w, model_h, self.mode)}
                for m in exif_metas]
        return {"world_points": wp, "conf": conf, "colors": colors, "preprocess": prep,
                "elapsed_sec": elapsed, "peak_vram_gb": peak_vram}

    def unload(self) -> None:
        self.model = None
        super().unload()


class DA3Runner(BaseReconRunner):
    def __init__(self, tag: str, model_id: str, use_ray_pose: bool = False, shared_model_holder: dict | None = None):
        self.tag = tag
        self.weights = model_id
        self.use_ray_pose = use_ray_pose
        self.units = "relative"
        self._holder = shared_model_holder if shared_model_holder is not None else {}
        self.model = None

    def load(self, device: str) -> None:
        if self.weights in self._holder:
            self.model = self._holder[self.weights]
            return
        from depth_anything_3.api import DepthAnything3  # type: ignore
        self.model = DepthAnything3.from_pretrained(self.weights).to(device=device)
        self._holder[self.weights] = self.model

    def infer(self, image_paths: list[Path], device: str) -> dict[str, Any]:
        import torch
        t0 = time.perf_counter()
        exif_metas = []
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_paths = []
            for idx, f in enumerate(image_paths):
                img, meta = load_exif_rgb(f)
                tp = Path(tmpdir) / f"{idx:03d}_{f.stem}.png"
                img.save(tp)
                tmp_paths.append(str(tp))
                exif_metas.append(meta)

            if device == "cuda":
                torch.cuda.reset_peak_memory_stats()

            sig = inspect.signature(self.model.inference)
            kwargs: dict[str, Any] = {}
            if "use_ray_pose" in sig.parameters:
                kwargs["use_ray_pose"] = self.use_ray_pose
            elif self.use_ray_pose:
                print(f"[WARN] {self.tag}: installed DA3 inference() has no `use_ray_pose` kwarg; running default.")
            prediction = self.model.inference(tmp_paths, **kwargs)
            peak_vram = round(torch.cuda.max_memory_allocated() / (1024**3), 2) if device == "cuda" else 0.0

        elapsed = round(time.perf_counter() - t0, 2)
        if prediction.extrinsics is None or prediction.intrinsics is None:
            raise RuntimeError(f"DA3 checkpoint {self.weights} returned no extrinsics/intrinsics.")
        depth = np.asarray(prediction.depth, dtype=np.float32)
        intrinsics = np.asarray(prediction.intrinsics, dtype=np.float32)
        extrinsics = np.asarray(prediction.extrinsics, dtype=np.float32)
        colors = np.asarray(prediction.processed_images, dtype=np.uint8)
        conf = (
            np.asarray(prediction.conf, dtype=np.float32)
            if getattr(prediction, "conf", None) is not None
            else np.ones_like(depth, dtype=np.float32)
        )
        wp = unproject_da3_to_world(depth, intrinsics, extrinsics)
        _, model_h, model_w, _ = wp.shape
        prep = [{**m, "model_w": int(model_w), "model_h": int(model_h),
                 **infer_resize_or_crop(m["orig_w"], m["orig_h"], model_w, model_h)}
                for m in exif_metas]
        return {"world_points": wp, "conf": conf, "colors": colors, "preprocess": prep,
                "elapsed_sec": elapsed, "peak_vram_gb": peak_vram}

    def unload(self) -> None:
        self._holder.pop(self.weights, None)
        self.model = None
        super().unload()


class MapAnythingRunner(BaseReconRunner):
    def __init__(self, model_id: str = "facebook/map-anything-apache"):
        self.tag = "mapanything"
        self.weights = model_id
        self.units = "metric_est_m"
        self.model = None
        self._load_images = None

    def load(self, device: str) -> None:
        from mapanything.models import MapAnything  # type: ignore
        from mapanything.utils.image import load_images  # type: ignore
        self._load_images = load_images
        self.model = MapAnything.from_pretrained(self.weights).to(device)

    def infer(self, image_paths: list[Path], device: str) -> dict[str, Any]:
        import torch

        def to_np(x):
            return x.detach().float().cpu().numpy() if hasattr(x, "detach") else np.asarray(x, dtype=np.float32)

        t0 = time.perf_counter()
        exif_metas = []
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_paths = []
            for idx, f in enumerate(image_paths):
                img, meta = load_exif_rgb(f)
                tp = Path(tmpdir) / f"{idx:03d}_{f.stem}.png"
                img.save(tp)
                tmp_paths.append(str(tp))
                exif_metas.append(meta)

            views = self._load_images(tmp_paths)
            if device == "cuda":
                torch.cuda.reset_peak_memory_stats()
            predictions = self.model.infer(
                views,
                memory_efficient_inference=True,
                use_amp=(device == "cuda"),
            )
            peak_vram = round(torch.cuda.max_memory_allocated() / (1024**3), 2) if device == "cuda" else 0.0

        elapsed = round(time.perf_counter() - t0, 2)
        pts_list, conf_list, col_list = [], [], []
        for pred in predictions:
            p3 = to_np(pred["pts3d"])[0]
            cf = to_np(pred["conf"])[0] if pred.get("conf") is not None else np.ones(p3.shape[:2], dtype=np.float32)
            if pred.get("mask") is not None:
                mk = to_np(pred["mask"])[0].squeeze(-1) > 0.5
                cf = np.where(mk, cf, 0.0)
            iv = to_np(pred["img_no_norm"])[0]
            if iv.max() <= 1.5:
                iv = iv * 255.0
            pts_list.append(p3)
            conf_list.append(cf)
            col_list.append(np.clip(iv, 0, 255).astype(np.uint8))

        wp = np.stack(pts_list, axis=0)
        conf = np.stack(conf_list, axis=0)
        colors = np.stack(col_list, axis=0)
        _, model_h, model_w, _ = wp.shape
        prep = [{**m, "model_w": int(model_w), "model_h": int(model_h),
                 **infer_resize_or_crop(m["orig_w"], m["orig_h"], model_w, model_h)}
                for m in exif_metas]
        return {"world_points": wp, "conf": conf, "colors": colors, "preprocess": prep,
                "elapsed_sec": elapsed, "peak_vram_gb": peak_vram}

    def unload(self) -> None:
        self.model = None
        super().unload()


class DryRunGTNoisyRunner(BaseReconRunner):
    """Offline CPU verification runner simulating a noisy anisotropic relative-scale model."""

    def __init__(self, tag: str = "dryrun_gt_noisy", noise_mm: float = 1.8, aniso=(1.02, 0.98, 1.04)):
        self.tag = tag
        self.weights = "synthetic_gt_sim"
        self.units = "relative"
        self.noise_mm = noise_mm
        self.aniso = np.array(aniso, dtype=np.float64)

    def load(self, device: str) -> None:
        pass

    def infer(self, image_paths: list[Path], device: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        scene_dir = image_paths[0].parent.parent
        gt_npz = np.load(scene_dir / "gt_pointmaps.npz", allow_pickle=False)
        wp_mm = gt_npz["world_points"][:len(image_paths)].astype(np.float64)
        rng = np.random.default_rng(77)
        # Convert mm -> arbitrary relative scale (~1/800) + anisotropy + Gaussian noise + 1.5% low-conf flyers
        wp_rel = (wp_mm * self.aniso[None, None, None, :] + rng.normal(0.0, self.noise_mm, wp_mm.shape)) / 800.0
        conf = np.where(np.isfinite(wp_rel[..., 0]), rng.uniform(0.55, 1.0, wp_rel.shape[:3]), 0.0).astype(np.float32)
        fly = rng.random(conf.shape) < 0.015
        wp_rel[fly] += rng.normal(0.0, 0.35, (int(fly.sum()), 3))
        conf[fly] = rng.uniform(0.02, 0.20, int(fly.sum())).astype(np.float32)

        colors = []
        prep = []
        for f in image_paths:
            im, m = load_exif_rgb(f)
            arr = np.asarray(im)
            colors.append(arr)
            prep.append({**m, "model_w": arr.shape[1], "model_h": arr.shape[0],
                         "scale_x": 1.0, "scale_y": 1.0, "crop_x": 0.0, "crop_y": 0.0})
        return {
            "world_points": wp_rel.astype(np.float32),
            "conf": conf,
            "colors": np.stack(colors, axis=0),
            "preprocess": prep,
            "elapsed_sec": round(time.perf_counter() - t0, 3),
            "peak_vram_gb": 0.0,
        }


# ---------------------------------------------------------------------------
# Scene Discovery & Main Stress-Test Loop
# ---------------------------------------------------------------------------
def discover_scenes(bench_dir: Path, scene_filter: str = "") -> list[dict[str, Any]]:
    manifest_p = bench_dir / "benchmark_manifest.json"
    scenes: list[dict[str, Any]] = []
    if manifest_p.is_file():
        data = json.loads(manifest_p.read_text(encoding="utf-8"))
        for rec in data.get("scenes", []):
            if rec.get("status") != "ok":
                continue
            sdir = Path(rec["scene_dir"])
            if not sdir.exists():
                # Resolve relative to bench_dir if moved across machines (e.g. uploaded to Colab)
                cand = next(bench_dir.rglob(rec["scene_id"]), None)
                if cand and cand.is_dir():
                    sdir = cand
            if (sdir / "rgb").is_dir():
                scenes.append({"scene_id": rec["scene_id"], "scene_dir": sdir, "source": rec.get("source", "unknown")})
    else:
        for meta_p in sorted(bench_dir.rglob("gt_metadata.json")):
            sdir = meta_p.parent
            if (sdir / "rgb").is_dir():
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
                scenes.append({"scene_id": meta.get("scene_id", sdir.name), "scene_dir": sdir, "source": meta.get("source", "custom")})
        if not scenes:
            # Fallback: any folder with images directly
            imgs = sorted(p for p in bench_dir.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS)
            if imgs:
                scenes.append({"scene_id": bench_dir.name, "scene_dir": bench_dir, "source": "raw_folder"})

    if scene_filter:
        tokens = [t.strip().lower() for t in scene_filter.split(",") if t.strip()]
        scenes = [s for s in scenes if any(t in s["scene_id"].lower() for t in tokens)]
    return scenes


def detect_gpu_info() -> tuple[str, str, float]:
    try:
        import torch
        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            vram_gb = round(props.total_memory / (1024**3), 2)
            return "cuda", props.name, vram_gb
    except ImportError:
        pass
    return "cpu", "cpu", 0.0


def main() -> None:
    ap = argparse.ArgumentParser(description="MARS Colab multi-model 3D reconstruction stress test + l2_obb end-to-end eval.")
    ap.add_argument("--bench-dir", required=True, help="Benchmark directory created by 00_fetch_public_benchmarks.py")
    ap.add_argument("--out-dir", required=True, help="Output directory for CSV/JSON metrics, PLY/NPZ, and 3-view PNGs")
    ap.add_argument(
        "--models",
        default="vggt_crop,da3_large,da3_large_raypose,mapanything",
        help="Comma-separated models: vggt_crop,da3_large,da3_large_raypose,da3_giant,mapanything",
    )
    ap.add_argument("--include-giant", action="store_true", help="Explicitly include DA3-GIANT-1.1")
    ap.add_argument("--no-auto-giant", action="store_true", help="Disable auto-enabling DA3-GIANT-1.1 when GPU VRAM >= 22 GB")
    ap.add_argument("--vggt-id", default=os.environ.get("VGGT_MODEL", "facebook/VGGT-1B"))
    ap.add_argument("--vggt-repo", default=os.environ.get("VGGT_REPO", ""))
    ap.add_argument("--da3-large-id", default=os.environ.get("DA3_LARGE_MODEL", "depth-anything/DA3-LARGE-1.1"))
    ap.add_argument("--da3-giant-id", default=os.environ.get("DA3_GIANT_MODEL", "depth-anything/DA3-GIANT-1.1"))
    ap.add_argument("--mapanything-id", default=os.environ.get("MAPANYTHING_MODEL", "facebook/map-anything-apache"))
    ap.add_argument("--conf-quantile", type=float, default=0.35, help="Confidence quantile threshold (default 0.35)")
    ap.add_argument("--max-views", type=int, default=8, help="Max views per scene (default 8)")
    ap.add_argument("--scenes", default="", help="Optional comma-separated scene_id substrings to filter")
    ap.add_argument("--l2-obb-path", default="", help="Optional explicit path to l2_obb.py")
    ap.add_argument("--no-save-pointmaps", action="store_true", help="Skip saving dense pointmaps.npz to save disk")
    ap.add_argument("--dry-run-gt", action="store_true", help="CPU smoke-test using synthetic GT + simulated noise (no GPU)")
    args = ap.parse_args()

    bench_dir = Path(args.bench_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    l2_obb_mod = _load_l2_obb_module(args.l2_obb_path)

    device, gpu_name, total_vram_gb = detect_gpu_info()
    print(f"[ENV] device={device} | gpu={gpu_name} | total_vram={total_vram_gb} GB")

    scenes = discover_scenes(bench_dir, args.scenes)
    if not scenes:
        sys.exit(f"[ERROR] No valid scenes found under {bench_dir}")
    print(f"[INFO] Discovered {len(scenes)} scenes: {[s['scene_id'] for s in scenes]}")

    # Build ordered runner list (grouped so DA3-LARGE and DA3-LARGE-raypose share loaded weights)
    da3_shared: dict[str, Any] = {}
    runners: list[BaseReconRunner] = []
    if args.dry_run_gt:
        runners = [
            DryRunGTNoisyRunner("dryrun_clean_sim", noise_mm=0.4, aniso=(1.00, 1.00, 1.00)),
            DryRunGTNoisyRunner("dryrun_noisy_aniso", noise_mm=2.2, aniso=(1.03, 0.97, 1.05)),
        ]
    else:
        req_models = [m.strip().lower() for m in args.models.split(",") if m.strip()]
        if (args.include_giant or (not args.no_auto_giant and total_vram_gb >= 22.0)) and "da3_giant" not in req_models:
            req_models.append("da3_giant")
            print(f"[INFO] Enabled da3_giant (include_giant={args.include_giant}, VRAM={total_vram_gb}GB >= 22GB)")
        for m in req_models:
            if m == "vggt_crop":
                runners.append(VGGTCropRunner(args.vggt_id, mode="crop", vggt_repo=args.vggt_repo))
            elif m == "da3_large":
                runners.append(DA3Runner("da3_large", args.da3_large_id, use_ray_pose=False, shared_model_holder=da3_shared))
            elif m == "da3_large_raypose":
                runners.append(DA3Runner("da3_large_raypose", args.da3_large_id, use_ray_pose=True, shared_model_holder=da3_shared))
            elif m == "da3_giant":
                runners.append(DA3Runner("da3_giant", args.da3_giant_id, use_ray_pose=False, shared_model_holder=da3_shared))
            elif m == "mapanything":
                runners.append(MapAnythingRunner(args.mapanything_id))
            else:
                print(f"[WARN] Unknown model key '{m}' ignored.")

    # Cache GT data & collect visual rows per scene
    scene_vis_rows: dict[str, list[tuple[str, str, np.ndarray, np.ndarray]]] = {}
    for s in scenes:
        sid = s["scene_id"]
        sdir = s["scene_dir"]
        scene_vis_rows[sid] = []
        gt_ply = sdir / "gt_cloud.ply"
        if gt_ply.is_file():
            pts_gt = read_ply_xyz(gt_ply, max_points=35000)
            if len(pts_gt) > 0:
                cols_gt = np.full((len(pts_gt), 3), 185, dtype=np.uint8)
                scene_vis_rows[sid].append(("GT_Cloud", f"pts={len(pts_gt)} (mm)", pts_gt, cols_gt))

    all_rows: list[dict[str, Any]] = []
    all_obb_rows: list[dict[str, Any]] = []
    rng = np.random.default_rng(42)

    for r_idx, runner in enumerate(runners):
        print(f"\n================ [{r_idx + 1}/{len(runners)}] Model: {runner.tag} ({runner.weights}) ================")
        try:
            runner.load(device)
        except Exception as load_exc:
            print(f"[ERROR] Failed to load model '{runner.tag}': {load_exc}")
            for s in scenes:
                all_rows.append({
                    "scene_id": s["scene_id"], "source": s["source"], "model": runner.tag,
                    "weights": runner.weights, "status": "load_failed", "error": f"{type(load_exc).__name__}: {load_exc}",
                })
            runner.unload()
            continue

        for s in scenes:
            sid = s["scene_id"]
            sdir = s["scene_dir"]
            rgb_dir = sdir / "rgb" if (sdir / "rgb").is_dir() else sdir
            img_paths = sorted(p for p in rgb_dir.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS)[:args.max_views]
            if not img_paths:
                continue

            gt_meta_p = sdir / "gt_metadata.json"
            gt_meta = json.loads(gt_meta_p.read_text(encoding="utf-8")) if gt_meta_p.is_file() else {}
            gt_npz_p = sdir / "gt_pointmaps.npz"
            gt_npz = np.load(gt_npz_p, allow_pickle=False) if gt_npz_p.is_file() else None
            gt_ply_p = sdir / "gt_cloud.ply"

            try:
                res = runner.infer(img_paths, device)
                wp = res["world_points"]      # (N, H, W, 3)
                conf = res["conf"]            # (N, H, W)
                colors = res["colors"]        # (N, H, W, 3)
                prep = res["preprocess"]

                finite_mask = np.isfinite(wp).all(axis=-1) & np.isfinite(conf) & (conf > 0)
                if not finite_mask.any():
                    finite_mask = np.isfinite(wp).all(axis=-1) & np.isfinite(conf)
                raw_points = int(finite_mask.sum())
                if raw_points < 50:
                    raise RuntimeError(f"Too few valid 3D points ({raw_points})")

                # Raw flying / curtain metrics BEFORE confidence quantile filter
                art_raw = compute_curtain_and_flyer_ratios(wp, finite_mask, rng)

                # Confidence quantile filter
                conf_thr = float(np.quantile(conf[finite_mask], args.conf_quantile)) if args.conf_quantile > 0 else float(conf[finite_mask].min())
                filt_mask = finite_mask & (conf >= conf_thr)
                filt_points = int(filt_mask.sum())
                art_filt = compute_curtain_and_flyer_ratios(wp, filt_mask, rng)

                # Export PLY + optional pointmaps.npz for downstream Role B / CAD inspection
                run_out = out_dir / "clouds" / sid / runner.tag
                run_out.mkdir(parents=True, exist_ok=True)
                pts_f = wp[filt_mask]
                cols_f = colors[filt_mask]
                ply_idx = np.linspace(0, len(pts_f) - 1, min(len(pts_f), 120000), dtype=int)
                write_ply_ascii(run_out / "cloud.ply", pts_f[ply_idx], cols_f[ply_idx])
                if not args.no_save_pointmaps:
                    np.savez_compressed(
                        run_out / "pointmaps.npz",
                        world_points=wp.astype(np.float32),
                        conf=conf.astype(np.float32),
                        colors=colors.astype(np.uint8),
                        image_names=np.array([r["filename"] for r in prep]),
                    )
                    (run_out / "preprocess_meta.json").write_text(
                        json.dumps({"images": prep}, indent=2, ensure_ascii=False), encoding="utf-8"
                    )

                # Tri-arm 120x90x60 scale consistency + independent cabinet verification
                tri_metrics = evaluate_tri_calib_and_verify_edges(wp, conf, prep, gt_meta, runner.units)

                # Sim(3) alignment against GT (pixel-wise when gt_pointmaps.npz exists, else Sim(3)-ICP vs gt_cloud.ply)
                sim3_scale, sim3_R, sim3_t = 1.0, np.eye(3), np.zeros(3)
                has_sim3 = False
                chamfer_m = {"pred2gt_mean_mm": "", "gt2pred_mean_mm": "", "sim3_chamfer_mm": "", "sim3_rmse_mm": ""}

                if gt_npz is not None and "world_points" in gt_npz:
                    gt_wp = gt_npz["world_points"]  # (N_gt, H_gt, W_gt, 3) in mm
                    gt_names = {str(x): i for i, x in enumerate(gt_npz["image_names"])}
                    src_corr, dst_corr = [], []
                    hm, wm = wp.shape[1], wp.shape[2]
                    uu_m, vv_m = np.meshgrid(np.arange(wm, dtype=np.float64), np.arange(hm, dtype=np.float64))
                    for vi, rec in enumerate(prep):
                        gi = gt_names.get(rec["filename"])
                        if gi is None:
                            continue
                        gview = gt_wp[gi]
                        hg, wg = gview.shape[:2]
                        uo = np.round((uu_m + float(rec.get("crop_x", 0.0))) / max(float(rec["scale_x"]), 1e-9)).astype(np.int32)
                        vo = np.round((vv_m + float(rec.get("crop_y", 0.0))) / max(float(rec["scale_y"]), 1e-9)).astype(np.int32)
                        inside = filt_mask[vi] & (uo >= 0) & (uo < wg) & (vo >= 0) & (vo < hg)
                        if not inside.any():
                            continue
                        p_src = wp[vi][inside].astype(np.float64)
                        p_dst = gview[vo[inside], uo[inside]].astype(np.float64)
                        ok = np.isfinite(p_src).all(axis=1) & np.isfinite(p_dst).all(axis=1)
                        if ok.any():
                            sel = np.flatnonzero(ok)
                            if len(sel) > 2500:
                                sel = rng.choice(sel, 2500, replace=False)
                            src_corr.append(p_src[sel])
                            dst_corr.append(p_dst[sel])
                    if src_corr:
                        s_all = np.concatenate(src_corr, axis=0)
                        d_all = np.concatenate(dst_corr, axis=0)
                        if len(s_all) >= 50:
                            sim3_scale, sim3_R, sim3_t = robust_sim3_correspondences(s_all, d_all)
                            has_sim3 = True

                gt_cloud_mm = read_ply_xyz(gt_ply_p, max_points=40000) if gt_ply_p.is_file() else np.zeros((0, 3))
                if not has_sim3 and len(gt_cloud_mm) >= 100:
                    sim3_scale, sim3_R, sim3_t = sim3_icp_unaligned(pts_f.astype(np.float64), gt_cloud_mm, rng)
                    has_sim3 = True

                if has_sim3:
                    pts_aligned_mm = apply_sim3(pts_f.astype(np.float64), sim3_scale, sim3_R, sim3_t)
                    wp_aligned_mm = apply_sim3(wp.reshape(-1, 3).astype(np.float64), sim3_scale, sim3_R, sim3_t).reshape(wp.shape)
                    if len(gt_cloud_mm) >= 50:
                        chamfer_m = compute_chamfer_and_rmse(pts_aligned_mm, gt_cloud_mm, rng)
                    plane_m = compute_plane_residuals(pts_aligned_mm, rng)
                    vis_pts = pts_aligned_mm
                else:
                    # No GT cloud: evaluate plane residual in native cloud units (or mm if tri_s_fused available)
                    s_vis = float(tri_metrics["tri_s_fused"]) if tri_metrics["tri_s_fused"] != "" else (1000.0 if runner.units == "metric_est_m" else 1.0)
                    pts_scaled = pts_f.astype(np.float64) * s_vis
                    wp_aligned_mm = wp.astype(np.float64) * s_vis
                    plane_m = compute_plane_residuals(pts_scaled, rng)
                    vis_pts = pts_scaled

                # End-to-end l2_obb.py check on reconstructed clutter items
                obb_summary, obb_rows = evaluate_l2_obb_end2end(
                    l2_obb_mod, sid, runner.tag, wp_aligned_mm, filt_mask, prep, gt_npz, gt_meta
                )
                all_obb_rows.extend(obb_rows)

                subtitle = (
                    f"{res['elapsed_sec']}s | VRAM={res['peak_vram_gb']}G | "
                    f"Curtain:{art_raw['curtain_pct']:.1f}%->{art_filt['curtain_pct']:.1f}% | "
                    f"CD={chamfer_m['sim3_chamfer_mm']}mm | TriAniso={tri_metrics['tri_anisotropy_pct']}% | "
                    f"OBB={obb_summary['l2_obb_mean_rel_err_pct']}%"
                )
                scene_vis_rows[sid].append((runner.tag, subtitle, vis_pts, cols_f))

                row = {
                    "scene_id": sid,
                    "source": s["source"],
                    "model": runner.tag,
                    "weights": runner.weights,
                    "num_views": len(img_paths),
                    "status": "ok",
                    "elapsed_sec": res["elapsed_sec"],
                    "peak_vram_gb": res["peak_vram_gb"],
                    "raw_points": raw_points,
                    "filtered_points": filt_points,
                    "curtain_ratio_raw_pct": art_raw["curtain_pct"],
                    "curtain_ratio_filt_pct": art_filt["curtain_pct"],
                    "flyer_ratio_raw_pct": art_raw["flyer_pct"],
                    "flyer_ratio_filt_pct": art_filt["flyer_pct"],
                    "artifact_total_raw_pct": art_raw["artifact_total_pct"],
                    "artifact_total_filt_pct": art_filt["artifact_total_pct"],
                    "sim3_scale": round(sim3_scale, 4) if has_sim3 else "",
                    **chamfer_m,
                    "plane_count": plane_m["plane_count"],
                    "plane_resid_mm": plane_m["plane_resid_mm"] if np.isfinite(plane_m["plane_resid_mm"]) else "",
                    "plane_resid_ratio_pct": plane_m["plane_resid_ratio_pct"] if np.isfinite(plane_m["plane_resid_ratio_pct"]) else "",
                    **tri_metrics,
                    **obb_summary,
                    "error": "",
                }
                all_rows.append(row)
                print(f"  [OK] {sid:<26} | {subtitle}")
            except Exception as exc:
                print(f"  [FAIL] {sid} ({runner.tag}): {type(exc).__name__}: {exc}")
                traceback.print_exc(limit=2)
                all_rows.append({
                    "scene_id": sid, "source": s["source"], "model": runner.tag,
                    "weights": runner.weights, "num_views": len(img_paths),
                    "status": "failed", "error": f"{type(exc).__name__}: {exc}",
                })
                try:
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except ImportError:
                    pass

        # Unload model unless next runner shares the exact same DA3 checkpoint
        next_shares = (
            r_idx + 1 < len(runners)
            and isinstance(runner, DA3Runner)
            and isinstance(runners[r_idx + 1], DA3Runner)
            and runners[r_idx + 1].weights == runner.weights
        )
        if not next_shares:
            runner.unload()

    # Save per-scene 3-view comparison PNGs
    vis_dir = out_dir / "vis"
    for sid, rdata in scene_vis_rows.items():
        if rdata:
            save_scene_3view_montage(sid, rdata, vis_dir / f"{sid}_3view_compare.png")

    # Save master CSV + JSON
    fieldnames = [
        "scene_id", "source", "model", "weights", "num_views", "status",
        "elapsed_sec", "peak_vram_gb", "raw_points", "filtered_points",
        "curtain_ratio_raw_pct", "curtain_ratio_filt_pct",
        "flyer_ratio_raw_pct", "flyer_ratio_filt_pct",
        "artifact_total_raw_pct", "artifact_total_filt_pct",
        "sim3_scale", "sim3_chamfer_mm", "sim3_rmse_mm", "pred2gt_mean_mm", "gt2pred_mean_mm",
        "plane_count", "plane_resid_mm", "plane_resid_ratio_pct",
        "tri_s_x", "tri_s_y", "tri_s_z", "tri_s_fused", "tri_anisotropy_pct", "corner_crossview_err_pct",
        "verify_width_err_mm", "verify_width_err_pct",
        "verify_height_err_mm", "verify_height_err_pct",
        "verify_depth_err_mm", "verify_depth_err_pct", "verify_mean_err_pct",
        "raw_metric_width_err_pct",
        "l2_obb_items_ok", "l2_obb_mean_rel_err_pct", "l2_obb_max_abs_err_mm", "l2_obb_refined_pct",
        "error",
    ]
    csv_path = out_dir / "recon_stress_summary.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in all_rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})

    # Per-model aggregate table
    agg_cols = [
        "elapsed_sec", "peak_vram_gb", "curtain_ratio_raw_pct", "curtain_ratio_filt_pct",
        "artifact_total_raw_pct", "artifact_total_filt_pct", "sim3_chamfer_mm", "sim3_rmse_mm",
        "plane_resid_ratio_pct", "tri_anisotropy_pct", "verify_mean_err_pct", "l2_obb_mean_rel_err_pct",
    ]
    agg_rows = []
    seen_models = list(dict.fromkeys(r["model"] for r in all_rows))
    for m in seen_models:
        sub = [r for r in all_rows if r["model"] == m]
        ok_sub = [r for r in sub if r.get("status") == "ok"]
        ar: dict[str, Any] = {"model": m, "ok_scenes": f"{len(ok_sub)}/{len(sub)}"}
        for col in agg_cols:
            vals = [float(r[col]) for r in ok_sub if r.get(col, "") != ""]
            ar[f"mean_{col}"] = round(float(np.mean(vals)), 3) if vals else ""
        agg_rows.append(ar)

    agg_csv = out_dir / "recon_model_aggregate.csv"
    if agg_rows:
        with agg_csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(agg_rows[0].keys()))
            w.writeheader()
            w.writerows(agg_rows)

    if all_obb_rows:
        obb_csv = out_dir / "l2_obb_end2end.csv"
        with obb_csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(all_obb_rows[0].keys()))
            w.writeheader()
            w.writerows(all_obb_rows)

    (out_dir / "recon_stress_summary.json").write_text(
        json.dumps({
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "device": device, "gpu": gpu_name, "total_vram_gb": total_vram_gb,
            "conf_quantile": args.conf_quantile,
            "aggregate": agg_rows,
            "runs": all_rows,
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"\n[DONE] Recon stress test finished -> {out_dir}")
    print(f"       Summary CSV : {csv_path}")
    print(f"       Aggregate   : {agg_csv}")
    print(f"       3-View Vis  : {vis_dir}")


if __name__ == "__main__":
    main()
