"""Role A Candidate 2: Depth Anything 3 (DA3) unified runner (ICLR 2026 Oral, Apache 2.0).

Unprojects per-view depth + intrinsics + OpenCV extrinsics (world-to-cam) into dense per-view
world_points (N, H_m, W_m, 3) and exports the exact same Role A unified bundle as VGGT/MapAnything.

Usage (on GPU server inside mars_da3 venv):
    python scripts/run_da3_full.py \
        --images data/dev_synthetic_cabinet/00_raw_images \
        --out outputs/A_run_02_da3_large \
        --model depth-anything/DA3-LARGE \
        --max-views 4 \
        --exp-id A_run_02_da3_4v
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import numpy as np
import torch

SCRIPT_DIR = Path(__file__).resolve().parent
ROLE_A_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from common_io import append_csv_row, load_exif_rgb, save_unified_reconstruction

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def collect_images(images_arg: str, max_views: int | None) -> list[Path]:
    p = Path(images_arg)
    if p.is_dir():
        files = sorted(f for f in p.iterdir() if f.suffix.lower() in IMG_EXTS)
    else:
        files = [p]
    if max_views is not None and max_views > 0:
        files = files[:max_views]
    if not files:
        raise FileNotFoundError(f"No images found in {images_arg}")
    return files


def unproject_da3_to_world(
    depth: np.ndarray,
    intrinsics: np.ndarray,
    extrinsics: np.ndarray,
) -> np.ndarray:
    """Convert DA3 per-view depth (N,H,W), K (N,3,3), OpenCV w2c [R|t] (N,3,4) -> world_points (N,H,W,3)."""
    n, h, w = depth.shape
    uu, vv = np.meshgrid(np.arange(w, dtype=np.float64), np.arange(h, dtype=np.float64))
    ones = np.ones_like(uu)
    pix_hom = np.stack([uu, vv, ones], axis=-1).reshape(-1, 3)  # (HW, 3)

    world_pts = np.empty((n, h, w, 3), dtype=np.float32)
    for i in range(n):
        K_inv = np.linalg.inv(intrinsics[i].astype(np.float64))
        d_flat = depth[i].reshape(-1, 1).astype(np.float64)
        cam_pts = (pix_hom @ K_inv.T) * d_flat  # (HW, 3)
        ext = extrinsics[i].astype(np.float64)
        R = ext[:3, :3]
        t = ext[:3, 3]
        # OpenCV w2c: X_cam = R @ X_world + t  =>  X_world = R^T @ (X_cam - t)
        w_pts = (cam_pts - t[None, :]) @ R
        world_pts[i] = w_pts.reshape(h, w, 3).astype(np.float32)
    return world_pts


def infer_resize_or_crop(orig_w: int, orig_h: int, model_w: int, model_h: int) -> dict[str, float]:
    """Estimate orig -> model pixel mapping from observed processed image shape."""
    ar_orig = orig_w / orig_h
    ar_model = model_w / model_h
    if abs(ar_orig - ar_model) / ar_orig < 0.03:
        return {
            "scale_x": model_w / orig_w,
            "scale_y": model_h / orig_h,
            "crop_x": 0.0,
            "crop_y": 0.0,
        }
    # Assume center crop along the trimmed axis
    if ar_orig > ar_model:
        s = model_h / orig_h
        crop_x = max(0.0, (orig_w * s - model_w) / 2.0)
        return {"scale_x": s, "scale_y": s, "crop_x": crop_x, "crop_y": 0.0}
    s = model_w / orig_w
    crop_y = max(0.0, (orig_h * s - model_h) / 2.0)
    return {"scale_x": s, "scale_y": s, "crop_x": 0.0, "crop_y": crop_y}


def main():
    ap = argparse.ArgumentParser(description="Run Depth Anything 3 and export unified Role A pointmaps.")
    ap.add_argument("--images", required=True, help="Image folder (e.g. 00_raw_images)")
    ap.add_argument("--out", required=True, help="Output directory")
    ap.add_argument("--exp-id", default="A_run_da3", help="Experiment ID")
    ap.add_argument(
        "--model",
        default=os.environ.get("DA3_MODEL", "depth-anything/DA3-LARGE"),
        help="HF model id or local checkpoint dir (e.g. depth-anything/DA3-LARGE or depth-anything/DA3NESTED-GIANT-LARGE)",
    )
    ap.add_argument("--max-views", type=int, default=None, help="Limit number of views (e.g. 4 / 6 / 8)")
    ap.add_argument("--conf-quantile", type=float, default=0.35, help="Confidence quantile filter")
    args = ap.parse_args()

    from depth_anything_3.api import DepthAnything3

    files = collect_images(args.images, args.max_views)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    t0 = time.perf_counter()

    exif_metas = []
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_paths = []
        for idx, f in enumerate(files):
            img, meta = load_exif_rgb(f)
            tp = Path(tmpdir) / f"{idx:03d}_{f.stem}.png"
            img.save(tp)
            tmp_paths.append(str(tp))
            exif_metas.append(meta)

        model = DepthAnything3.from_pretrained(args.model).to(device=device)
        if device.type == "cuda":
            torch.cuda.reset_peak_memory_stats()
        prediction = model.inference(tmp_paths)
        peak_vram_gb = round(torch.cuda.max_memory_allocated() / (1024**3), 2) if device.type == "cuda" else 0.0

    elapsed = round(time.perf_counter() - t0, 2)

    if prediction.extrinsics is None or prediction.intrinsics is None:
        raise RuntimeError(
            f"Model {args.model} did not return camera extrinsics/intrinsics. "
            "Use a multi-view geometry checkpoint such as depth-anything/DA3-LARGE or depth-anything/DA3NESTED-GIANT-LARGE."
        )

    depth = np.asarray(prediction.depth, dtype=np.float32)              # (N, H, W)
    intrinsics = np.asarray(prediction.intrinsics, dtype=np.float32)    # (N, 3, 3)
    extrinsics = np.asarray(prediction.extrinsics, dtype=np.float32)    # (N, 3, 4)
    colors = np.asarray(prediction.processed_images, dtype=np.uint8)    # (N, H, W, 3)
    conf = (
        np.asarray(prediction.conf, dtype=np.float32)
        if getattr(prediction, "conf", None) is not None
        else np.ones_like(depth, dtype=np.float32)
    )

    world_points = unproject_da3_to_world(depth, intrinsics, extrinsics)
    _, model_h, model_w, _ = world_points.shape

    preprocess_records = []
    for meta in exif_metas:
        tf = infer_resize_or_crop(meta["orig_w"], meta["orig_h"], model_w, model_h)
        preprocess_records.append({
            **meta,
            "model_w": int(model_w),
            "model_h": int(model_h),
            **tf,
        })

    # Also save raw DA3 camera params for downstream verification
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_dir / "da3_cameras.npz",
        intrinsics=intrinsics,
        extrinsics=extrinsics,
        depth=depth,
    )

    summary = save_unified_reconstruction(
        out_dir=out_dir,
        world_points=world_points,
        conf=conf,
        colors_uint8=colors,
        preprocess_records=preprocess_records,
        run_meta={
            "exp_id": args.exp_id,
            "method": "DepthAnything3",
            "weights": args.model,
            "num_views": len(files),
            "preprocess_mode": "da3_default",
            "elapsed_sec": elapsed,
            "peak_vram_gb": peak_vram_gb,
            "device": torch.cuda.get_device_name(0) if device.type == "cuda" else "cpu",
        },
        units="relative",
        conf_quantile=args.conf_quantile,
    )

    append_csv_row(
        ROLE_A_ROOT / "logs" / "recon_run_log.csv",
        [
            "exp_id", "date", "input_set", "num_views", "method", "weights",
            "preprocess_mode", "device", "elapsed_sec", "valid_points",
            "output_dir", "observation", "next_step",
        ],
        {
            "exp_id": args.exp_id,
            "date": date.today().isoformat(),
            "input_set": str(Path(args.images).name),
            "num_views": len(files),
            "method": "DepthAnything3",
            "weights": args.model,
            "preprocess_mode": f"da3_default ({model_w}x{model_h})",
            "device": summary["device"],
            "elapsed_sec": elapsed,
            "valid_points": summary["valid_points_after_filter"],
            "output_dir": str(out_dir.resolve()),
            "observation": f"peak_vram={peak_vram_gb}GB; saved da3_cameras.npz",
            "next_step": "Run eval_cloud.py & pixel_to_3d_check.py",
        },
    )
    print(f"[DA3] Done in {elapsed}s | peak_vram={peak_vram_gb}GB | pointmap={world_points.shape} -> {out_dir}")


if __name__ == "__main__":
    main()
