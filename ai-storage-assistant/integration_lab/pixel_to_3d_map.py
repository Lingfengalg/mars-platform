# -*- coding: utf-8 -*-
"""
Unified Original-Image Pixel / 2D Mask <-> Role A 3D Pointmap Interface.

Bridges Role A reconstruction outputs (`pointmaps.npz`, `preprocess_meta.json`,
`run_meta.json`) with Role B (2D instance masks/bboxes in original photo space)
and Role D (calibration marker endpoints / multi-view corner checks).

Supported Role A preprocessing conventions:
  - Identity (synthetic GT)
  - VGGT `crop` / `pad` (resize width=518, round H to multiple of 14, optional center crop or pad)
  - MapAnything default resize / center-crop
  - DepthAnything3 (DA3-Base / DA3-Large) aspect-preserving resize / crop

Core mapping contract (after EXIF transpose):
  u_model = (u_orig + offset) * scale_x - crop_x - offset
  v_model = (v_orig + offset) * scale_y - crop_y - offset
where `offset = 0.5` for exact pixel-center bilinear resampling (align_corners=False),
or `offset = 0.0` to match Role A's legacy `common_io.orig_pixel_to_model_pixel`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np


def infer_preprocess_transform(
    orig_w: int,
    orig_h: int,
    model_w: int,
    model_h: int,
    method: str = "generic",
    preprocess_mode: str = "default",
) -> dict[str, float]:
    """Derive exact orig -> model affine pixel transform when metadata is absent or synthesized.

    Returns dict with keys: `scale_x`, `scale_y`, `crop_x`, `crop_y`.
    Convention: u_model = u_orig * scale_x - crop_x (negative crop_x means left padding).
    """
    m = method.lower()
    mode = preprocess_mode.lower()

    if m == "vggt":
        if mode == "pad":
            s = min(model_w / orig_w, model_h / orig_h)
            pad_x = (model_w - orig_w * s) / 2.0
            pad_y = (model_h - orig_h * s) / 2.0
            return {"scale_x": s, "scale_y": s, "crop_x": -pad_x, "crop_y": -pad_y}
        # VGGT crop mode: width resized to model_w (typically 518), height rounded to mult of 14,
        # then center-cropped vertically if > model_h (typically 518).
        scale_x = model_w / orig_w
        unclipped_h = round(orig_h * scale_x / 14.0) * 14.0
        scale_y = unclipped_h / orig_h
        crop_y = max(0.0, (unclipped_h - model_h) / 2.0)
        return {"scale_x": scale_x, "scale_y": scale_y, "crop_x": 0.0, "crop_y": crop_y}

    # DA3 / MapAnything / generic aspect-preserving resize + optional center-crop
    ar_orig = orig_w / orig_h
    ar_model = model_w / model_h
    if abs(ar_orig - ar_model) / max(ar_orig, 1e-9) < 0.03:
        return {
            "scale_x": model_w / orig_w,
            "scale_y": model_h / orig_h,
            "crop_x": 0.0,
            "crop_y": 0.0,
        }
    if ar_orig > ar_model:
        s = model_h / orig_h
        crop_x = max(0.0, (orig_w * s - model_w) / 2.0)
        return {"scale_x": s, "scale_y": s, "crop_x": crop_x, "crop_y": 0.0}
    s = model_w / orig_w
    crop_y = max(0.0, (orig_h * s - model_h) / 2.0)
    return {"scale_x": s, "scale_y": s, "crop_x": 0.0, "crop_y": crop_y}


def orig_to_model_uv(
    u_orig: float | np.ndarray,
    v_orig: float | np.ndarray,
    img_meta: dict[str, Any],
    pixel_center: bool = True,
) -> tuple[float | np.ndarray, float | np.ndarray]:
    """Map EXIF-corrected original-image pixel (u_orig, v_orig) to model pointmap pixel (u_m, v_m)."""
    sx = float(img_meta["scale_x"])
    sy = float(img_meta["scale_y"])
    cx = float(img_meta.get("crop_x", 0.0))
    cy = float(img_meta.get("crop_y", 0.0))
    if pixel_center:
        u_m = (u_orig + 0.5) * sx - cx - 0.5
        v_m = (v_orig + 0.5) * sy - cy - 0.5
    else:
        u_m = u_orig * sx - cx
        v_m = v_orig * sy - cy
    return u_m, v_m


def model_to_orig_uv(
    u_model: float | np.ndarray,
    v_model: float | np.ndarray,
    img_meta: dict[str, Any],
    pixel_center: bool = True,
) -> tuple[float | np.ndarray, float | np.ndarray]:
    """Inverse map model pointmap pixel (u_model, v_model) back to original image coordinates."""
    sx = float(img_meta["scale_x"])
    sy = float(img_meta["scale_y"])
    cx = float(img_meta.get("crop_x", 0.0))
    cy = float(img_meta.get("crop_y", 0.0))
    if pixel_center:
        u_o = (u_model + 0.5 + cx) / sx - 0.5
        v_o = (v_model + 0.5 + cy) / sy - 0.5
    else:
        u_o = (u_model + cx) / sx
        v_o = (v_model + cy) / sy
    return u_o, v_o


def compute_pointmap_jump_map(world_points_view: np.ndarray) -> np.ndarray:
    """Compute per-pixel median 4-neighbor 3D Euclidean jump (in same units as world_points).

    Pixels on depth discontinuities (object silhouettes / flying bridges) have large jump values,
    whereas interior surface pixels have small smooth jumps.
    """
    h, w, _ = world_points_view.shape
    wp = world_points_view.astype(np.float64)
    jumps = np.full((4, h, w), np.nan, dtype=np.float64)
    # left, right, up, down differences
    jumps[0, :, 1:] = np.linalg.norm(wp[:, 1:, :] - wp[:, :-1, :], axis=-1)
    jumps[1, :, :-1] = jumps[0, :, 1:]
    jumps[2, 1:, :] = np.linalg.norm(wp[1:, :, :] - wp[:-1, :, :], axis=-1)
    jumps[3, :-1, :] = jumps[2, 1:, :]
    # Use 2nd-smallest valid neighbor jump (robust at corners where 2 neighbors are on the same surface
    # and 2 neighbors jump off the edge!)
    sorted_j = np.sort(jumps, axis=0)  # NaNs sort to end
    valid_cnt = np.sum(np.isfinite(jumps), axis=0)
    # Pick index 1 when >=2 finite neighbors exist, else index 0
    pick_idx = np.where(valid_cnt >= 2, 1, 0)
    out = np.take_along_axis(sorted_j, pick_idx[None, :, :], axis=0)[0]
    return out


@dataclass
class RunPointmapBundle:
    run_dir: Path
    exp_id: str
    method: str
    units: str
    preprocess_mode: str
    world_points: np.ndarray  # (N, H, W, 3) float32
    conf: np.ndarray          # (N, H, W) float32
    colors: np.ndarray        # (N, H, W, 3) uint8
    image_names: list[str]
    img_index: dict[str, tuple[int, dict[str, Any]]]
    run_meta: dict[str, Any]

    @classmethod
    def load(cls, run_dir: str | Path) -> "RunPointmapBundle":
        rdir = Path(run_dir)
        npz = np.load(rdir / "pointmaps.npz", allow_pickle=False)
        wp = npz["world_points"]
        cf = npz["conf"]
        col = npz["colors"]
        names = [str(x) for x in npz["image_names"].tolist()]

        run_meta_path = rdir / "run_meta.json"
        run_meta = json.loads(run_meta_path.read_text(encoding="utf-8")) if run_meta_path.exists() else {}
        method = run_meta.get("method", "unknown")
        units = run_meta.get("units", "relative")
        preprocess_mode = run_meta.get("preprocess_mode", "default")
        exp_id = run_meta.get("exp_id", rdir.name)

        prep_path = rdir / "preprocess_meta.json"
        if prep_path.exists():
            prep = json.loads(prep_path.read_text(encoding="utf-8"))
            img_index = {rec["filename"]: (idx, rec) for idx, rec in enumerate(prep["images"])}
        else:
            # Graceful fallback if preprocess_meta.json is missing
            _, mh, mw, _ = wp.shape
            img_index = {}
            for idx, fn in enumerate(names):
                img_index[fn] = (
                    idx,
                    {
                        "filename": fn,
                        "orig_w": mw,
                        "orig_h": mh,
                        "model_w": mw,
                        "model_h": mh,
                        "scale_x": 1.0,
                        "scale_y": 1.0,
                        "crop_x": 0.0,
                        "crop_y": 0.0,
                    },
                )

        return cls(
            run_dir=rdir,
            exp_id=exp_id,
            method=method,
            units=units,
            preprocess_mode=preprocess_mode,
            world_points=wp,
            conf=cf,
            colors=col,
            image_names=names,
            img_index=img_index,
            run_meta=run_meta,
        )

    def lookup_point_3d(
        self,
        view_name: str,
        u_orig: float,
        v_orig: float,
        *,
        mode: str = "adaptive",
        patch_radius: int = 1,
        pixel_center: bool = True,
    ) -> tuple[np.ndarray, float, dict[str, Any]]:
        """Map an original-image pixel (u_orig, v_orig) in `view_name` to a 3D world point.

        Modes:
          - "nearest": direct nearest model pixel lookup.
          - "patch_median": Role A baseline (top-half confidence median in (2r+1)x(2r+1) patch).
          - "bilinear": sub-pixel bilinear interpolation across the 4 surrounding pixels (requires all 4 finite).
          - "adaptive": uses bilinear when the 2x2 cell is smooth (no depth discontinuity), otherwise
            falls back to high-confidence foreground-consistent median in the local patch.
        """
        idx, meta = self.img_index[view_name]
        wp_v = self.world_points[idx]
        cf_v = self.conf[idx]
        h, w, _ = wp_v.shape

        um, vm = orig_to_model_uv(u_orig, v_orig, meta, pixel_center=pixel_center)
        # Original pixel coords in [0, W) x [0, H) can map up to W-0.5..W (bottom/right sub-pixel border).
        if not (-0.5 <= um <= w and -0.5 <= vm <= h):
            raise ValueError(
                f"Mapped pixel ({um:.2f}, {vm:.2f}) from orig ({u_orig:.2f}, {v_orig:.2f}) "
                f"is outside model frame ({w}x{h}) in {self.exp_id}/{view_name}."
            )
        um_c = float(np.clip(um, 0.0, w - 1.0))
        vm_c = float(np.clip(vm, 0.0, h - 1.0))
        cx, cy = int(round(um_c)), int(round(vm_c))

        info: dict[str, Any] = {
            "view": view_name,
            "orig_uv": [round(float(u_orig), 2), round(float(v_orig), 2)],
            "model_uv": [round(um, 3), round(vm, 3)],
            "mode_requested": mode,
            "mode_used": mode,
        }

        if mode == "nearest":
            p = wp_v[cy, cx].astype(np.float64)
            c = float(cf_v[cy, cx])
            if not np.isfinite(p).all():
                mode = "patch_median"
                info["mode_used"] = "patch_median_fallback"
            else:
                return p, c, info

        if mode in ("bilinear", "adaptive"):
            x0 = int(np.floor(um_c))
            y0 = int(np.floor(vm_c))
            x1 = min(x0 + 1, w - 1)
            y1 = min(y0 + 1, h - 1)
            fx = um_c - x0
            fy = vm_c - y0
            corners = np.stack(
                [wp_v[y0, x0], wp_v[y0, x1], wp_v[y1, x0], wp_v[y1, x1]], axis=0
            ).astype(np.float64)
            confs = np.array(
                [cf_v[y0, x0], cf_v[y0, x1], cf_v[y1, x0], cf_v[y1, x1]], dtype=np.float64
            )
            all_fin = bool(np.isfinite(corners).all() and np.isfinite(confs).all())

            can_bilinear = all_fin
            if all_fin and mode == "adaptive":
                # Check if 2x2 cell straddles a depth discontinuity by comparing its span
                # against local typical pixel step in a 5x5 neighborhood
                cell_span = float(np.max(np.linalg.norm(corners - corners.mean(0), axis=1)))
                py0, py1 = max(0, cy - 2), min(h, cy + 3)
                px0, px1 = max(0, cx - 2), min(w, cx + 3)
                sub = wp_v[py0:py1, px0:px1].astype(np.float64)
                du = np.linalg.norm(sub[:, 1:, :] - sub[:, :-1, :], axis=-1)
                dv = np.linalg.norm(sub[1:, :, :] - sub[:-1, :, :], axis=-1)
                steps = np.concatenate([du[np.isfinite(du)], dv[np.isfinite(dv)]])
                local_step = float(np.median(steps)) if len(steps) > 0 else cell_span
                info["cell_span"] = round(cell_span, 6)
                info["local_step"] = round(local_step, 6)
                # Discontinuity if 2x2 cell span > 3.5x local pixel step
                if local_step > 0 and cell_span > 3.5 * local_step:
                    can_bilinear = False

            if can_bilinear:
                weights = np.array(
                    [(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy], dtype=np.float64
                )
                p_bi = (corners * weights[:, None]).sum(axis=0)
                c_bi = float((confs * weights).sum())
                info["mode_used"] = "bilinear"
                return p_bi, c_bi, info

        # Patch median fallback (top-half confidence median)
        x0, x1 = max(0, cx - patch_radius), min(w, cx + patch_radius + 1)
        y0, y1 = max(0, cy - patch_radius), min(h, cy + patch_radius + 1)
        pts_p = wp_v[y0:y1, x0:x1].reshape(-1, 3).astype(np.float64)
        cf_p = cf_v[y0:y1, x0:x1].reshape(-1).astype(np.float64)
        valid = np.isfinite(pts_p).all(axis=1) & np.isfinite(cf_p)
        if not valid.any():
            raise ValueError(f"No finite 3D point around ({cx}, {cy}) in {self.exp_id}/{view_name}.")
        pv, cv = pts_p[valid], cf_p[valid]
        top = cv >= float(np.median(cv))
        p_med = np.median(pv[top], axis=0)
        info["mode_used"] = "patch_median"
        info["patch_valid_count"] = int(valid.sum())
        return p_med, float(np.mean(cv[top])), info

    def lookup_landmark_multiview(
        self,
        observations: Sequence[dict[str, Any]],
        *,
        mode: str = "adaptive",
        patch_radius: int = 1,
        pixel_center: bool = True,
        robust_fusion: str = "median",
        skip_out_of_bounds: bool = True,
    ) -> dict[str, Any]:
        """Fuse a 3D landmark across multiple views and report cross-view consistency metrics.

        `observations`: list of `{"img": "img_001.jpg", "u": float, "v": float}`.
        """
        pts = []
        confs = []
        per_view = []
        skipped_views = []
        for obs in observations:
            vn = obs["img"]
            if vn not in self.img_index:
                continue
            try:
                p3, c, info = self.lookup_point_3d(
                    vn, obs["u"], obs["v"], mode=mode, patch_radius=patch_radius, pixel_center=pixel_center
                )
            except ValueError as e:
                if skip_out_of_bounds:
                    skipped_views.append({"img": vn, "reason": str(e)})
                    continue
                raise
            pts.append(p3)
            confs.append(c)
            per_view.append({
                "img": vn,
                "orig_uv": [obs["u"], obs["v"]],
                "model_uv": info["model_uv"],
                "mode_used": info["mode_used"],
                "pt3d": p3.tolist(),
                "conf": c,
            })

        if not pts:
            raise ValueError(f"No valid view observations found in this bundle (skipped={skipped_views}).")
        arr = np.stack(pts, axis=0)
        if robust_fusion == "median":
            fused = np.median(arr, axis=0)
        elif robust_fusion == "conf_weighted":
            w = np.maximum(np.asarray(confs, dtype=np.float64), 1e-6)
            fused = (arr * w[:, None]).sum(axis=0) / w.sum()
        else:
            fused = arr.mean(axis=0)

        devs = np.linalg.norm(arr - fused[None, :], axis=1)
        # All pairwise distances
        if len(arr) >= 2:
            diffs = arr[:, None, :] - arr[None, :, :]
            pdist = np.linalg.norm(diffs, axis=-1)
            iu = np.triu_indices(len(arr), k=1)
            pair_dists = pdist[iu]
            pair_med = float(np.median(pair_dists))
            pair_max = float(np.max(pair_dists))
        else:
            pair_med = pair_max = 0.0

        return {
            "pt3d_fused": fused,
            "num_views": len(arr),
            "dev_median": float(np.median(devs)),
            "dev_max": float(np.max(devs)),
            "pairwise_median": pair_med,
            "pairwise_max": pair_max,
            "per_view": per_view,
        }

    def map_orig_mask_to_model(
        self,
        view_name: str,
        mask_orig: np.ndarray,
        *,
        erode_px: int = 0,
        pixel_center: bool = True,
    ) -> np.ndarray:
        """Warp an original-resolution 2D boolean mask (orig_h, orig_w) into model space (model_h, model_w).

        Uses exact inverse affine coordinate lookup (nearest-neighbor) so binary masks never
        bleed across object edges, even under VGGT crop/pad or arbitrary aspect-ratio scaling.
        """
        idx, meta = self.img_index[view_name]
        h_m, w_m, _ = self.world_points[idx].shape
        mask_b = np.asarray(mask_orig, dtype=bool)
        h_o, w_o = mask_b.shape

        # Compute inverse map: for each model pixel (u_m, v_m), find corresponding (u_o, v_o)
        uu_m, vv_m = np.meshgrid(np.arange(w_m, dtype=np.float64), np.arange(h_m, dtype=np.float64))
        uu_o, vv_o = model_to_orig_uv(uu_m, vv_m, meta, pixel_center=pixel_center)
        iu = np.rint(uu_o).astype(np.int64)
        iv = np.rint(vv_o).astype(np.int64)
        inside = (iu >= 0) & (iu < w_o) & (iv >= 0) & (iv < h_o)
        out = np.zeros((h_m, w_m), dtype=bool)
        out[inside] = mask_b[iv[inside], iu[inside]]

        if erode_px > 0 and out.any():
            k = 2 * int(erode_px) + 1
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
            out = cv2.erode(out.astype(np.uint8), kernel) > 0
        return out

    def mask_orig_to_3d(
        self,
        view_name: str,
        mask_orig: np.ndarray,
        *,
        erode_px: int = 0,
        conf_min: float | None = None,
        conf_quantile: float | None = None,
        jump_max: float | None = None,
        pixel_center: bool = True,
    ) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
        """Lift a single-view original-resolution 2D mask to 3D points (raw model units) + confidences."""
        idx, _ = self.img_index[view_name]
        wp_v = self.world_points[idx]
        cf_v = self.conf[idx]

        m_raw = self.map_orig_mask_to_model(view_name, mask_orig, erode_px=0, pixel_center=pixel_center)
        m_used = (
            self.map_orig_mask_to_model(view_name, mask_orig, erode_px=erode_px, pixel_center=pixel_center)
            if erode_px > 0
            else m_raw
        )

        valid = m_used & np.isfinite(wp_v).all(axis=-1) & np.isfinite(cf_v)
        n_before_quality = int(valid.sum())

        if conf_min is not None:
            valid &= cf_v >= conf_min
        if conf_quantile is not None and conf_quantile > 0 and valid.any():
            c_vals = cf_v[valid]
            if float(c_vals.max() - c_vals.min()) > 1e-9:
                q_thr = float(np.quantile(c_vals, conf_quantile))
                valid &= cf_v >= q_thr

        if jump_max is not None and valid.any():
            jmap = compute_pointmap_jump_map(wp_v)
            valid &= np.isfinite(jmap) & (jmap <= jump_max)

        pts = wp_v[valid].astype(np.float64)
        confs = cf_v[valid].astype(np.float64)
        stats = {
            "view": view_name,
            "mask_model_pixels_raw": int(m_raw.sum()),
            "mask_model_pixels_eroded": int(m_used.sum()),
            "points_before_quality_filter": n_before_quality,
            "points_kept": int(len(pts)),
        }
        return pts, confs, stats

    def masks_orig_to_3d(
        self,
        view_masks: dict[str, np.ndarray],
        *,
        erode_px: int = 0,
        conf_min: float | None = None,
        conf_quantile: float | None = None,
        jump_max: float | None = None,
        pixel_center: bool = True,
    ) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
        """Fuse multi-view original-resolution 2D masks of the same object into one 3D point cloud."""
        all_pts, all_cf, all_stats = [], [], []
        for vn, mask in view_masks.items():
            if vn not in self.img_index:
                continue
            p, c, st = self.mask_orig_to_3d(
                vn,
                mask,
                erode_px=erode_px,
                conf_min=conf_min,
                conf_quantile=conf_quantile,
                jump_max=jump_max,
                pixel_center=pixel_center,
            )
            all_stats.append(st)
            if len(p) > 0:
                all_pts.append(p)
                all_cf.append(c)
        if not all_pts:
            return np.zeros((0, 3), dtype=np.float64), np.zeros((0,), dtype=np.float64), all_stats
        return np.vstack(all_pts), np.concatenate(all_cf), all_stats


def self_test_transforms() -> dict[str, Any]:
    """Verify exact round-trip mapping for VGGT crop (portrait/landscape), VGGT pad, and DA3/MA."""
    cases = [
        ("VGGT_crop_4x3", 640, 480, 518, 392, "VGGT", "crop"),
        ("VGGT_crop_portrait_3x4", 3024, 4032, 518, 518, "VGGT", "crop"),
        ("VGGT_pad_16x9", 1920, 1080, 518, 518, "VGGT", "pad"),
        ("DA3_resize_4x3", 640, 480, 504, 378, "DepthAnything3", "da3_default"),
        ("MA_crop_16x9", 1920, 1080, 518, 392, "MapAnything", "mapanything_default"),
    ]
    results = {}
    for name, ow, oh, mw, mh, method, mode in cases:
        tf = infer_preprocess_transform(ow, oh, mw, mh, method, mode)
        # Test center and 25%/75% points
        pts_o = np.array([[ow * 0.5, oh * 0.5], [ow * 0.25, oh * 0.25], [ow * 0.75, oh * 0.75]])
        um, vm = orig_to_model_uv(pts_o[:, 0], pts_o[:, 1], tf, pixel_center=True)
        uo, vo = model_to_orig_uv(um, vm, tf, pixel_center=True)
        err = float(np.max(np.abs(np.column_stack([uo, vo]) - pts_o)))
        # Center of original image should map to center of model image for symmetric crop/pad
        center_err = float(np.hypot(um[0] - (mw - 1) / 2.0, vm[0] - (mh - 1) / 2.0))
        results[name] = {
            "tf": {k: round(v, 6) for k, v in tf.items()},
            "roundtrip_max_err_px": round(err, 9),
            "center_align_err_px": round(center_err, 4),
            "ok": err < 1e-6 and center_err < 1.5,
        }
    return results


if __name__ == "__main__":
    print(json.dumps(self_test_transforms(), indent=2, ensure_ascii=False))
