"""Role A Pixel <-> 3D Corner Consistency Checker & Role D Scale Marker Endpoint Exporter.

Supports two essential Role A deliverables from the v2 guide:
1. `check-pair`: Given original-image pixel coordinates (u1, v1) in img_a and (u2, v2) in img_b
   for the SAME cabinet corner, automatically maps them through `preprocess_meta.json` into
   `pointmaps.npz`, computes the 3D discrepancy distance, checks it against the 1% cabinet-width
   threshold, logs to `logs/corner_3d_check.csv`, and saves visual crosshair verification PNGs.
2. `export-endpoints`: Given pixel coordinates of calibration marker endpoints (e.g. A4 corners or
   3D-printed scale bar tips) across one or more images, exports fused 3D coordinates + pairwise
   point-cloud edge lengths into JSON for Role D scale calibration.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
ROLE_A_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from common_io import append_csv_row, lookup_3d_point, orig_pixel_to_model_pixel


def load_run_bundle(run_dir: Path):
    npz = np.load(run_dir / "pointmaps.npz", allow_pickle=False)
    preprocess = json.loads((run_dir / "preprocess_meta.json").read_text(encoding="utf-8"))
    run_meta = json.loads((run_dir / "run_meta.json").read_text(encoding="utf-8"))
    img_index = {rec["filename"]: (idx, rec) for idx, rec in enumerate(preprocess["images"])}
    return npz["world_points"], npz["conf"], npz["colors"], img_index, run_meta


def draw_crosshair(color_hwc: np.ndarray, u: float, v: float, label: str, out_path: Path) -> None:
    img = Image.fromarray(color_hwc.astype(np.uint8))
    draw = ImageDraw.Draw(img)
    r = 10
    draw.ellipse((u - r, v - r, u + r, v + r), outline=(255, 40, 40), width=2)
    draw.line((u - 16, v, u + 16, v), fill=(255, 40, 40), width=2)
    draw.line((u, v - 16, u, v + 16), fill=(255, 40, 40), width=2)
    draw.text((min(img.width - 120, max(4, u + 12)), max(4, v - 14)), label, fill=(255, 255, 0))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def cmd_check_pair(args):
    run_dir = Path(args.run_dir)
    wp, conf, colors, img_index, run_meta = load_run_bundle(run_dir)

    idx1, meta1 = img_index[args.img1]
    idx2, meta2 = img_index[args.img2]

    um1, vm1 = orig_pixel_to_model_pixel(args.u1, args.v1, meta1)
    um2, vm2 = orig_pixel_to_model_pixel(args.u2, args.v2, meta2)

    p1, c1, info1 = lookup_3d_point(wp[idx1], conf[idx1], um1, vm1, patch_radius=args.patch_radius)
    p2, c2, info2 = lookup_3d_point(wp[idx2], conf[idx2], um2, vm2, patch_radius=args.patch_radius)

    dist = float(np.linalg.norm(p1 - p2))
    # Estimate reference cloud scale or use user-supplied cabinet width in same units
    if args.ref_width is not None and args.ref_width > 0:
        ref_scale = args.ref_width
        ref_label = "cabinet_width"
    else:
        finite = np.isfinite(wp).all(axis=-1)
        ref_scale = float(np.ptp(wp[finite], axis=0).max())
        ref_label = "cloud_bbox_max"

    ratio_pct = dist / max(ref_scale, 1e-9) * 100.0
    passed = ratio_pct < 1.0

    # Save visual crosshairs in model frame
    vis_dir = run_dir / "corner_check_vis"
    draw_crosshair(colors[idx1], um1, vm1, f"{args.landmark} ({args.img1})", vis_dir / f"{args.landmark}_{args.img1}.png")
    draw_crosshair(colors[idx2], um2, vm2, f"{args.landmark} ({args.img2})", vis_dir / f"{args.landmark}_{args.img2}.png")

    result = {
        "exp_id": run_meta.get("exp_id", run_dir.name),
        "method": run_meta.get("method", "unknown"),
        "units": run_meta.get("units", "relative"),
        "landmark": args.landmark,
        "img1": args.img1,
        "orig_uv1": [args.u1, args.v1],
        "model_uv1": [info1["model_u"], info1["model_v"]],
        "pt3d_1": np.round(p1, 4).tolist(),
        "conf_1": round(c1, 4),
        "img2": args.img2,
        "orig_uv2": [args.u2, args.v2],
        "model_uv2": [info2["model_u"], info2["model_v"]],
        "pt3d_2": np.round(p2, 4).tolist(),
        "conf_2": round(c2, 4),
        "distance_3d": round(dist, 4),
        "ref_scale_type": ref_label,
        "ref_scale_val": round(ref_scale, 4),
        "distance_pct_of_ref": round(ratio_pct, 4),
        "pass_lt_1pct": passed,
    }

    append_csv_row(
        ROLE_A_ROOT / "logs" / "corner_3d_check.csv",
        [
            "date", "exp_id", "method", "units", "landmark",
            "img1", "orig_uv1", "pt3d_1",
            "img2", "orig_uv2", "pt3d_2",
            "distance_3d", "ref_scale_val", "distance_pct_of_ref", "pass_lt_1pct",
        ],
        {
            "date": date.today().isoformat(),
            **{k: result[k] for k in result if k in {
                "exp_id", "method", "units", "landmark",
                "img1", "orig_uv1", "pt3d_1",
                "img2", "orig_uv2", "pt3d_2",
                "distance_3d", "ref_scale_val", "distance_pct_of_ref", "pass_lt_1pct",
            }},
        },
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


def cmd_export_endpoints(args):
    run_dir = Path(args.run_dir)
    wp, conf, _, img_index, run_meta = load_run_bundle(run_dir)
    spec = json.loads(Path(args.spec_json).read_text(encoding="utf-8"))

    # spec format: {"endpoints": {"a4_corner_0": [{"img": "img_001.jpg", "u": 123, "v": 456}, ...]}, "edges": [["a4_corner_0", "a4_corner_1"]]}
    fused: dict[str, dict] = {}
    for ep_name, obs_list in spec["endpoints"].items():
        pts = []
        per_view = []
        for obs in obs_list:
            idx, meta = img_index[obs["img"]]
            um, vm = orig_pixel_to_model_pixel(obs["u"], obs["v"], meta)
            p3, c, _ = lookup_3d_point(wp[idx], conf[idx], um, vm, patch_radius=args.patch_radius)
            pts.append(p3)
            per_view.append({"img": obs["img"], "orig_uv": [obs["u"], obs["v"]], "pt3d": np.round(p3, 4).tolist(), "conf": round(c, 4)})
        pts_arr = np.stack(pts, axis=0)
        mean_pt = pts_arr.mean(axis=0)
        spread = float(np.max(np.linalg.norm(pts_arr - mean_pt[None, :], axis=1))) if len(pts_arr) > 1 else 0.0
        fused[ep_name] = {
            "pt3d_fused": np.round(mean_pt, 4).tolist(),
            "cross_view_max_dev": round(spread, 4),
            "observations": per_view,
        }

    edges_out = []
    for a, b in spec.get("edges", []):
        pa = np.array(fused[a]["pt3d_fused"])
        pb = np.array(fused[b]["pt3d_fused"])
        edges_out.append({
            "from": a,
            "to": b,
            "cloud_length": round(float(np.linalg.norm(pa - pb)), 4),
        })

    payload = {
        "exp_id": run_meta.get("exp_id", run_dir.name),
        "method": run_meta.get("method", "unknown"),
        "units": run_meta.get("units", "relative"),
        "endpoints": fused,
        "edges": edges_out,
    }
    out_path = Path(args.out_json) if args.out_json else (run_dir / "marker_endpoints_for_role_d.json")
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Exported marker endpoints for Role D -> {out_path}")
    print(json.dumps(payload["edges"], indent=2, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description="Role A pixel<->3D corner verification & Role D endpoint export")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("check-pair", help="Check 3D distance of the same cabinet corner clicked in two photos")
    p1.add_argument("--run-dir", required=True)
    p1.add_argument("--landmark", default="cabinet_corner_1")
    p1.add_argument("--img1", required=True)
    p1.add_argument("--u1", type=float, required=True)
    p1.add_argument("--v1", type=float, required=True)
    p1.add_argument("--img2", required=True)
    p1.add_argument("--u2", type=float, required=True)
    p1.add_argument("--v2", type=float, required=True)
    p1.add_argument("--ref-width", type=float, default=None, help="Reference cabinet inner width in cloud units")
    p1.add_argument("--patch-radius", type=int, default=1)
    p1.set_defaults(func=cmd_check_pair)

    p2 = sub.add_parser("export-endpoints", help="Export 3D coordinates of calibration marker endpoints for Role D")
    p2.add_argument("--run-dir", required=True)
    p2.add_argument("--spec-json", required=True)
    p2.add_argument("--out-json", default="")
    p2.add_argument("--patch-radius", type=int, default=1)
    p2.set_defaults(func=cmd_export_endpoints)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
