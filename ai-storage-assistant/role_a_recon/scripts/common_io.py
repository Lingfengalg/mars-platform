"""Role A shared IO helpers: EXIF-safe image reading, unified outputs, PLY export, pixel<->3D mapping."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageOps


def load_exif_rgb(path: str | Path) -> tuple[Image.Image, dict[str, Any]]:
    """Open an image, apply EXIF orientation, return RGB PIL Image and original metadata."""
    p = Path(path)
    with Image.open(p) as raw:
        raw_w, raw_h = raw.size
        exif = raw.getexif()
        orientation = int(exif.get(274, 1)) if exif else 1
        img = ImageOps.exif_transpose(raw).convert("RGB")
    orig_w, orig_h = img.size
    meta = {
        "filename": p.name,
        "path": str(p.resolve()),
        "raw_w": raw_w,
        "raw_h": raw_h,
        "exif_orientation": orientation,
        "orig_w": orig_w,
        "orig_h": orig_h,
    }
    return img, meta


def write_ply_ascii(path: str | Path, xyz: np.ndarray, rgb: np.ndarray) -> None:
    """Write an XYZRGB ASCII PLY viewable directly in CloudCompare / MeshLab (no open3d needed)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    xyz = np.asarray(xyz, dtype=np.float32).reshape(-1, 3)
    rgb = np.clip(np.asarray(rgb, dtype=np.int32).reshape(-1, 3), 0, 255)
    n = len(xyz)
    header = (
        "ply\n"
        "format ascii 1.0\n"
        f"element vertex {n}\n"
        "property float x\n"
        "property float y\n"
        "property float z\n"
        "property uchar red\n"
        "property uchar green\n"
        "property uchar blue\n"
        "end_header\n"
    )
    with p.open("w", encoding="utf-8") as f:
        f.write(header)
        for (x, y, z), (r, g, b) in zip(xyz, rgb):
            f.write(f"{x:.6f} {y:.6f} {z:.6f} {r} {g} {b}\n")


