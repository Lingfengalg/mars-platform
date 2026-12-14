# -*- coding: utf-8 -*-
"""
Confidence / Depth-Jump / 3D-Outlier Filtering + L2.5 Cabinet Parameterization Prototype.

Pure NumPy (+ cv2 optional, not required here). No GT cabinet geometry is ever leaked into
alignment or plane fitting:
  - Scale `scale_mm` comes strictly from A4 calibration marker endpoints (210 x 297 mm).
  - Floor plane (`+Z`), Manhattan cabinet yaw (`X/Y`), and all 6 inner cabinet planes
    (left side, right side, back wall, front opening, bottom inner board, top inner ceiling,
    plus optional middle shelf) are extracted automatically from the scaled pointmap using:
      1. Oriented outward surface normals computed directly on the (N, H, W, 3) grid:
         n_out = normalize(dP/dv x dP/du)  (always faces camera, zero extrinsics needed!)
      2. Floor RANSAC + IRLS refinement
      3. 4-fold circular histogram on vertical-wall horizontal normals (Manhattan alignment)
      4. A4 centroid solely to disambiguate front (-Y) vs back (+Y)
      5. Oriented-normal 1D KDE peak selection + 3D RANSAC/IRLS plane fitting per cabinet face

Outputs:
  - Canonical cabinet rigid transform (R_to_cab, t_to_cab, scale_mm) mapping raw model points
    into canonical mm frame: X = Left->Right width, Y = Front->Back inward depth, Z = Floor->Up height
    (exact coordinate convention expected by `l2_obb.py`!).
  - Extracted cabinet inner dimensions (inner_width_X_mm, inner_depth_Y_mm, inner_height_Z_mm)
    and per-plane residuals (RMSE, MAD, p95, inlier count).
  - Before vs After filtering comparison metrics (flying-point rejection rate & plane residuals).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from pixel_to_3d_map import RunPointmapBundle, compute_pointmap_jump_map


# ------------------------------------------------------------------ A4 Calibration
def calibrate_scale_from_a4(
    bundle: RunPointmapBundle,
    a4_spec: dict[str, Any],
    *,
    a4_width_mm: float = 210.0,
    a4_length_mm: float = 297.0,
    lookup_mode: str = "adaptive",
    patch_radius: int = 1,
) -> dict[str, Any]:
    """Compute metric scale (mm per cloud unit) and A4 3D corners strictly from A4 spec."""
    corners: dict[str, np.ndarray] = {}
    cross_view_stats: dict[str, dict[str, float]] = {}
    for name, obs_list in a4_spec["endpoints"].items():
        res = bundle.lookup_landmark_multiview(
            obs_list, mode=lookup_mode, patch_radius=patch_radius, robust_fusion="median"
        )
        corners[name] = res["pt3d_fused"]
        cross_view_stats[name] = {
            "dev_median_raw": res["dev_median"],
            "dev_max_raw": res["dev_max"],
            "pairwise_max_raw": res["pairwise_max"],
        }

    # Short edges (210 mm): 0-1 and 2-3; Long edges (297 mm): 1-2 and 3-0
    c0 = corners["a4_corner_0_back_left"]
    c1 = corners["a4_corner_1_back_right"]
    c2 = corners["a4_corner_2_front_right"]
    c3 = corners["a4_corner_3_front_left"]

    e01 = float(np.linalg.norm(c1 - c0))
    e23 = float(np.linalg.norm(c3 - c2))
    e12 = float(np.linalg.norm(c2 - c1))
    e30 = float(np.linalg.norm(c0 - c3))

    short_cloud = 0.5 * (e01 + e23)
    long_cloud = 0.5 * (e12 + e30)
    aspect = long_cloud / max(short_cloud, 1e-12)
    aspect_err_pct = abs(aspect - (a4_length_mm / a4_width_mm)) / (a4_length_mm / a4_width_mm) * 100.0
    scale_mm = 0.5 * (a4_width_mm / max(short_cloud, 1e-12) + a4_length_mm / max(long_cloud, 1e-12))

    a4_center_raw = 0.25 * (c0 + c1 + c2 + c3)
    # Outward normal of A4 sheet (pointing up if corners are ordered CW/CCW on floor)
    n_a4 = np.cross(c1 - c0, c3 - c0)
    n_norm = float(np.linalg.norm(n_a4))
    n_a4 = n_a4 / n_norm if n_norm > 1e-12 else np.array([0.0, 0.0, 1.0])

    return {
        "scale_mm_per_unit": float(scale_mm),
        "a4_aspect_ratio": float(aspect),
        "a4_aspect_err_pct": float(aspect_err_pct),
        "short_edges_mm": [e01 * scale_mm, e23 * scale_mm],
        "long_edges_mm": [e12 * scale_mm, e30 * scale_mm],
        "a4_center_raw": a4_center_raw,
        "a4_center_mm": a4_center_raw * scale_mm,
        "a4_corners_raw": corners,
        "a4_normal_raw": n_a4,
        "cross_view_stats": cross_view_stats,
    }


# ------------------------------------------------------------------ Normals & Filtering
def compute_pointmap_normals(world_points: np.ndarray) -> np.ndarray:
    """Compute outward unit normals directly on (N, H, W, 3) grid via dP/dv x dP/du."""
    wp = world_points.astype(np.float64)
    du = wp[:, 1:-1, 2:, :] - wp[:, 1:-1, :-2, :]
    dv = wp[:, 2:, 1:-1, :] - wp[:, :-2, 1:-1, :]
    nrm = np.cross(dv, du)
    norm = np.linalg.norm(nrm, axis=-1, keepdims=True)
    good = np.isfinite(norm) & (norm > 1e-12)
    unit = np.where(good, nrm / np.where(good, norm, 1.0), np.nan)
    out = np.full(wp.shape, np.nan, dtype=np.float32)
    out[:, 1:-1, 1:-1, :] = unit.astype(np.float32)
    return out


def voxel_density_filter_fast(
    pts: np.ndarray,
    voxel_mm: float = 25.0,
    min_nb_points: int = 12,
) -> np.ndarray:
    """Pure-NumPy vectorized 3D 27-voxel neighborhood density filter (replaces O(N^2) Python loops).

    Returns boolean keep mask of shape (len(pts),). Runs in ~30-60 ms for 300k points.
    """
    n = len(pts)
    if n == 0:
        return np.zeros(0, dtype=bool)

    keys = np.floor(pts / voxel_mm).astype(np.int64)
    # Shift to non-negative integers for fast 64-bit Morton/linear key packing
    kmin = keys.min(axis=0)
    ks = keys - kmin
    # Guard against huge outlier spans overflowing 21-bit packing by clamping / fallback
    spans = ks.max(axis=0)
    if np.any(spans > (1 << 20) - 4):
        # First reject extreme 0.2% / 99.8% bbox outliers that are > 50 meters away
        med = np.median(pts, axis=0)
        far = np.linalg.norm(pts - med, axis=1) > 10000.0
        if far.all():
            return np.ones(n, dtype=bool)
        keep_sub = voxel_density_filter_fast(pts[~far], voxel_mm=voxel_mm, min_nb_points=min_nb_points)
        keep = np.zeros(n, dtype=bool)
        keep[~far] = keep_sub
        return keep

    # Pack (x, y, z) into single int64 with 21 bits per axis (+1 offset so -1 neighbor never underflows)
    xs, ys, zs = ks[:, 0] + 1, ks[:, 1] + 1, ks[:, 2] + 1
    code = (xs << 42) | (ys << 21) | zs
    uniq_codes, inv, counts = np.unique(code, return_inverse=True, return_counts=True)

    # Accumulate 27-neighbor voxel point counts via vectorized binary search (`searchsorted`)
    nb_counts = np.zeros(len(uniq_codes), dtype=np.int64)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                offset = (dx << 42) + (dy << 21) + dz
                q = uniq_codes + offset
                pos = np.searchsorted(uniq_codes, q)
                in_rng = pos < len(uniq_codes)
                pos_safe = np.where(in_rng, pos, 0)
                match = in_rng & (uniq_codes[pos_safe] == q)
                nb_counts[match] += counts[pos_safe[match]]

    return nb_counts[inv] >= min_nb_points


def prepare_scaled_pointcloud(
    bundle: RunPointmapBundle,
    scale_mm: float,
    *,
    apply_filter: bool = True,
    conf_quantile: float = 0.40,
    jump_thr_mm: float = 35.0,
    voxel_sor_mm: float = 25.0,
    min_nb_pts: int = 12,
    max_points: int = 250000,
) -> dict[str, Any]:
    """Scale pointmap to mm, compute outward normals, and optionally apply 3-stage outlier filter.

    3-stage filter (when `apply_filter=True`):
      1. Confidence quantile filter (removes low-confidence sky/background hallucinations)
      2. 2D pointmap 4-neighbor jump filter (removes depth-bleeding silhouettes / flying bridges)
      3. Vectorized 3D voxel-neighborhood density filter (removes isolated floating dust)
    """
    wp_mm = bundle.world_points.astype(np.float64) * scale_mm
    cf = bundle.conf.astype(np.float64)
    col = bundle.colors
    nrm = compute_pointmap_normals(wp_mm)

    n_views, h, w, _ = wp_mm.shape
    total_pixels = n_views * h * w

    finite_mask = np.isfinite(wp_mm).all(axis=-1) & np.isfinite(cf) & np.isfinite(nrm).all(axis=-1)
    n_finite = int(finite_mask.sum())

    # Diagnostic ground-truth-free indicator: dark sky pixels (RGB max < 25) in synthetic scene
    dark_sky_mask = col.max(axis=-1) < 25
    n_dark_sky_finite = int((finite_mask & dark_sky_mask).sum())

    stage_stats: dict[str, Any] = {
        "total_pixels": total_pixels,
        "finite_with_normal": n_finite,
        "dark_sky_in_finite": n_dark_sky_finite,
    }

    keep_grid = finite_mask.copy()

    if apply_filter:
        # Stage 1: Confidence quantile (skip if confidence is constant, e.g. GT=1.0)
        c_fin = cf[keep_grid]
        if len(c_fin) > 0 and float(c_fin.max() - c_fin.min()) > 1e-6 and conf_quantile > 0:
            c_thr = float(np.quantile(c_fin, conf_quantile))
            keep_grid &= cf >= c_thr
        else:
            c_thr = float(c_fin.min()) if len(c_fin) > 0 else 0.0
        stage_stats["conf_threshold"] = round(c_thr, 4)
        stage_stats["after_conf"] = int(keep_grid.sum())

        # Stage 2: 2D depth-jump (edge-bleeding) filter
        jump_ok = np.zeros((n_views, h, w), dtype=bool)
        for v in range(n_views):
            jmap = compute_pointmap_jump_map(wp_mm[v])
            jump_ok[v] = np.isfinite(jmap) & (jmap <= jump_thr_mm)
        keep_grid &= jump_ok
        stage_stats["jump_thr_mm"] = jump_thr_mm
        stage_stats["after_jump"] = int(keep_grid.sum())
    else:
        stage_stats["after_conf"] = n_finite
        stage_stats["after_jump"] = n_finite

    pts = wp_mm[keep_grid]
    normals = nrm[keep_grid].astype(np.float64)
    confs = cf[keep_grid]
    colors = col[keep_grid]
    dark_sky_kept = dark_sky_mask[keep_grid]

    # Deterministic stride subsample before 3D SOR / RANSAC for fast uniform runtime
    if len(pts) > max_points:
        sel = np.linspace(0, len(pts) - 1, max_points, dtype=int)
        pts = pts[sel]
        normals = normals[sel]
        confs = confs[sel]
        colors = colors[sel]
        dark_sky_kept = dark_sky_kept[sel]

    n_pre_sor = len(pts)
    if apply_filter and n_pre_sor > 0:
        sor_keep = voxel_density_filter_fast(pts, voxel_mm=voxel_sor_mm, min_nb_points=min_nb_pts)
        pts = pts[sor_keep]
        normals = normals[sor_keep]
        confs = confs[sor_keep]
        colors = colors[sor_keep]
        dark_sky_kept = dark_sky_kept[sor_keep]

    # Compute rejection stats (scaled back to pre-subsample basis accurately)
    sor_keep_rate = len(pts) / max(n_pre_sor, 1)
    effective_kept = int(round(stage_stats["after_jump"] * sor_keep_rate))
    total_rejection_pct = (1.0 - effective_kept / max(n_finite, 1)) * 100.0
    sky_in_kept_pct = float(dark_sky_kept.mean() * 100.0) if len(dark_sky_kept) > 0 else 0.0
    sky_est_remaining = int(round(effective_kept * (sky_in_kept_pct / 100.0)))
    sky_rejection_pct = (
        (1.0 - sky_est_remaining / max(n_dark_sky_finite, 1)) * 100.0
        if n_dark_sky_finite > 0
        else 0.0
    )

    stage_stats.update({
        "after_sor_sampled": int(len(pts)),
        "effective_kept_est": effective_kept,
        "total_rejection_pct": round(total_rejection_pct, 2),
        "dark_sky_pct_in_kept": round(sky_in_kept_pct, 3),
        "dark_sky_rejection_pct": round(sky_rejection_pct, 2),
    })

    return {
        "pts": pts,
        "normals": normals,
        "confs": confs,
        "colors": colors,
        "stats": stage_stats,
    }


# ------------------------------------------------------------------ Plane Fitting Primitives
def fit_plane_svd(pts: np.ndarray, ref_normal: np.ndarray | None = None) -> tuple[np.ndarray, float]:
    """Fit plane n·x + d = 0 via SVD; orient n to agree with ref_normal if provided."""
    c = pts.mean(axis=0)
    X = pts - c
    _, _, vt = np.linalg.svd(X, full_matrices=False)
    n = vt[-1]
    n = n / (np.linalg.norm(n) + 1e-12)
    if ref_normal is not None and float(n @ ref_normal) < 0:
        n = -n
    d = -float(n @ c)
    return n, d


def fit_plane_ransac(
    pts: np.ndarray,
    *,
    tol_mm: float = 12.0,
    iters: int = 250,
    ref_normal: np.ndarray | None = None,
    min_normal_cos: float = 0.0,
    seed: int = 42,
) -> dict[str, Any]:
    """RANSAC + IRLS 3D plane fitting with detailed residual statistics."""
    n_pts = len(pts)
    if n_pts < 20:
        return {"ok": False, "n_inliers": 0, "reason": f"too few points ({n_pts})"}

    rng = np.random.default_rng(seed)
    # Subsample candidate pool for fast hypothesis scoring
    eval_pts = pts if n_pts <= 30000 else pts[rng.choice(n_pts, 30000, replace=False)]

    best_n = None
    best_d = 0.0
    best_cnt = -1

    idx3 = rng.integers(0, len(eval_pts), size=(iters, 3))
    p0 = eval_pts[idx3[:, 0]]
    p1 = eval_pts[idx3[:, 1]]
    p2 = eval_pts[idx3[:, 2]]
    normals = np.cross(p1 - p0, p2 - p0)
    norms = np.linalg.norm(normals, axis=1)

    for k in range(iters):
        if norms[k] < 1e-6:
            continue
        nk = normals[k] / norms[k]
        if ref_normal is not None:
            dot = float(nk @ ref_normal)
            if abs(dot) < min_normal_cos:
                continue
            if dot < 0:
                nk = -nk
        dk = -float(nk @ p0[k])
        cnt = int(np.sum(np.abs(eval_pts @ nk + dk) <= tol_mm))
        if cnt > best_cnt:
            best_cnt = cnt
            best_n = nk
            best_d = dk

    if best_n is None or best_cnt < 10:
        return {"ok": False, "n_inliers": 0, "reason": "RANSAC found no valid plane"}

    # Refine on ALL pts with 2 rounds of trimmed SVD
    inliers = np.abs(pts @ best_n + best_d) <= tol_mm
    for _ in range(2):
        if inliers.sum() < 10:
            break
        best_n, best_d = fit_plane_svd(pts[inliers], ref_normal=ref_normal if ref_normal is not None else best_n)
        res_all = np.abs(pts @ best_n + best_d)
        inliers = res_all <= tol_mm

    res_in = np.abs(pts[inliers] @ best_n + best_d)
    # Also compute unclipped residual on candidate pool (shows outlier pull before vs after!)
    res_pool = np.abs(pts @ best_n + best_d)
    centroid = pts[inliers].mean(axis=0)
    return {
        "ok": True,
        "normal": best_n,
        "d": float(best_d),
        "offset_along_normal": float(-best_d),
        "centroid": centroid,
        "n_candidates": int(n_pts),
        "n_inliers": int(inliers.sum()),
        "inlier_ratio": float(inliers.mean()),
        "rmse_mm": float(np.sqrt(np.mean(res_in**2))),
        "mad_mm": float(np.median(res_in)),
        "p95_mm": float(np.percentile(res_in, 95)),
        "pool_p90_mm": float(np.percentile(res_pool, 90)),
    }


def find_1d_mode_band(
    values: np.ndarray,
    *,
    bin_mm: float = 4.0,
    band_half_mm: float = 22.0,
    prefer: str = "dominant",
    min_peak_frac: float = 0.25,
) -> tuple[float, np.ndarray]:
    """Find a 1D peak in `values` and return (peak_pos, boolean_mask_within_band).

    `prefer`:
      - "dominant": global highest density bin (smoothed by 3-bin box filter)
      - "min": smallest-coordinate local peak with density >= min_peak_frac * max_density
      - "max": largest-coordinate local peak with density >= min_peak_frac * max_density
    """
    if len(values) == 0:
        return float("nan"), np.zeros(0, dtype=bool)
    lo = float(np.percentile(values, 1)) - bin_mm
    hi = float(np.percentile(values, 99)) + bin_mm
    if hi - lo < bin_mm * 2:
        med = float(np.median(values))
        return med, np.abs(values - med) <= band_half_mm

    nbins = max(8, min(1500, int(np.ceil((hi - lo) / bin_mm))))
    hist, edges = np.histogram(values, bins=nbins, range=(lo, hi))
    centers = 0.5 * (edges[:-1] + edges[1:])
    # 3-bin triangular smoothing
    smooth = np.convolve(hist.astype(np.float64), [0.25, 0.5, 0.25], mode="same")
    max_h = float(smooth.max())
    if max_h <= 0:
        med = float(np.median(values))
        return med, np.abs(values - med) <= band_half_mm

    if prefer == "dominant":
        best_i = int(np.argmax(smooth))
    else:
        # Find local maxima above threshold
        thr = max_h * min_peak_frac
        padded = np.r_[0.0, smooth, 0.0]
        is_peak = (smooth >= padded[:-2]) & (smooth >= padded[2:]) & (smooth >= thr)
        peak_idxs = np.flatnonzero(is_peak)
        if len(peak_idxs) == 0:
            best_i = int(np.argmax(smooth))
        elif prefer == "min":
            best_i = int(peak_idxs[0])
        else:
            best_i = int(peak_idxs[-1])

    peak_val = float(centers[best_i])
    mask = np.abs(values - peak_val) <= band_half_mm
    if mask.sum() >= 5:
        peak_val = float(np.median(values[mask]))
        mask = np.abs(values - peak_val) <= band_half_mm
    return peak_val, mask


# ------------------------------------------------------------------ L2.5 Cabinet Parameterizer
def fit_cabinet_l25(
    pts_mm: np.ndarray,
    normals: np.ndarray,
    a4_center_mm: np.ndarray,
    *,
    a4_normal_hint: np.ndarray | None = None,
    plane_tol_mm: float = 15.0,
) -> dict[str, Any]:
    """Automatically extract canonical cabinet frame + 6 structural inner planes (zero GT used).

    Returns dict containing:
      - `R_to_cab` (3x3), `t_to_cab` (3,): transforms scaled mm points to canonical cabinet frame
        (X = Left->Right, Y = Front->Back inward depth, Z = Floor->Up height)
      - `dimensions_mm`: inner_width_X, inner_depth_Y, inner_height_Z, outer_height_Z, mid_shelf_Z
      - `planes`: fitted 3D plane diagnostics (residual RMSE/MAD/p95, inlier count, position)
    """
    if len(pts_mm) < 200:
        return {"ok": False, "reason": "Insufficient points for L2.5 cabinet fitting"}

    # 1. Floor plane via RANSAC
    # Use broad neighborhood around A4 center (within 2500 mm) so far sky artifacts don't hijack floor RANSAC
    d_a4 = np.linalg.norm(pts_mm - a4_center_mm[None, :], axis=1)
    near_scene = d_a4 < 2500.0
    scene_pts = pts_mm[near_scene] if near_scene.sum() > 500 else pts_mm
    scene_nrm = normals[near_scene] if near_scene.sum() > 500 else normals

    # Select roughly horizontal points using a4_normal_hint if given, else global RANSAC
    if a4_normal_hint is not None:
        # Ensure hint points toward majority of points above floor
        hint = a4_normal_hint / (np.linalg.norm(a4_normal_hint) + 1e-12)
        h_proj = (scene_pts - a4_center_mm[None, :]) @ hint
        if float(np.percentile(h_proj, 90)) < abs(float(np.percentile(h_proj, 10))):
            hint = -hint
        horiz_cand = scene_pts[np.abs(scene_nrm @ hint) > 0.70]
        if len(horiz_cand) < 200:
            horiz_cand = scene_pts
        floor_fit = fit_plane_ransac(
            horiz_cand, tol_mm=12.0, iters=300, ref_normal=hint, min_normal_cos=0.75, seed=11
        )
    else:
        floor_fit = fit_plane_ransac(scene_pts, tol_mm=12.0, iters=400, seed=11)

    if not floor_fit["ok"]:
        return {"ok": False, "reason": f"Floor plane fit failed: {floor_fit.get('reason')}"}

    z_axis = floor_fit["normal"].copy()
    # Orient +Z upward (toward the bulk of above-floor points)
    z_vals_all = scene_pts @ z_axis + floor_fit["d"]
    if float(np.percentile(z_vals_all, 92)) < abs(float(np.percentile(z_vals_all, 8))):
        z_axis = -z_axis
        floor_d = -floor_fit["d"]
    else:
        floor_d = floor_fit["d"]

    # Build temporary tangent frame (u0, v0, z_axis)
    ref = np.array([1.0, 0.0, 0.0]) if abs(z_axis[0]) < 0.8 else np.array([0.0, 1.0, 0.0])
    u0 = np.cross(ref, z_axis)
    u0 /= np.linalg.norm(u0)
    v0 = np.cross(z_axis, u0)

    # 2. Isolate above-floor cabinet region (avoid far background > 1800 mm from A4 center)
    # Note: threshold 12.0 mm sits cleanly between floor noise (Z~0) and cabinet bottom board (Z~20 mm)
    z_height = pts_mm @ z_axis + floor_d
    dist_xy_a4 = np.hypot((pts_mm - a4_center_mm) @ u0, (pts_mm - a4_center_mm) @ v0)
    above = (z_height > 12.0) & (z_height < 1400.0) & (dist_xy_a4 < 1600.0)
    if above.sum() < 200:
        return {"ok": False, "reason": f"Too few above-floor cabinet points ({above.sum()})"}

    cab_pts_raw = pts_mm[above]
    cab_nrm_raw = normals[above]

    # 3. Manhattan horizontal azimuth estimation via 4-fold circular histogram on vertical walls
    nz = cab_nrm_raw @ z_axis
    vert_mask = np.abs(nz) < 0.30
    if vert_mask.sum() < 100:
        vert_mask = np.abs(nz) < 0.50
    vn = cab_nrm_raw[vert_mask]
    nu = vn @ u0
    nv = vn @ v0
    phi = np.arctan2(nv, nu)  # [-pi, pi]
    # Fold mod (pi/2) -> [0, pi/2)
    phi_mod = np.mod(phi, np.pi / 2.0)
    hist, edges = np.histogram(phi_mod, bins=90, range=(0.0, np.pi / 2.0))
    smooth_h = np.convolve(np.r_[hist[-1], hist, hist[0]], [0.25, 0.5, 0.25], mode="valid")
    peak_ang = float(0.5 * (edges[int(np.argmax(smooth_h))] + edges[int(np.argmax(smooth_h)) + 1]))
    # Refine peak angle using 4-fold circular mean within +-12 deg of peak
    ang_diff = np.angle(np.exp(1j * 4.0 * (phi_mod - peak_ang))) / 4.0
    near_peak = np.abs(ang_diff) < np.deg2rad(12.0)
    if near_peak.sum() > 20:
        theta = peak_ang + float(np.median(ang_diff[near_peak]))
    else:
        theta = peak_ang

    h1 = np.cos(theta) * u0 + np.sin(theta) * v0
    h2 = -np.sin(theta) * u0 + np.cos(theta) * v0

    # Disambiguate +Y (Front -> Back inward depth) using A4 center -> cabinet median vector
    cab_med = np.median(cab_pts_raw, axis=0)
    to_cab = cab_med - a4_center_mm
    to_cab_h = to_cab - (to_cab @ z_axis) * z_axis
    cands = [h1, -h1, h2, -h2]
    y_axis = max(cands, key=lambda v: float(v @ to_cab_h))
    # Right-handed: X = Y x Z (Left -> Right width)
    x_axis = np.cross(y_axis, z_axis)
    x_axis /= np.linalg.norm(x_axis)
    y_axis = np.cross(z_axis, x_axis)
    y_axis /= np.linalg.norm(y_axis)

    R_init = np.vstack([x_axis, y_axis, z_axis])  # rows are new basis vectors

    # Transform points & normals into initial canonical frame (Z=0 is floor, Y=0 temporarily at a4_center)
    def apply_frame(P, N, R, origin_z_d):
        P_c = P @ R.T
        P_c[:, 2] = P @ R[2] + origin_z_d
        N_c = N @ R.T
        return P_c, N_c

    P_all, N_all = apply_frame(pts_mm, normals, R_init, floor_d)
    P_cab = P_all[above]
    N_cab = N_all[above]

    # Tight cabinet X/Y/Z bounds (robust p2..p98 of above-floor cluster)
    # First restrict around cabinet lateral core (remove peripheral wall/sky clutter if any)
    a4_c = a4_center_mm @ R_init.T
    # Cabinet lies strictly behind A4 (Y > a4_c[1] + 50)
    behind_a4 = (P_cab[:, 1] > a4_c[1] + 50.0) & (np.abs(P_cab[:, 0] - a4_c[0]) < 900.0)
    if behind_a4.sum() > 200:
        P_cab = P_cab[behind_a4]
        N_cab = N_cab[behind_a4]

    x_lo, x_hi = float(np.percentile(P_cab[:, 0], 2)), float(np.percentile(P_cab[:, 0], 98))
    y_lo, y_hi = float(np.percentile(P_cab[:, 1], 2)), float(np.percentile(P_cab[:, 1], 98))
    z_hi = float(np.percentile(P_cab[:, 2], 98))

    # 4. Fit Left Inner Side Panel (n_x > +0.70, near left side [x_lo - 40, x_lo + 140])
    m_li = (
        (N_cab[:, 0] > 0.70)
        & (P_cab[:, 0] >= x_lo - 40.0)
        & (P_cab[:, 0] <= x_lo + 140.0)
        & (P_cab[:, 2] >= 30.0)
        & (P_cab[:, 2] <= z_hi - 20.0)
    )
    x_li_peak, b_li = find_1d_mode_band(P_cab[m_li, 0], bin_mm=4.0, band_half_mm=28.0, prefer="min")
    left_inner_fit = fit_plane_ransac(
        P_cab[m_li][b_li], tol_mm=plane_tol_mm, iters=200, ref_normal=np.array([1.0, 0.0, 0.0]), min_normal_cos=0.90
    )

    # 5. Fit Right Inner Side Panel (n_x < -0.70, near right side [x_hi - 140, x_hi + 40])
    m_ri = (
        (N_cab[:, 0] < -0.70)
        & (P_cab[:, 0] >= x_hi - 140.0)
        & (P_cab[:, 0] <= x_hi + 40.0)
        & (P_cab[:, 2] >= 30.0)
        & (P_cab[:, 2] <= z_hi - 20.0)
    )
    x_ri_peak, b_ri = find_1d_mode_band(P_cab[m_ri, 0], bin_mm=4.0, band_half_mm=28.0, prefer="max")
    right_inner_fit = fit_plane_ransac(
        P_cab[m_ri][b_ri], tol_mm=plane_tol_mm, iters=200, ref_normal=np.array([-1.0, 0.0, 0.0]), min_normal_cos=0.90
    )

    x_left_pos = float(left_inner_fit["centroid"][0]) if left_inner_fit["ok"] else x_li_peak
    x_right_pos = float(right_inner_fit["centroid"][0]) if right_inner_fit["ok"] else x_ri_peak

    # 6. Fit Back Inner Wall (n_y < -0.70, inside X bounds, deepest peak near y_hi)
    m_back = (
        (N_cab[:, 1] < -0.70)
        & (P_cab[:, 0] >= x_left_pos + 15.0)
        & (P_cab[:, 0] <= x_right_pos - 15.0)
        & (P_cab[:, 2] >= 30.0)
        & (P_cab[:, 2] <= z_hi - 20.0)
        & (P_cab[:, 1] >= y_hi - 150.0)
    )
    y_back_peak, b_back = find_1d_mode_band(P_cab[m_back, 1], bin_mm=4.0, band_half_mm=30.0, prefer="max")
    back_inner_fit = fit_plane_ransac(
        P_cab[m_back][b_back], tol_mm=plane_tol_mm, iters=250, ref_normal=np.array([0.0, -1.0, 0.0]), min_normal_cos=0.90
    )
    y_back_pos = float(back_inner_fit["centroid"][1]) if back_inner_fit["ok"] else y_back_peak

    # 7. Fit Front Opening Plane (cabinet frame rim: points near side walls or top/bottom edges facing -Y)
    near_frame = (
        (np.abs(P_cab[:, 0] - x_left_pos) <= 45.0)
        | (np.abs(P_cab[:, 0] - x_right_pos) <= 45.0)
        | (P_cab[:, 2] >= z_hi - 45.0)
        | (P_cab[:, 2] <= 45.0)
    )
    m_front = (
        (N_cab[:, 1] < -0.60)
        & near_frame
        & (P_cab[:, 1] <= y_lo + 90.0)
    )
    y_front_peak, b_front = find_1d_mode_band(P_cab[m_front, 1], bin_mm=3.0, band_half_mm=22.0, prefer="min")
    front_fit = fit_plane_ransac(
        P_cab[m_front][b_front], tol_mm=plane_tol_mm, iters=200, ref_normal=np.array([0.0, -1.0, 0.0]), min_normal_cos=0.88
    )
    y_front_pos = float(front_fit["centroid"][1]) if front_fit["ok"] else y_front_peak

    # 8. Fit Bottom Inner Board (n_z > +0.70, inside cabinet X & Y, Z in [8, 90] mm above floor)
    m_bot = (
        (N_cab[:, 2] > 0.70)
        & (P_cab[:, 0] >= x_left_pos + 20.0)
        & (P_cab[:, 0] <= x_right_pos - 20.0)
        & (P_cab[:, 1] >= y_front_pos + 15.0)
        & (P_cab[:, 1] <= y_back_pos - 15.0)
        & (P_cab[:, 2] >= 8.0)
        & (P_cab[:, 2] <= 90.0)
    )
    z_bot_peak, b_bot = find_1d_mode_band(P_cab[m_bot, 2], bin_mm=3.0, band_half_mm=20.0, prefer="dominant")
    bottom_inner_fit = fit_plane_ransac(
        P_cab[m_bot][b_bot], tol_mm=12.0, iters=200, ref_normal=np.array([0.0, 0.0, 1.0]), min_normal_cos=0.90
    )
    z_bot_pos = float(bottom_inner_fit["centroid"][2]) if bottom_inner_fit["ok"] else z_bot_peak

    # 9. Fit Top Inner Ceiling (n_z < -0.70, inside cabinet X & Y, Z near top [z_hi - 110, z_hi + 20])
    m_top_in = (
        (N_cab[:, 2] < -0.70)
        & (P_cab[:, 0] >= x_left_pos + 20.0)
        & (P_cab[:, 0] <= x_right_pos - 20.0)
        & (P_cab[:, 1] >= y_front_pos + 10.0)
        & (P_cab[:, 1] <= y_back_pos - 10.0)
        & (P_cab[:, 2] >= z_hi - 110.0)
    )
    z_top_in_peak, b_top_in = find_1d_mode_band(P_cab[m_top_in, 2], bin_mm=3.0, band_half_mm=22.0, prefer="max")
    top_inner_fit = fit_plane_ransac(
        P_cab[m_top_in][b_top_in], tol_mm=14.0, iters=200, ref_normal=np.array([0.0, 0.0, -1.0]), min_normal_cos=0.90
    )
    z_top_in_pos = float(top_inner_fit["centroid"][2]) if top_inner_fit["ok"] else z_top_in_peak

    # Bonus: Top Outer surface & Middle Shelf top
    m_top_out = (
        (N_cab[:, 2] > 0.70)
        & (P_cab[:, 0] >= x_left_pos - 30.0)
        & (P_cab[:, 0] <= x_right_pos + 30.0)
        & (P_cab[:, 2] >= z_hi - 60.0)
    )
    z_top_out_peak, b_top_out = find_1d_mode_band(P_cab[m_top_out, 2], bin_mm=3.0, band_half_mm=20.0, prefer="max")
    top_outer_fit = fit_plane_ransac(
        P_cab[m_top_out][b_top_out], tol_mm=12.0, iters=150, ref_normal=np.array([0.0, 0.0, 1.0]), min_normal_cos=0.90
    )
    z_top_out_pos = float(top_outer_fit["centroid"][2]) if top_outer_fit["ok"] else z_top_out_peak

    m_shelf = (
        (N_cab[:, 2] > 0.70)
        & (P_cab[:, 0] >= x_left_pos + 20.0)
        & (P_cab[:, 0] <= x_right_pos - 20.0)
        & (P_cab[:, 1] >= y_front_pos + 15.0)
        & (P_cab[:, 1] <= y_back_pos - 15.0)
        & (P_cab[:, 2] >= z_bot_pos + 150.0)
        & (P_cab[:, 2] <= z_top_in_pos - 150.0)
    )
    z_shelf_pos = float("nan")
    shelf_fit = {"ok": False}
    if m_shelf.sum() > 50:
        z_sh_peak, b_sh = find_1d_mode_band(P_cab[m_shelf, 2], bin_mm=4.0, band_half_mm=20.0, prefer="dominant")
        shelf_fit = fit_plane_ransac(
            P_cab[m_shelf][b_sh], tol_mm=12.0, iters=150, ref_normal=np.array([0.0, 0.0, 1.0]), min_normal_cos=0.90
        )
        z_shelf_pos = float(shelf_fit["centroid"][2]) if shelf_fit["ok"] else z_sh_peak

    # 10. Refine canonical frame using fitted back/side normals so cabinet axes are locked to real geometry
    # Compute small residual yaw correction from left/right/back normals in initial canonical frame
    yaw_vecs = []
    if left_inner_fit["ok"]:
        n = left_inner_fit["normal"]
        yaw_vecs.append(np.array([n[0], n[1]]))
    if right_inner_fit["ok"]:
        n = -right_inner_fit["normal"]
        yaw_vecs.append(np.array([n[0], n[1]]))
    if back_inner_fit["ok"]:
        # -n_back points along +Y -> rotate -90 deg to get +X
        n = -back_inner_fit["normal"]
        yaw_vecs.append(np.array([n[1], -n[0]]))
    if yaw_vecs:
        mean_x2d = np.mean(yaw_vecs, axis=0)
        dyaw = float(np.arctan2(mean_x2d[1], mean_x2d[0]))
        c_y, s_y = np.cos(dyaw), np.sin(dyaw)
        R_yaw = np.array([[c_y, s_y, 0.0], [-s_y, c_y, 0.0], [0.0, 0.0, 1.0]])
    else:
        R_yaw = np.eye(3)

    R_final = R_yaw @ R_init
    # Final translation places origin at: X=cabinet_mid, Y=front_opening, Z=floor
    x_mid = 0.5 * (x_left_pos + x_right_pos)
    t_init = np.array([0.0, 0.0, floor_d], dtype=np.float64)
    offset_final = R_yaw @ np.array([x_mid, y_front_pos, 0.0], dtype=np.float64)
    t_final = R_yaw @ t_init - offset_final

    # Compute exact inner dimensions directly from plane-to-plane distances (using plane offsets along axes)
    inner_width_x = float(x_right_pos - x_left_pos)
    inner_depth_y = float(y_back_pos - y_front_pos)
    inner_height_z = float(z_top_in_pos - z_bot_pos)

    def summarize_plane(fit: dict[str, Any], pos: float, axis_name: str) -> dict[str, Any]:
        if not fit.get("ok"):
            return {"ok": False, "pos_mm": round(pos, 2)}
        return {
            "ok": True,
            "axis": axis_name,
            "pos_mm": round(pos, 2),
            "n_inliers": fit["n_inliers"],
            "inlier_ratio": round(fit["inlier_ratio"], 3),
            "rmse_mm": round(fit["rmse_mm"], 2),
            "mad_mm": round(fit["mad_mm"], 2),
            "p95_mm": round(fit["p95_mm"], 2),
            "pool_p90_mm": round(fit["pool_p90_mm"], 2),
        }

    # Evaluate floor plane residual in the same format
    floor_summary = summarize_plane(floor_fit, 0.0, "Z")

    return {
        "ok": True,
        "R_to_cab": R_final,
        "t_to_cab": t_final,
        "dimensions_mm": {
            "inner_width_X": round(inner_width_x, 2),
            "inner_depth_Y": round(inner_depth_y, 2),
            "inner_height_Z": round(inner_height_z, 2),
            "outer_height_Z": round(z_top_out_pos, 2),
            "mid_shelf_top_Z": round(z_shelf_pos, 2) if np.isfinite(z_shelf_pos) else None,
            "bottom_inner_Z": round(z_bot_pos, 2),
            "top_inner_Z": round(z_top_in_pos, 2),
        },
        "planes": {
            "floor": floor_summary,
            "left_inner": summarize_plane(left_inner_fit, x_left_pos - x_mid, "X"),
            "right_inner": summarize_plane(right_inner_fit, x_right_pos - x_mid, "X"),
            "back_inner": summarize_plane(back_inner_fit, y_back_pos - y_front_pos, "Y"),
            "front_frame": summarize_plane(front_fit, 0.0, "Y"),
            "bottom_inner": summarize_plane(bottom_inner_fit, z_bot_pos, "Z"),
            "top_inner": summarize_plane(top_inner_fit, z_top_in_pos, "Z"),
            "top_outer": summarize_plane(top_outer_fit, z_top_out_pos, "Z"),
            "mid_shelf": summarize_plane(shelf_fit, z_shelf_pos, "Z"),
        },
    }


def eval_corridor_residuals(
    pts_mm: np.ndarray,
    normals: np.ndarray,
    fit_ref: dict[str, Any],
    corridor_mm: float = 40.0,
) -> dict[str, dict[str, Any]]:
    """Evaluate plane residuals on any cloud (raw or filtered) in the SAME fitted canonical frame.

    Measures points with matching outward normal inside a +-`corridor_mm` slab around each
    fitted structural plane, giving an apples-to-apples before/after filtering plane quality metric.
    """
    R = fit_ref["R_to_cab"]
    t = fit_ref["t_to_cab"]
    P = pts_mm @ R.T + t[None, :]
    N = normals @ R.T
    pl = fit_ref["planes"]
    xl = pl["left_inner"]["pos_mm"]
    xr = pl["right_inner"]["pos_mm"]
    yb = pl["back_inner"]["pos_mm"]
    zb = pl["bottom_inner"]["pos_mm"]
    zt = pl["top_inner"]["pos_mm"]

    specs = [
        ("left_inner", 0, xl, (N[:, 0] > 0.70) & (P[:, 1] > 10) & (P[:, 1] < yb) & (P[:, 2] > zb + 10) & (P[:, 2] < zt - 10)),
        ("right_inner", 0, xr, (N[:, 0] < -0.70) & (P[:, 1] > 10) & (P[:, 1] < yb) & (P[:, 2] > zb + 10) & (P[:, 2] < zt - 10)),
        ("back_inner", 1, yb, (N[:, 1] < -0.70) & (P[:, 0] > xl + 15) & (P[:, 0] < xr - 15) & (P[:, 2] > zb + 10) & (P[:, 2] < zt - 10)),
        ("bottom_inner", 2, zb, (N[:, 2] > 0.70) & (P[:, 0] > xl + 15) & (P[:, 0] < xr - 15) & (P[:, 1] > 10) & (P[:, 1] < yb - 10)),
        ("top_inner", 2, zt, (N[:, 2] < -0.70) & (P[:, 0] > xl + 15) & (P[:, 0] < xr - 15) & (P[:, 1] > 10) & (P[:, 1] < yb - 10)),
        ("floor", 2, 0.0, (N[:, 2] > 0.70) & (P[:, 1] < -20) & (P[:, 1] > -1200) & (np.abs(P[:, 0]) < 1200)),
    ]
    out: dict[str, dict[str, Any]] = {}
    for name, ax, pos, region in specs:
        m = region & (np.abs(P[:, ax] - pos) <= corridor_mm)
        if m.sum() < 10:
            out[name] = {"n": int(m.sum()), "rmse_mm": None, "mad_mm": None, "p95_mm": None}
            continue
        err = np.abs(P[m, ax] - pos)
        out[name] = {
            "n": int(m.sum()),
            "rmse_mm": round(float(np.sqrt(np.mean(err**2))), 2),
            "mad_mm": round(float(np.median(err)), 2),
            "p95_mm": round(float(np.percentile(err, 95)), 2),
        }
    return out


def transform_points_to_cabinet_mm(
    pts_raw: np.ndarray,
    scale_mm: float,
    R_to_cab: np.ndarray,
    t_to_cab: np.ndarray,
) -> np.ndarray:
    """Transform raw Role A model-frame points into canonical cabinet mm coordinates (X=W, Y=D, Z=H)."""
    pts_mm = np.asarray(pts_raw, dtype=np.float64) * float(scale_mm)
    return pts_mm @ R_to_cab.T + t_to_cab[None, :]
