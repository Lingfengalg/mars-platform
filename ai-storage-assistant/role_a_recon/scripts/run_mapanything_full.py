"""Role A Candidate 3: MapAnything unified runner (Apache 2.0, universal metric 3D reconstruction).

Usage (on GPU server inside mars_mapanything venv):
    python scripts/run_mapanything_full.py \
        --images data/dev_synthetic_cabinet/00_raw_images \
        --out outputs/A_run_03_mapanything \
        --model facebook/map-anything-apache \
        --max-views 4 \
        --exp-id A_run_03_ma_4v
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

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


def infer_resize_or_crop(orig_w: int, orig_h: int, model_w: int, model_h: int) -> dict[str, float]:
    ar_orig = orig_w / orig_h
    ar_model = model_w / model_h
    if abs(ar_orig - ar_model) / ar_orig < 0.03:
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


def to_numpy(x):
    if hasattr(x, "detach"):
        return x.detach().float().cpu().numpy()
    return np.asarray(x, dtype=np.float32)


def main():
    ap = argparse.ArgumentParser(description="Run MapAnything and export unified Role A metric pointmaps.")
    ap.add_argument("--images", required=True, help="Image folder (e.g. 00_raw_images)")
    ap.add_argument("--out", required=True, help="Output directory")
    ap.add_argument("--exp-id", default="A_run_mapanything", help="Experiment ID")
    ap.add_argument(
        "--model",
        default=os.environ.get("MAPANYTHING_MODEL", "facebook/map-anything-apache"),
        help="HF id or local checkpoint dir (default: Apache-2.0 facebook/map-anything-apache)",
    )
    ap.add_argument("--max-views", type=int, default=None, help="Limit number of views (e.g. 4 / 6 / 8)")
    ap.add_argument("--conf-quantile", type=float, default=0.35, help="Confidence quantile filter")
    args = ap.parse_args()

    from mapanything.models import MapAnything
    from mapanything.utils.image import load_images

    files = collect_images(args.images, args.max_views)
    device = "cuda" if torch.cuda.is_available() else "cpu"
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

        model = MapAnything.from_pretrained(args.model).to(device)
        views = load_images(tmp_paths)
        if device == "cuda":
            torch.cuda.reset_peak_memory_stats()
        predictions = model.infer(
            views,
            memory_efficient_inference=True,
            use_amp=(device == "cuda"),
        )
        peak_vram_gb = round(torch.cuda.max_memory_allocated() / (1024**3), 2) if device == "cuda" else 0.0

    elapsed = round(time.perf_counter() - t0, 2)

    pts_list = []
    conf_list = []
    col_list = []
    for pred in predictions:
        p3 = to_numpy(pred["pts3d"])[0]  # (H, W, 3) in meters (metric estimate)
        if "conf" in pred and pred["conf"] is not None:
            cf = to_numpy(pred["conf"])[0]
        else:
            cf = np.ones(p3.shape[:2], dtype=np.float32)
        if "mask" in pred and pred["mask"] is not None:
            mk = to_numpy(pred["mask"])[0].squeeze(-1) > 0.5
            cf = np.where(mk, cf, 0.0)
        img_vis = to_numpy(pred["img_no_norm"])[0]
        if img_vis.max() <= 1.5:
            img_vis = img_vis * 255.0
        pts_list.append(p3)
        conf_list.append(cf)
        col_list.append(np.clip(img_vis, 0, 255).astype(np.uint8))

    world_points = np.stack(pts_list, axis=0)  # (N, H_m, W_m, 3)
    conf = np.stack(conf_list, axis=0)         # (N, H_m, W_m)
    colors = np.stack(col_list, axis=0)        # (N, H_m, W_m, 3)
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

    summary = save_unified_reconstruction(
        out_dir=args.out,
        world_points=world_points,
        conf=conf,
        colors_uint8=colors,
        preprocess_records=preprocess_records,
        run_meta={
            "exp_id": args.exp_id,
            "method": "MapAnything",
            "weights": args.model,
            "num_views": len(files),
            "preprocess_mode": "mapanything_default",
            "elapsed_sec": elapsed,
            "peak_vram_gb": peak_vram_gb,
            "device": torch.cuda.get_device_name(0) if device == "cuda" else "cpu",
        },
        units="metric_est_m",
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
            "method": "MapAnything",
            "weights": args.model,
            "preprocess_mode": f"default ({model_w}x{model_h})",
            "device": summary["device"],
            "elapsed_sec": elapsed,
            "valid_points": summary["valid_points_after_filter"],
            "output_dir": str(Path(args.out).resolve()),
            "observation": f"peak_vram={peak_vram_gb}GB; metric_est_m (compare against Role D scale bar)",
            "next_step": "Run eval_cloud.py & pixel_to_3d_check.py",
        },
    )
    print(f"[MapAnything] Done in {elapsed}s | peak_vram={peak_vram_gb}GB | pointmap={world_points.shape} -> {args.out}")


if __name__ == "__main__":
    main()
