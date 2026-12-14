"""Role A Candidate 1: VGGT-1B unified runner (saves full per-view pointmaps + exact preprocess meta).

Usage (on GPU server inside mars_vggt venv):
    python scripts/run_vggt_full.py \
        --images data/dev_synthetic_cabinet/00_raw_images \
        --out outputs/A_run_01_vggt_crop \
        --mode crop \
        --max-views 4 \
        --exp-id A_run_01_vggt_4v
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


def infer_transform(orig_w: int, orig_h: int, model_w: int, model_h: int, mode: str) -> dict[str, float]:
    """Compute orig -> model pixel transform matching VGGT load_and_preprocess_images."""
    if mode == "pad":
        s = min(model_w / orig_w, model_h / orig_h)
        resized_w = orig_w * s
        resized_h = orig_h * s
        pad_x = (model_w - resized_w) / 2.0
        pad_y = (model_h - resized_h) / 2.0
        return {
            "scale_x": s,
            "scale_y": s,
            "crop_x": -pad_x,
            "crop_y": -pad_y,
        }
    # Default VGGT 'crop' mode: resize width to 518, round height to multiple of 14, then center-crop if > 518
    scale_x = model_w / orig_w
    unclipped_h = round(orig_h * scale_x / 14.0) * 14.0
    scale_y = unclipped_h / orig_h
    crop_y = max(0.0, (unclipped_h - model_h) / 2.0)
    return {
        "scale_x": scale_x,
        "scale_y": scale_y,
        "crop_x": 0.0,
        "crop_y": crop_y,
    }


def main():
    ap = argparse.ArgumentParser(description="Run VGGT and export unified Role A pointmaps + cloud.")
    ap.add_argument("--images", required=True, help="Image folder (e.g. 00_raw_images)")
    ap.add_argument("--out", required=True, help="Output directory (e.g. outputs/A_run_01_vggt)")
    ap.add_argument("--exp-id", default="A_run_vggt", help="Experiment ID for recon_run_log.csv")
    ap.add_argument("--model", default=os.environ.get("VGGT_MODEL", "facebook/VGGT-1B"), help="HF id or local dir")
    ap.add_argument("--vggt-repo", default=os.environ.get("VGGT_REPO", ""), help="Optional local vggt repo path")
    ap.add_argument("--mode", choices=["crop", "pad"], default="crop", help="VGGT preprocess mode")
    ap.add_argument("--max-views", type=int, default=None, help="Limit number of views (e.g. 4 / 6 / 8)")
    ap.add_argument("--conf-quantile", type=float, default=0.4, help="Confidence quantile filter for PLY/JSON")
    args = ap.parse_args()

    if args.vggt_repo:
        sys.path.insert(0, args.vggt_repo)
    from vggt.models.vggt import VGGT
    from vggt.utils.load_fn import load_and_preprocess_images

    files = collect_images(args.images, args.max_views)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    t0 = time.perf_counter()

    # Save EXIF-transposed temp copies so orientation matches our unified convention 100%
    exif_metas = []
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_paths = []
        for idx, f in enumerate(files):
            img, meta = load_exif_rgb(f)
            tp = Path(tmpdir) / f"{idx:03d}_{f.stem}.png"
            img.save(tp)
            tmp_paths.append(str(tp))
            exif_metas.append(meta)

        model = VGGT.from_pretrained(args.model).to(device).eval()
        images = load_and_preprocess_images(tmp_paths, mode=args.mode).to(device)
        # images shape: (N, 3, H_m, W_m)
        _, _, model_h, model_w = images.shape

        if device == "cuda":
            torch.cuda.reset_peak_memory_stats()
            dtype = torch.bfloat16 if torch.cuda.get_device_capability()[0] >= 8 else torch.float16
            with torch.inference_mode(), torch.autocast("cuda", dtype=dtype):
                pred = model(images)
            peak_vram_gb = round(torch.cuda.max_memory_allocated() / (1024**3), 2)
        else:
            with torch.inference_mode():
                pred = model(images)
            peak_vram_gb = 0.0

    elapsed = round(time.perf_counter() - t0, 2)
    world_points = pred["world_points"][0].float().cpu().numpy()       # (N, H_m, W_m, 3)
    conf = pred["world_points_conf"][0].float().cpu().numpy()          # (N, H_m, W_m)
    colors = np.clip(images.permute(0, 2, 3, 1).float().cpu().numpy() * 255.0, 0, 255).astype(np.uint8)

    preprocess_records = []
    for meta in exif_metas:
        tf = infer_transform(meta["orig_w"], meta["orig_h"], model_w, model_h, args.mode)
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
            "method": "VGGT",
            "weights": args.model,
            "num_views": len(files),
            "preprocess_mode": args.mode,
            "elapsed_sec": elapsed,
            "peak_vram_gb": peak_vram_gb,
            "device": torch.cuda.get_device_name(0) if device == "cuda" else "cpu",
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
            "method": "VGGT",
            "weights": args.model,
            "preprocess_mode": f"{args.mode} ({model_w}x{model_h})",
            "device": summary["device"],
            "elapsed_sec": elapsed,
            "valid_points": summary["valid_points_after_filter"],
            "output_dir": str(Path(args.out).resolve()),
            "observation": f"peak_vram={peak_vram_gb}GB; units=relative",
            "next_step": "Run eval_cloud.py & pixel_to_3d_check.py",
        },
    )
    print(f"[VGGT] Done in {elapsed}s | peak_vram={peak_vram_gb}GB | pointmap={world_points.shape} -> {args.out}")


if __name__ == "__main__":
    main()
