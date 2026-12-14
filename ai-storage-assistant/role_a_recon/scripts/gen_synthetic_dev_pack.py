"""Generate an 8-view synthetic cabinet dev set WITH exact GT pointmaps, corner pixels, and A4 corners.

Purpose:
1. Gives Role A an immediate 4 / 6 / 8 view benchmark set on day 1 before real scene_v1 photos arrive.
2. Produces exact ground-truth per-image world pointmaps (mm) + exact 2D pixel projections of cabinet
   corners and the A4 sheet so we can verify `pixel_to_3d_check.py`, `eval_cloud.py`, and
   `plane_consistency.py` locally with zero GPU.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SCRIPT_DIR = Path(__file__).resolve().parent
ROLE_A_ROOT = SCRIPT_DIR.parent
REPO_ROOT = ROLE_A_ROOT.parent
sys.path.insert(0, str(REPO_ROOT / "demo" / "tools"))
sys.path.insert(0, str(SCRIPT_DIR))

from common_io import append_csv_row, save_unified_reconstruction
from render_synthetic_cabinet import FOV_DEG, build_scene, camera_rays, intersect, shade

WIDTH, HEIGHT = 640, 480


def render_with_gt(boxes, eye, target, width, height):
    """Render RGB image AND exact world-space 3D hit points (in meters -> converted to mm)."""
    origin, dirs = camera_rays(eye, target, width, height)
    best_t = np.full(dirs.shape[0], np.inf)
    image = np.full((dirs.shape[0], 3), 0.05)
    world_pts = np.full((dirs.shape[0], 3), np.nan, dtype=np.float64)

    for box in boxes:
        t_enter, t_exit = intersect(origin, dirs, box)
        hit = (t_exit >= np.maximum(t_enter, 1e-6)) & (t_enter > 1e-6)
        better = hit & (t_enter < best_t)
        if not better.any():
            continue
        points = origin[None, :] + dirs[better] * t_enter[better, None]
        image[better] = shade(box, points)
        world_pts[better] = points
        best_t[better] = t_enter[better]

    rgb = (np.clip(image, 0.0, 1.0).reshape(height, width, 3) * 255.0).astype(np.uint8)
    pts_mm = (world_pts.reshape(height, width, 3) * 1000.0).astype(np.float32)
    conf = np.where(np.isfinite(pts_mm[..., 0]), 1.0, 0.0).astype(np.float32)
    return rgb, pts_mm, conf


def project_world_point(pt_m: np.ndarray, eye, target, width, height) -> tuple[float, float] | None:
    """Project a 3D world point (in meters) onto exact pixel coordinates (u, v) matching camera_rays."""
    eye_v = np.asarray(eye, dtype=np.float64)
    forward = np.asarray(target, dtype=np.float64) - eye_v
    forward /= np.linalg.norm(forward)
    world_up = np.array([0.0, 1.0, 0.0])
    right = np.cross(forward, world_up)
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)

    rel = np.asarray(pt_m, dtype=np.float64) - eye_v
    z_cam = float(rel @ forward)
    if z_cam <= 1e-6:
        return None
    x_cam = float(rel @ right)
    y_cam = float(rel @ up)

    tan_half = math.tan(math.radians(FOV_DEG) / 2.0)
    aspect = width / height
    u_ndc = (x_cam / z_cam) / (tan_half * aspect)
    v_ndc = (y_cam / z_cam) / tan_half

    u = (u_ndc + 1.0) / 2.0 * width - 0.5
    v = (1.0 - v_ndc) / 2.0 * height - 0.5
    if 0 <= u < width and 0 <= v < height:
        return round(u, 2), round(v, 2)
    return None


def main():
    dev_root = ROLE_A_ROOT / "data" / "dev_synthetic_cabinet"
    raw_dir = dev_root / "00_raw_images"
    gt_out_dir = ROLE_A_ROOT / "outputs" / "A_run_00_synthetic_gt"
    raw_dir.mkdir(parents=True, exist_ok=True)

    boxes = build_scene()
    target = (0.0, 0.34, 0.25)
    # 8 views covering left/center/right + top-down (shelf top visible) + slight low-angle
    views = [
        ((0.02, 0.62, 1.85), "img_001.jpg", "front_center"),
        ((-0.55, 0.72, 1.75), "img_002.jpg", "front_left"),
        ((0.58, 0.55, 1.78), "img_003.jpg", "front_right"),
        ((-0.25, 1.05, 1.58), "img_004.jpg", "high_left_topdown"),
        ((0.32, 1.08, 1.56), "img_005.jpg", "high_right_topdown"),
        ((-0.82, 0.52, 1.55), "img_006.jpg", "wide_left"),
        ((0.82, 0.52, 1.55), "img_007.jpg", "wide_right"),
        ((0.00, 0.28, 1.88), "img_008.jpg", "low_center"),
    ]

    # Exact cabinet front corners and A4 sheet corners (in meters, matching render_synthetic_cabinet.py)
    # Note: in synthetic scene, X=left-right, Y=up (0..0.75), Z=depth (back=0.0, front=0.34)
    landmarks_m = {
        "cabinet_front_top_left": [-0.44, 0.73, 0.34],
        "cabinet_front_top_right": [0.44, 0.73, 0.34],
        "cabinet_front_bottom_left": [-0.44, 0.02, 0.34],
        "cabinet_front_bottom_right": [0.44, 0.02, 0.34],
        "middle_shelf_front_left": [-0.44, 0.36, 0.34],
        "middle_shelf_front_right": [0.44, 0.36, 0.34],
        "a4_corner_0_back_left": [-0.105, 0.004, 0.50],
        "a4_corner_1_back_right": [0.105, 0.004, 0.50],
        "a4_corner_2_front_right": [0.105, 0.004, 0.797],
        "a4_corner_3_front_left": [-0.105, 0.004, 0.797],
    }

    all_rgb = []
    all_pts_mm = []
    all_conf = []
    preprocess_records = []
    gt_projections: dict[str, dict[str, list[float] | None]] = {}

    for eye, fname, desc in views:
        rgb, pts_mm, conf = render_with_gt(boxes, eye, target, WIDTH, HEIGHT)
        img_path = raw_dir / fname
        Image.fromarray(rgb).save(img_path, quality=95)
        all_rgb.append(rgb)
        all_pts_mm.append(pts_mm)
        all_conf.append(conf)
        preprocess_records.append({
            "filename": fname,
            "path": str(img_path.resolve()),
            "view_tag": desc,
            "orig_w": WIDTH,
            "orig_h": HEIGHT,
            "model_w": WIDTH,
            "model_h": HEIGHT,
            "scale_x": 1.0,
            "scale_y": 1.0,
            "crop_x": 0.0,
            "crop_y": 0.0,
            "exif_orientation": 1,
        })
        gt_projections[fname] = {
            k: list(p) if (p := project_world_point(np.array(v), eye, target, WIDTH, HEIGHT)) is not None else None
            for k, v in landmarks_m.items()
        }
        print(f"Rendered {fname} ({desc})")

    # Save ground-truth corners & A4 measurements
    gt_info = {
        "scene": "dev_synthetic_cabinet",
        "units": "mm",
        "cabinet_inner_width_mm": 880.0,
        "a4_width_mm": 210.0,
        "a4_length_mm": 297.0,
        "landmarks_3d_mm": {k: [round(x * 1000.0, 2) for x in v] for k, v in landmarks_m.items()},
        "projections_px": gt_projections,
    }
    (dev_root / "gt_landmarks.json").write_text(
        json.dumps(gt_info, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    summary = save_unified_reconstruction(
        out_dir=gt_out_dir,
        world_points=np.stack(all_pts_mm, axis=0),
        conf=np.stack(all_conf, axis=0),
        colors_uint8=np.stack(all_rgb, axis=0),
        preprocess_records=preprocess_records,
        run_meta={
            "exp_id": "A_run_00_synthetic_gt",
            "method": "synthetic_raycast_gt",
            "weights": "none",
            "num_views": len(views),
            "preprocess_mode": "identity",
            "elapsed_sec": 0.0,
            "device": "cpu",
        },
        units="mm",
        conf_quantile=0.0,
    )

    append_csv_row(
        ROLE_A_ROOT / "logs" / "recon_run_log.csv",
        [
            "exp_id", "date", "input_set", "num_views", "method", "weights",
            "preprocess_mode", "device", "elapsed_sec", "valid_points",
            "output_dir", "observation", "next_step",
        ],
        {
            "exp_id": "A_run_00_synthetic_gt",
            "date": "2026-12-02",
            "input_set": "dev_synthetic_cabinet (img_001..008, 640x480)",
            "num_views": 8,
            "method": "synthetic_raycast_gt",
            "weights": "N/A",
            "preprocess_mode": "identity",
            "device": "local_cpu",
            "elapsed_sec": "0.0",
            "valid_points": summary["valid_points_after_filter"],
            "output_dir": str(gt_out_dir),
            "observation": "本地8视角合成柜格真值点云与投影基准生成完毕，用于校验像素<->三维脚本与4090D链路",
            "next_step": "在学校GPU容器上用这8张图和真实scene_v1跑VGGT/DA3/MapAnything对比",
        },
    )
    print("Saved synthetic GT baseline to:", gt_out_dir)


if __name__ == "__main__":
    main()