def save_unified_reconstruction(
    out_dir: str | Path,
    world_points: np.ndarray,
    conf: np.ndarray,
    colors_uint8: np.ndarray,
    preprocess_records: list[dict[str, Any]],
    run_meta: dict[str, Any],
    *,
    units: str = "relative",
    conf_quantile: float = 0.4,
    max_json_points: int = 30000,
    max_ply_points: int = 200000,
) -> dict[str, Any]:
    """Persist standardized Role A outputs (pointmaps.npz, cloud.ply, cloud.json, metadata JSONs)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    wp = np.asarray(world_points, dtype=np.float32)  # (N, H, W, 3)
    cf = np.asarray(conf, dtype=np.float32)          # (N, H, W)
    col = np.clip(np.asarray(colors_uint8, dtype=np.uint8), 0, 255)  # (N, H, W, 3)
    if wp.ndim != 4 or wp.shape[-1] != 3:
        raise ValueError(f"Expected world_points shape (N, H, W, 3), got {wp.shape}")

    image_names = [r["filename"] for r in preprocess_records]

    # 1. Per-view dense pointmaps (for pixel<->3D corner check, Role B mask->3D, Role D scale)
    np.savez_compressed(
        out / "pointmaps.npz",
        world_points=wp,
        conf=cf,
        colors=col,
        image_names=np.array(image_names),
    )

    # 2. Filter valid points
    pts_flat = wp.reshape(-1, 3)
    cf_flat = cf.reshape(-1)
    col_flat = col.reshape(-1, 3)
    good = np.isfinite(pts_flat).all(axis=1) & np.isfinite(cf_flat) & (cf_flat > 0)
    if not good.any():
        good = np.isfinite(pts_flat).all(axis=1) & np.isfinite(cf_flat)
    if not good.any():
        raise RuntimeError("No finite 3D points produced.")

    if conf_quantile > 0:
        thresh = float(np.quantile(cf_flat[good], conf_quantile))
        good = good & (cf_flat >= thresh)
    else:
        thresh = float(cf_flat[good].min())

    valid_idx = np.flatnonzero(good)

    # 3. PLY (higher density for CloudCompare / MeshLab visual check)
    ply_idx = valid_idx
    if len(ply_idx) > max_ply_points:
        ply_idx = ply_idx[np.linspace(0, len(ply_idx) - 1, max_ply_points, dtype=int)]
    write_ply_ascii(out / "cloud.ply", pts_flat[ply_idx], col_flat[ply_idx])

    # 4. cloud.json (compatible with demo/tools/eval_cloud.py & plane_consistency.py)
    json_idx = valid_idx
    if len(json_idx) > max_json_points:
        json_idx = json_idx[np.linspace(0, len(json_idx) - 1, max_json_points, dtype=int)]
    cloud_payload = {
        "points": np.round(pts_flat[json_idx].astype(np.float64), 5).tolist(),
        "colors": col_flat[json_idx].astype(int).tolist(),
        "units": units,
        "preprocess": run_meta.get("preprocess_mode", "default"),
        "count": int(len(json_idx)),
    }
    (out / "cloud.json").write_text(
        json.dumps(cloud_payload, separators=(",", ":")),
        encoding="utf-8",
    )

    # 5. Preprocessing transform metadata (critical for exact orig pixel -> model pixel mapping)
    preprocess_payload = {
        "convention": "u_model = u_orig * scale_x - crop_x; v_model = v_orig * scale_y - crop_y (after EXIF transpose)",
        "images": preprocess_records,
    }
    (out / "preprocess_meta.json").write_text(
        json.dumps(preprocess_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    summary = {
        **run_meta,
        "units": units,
        "pointmap_shape": list(wp.shape),
        "valid_points_after_filter": int(len(valid_idx)),
        "ply_points": int(len(ply_idx)),
        "json_points": int(len(json_idx)),
        "conf_threshold_used": round(thresh, 6),
        "saved_at": datetime.now().isoformat(timespec="seconds"),
    }
    (out / "run_meta.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return summary


def orig_pixel_to_model_pixel(u_orig: float, v_orig: float, img_meta: dict[str, Any]) -> tuple[float, float]:
    """Map an EXIF-corrected original image pixel (u_orig, v_orig) into model pointmap pixel coordinates."""
    u_m = u_orig * float(img_meta["scale_x"]) - float(img_meta.get("crop_x", 0.0))
    v_m = v_orig * float(img_meta["scale_y"]) - float(img_meta.get("crop_y", 0.0))
    return u_m, v_m


def lookup_3d_point(
    world_points_view: np.ndarray,
    conf_view: np.ndarray,
    u_model: float,
    v_model: float,
    patch_radius: int = 1,
) -> tuple[np.ndarray, float, dict[str, Any]]:
    """Lookup robust 3D point around (u_model, v_model) using finite high-confidence median in a small patch."""
    h, w, _ = world_points_view.shape
    cx = int(round(u_model))
    cy = int(round(v_model))
    if not (0 <= cx < w and 0 <= cy < h):
        raise ValueError(
            f"Mapped pixel ({u_model:.2f}, {v_model:.2f}) falls outside model frame ({w}x{h}). "
            "Check crop margins or preprocessing mode."
        )
    x0, x1 = max(0, cx - patch_radius), min(w, cx + patch_radius + 1)
    y0, y1 = max(0, cy - patch_radius), min(h, cy + patch_radius + 1)
    pts_patch = world_points_view[y0:y1, x0:x1].reshape(-1, 3)
    conf_patch = conf_view[y0:y1, x0:x1].reshape(-1)
    valid = np.isfinite(pts_patch).all(axis=1) & np.isfinite(conf_patch)
    if not valid.any():
        raise ValueError(f"No finite 3D point around model pixel ({cx}, {cy}).")

    pts_v = pts_patch[valid]
    conf_v = conf_patch[valid]
    # Keep top-half confidence pixels inside the local window to resist edge bleeding
    med_conf = float(np.median(conf_v))
    top_mask = conf_v >= med_conf
    chosen_pts = pts_v[top_mask]
    chosen_conf = conf_v[top_mask]

    pt3d = np.median(chosen_pts, axis=0)
    return pt3d.astype(np.float64), float(np.mean(chosen_conf)), {
        "model_u": round(u_model, 2),
        "model_v": round(v_model, 2),
        "center_px": [cx, cy],
        "patch_valid_count": int(valid.sum()),
        "patch_std_norm": round(float(np.linalg.norm(np.std(chosen_pts, axis=0))), 6),
    }


def append_csv_row(csv_path: str | Path, fieldnames: list[str], row: dict[str, Any]) -> None:
    """Append one experiment log row, creating headers if the file does not exist."""
    p = Path(csv_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    exists = p.exists() and p.stat().st_size > 0
    with p.open("a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in fieldnames})
