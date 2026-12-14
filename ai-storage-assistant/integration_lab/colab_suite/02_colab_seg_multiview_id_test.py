#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""02_colab_seg_multiview_id_test.py — MARS Colab GroundingDINO + SAM 2 & Cross-View ID Benchmark.

Batch-evaluates 2D open-vocabulary segmentation and cross-view instance ID consistency on
multi-view sequences (BOP-HOPE and/or procedural multi-item cabinet scenes from script 00):

  (a) Vocabulary x box_threshold sensitivity sweep:
      - 3 curated vocabularies:
          1. broad        (宽泛词表)
          2. scene_6class (6 类柜格收纳词表)
          3. fine_grained (细化日用品/BOP词表)
      - 3 box_threshold values: 0.20 / 0.25 / 0.30
      -> Computes Precision, Recall, F1, mean Box IoU, mean Mask IoU + visual grid PNG.

  (b) Cross-view same-object ID association comparison:
      - Route 1 (`sam2_video`): SAM 2 Video Predictor tracking propagated from Frame-0 detections.
      - Route 2 (`mask2d_to_3d`): Per-view 2D masks lifted onto 3D point cloud (from script 01 recon
        or scene GT pointmaps) and matched across views by scale-invariant 3D centroid + 3D AABB IoU.
      -> Outputs cross-view ID retention rate, temporal ID switches, cross-object ID swaps,
         and side-by-side color-coded tracking filmstrip PNGs.

Single-scene or single-route failures are isolated without interrupting the batch.

Examples:
    python 02_colab_seg_multiview_id_test.py --bench-dir ./benchmarks --out-dir ./results_seg
    python 02_colab_seg_multiview_id_test.py --bench-dir ./benchmarks --recon-dir ./results_recon/clouds --recon-model da3_large --out-dir ./results_seg
    python 02_colab_seg_multiview_id_test.py --bench-dir ./benchmarks_smoke --out-dir ./results_seg_smoke --dry-run-gt
"""

from __future__ import annotations

import argparse
import csv
import gc
import inspect
import json
import os
import sys
import tempfile
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

DEFAULT_VOCABS: dict[str, str] = {
    "broad": "object . item . container . box . bottle . cup . book . bag . package . household item .",
    "scene_6class": "box . bottle . cup . book . storage bin . package .",
    "fine_grained": "cardboard box . plastic storage bin . bottle . mug . tin can . carton . jar . book . pouch . snack box .",
}

TRACK_COLORS = [
    (239, 68, 68),    # red
    (59, 130, 246),   # blue
    (34, 197, 94),    # green
    (245, 158, 11),   # amber
    (168, 85, 247),   # purple
    (20, 184, 166),   # teal
    (236, 72, 153),   # pink
    (234, 88, 12),    # orange
    (99, 102, 241),   # indigo
    (132, 204, 22),   # lime
    (6, 182, 212),    # cyan
    (244, 63, 94),    # rose
]


# ---------------------------------------------------------------------------
# Geometry, IoU, NMS & Bipartite Matching Utilities (Pure NumPy)
# ---------------------------------------------------------------------------
def box_iou_matrix(boxes_a: np.ndarray, boxes_b: np.ndarray) -> np.ndarray:
    """Pairwise IoU for xyxy boxes (M, 4) vs (N, 4)."""
    if len(boxes_a) == 0 or len(boxes_b) == 0:
        return np.zeros((len(boxes_a), len(boxes_b)), dtype=np.float64)
    a = np.asarray(boxes_a, dtype=np.float64)
    b = np.asarray(boxes_b, dtype=np.float64)
    x0 = np.maximum(a[:, None, 0], b[None, :, 0])
    y0 = np.maximum(a[:, None, 1], b[None, :, 1])
    x1 = np.minimum(a[:, None, 2], b[None, :, 2])
    y1 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.maximum(0.0, x1 - x0) * np.maximum(0.0, y1 - y0)
    area_a = np.maximum(0.0, a[:, 2] - a[:, 0]) * np.maximum(0.0, a[:, 3] - a[:, 1])
    area_b = np.maximum(0.0, b[:, 2] - b[:, 0]) * np.maximum(0.0, b[:, 3] - b[:, 1])
    union = area_a[:, None] + area_b[None, :] - inter
    return np.where(union > 1e-9, inter / np.maximum(union, 1e-9), 0.0)


def mask_iou(m1: np.ndarray, m2: np.ndarray) -> float:
    inter = float(np.logical_and(m1, m2).sum())
    union = float(np.logical_or(m1, m2).sum())
    return inter / union if union > 0 else 0.0


def mask_to_box(mask: np.ndarray) -> list[float] | None:
    ys, xs = np.nonzero(mask)
    if len(xs) < 4:
        return None
    return [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())]


def nms_boxes(boxes: np.ndarray, scores: np.ndarray, iou_thr: float = 0.65) -> list[int]:
    """Class-agnostic greedy NMS returning kept indices."""
    if len(boxes) == 0:
        return []
    order = np.argsort(-scores)
    kept: list[int] = []
    while len(order) > 0:
        cur = int(order[0])
        kept.append(cur)
        if len(order) == 1:
            break
        rest = order[1:]
        ious = box_iou_matrix(boxes[cur:cur + 1], boxes[rest])[0]
        order = rest[ious <= iou_thr]
    return kept


def greedy_bipartite_match(sim_matrix: np.ndarray, min_sim: float) -> list[tuple[int, int, float]]:
    """Optimal-first greedy 1-to-1 matching on similarity matrix (M, N) >= min_sim."""
    if sim_matrix.size == 0:
        return []
    m, n = sim_matrix.shape
    pairs = []
    for i in range(m):
        for j in range(n):
            v = float(sim_matrix[i, j])
            if v >= min_sim:
                pairs.append((v, i, j))
    pairs.sort(key=lambda x: -x[0])
    used_i, used_j = set(), set()
    matches = []
    for v, i, j in pairs:
        if i not in used_i and j not in used_j:
            used_i.add(i)
            used_j.add(j)
            matches.append((i, j, v))
    return matches


def aabb3d_iou(lo1: np.ndarray, hi1: np.ndarray, lo2: np.ndarray, hi2: np.ndarray) -> float:
    inter_lo = np.maximum(lo1, lo2)
    inter_hi = np.minimum(hi1, hi2)
    inter = float(np.prod(np.maximum(0.0, inter_hi - inter_lo)))
    if inter <= 0.0:
        return 0.0
    v1 = float(np.prod(np.maximum(1e-9, hi1 - lo1)))
    v2 = float(np.prod(np.maximum(1e-9, hi2 - lo2)))
    return inter / max(v1 + v2 - inter, 1e-9)


# ---------------------------------------------------------------------------
# Visualization Helpers (Pure PIL + NumPy)
# ---------------------------------------------------------------------------
def overlay_detections_on_rgb(
    rgb: np.ndarray,
    dets: list[dict[str, Any]],
    title: str = "",
) -> np.ndarray:
    """Draw colored semi-transparent masks, boxes, and ID/label tags onto RGB array."""
    base = rgb.astype(np.float32).copy()
    for d in dets:
        tid = int(d.get("track_id", d.get("gt_id", 0)))
        col = np.array(TRACK_COLORS[tid % len(TRACK_COLORS)], dtype=np.float32)
        mask = d.get("mask")
        if mask is not None and mask.shape[:2] == base.shape[:2]:
            base[mask] = base[mask] * 0.55 + col * 0.45

    im = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(im)
    for d in dets:
        tid = int(d.get("track_id", d.get("gt_id", 0)))
        col = TRACK_COLORS[tid % len(TRACK_COLORS)]
        box = d.get("box_xyxy")
        if box is not None:
            bx0, by0, bx1, by1 = [int(round(v)) for v in box]
            x0, x1 = max(0, min(bx0, bx1)), min(im.width - 1, max(bx0, bx1))
            y0, y1 = max(0, min(by0, by1)), min(im.height - 1, max(by0, by1))
            if x1 > x0 and y1 > y0:
                draw.rectangle((x0, y0, x1, y1), outline=col, width=2)
                tag = str(d.get("tag", f"ID:{tid}"))
                ty0 = max(0, y0 - 15)
                ty1 = max(ty0 + 13, y0)
                tx1 = min(im.width - 1, max(x0 + 8, x0 + 6 * len(tag) + 8))
                if tx1 > x0:
                    draw.rectangle((x0, ty0, tx1, ty1), fill=col)
                    draw.text((x0 + 3, ty0 + 1), tag, fill=(255, 255, 255))
    if title:
        draw.rectangle((0, 0, im.width, 20), fill=(15, 23, 42))
        draw.text((6, 4), title[:72], fill=(241, 245, 249))
    return np.asarray(im)


def save_grid_png(grid_rows: list[list[np.ndarray]], out_path: Path, header_text: str = "", cell_w: int = 320, cell_h: int = 240) -> None:
    if not grid_rows or not grid_rows[0]:
        return
    n_rows = len(grid_rows)
    n_cols = max(len(r) for r in grid_rows)
    pad = 6
    top_h = 30 if header_text else 0
    canvas = Image.new("RGB", (n_cols * (cell_w + pad) + pad, top_h + n_rows * (cell_h + pad) + pad), (18, 22, 30))
    draw = ImageDraw.Draw(canvas)
    if header_text:
        draw.rectangle((0, 0, canvas.width, top_h), fill=(30, 41, 59))
        draw.text((10, 8), header_text[:140], fill=(248, 250, 252))
    for r, row in enumerate(grid_rows):
        for c, arr in enumerate(row):
            im = Image.fromarray(arr.astype(np.uint8)).resize((cell_w, cell_h), Image.BILINEAR)
            canvas.paste(im, (pad + c * (cell_w + pad), top_h + pad + r * (cell_h + pad)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


# ---------------------------------------------------------------------------
# Detector + Segmenter Wrappers (GroundingDINO HF + SAM 2 Image/Video)
# ---------------------------------------------------------------------------
class GroundingDINOWrapper:
    def __init__(self, model_id: str = "IDEA-Research/grounding-dino-base"):
        self.model_id = model_id
        self.processor = None
        self.model = None
        self._post_sig_params: set[str] = set()

    def load(self, device: str) -> None:
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor  # type: ignore

        self.processor = AutoProcessor.from_pretrained(self.model_id)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(self.model_id).to(device).eval()
        self._post_sig_params = set(inspect.signature(self.processor.post_process_grounded_object_detection).parameters.keys())

    def detect(
        self,
        pil_img: Image.Image,
        prompt: str,
        box_threshold: float,
        text_threshold: float,
        device: str,
        max_area_frac: float = 0.65,
    ) -> list[dict[str, Any]]:
        import torch

        text = prompt.strip().lower()
        if not text.endswith("."):
            text += "."
        inputs = self.processor(images=pil_img, text=text, return_tensors="pt").to(device)
        with torch.inference_mode():
            outputs = self.model(**inputs)

        post_kwargs: dict[str, Any] = {
            "text_threshold": text_threshold,
            "target_sizes": [pil_img.size[::-1]],
        }
        # Handle transformers version drift (`threshold` in >=4.49 vs `box_threshold` in <=4.48)
        if "threshold" in self._post_sig_params:
            post_kwargs["threshold"] = box_threshold
        else:
            post_kwargs["box_threshold"] = box_threshold

        res = self.processor.post_process_grounded_object_detection(outputs, inputs.input_ids, **post_kwargs)[0]
        boxes = res["boxes"].detach().float().cpu().numpy()
        scores = res["scores"].detach().float().cpu().numpy()
        labels = res.get("text_labels", res.get("labels", [""] * len(boxes)))

        w, h = pil_img.size
        img_area = float(w * h)
        keep_pre = []
        for i, b in enumerate(boxes):
            area = max(0.0, (b[2] - b[0])) * max(0.0, (b[3] - b[1]))
            if 16.0 <= area <= max_area_frac * img_area:
                keep_pre.append(i)
        if not keep_pre:
            return []
        boxes = boxes[keep_pre]
        scores = scores[keep_pre]
        labels = [str(labels[i]) for i in keep_pre]

        nms_idx = nms_boxes(boxes, scores, iou_thr=0.65)
        dets = []
        for idx in nms_idx:
            dets.append({
                "box_xyxy": [float(v) for v in boxes[idx]],
                "score": float(scores[idx]),
                "label": labels[idx],
            })
        return dets

    def unload(self) -> None:
        self.model = None
        self.processor = None
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass


class SAM2ImageWrapper:
    def __init__(self, model_id: str = "facebook/sam2.1-hiera-base-plus"):
        self.model_id = model_id
        self.predictor = None
        self.available = False

    def load(self, device: str) -> None:
        try:
            from sam2.sam2_image_predictor import SAM2ImagePredictor  # type: ignore
            self.predictor = SAM2ImagePredictor.from_pretrained(self.model_id, device=device)
            self.available = True
        except Exception as exc:
            print(f"[WARN] SAM2ImagePredictor unavailable ({exc}); falling back to rectangular box masks.")
            self.available = False

    def segment_boxes(self, rgb: np.ndarray, dets: list[dict[str, Any]], device: str) -> list[dict[str, Any]]:
        h, w = rgb.shape[:2]
        if not dets:
            return dets
        if not self.available or self.predictor is None:
            out = []
            for d in dets:
                x0, y0, x1, y1 = [int(round(v)) for v in d["box_xyxy"]]
                m = np.zeros((h, w), dtype=bool)
                m[max(0, y0):min(h, y1), max(0, x0):min(w, x1)] = True
                out.append({**d, "mask": m})
            return out

        import torch
        use_cuda = device == "cuda"
        dtype = torch.bfloat16 if (use_cuda and torch.cuda.get_device_capability()[0] >= 8) else torch.float16
        ctx = torch.autocast("cuda", dtype=dtype) if use_cuda else _NullContext()
        with torch.inference_mode(), ctx:
            self.predictor.set_image(rgb)
            box_arr = np.array([d["box_xyxy"] for d in dets], dtype=np.float32)
            masks, scores, _ = self.predictor.predict(box=box_arr, multimask_output=False)
        if masks.ndim == 4:
            masks = masks[:, 0]
        elif masks.ndim == 2:
            masks = masks[None, ...]
        out = []
        for i, d in enumerate(dets):
            m = masks[i] > 0.0
            out.append({**d, "mask": m.astype(bool)})
        return out

    def unload(self) -> None:
        self.predictor = None
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass


class _NullContext:
    def __enter__(self):
        return None

    def __exit__(self, *args):
        return False


# ---------------------------------------------------------------------------
# Cross-View ID Route 1: SAM 2 Video Tracking
# ---------------------------------------------------------------------------
def run_sam2_video_tracking(
    sam2_video_id: str,
    rgb_list: list[np.ndarray],
    init_dets_frame0: list[dict[str, Any]],
    device: str,
) -> tuple[list[list[dict[str, Any]]], float, float]:
    """Propagate Frame-0 boxes across views using SAM2VideoPredictor."""
    import torch
    from sam2.sam2_video_predictor import SAM2VideoPredictor  # type: ignore

    t0 = time.perf_counter()
    h, w = rgb_list[0].shape[:2]
    if not init_dets_frame0:
        return [[] for _ in rgb_list], 0.0, 0.0

    predictor = SAM2VideoPredictor.from_pretrained(sam2_video_id, device=device)
    per_frame: list[list[dict[str, Any]]] = [[] for _ in rgb_list]
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            # SAM 2 video predictor strictly expects numeric JPEG frame names: 00000.jpg, 00001.jpg, ...
            for i, arr in enumerate(rgb_list):
                Image.fromarray(arr).save(Path(tmpdir) / f"{i:05d}.jpg", quality=95)

            if device == "cuda":
                torch.cuda.reset_peak_memory_stats()
                dtype = torch.bfloat16 if torch.cuda.get_device_capability()[0] >= 8 else torch.float16
                ctx = torch.autocast("cuda", dtype=dtype)
            else:
                ctx = _NullContext()

            with torch.inference_mode(), ctx:
                state = predictor.init_state(video_path=tmpdir)
                for tid, d in enumerate(init_dets_frame0, start=1):
                    box = np.array(d["box_xyxy"], dtype=np.float32)
                    predictor.add_new_points_or_box(
                        inference_state=state,
                        frame_idx=0,
                        obj_id=tid,
                        box=box,
                    )
                for out_fidx, out_obj_ids, out_mask_logits in predictor.propagate_in_video(state):
                    f_dets = []
                    for i, oid in enumerate(out_obj_ids):
                        m = (out_mask_logits[i] > 0.0).squeeze().detach().cpu().numpy().astype(bool)
                        if m.shape != (h, w):
                            m = np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize((w, h), Image.NEAREST)) > 127
                        if int(m.sum()) < 16:
                            continue
                        b = mask_to_box(m)
                        if b is None:
                            continue
                        f_dets.append({
                            "track_id": int(oid),
                            "box_xyxy": b,
                            "mask": m,
                            "tag": f"S2:{int(oid)}",
                        })
                    if 0 <= out_fidx < len(per_frame):
                        per_frame[out_fidx] = f_dets
            peak_vram = round(torch.cuda.max_memory_allocated() / (1024**3), 2) if device == "cuda" else 0.0
    finally:
        del predictor
        gc.collect()
        if device == "cuda":
            torch.cuda.empty_cache()

    elapsed = round(time.perf_counter() - t0, 2)
    return per_frame, elapsed, peak_vram


# ---------------------------------------------------------------------------
# Cross-View ID Route 2: 2D Mask -> 3D Point Cloud Centroid / 3D-IoU Matching
# ---------------------------------------------------------------------------
def lift_mask_to_3d_descriptor(
    mask: np.ndarray,
    wp_view: np.ndarray,
    conf_view: np.ndarray | None,
    prep_rec: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Project a 2D mask (H_orig, W_orig) into 3D pointmap and return robust centroid & 3D AABB."""
    hm, wm = wp_view.shape[:2]
    ho, wo = mask.shape[:2]
    if prep_rec is not None and (hm != ho or wm != wo):
        uu_m, vv_m = np.meshgrid(np.arange(wm, dtype=np.float64), np.arange(hm, dtype=np.float64))
        uo = np.round((uu_m + float(prep_rec.get("crop_x", 0.0))) / max(float(prep_rec["scale_x"]), 1e-9)).astype(np.int32)
        vo = np.round((vv_m + float(prep_rec.get("crop_y", 0.0))) / max(float(prep_rec["scale_y"]), 1e-9)).astype(np.int32)
        inside = (uo >= 0) & (uo < wo) & (vo >= 0) & (vo < ho)
        m_model = np.zeros((hm, wm), dtype=bool)
        m_model[inside] = mask[vo[inside], uo[inside]]
    elif (hm, wm) != (ho, wo):
        m_model = np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).resize((wm, hm), Image.NEAREST)) > 127
    else:
        m_model = mask

    sel = m_model & np.isfinite(wp_view).all(axis=-1)
    if conf_view is not None:
        sel &= np.isfinite(conf_view) & (conf_view > 0)
    pts = wp_view[sel].astype(np.float64)
    if len(pts) < 12:
        return None
    if conf_view is not None and len(pts) > 30:
        cvals = conf_view[sel]
        thr = float(np.quantile(cvals, 0.35))
        pts_hi = pts[cvals >= thr]
        if len(pts_hi) >= 12:
            pts = pts_hi

    # Robust 3D centroid & AABB trimmed against edge-bleed curtain pixels
    med = np.median(pts, axis=0)
    dists = np.linalg.norm(pts - med[None, :], axis=1)
    mad = float(np.median(dists)) + 1e-6
    inliers = pts[dists <= max(2.8 * mad, float(np.quantile(dists, 0.75)))]
    if len(inliers) < 8:
        inliers = pts
    lo = np.quantile(inliers, 0.08, axis=0)
    hi = np.quantile(inliers, 0.92, axis=0)
    centroid = np.median(inliers, axis=0)
    diag = float(np.linalg.norm(hi - lo))
    return {"centroid": centroid, "lo": lo, "hi": hi, "diag": max(diag, 1e-6), "n_pts": int(len(inliers))}


def run_mask2d_to_3d_matching(
    per_frame_dets: list[list[dict[str, Any]]],
    world_points: np.ndarray,
    conf: np.ndarray | None,
    prep_records: list[dict[str, Any]] | None,
    min_affinity: float = 0.28,
) -> tuple[list[list[dict[str, Any]]], float]:
    """Associate per-frame 2D masks across views via scale-invariant 3D centroid + 3D AABB IoU."""
    t0 = time.perf_counter()
    # Global characteristic object scale from median 3D descriptor diagonal across frames
    all_diags = []
    frame_descs: list[list[dict[str, Any] | None]] = []
    for fidx, dets in enumerate(per_frame_dets):
        wp_v = world_points[fidx]
        cf_v = conf[fidx] if conf is not None else None
        rec = prep_records[fidx] if (prep_records is not None and fidx < len(prep_records)) else None
        descs = []
        for d in dets:
            desc = lift_mask_to_3d_descriptor(d["mask"], wp_v, cf_v, rec)
            descs.append(desc)
            if desc is not None:
                all_diags.append(desc["diag"])
        frame_descs.append(descs)

    char_scale = float(np.median(all_diags)) if all_diags else 100.0
    sigma_dist = max(0.65 * char_scale, 1e-6)

    # Sequential track bank: each track maintains running centroid & merged 3D AABB
    tracks: list[dict[str, Any]] = []
    next_tid = 1
    out_frames: list[list[dict[str, Any]]] = []

    for fidx, dets in enumerate(per_frame_dets):
        descs = frame_descs[fidx]
        valid_det_idx = [i for i, ds in enumerate(descs) if ds is not None]
        assigned: dict[int, int] = {}

        if tracks and valid_det_idx:
            sim = np.zeros((len(valid_det_idx), len(tracks)), dtype=np.float64)
            for ri, di in enumerate(valid_det_idx):
                ds = descs[di]
                assert ds is not None
                for ci, tr in enumerate(tracks):
                    iou3d = aabb3d_iou(ds["lo"], ds["hi"], tr["lo"], tr["hi"])
                    cdist = float(np.linalg.norm(ds["centroid"] - tr["centroid"]))
                    prox = float(np.exp(-0.5 * (cdist / sigma_dist) ** 2))
                    # Combined affinity: 3D IoU + Gaussian centroid proximity
                    sim[ri, ci] = 0.55 * prox + 0.45 * iou3d
            matches = greedy_bipartite_match(sim, min_sim=min_affinity)
            for ri, ci, _score in matches:
                di = valid_det_idx[ri]
                ds = descs[di]
                assert ds is not None
                tr = tracks[ci]
                assigned[di] = tr["track_id"]
                # Exponential moving update of track 3D state
                tr["centroids"].append(ds["centroid"])
                tr["centroid"] = np.median(np.stack(tr["centroids"], axis=0), axis=0)
                tr["lo"] = 0.5 * tr["lo"] + 0.5 * ds["lo"]
                tr["hi"] = 0.5 * tr["hi"] + 0.5 * ds["hi"]

        f_out = []
        for di, d in enumerate(dets):
            ds = descs[di]
            if di in assigned:
                tid = assigned[di]
            else:
                tid = next_tid
                next_tid += 1
                if ds is not None:
                    tracks.append({
                        "track_id": tid,
                        "centroid": ds["centroid"].copy(),
                        "centroids": [ds["centroid"].copy()],
                        "lo": ds["lo"].copy(),
                        "hi": ds["hi"].copy(),
                    })
            f_out.append({
                "track_id": tid,
                "box_xyxy": d["box_xyxy"],
                "mask": d["mask"],
                "score": d.get("score", 1.0),
                "label": d.get("label", ""),
                "tag": f"3D:{tid}",
            })
        out_frames.append(f_out)

    elapsed = round(time.perf_counter() - t0, 3)
    return out_frames, elapsed


# ---------------------------------------------------------------------------
# Ground-Truth Extraction & Quantitative Evaluators
# ---------------------------------------------------------------------------
def extract_gt_per_frame(gt_meta: dict[str, Any], gt_npz: Any, view_names: list[str]) -> list[list[dict[str, Any]]]:
    """Return list of GT objects per frame: {gt_id, box_xyxy, mask, name}."""
    inst_masks = gt_npz["instance_masks"] if (gt_npz is not None and "instance_masks" in gt_npz) else None
    npz_names = {str(x): i for i, x in enumerate(gt_npz["image_names"])} if gt_npz is not None else {}
    instances = gt_meta.get("instances", [])
    per_frame: list[list[dict[str, Any]]] = []
    for vn in view_names:
        f_gt = []
        mi = npz_names.get(vn)
        imask = inst_masks[mi] if (inst_masks is not None and mi is not None) else None
        for item in instances:
            iid = int(item["instance_id"])
            rec = item.get("per_view_bboxes", {}).get(vn, {})
            box = rec.get("bbox_xyxy")
            m = (imask == iid) if imask is not None else None
            if m is not None and int(m.sum()) >= 24:
                if box is None:
                    box = mask_to_box(m)
            elif box is None:
                continue
            if box is None:
                continue
            f_gt.append({
                "gt_id": iid,
                "name": item.get("name", f"id{iid}"),
                "box_xyxy": [float(v) for v in box],
                "mask": m,
                "tag": f"GT:{iid}",
            })
        per_frame.append(f_gt)
    return per_frame


def evaluate_2d_detection_sequence(
    per_frame_preds: list[list[dict[str, Any]]],
    per_frame_gt: list[list[dict[str, Any]]],
    iou_thr: float = 0.5,
) -> dict[str, Any]:
    tp = fp = fn = 0
    box_ious, mask_ious = [], []
    for preds, gts in zip(per_frame_preds, per_frame_gt):
        pb = np.array([p["box_xyxy"] for p in preds], dtype=np.float64) if preds else np.zeros((0, 4))
        gb = np.array([g["box_xyxy"] for g in gts], dtype=np.float64) if gts else np.zeros((0, 4))
        iou_mat = box_iou_matrix(pb, gb)
        matches = greedy_bipartite_match(iou_mat, min_sim=iou_thr)
        tp += len(matches)
        fp += len(preds) - len(matches)
        fn += len(gts) - len(matches)
        for pi, gi, biou in matches:
            box_ious.append(biou)
            pm = preds[pi].get("mask")
            gm = gts[gi].get("mask")
            if pm is not None and gm is not None and pm.shape == gm.shape:
                mask_ious.append(mask_iou(pm, gm))

    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)
    f1 = 2 * prec * rec / max(prec + rec, 1e-9)
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "mean_box_iou": round(float(np.mean(box_ious)), 4) if box_ious else 0.0,
        "mean_mask_iou": round(float(np.mean(mask_ious)), 4) if mask_ious else 0.0,
        "avg_dets_per_frame": round(sum(len(p) for p in per_frame_preds) / max(len(per_frame_preds), 1), 2),
    }


def evaluate_crossview_id_tracking(
    per_frame_tracks: list[list[dict[str, Any]]],
    per_frame_gt: list[list[dict[str, Any]]],
    iou_thr: float = 0.35,
) -> dict[str, Any]:
    """Measure cross-view ID retention rate, temporal ID switches, and cross-object ID swaps."""
    gt_seq_tids: dict[int, list[tuple[int, int]]] = defaultdict(list)  # gt_id -> [(frame_idx, pred_tid)]
    pred_tid_to_gt_counts: dict[int, Counter] = defaultdict(Counter)
    matched_ious: list[float] = []
    total_gt_appearances = 0
    matched_appearances = 0
    all_gt_ids = set()

    for fidx, (preds, gts) in enumerate(zip(per_frame_tracks, per_frame_gt)):
        total_gt_appearances += len(gts)
        for g in gts:
            all_gt_ids.add(g["gt_id"])
        if not preds or not gts:
            continue
        sim = np.zeros((len(preds), len(gts)), dtype=np.float64)
        for pi, p in enumerate(preds):
            for gi, g in enumerate(gts):
                pm, gm = p.get("mask"), g.get("mask")
                if pm is not None and gm is not None and pm.shape == gm.shape:
                    sim[pi, gi] = mask_iou(pm, gm)
                else:
                    sim[pi, gi] = float(box_iou_matrix(np.array([p["box_xyxy"]]), np.array([g["box_xyxy"]]))[0, 0])
        matches = greedy_bipartite_match(sim, min_sim=iou_thr)
        for pi, gi, iou_v in matches:
            tid = int(preds[pi]["track_id"])
            gid = int(gts[gi]["gt_id"])
            gt_seq_tids[gid].append((fidx, tid))
            pred_tid_to_gt_counts[tid][gid] += 1
            matched_ious.append(iou_v)
            matched_appearances += 1

    # Retention: for each GT object, count observations matching its majority predicted track ID
    consistent_obs = 0
    temporal_switches = 0
    for gid, seq in gt_seq_tids.items():
        tids = [t for _, t in seq]
        if not tids:
            continue
        dominant_tid, dom_cnt = Counter(tids).most_common(1)[0]
        _ = dominant_tid
        consistent_obs += dom_cnt
        for a, b in zip(tids[:-1], tids[1:]):
            if a != b:
                temporal_switches += 1

    # Cross-object swaps (串号): count non-dominant GT assignments inside a single predicted track ID
    cross_obj_swaps = 0
    for tid, cnts in pred_tid_to_gt_counts.items():
        if len(cnts) > 1:
            dominant_gt_cnt = cnts.most_common(1)[0][1]
            cross_obj_swaps += sum(cnts.values()) - dominant_gt_cnt

    # Retention over matched appearances AND over all GT appearances
    id_retention_matched_pct = consistent_obs / max(matched_appearances, 1) * 100.0
    id_retention_total_pct = consistent_obs / max(total_gt_appearances, 1) * 100.0
    return {
        "gt_objects": len(all_gt_ids),
        "gt_objects_tracked": len(gt_seq_tids),
        "gt_appearances": total_gt_appearances,
        "matched_appearances": matched_appearances,
        "id_retention_rate_pct": round(id_retention_matched_pct, 2),
        "id_retention_over_all_gt_pct": round(id_retention_total_pct, 2),
        "temporal_id_switches": temporal_switches,
        "cross_obj_swaps": cross_obj_swaps,
        "total_id_errors": temporal_switches + cross_obj_swaps,
        "mean_track_iou": round(float(np.mean(matched_ious)), 4) if matched_ious else 0.0,
    }


# ---------------------------------------------------------------------------
# Offline CPU Dry-Run Simulator (Zero GPU Verification)
# ---------------------------------------------------------------------------
def simulate_detections_from_gt(
    per_frame_gt: list[list[dict[str, Any]]],
    vocab_name: str,
    box_thr: float,
    rng: np.random.Generator,
    img_shape: tuple[int, int],
) -> list[list[dict[str, Any]]]:
    """Simulate realistic vocab/threshold recall-precision tradeoff for offline CPU verification."""
    h, w = img_shape
    base_keep = {"broad": 0.96, "scene_6class": 0.90, "fine_grained": 0.86}.get(vocab_name, 0.90) - (box_thr - 0.20) * 1.4
    fp_rate = {"broad": 0.35, "scene_6class": 0.12, "fine_grained": 0.08}.get(vocab_name, 0.15) * max(0.2, 1.0 - (box_thr - 0.20) * 4.0)
    out = []
    for gts in per_frame_gt:
        f_dets = []
        for g in gts:
            if rng.random() <= base_keep:
                x0, y0, x1, y1 = g["box_xyxy"]
                jit = rng.normal(0.0, 2.5, 4)
                nx0 = float(np.clip(x0 + jit[0], 0.0, w - 3))
                ny0 = float(np.clip(y0 + jit[1], 0.0, h - 3))
                nx1 = float(np.clip(max(nx0 + 2.0, x1 + jit[2]), nx0 + 2.0, w - 1))
                ny1 = float(np.clip(max(ny0 + 2.0, y1 + jit[3]), ny0 + 2.0, h - 1))
                nb = [nx0, ny0, nx1, ny1]
                m = g["mask"].copy() if g["mask"] is not None else np.zeros((h, w), dtype=bool)
                f_dets.append({"box_xyxy": nb, "mask": m, "score": float(rng.uniform(box_thr, 0.95)), "label": g["name"]})
        if rng.random() < fp_rate:
            rx0 = float(rng.uniform(10, w * 0.6))
            ry0 = float(rng.uniform(10, h * 0.6))
            rx1, ry1 = min(float(w - 1), rx0 + 45.0), min(float(h - 1), ry0 + 45.0)
            fm = np.zeros((h, w), dtype=bool)
            fm[int(ry0):int(ry1), int(rx0):int(rx1)] = True
            f_dets.append({"box_xyxy": [rx0, ry0, rx1, ry1], "mask": fm, "score": box_thr + 0.02, "label": "fp_clutter"})
        out.append(f_dets)
    return out


def simulate_sam2_drift_tracks(per_frame_dets: list[list[dict[str, Any]]], rng: np.random.Generator) -> list[list[dict[str, Any]]]:
    """Simulate SAM 2 video tracking with occasional ID swap on large viewpoint jumps (CPU dry-run only)."""
    out = []
    for fidx, dets in enumerate(per_frame_dets):
        f_out = []
        for idx, d in enumerate(dets):
            tid = idx + 1
            if fidx >= 3 and len(dets) >= 2 and idx == 0 and rng.random() < 0.35:
                tid = 2  # simulated cross-view drift/swap
            f_out.append({**d, "track_id": tid, "tag": f"S2:{tid}"})
        out.append(f_out)
    return out


# ---------------------------------------------------------------------------
# Scene & 3D Pointmap Discovery
# ---------------------------------------------------------------------------
def discover_seg_scenes(bench_dir: Path, scene_filter: str = "") -> list[dict[str, Any]]:
    scenes: list[dict[str, Any]] = []
    for meta_p in sorted(bench_dir.rglob("gt_metadata.json")):
        sdir = meta_p.parent
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        if not meta.get("instances"):
            continue
        if (sdir / "rgb").is_dir():
            scenes.append({"scene_id": meta.get("scene_id", sdir.name), "scene_dir": sdir, "source": meta.get("source", "unknown"), "meta": meta})
    if scene_filter:
        toks = [t.strip().lower() for t in scene_filter.split(",") if t.strip()]
        scenes = [s for s in scenes if any(t in s["scene_id"].lower() for t in toks)]
    return scenes


def load_scene_3d_pointmaps(
    scene_dir: Path,
    scene_id: str,
    recon_dir: Path | None,
    recon_model: str,
    n_views: int,
) -> tuple[np.ndarray | None, np.ndarray | None, list[dict[str, Any]] | None, str]:
    """Load 3D pointmaps from script-01 recon outputs if available, else scene gt_pointmaps.npz."""
    if recon_dir is not None:
        cand = recon_dir / scene_id / recon_model / "pointmaps.npz"
        prep_p = recon_dir / scene_id / recon_model / "preprocess_meta.json"
        if cand.is_file():
            npz = np.load(cand, allow_pickle=False)
            prep = json.loads(prep_p.read_text(encoding="utf-8"))["images"] if prep_p.is_file() else None
            return npz["world_points"][:n_views], npz["conf"][:n_views], prep, f"recon:{recon_model}"
    gt_p = scene_dir / "gt_pointmaps.npz"
    if gt_p.is_file():
        npz = np.load(gt_p, allow_pickle=False)
        if "world_points" in npz:
            return npz["world_points"][:n_views], None, None, "gt_pointmaps"
    return None, None, None, "none"


# ---------------------------------------------------------------------------
# Main CLI
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description="MARS Colab GroundingDINO + SAM 2 vocab/threshold & cross-view ID benchmark.")
    ap.add_argument("--bench-dir", required=True, help="Benchmark directory created by 00_fetch_public_benchmarks.py")
    ap.add_argument("--out-dir", required=True, help="Output directory for CSV/JSON metrics and visual PNGs")
    ap.add_argument("--recon-dir", default="", help="Optional Script-01 clouds/ dir to lift 2D masks using reconstructed 3D pointmaps")
    ap.add_argument("--recon-model", default="da3_large", help="Model subfolder under --recon-dir/<scene_id>/ (default: da3_large)")
    ap.add_argument("--gdino-id", default=os.environ.get("GDINO_MODEL", "IDEA-Research/grounding-dino-base"))
    ap.add_argument("--sam2-id", default=os.environ.get("SAM2_MODEL", "facebook/sam2.1-hiera-base-plus"))
    ap.add_argument("--box-thresholds", default="0.20,0.25,0.30", help="Comma-separated box_threshold values")
    ap.add_argument("--text-threshold", type=float, default=0.20, help="GroundingDINO text_threshold")
    ap.add_argument("--track-vocab", default="auto", help="Vocab for Track (b): auto (best F1) or broad/scene_6class/fine_grained")
    ap.add_argument("--track-thresh", type=float, default=-1.0, help="box_threshold for Track (b) (<0 = auto best F1)")
    ap.add_argument("--max-views", type=int, default=8, help="Max views per scene")
    ap.add_argument("--scenes", default="", help="Optional comma-separated scene_id substrings")
    ap.add_argument("--dry-run-gt", action="store_true", help="CPU smoke-test using simulated detections + real 3D spatial matching")
    args = ap.parse_args()

    bench_dir = Path(args.bench_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    vis_dir = out_dir / "vis"
    recon_dir = Path(args.recon_dir) if args.recon_dir else None

    thresholds = [float(x.strip()) for x in args.box_thresholds.split(",") if x.strip()]
    scenes = discover_seg_scenes(bench_dir, args.scenes)
    if not scenes:
        sys.exit(f"[ERROR] No scenes with instance GT found under {bench_dir}")
    print(f"[INFO] Discovered {len(scenes)} instance-labeled scenes: {[s['scene_id'] for s in scenes]}")

    device = "cpu"
    if not args.dry_run_gt:
        try:
            import torch
            device = "cuda" if torch.cuda.is_available() else "cpu"
        except ImportError:
            device = "cpu"
    print(f"[ENV] device={device} | dry_run={args.dry_run_gt} | gdino={args.gdino_id} | sam2={args.sam2_id}")

    gdino = GroundingDINOWrapper(args.gdino_id)
    sam2_img = SAM2ImageWrapper(args.sam2_id)
    if not args.dry_run_gt:
        gdino.load(device)
        sam2_img.load(device)

    grid_rows_csv: list[dict[str, Any]] = []
    track_rows_csv: list[dict[str, Any]] = []
    track_details_json: list[dict[str, Any]] = []
    rng = np.random.default_rng(123)

    for s in scenes:
        sid = s["scene_id"]
        sdir = s["scene_dir"]
        gt_meta = s["meta"]
        print(f"\n================ Scene: {sid} ({s['source']}) ================")
        try:
            rgb_dir = sdir / "rgb"
            img_paths = sorted(p for p in rgb_dir.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS)[:args.max_views]
            view_names = [p.name for p in img_paths]
            pil_imgs = [Image.open(p).convert("RGB") for p in img_paths]
            rgb_list = [np.asarray(im) for im in pil_imgs]
            h, w = rgb_list[0].shape[:2]

            gt_npz_p = sdir / "gt_pointmaps.npz"
            gt_npz = np.load(gt_npz_p, allow_pickle=False) if gt_npz_p.is_file() else None
            per_frame_gt = extract_gt_per_frame(gt_meta, gt_npz, view_names)

            # ---- Track (a): 3 Vocabularies x 3 box_thresholds ----
            best_combo = ("scene_6class", thresholds[len(thresholds) // 2], -1.0)
            cached_preds: dict[tuple[str, float], list[list[dict[str, Any]]]] = {}
            vis_grid: list[list[np.ndarray]] = []

            for vname, prompt in DEFAULT_VOCABS.items():
                vis_row: list[np.ndarray] = []
                for bthr in thresholds:
                    t0 = time.perf_counter()
                    peak_vram = 0.0
                    if not args.dry_run_gt and device == "cuda":
                        import torch
                        torch.cuda.reset_peak_memory_stats()

                    if args.dry_run_gt:
                        seq_preds = simulate_detections_from_gt(per_frame_gt, vname, bthr, rng, (h, w))
                    else:
                        seq_preds = []
                        for pil_im, rgb_arr in zip(pil_imgs, rgb_list):
                            dets = gdino.detect(pil_im, prompt, bthr, args.text_threshold, device)
                            dets_m = sam2_img.segment_boxes(rgb_arr, dets, device)
                            seq_preds.append(dets_m)
                        if device == "cuda":
                            import torch
                            peak_vram = round(torch.cuda.max_memory_allocated() / (1024**3), 2)

                    elapsed = round(time.perf_counter() - t0, 2)
                    ev = evaluate_2d_detection_sequence(seq_preds, per_frame_gt, iou_thr=0.5)
                    cached_preds[(vname, bthr)] = seq_preds

                    if ev["f1"] > best_combo[2]:
                        best_combo = (vname, bthr, ev["f1"])

                    row = {
                        "scene_id": sid,
                        "source": s["source"],
                        "num_views": len(img_paths),
                        "vocab": vname,
                        "box_threshold": bthr,
                        "text_threshold": args.text_threshold,
                        **ev,
                        "elapsed_sec": elapsed,
                        "peak_vram_gb": peak_vram,
                        "status": "ok",
                        "error": "",
                    }
                    grid_rows_csv.append(row)
                    print(
                        f"  [Grid] {vname:<12} thr={bthr:.2f} | P={ev['precision']:.3f} R={ev['recall']:.3f} "
                        f"F1={ev['f1']:.3f} | BoxIoU={ev['mean_box_iou']:.3f} MaskIoU={ev['mean_mask_iou']:.3f} | {elapsed}s"
                    )

                    # Visualize frame 0 overlay for this (vocab, threshold) cell
                    f0_draw = [{**d, "track_id": i + 1, "tag": f"{d.get('label','')[:8]}:{d.get('score',0):.2f}"}
                               for i, d in enumerate(seq_preds[0])]
                    cell = overlay_detections_on_rgb(
                        rgb_list[0], f0_draw,
                        title=f"{vname} thr={bthr:.2f} | P={ev['precision']:.2f} R={ev['recall']:.2f} mIoU={ev['mean_mask_iou']:.2f}"
                    )
                    vis_row.append(cell)
                vis_grid.append(vis_row)

            save_grid_png(
                vis_grid,
                vis_dir / f"{sid}_vocab_thresh_grid.png",
                header_text=f"MARS GroundingDINO + SAM2 Sensitivity Grid — {sid} (Rows: broad / scene_6class / fine_grained | Cols: thr={thresholds})",
            )

            # ---- Track (b): Cross-View Same-Object ID Comparison ----
            chosen_vocab = best_combo[0] if args.track_vocab == "auto" else args.track_vocab
            chosen_thr = best_combo[1] if args.track_thresh < 0 else args.track_thresh
            base_preds = cached_preds.get((chosen_vocab, chosen_thr)) or cached_preds[(best_combo[0], best_combo[1])]

            # Route 1: SAM 2 Video Tracking
            s2_tracks: list[list[dict[str, Any]]] = [[] for _ in rgb_list]
            try:
                if args.dry_run_gt:
                    t_s2 = time.perf_counter()
                    s2_tracks = simulate_sam2_drift_tracks(base_preds, rng)
                    s2_elapsed, s2_vram = round(time.perf_counter() - t_s2, 3), 0.0
                else:
                    s2_tracks, s2_elapsed, s2_vram = run_sam2_video_tracking(args.sam2_id, rgb_list, base_preds[0], device)
                s2_ev = evaluate_crossview_id_tracking(s2_tracks, per_frame_gt, iou_thr=0.35)
                s2_row = {
                    "scene_id": sid, "source": s["source"], "num_views": len(img_paths),
                    "route": "sam2_video", "pointmap_source": "2d_video_memory",
                    "vocab": chosen_vocab, "box_threshold": chosen_thr,
                    **s2_ev, "elapsed_sec": s2_elapsed, "peak_vram_gb": s2_vram, "status": "ok", "error": "",
                }
                track_rows_csv.append(s2_row)
                track_details_json.append(s2_row)
                print(
                    f"  [Track:sam2_video]   ID_Retain={s2_ev['id_retention_rate_pct']:.1f}% | "
                    f"Switches={s2_ev['temporal_id_switches']} | CrossSwaps={s2_ev['cross_obj_swaps']} | {s2_elapsed}s"
                )
            except Exception as exc:
                print(f"  [WARN] Route sam2_video failed on {sid}: {exc}")
                track_rows_csv.append({
                    "scene_id": sid, "source": s["source"], "num_views": len(img_paths),
                    "route": "sam2_video", "pointmap_source": "2d_video_memory",
                    "vocab": chosen_vocab, "box_threshold": chosen_thr,
                    "status": "failed", "error": f"{type(exc).__name__}: {exc}",
                })

            # Route 2: 2D Mask -> 3D Point Cloud Spatial Centroid / 3D-IoU Matching
            wp_3d, cf_3d, prep_3d, pm_src = load_scene_3d_pointmaps(sdir, sid, recon_dir, args.recon_model, len(img_paths))
            m3d_tracks: list[list[dict[str, Any]]] = [[] for _ in rgb_list]
            try:
                if wp_3d is None:
                    raise FileNotFoundError(f"No 3D pointmaps available for {sid} (neither --recon-dir nor gt_pointmaps.npz)")
                m3d_tracks, m3d_elapsed = run_mask2d_to_3d_matching(base_preds, wp_3d, cf_3d, prep_3d)
                m3d_ev = evaluate_crossview_id_tracking(m3d_tracks, per_frame_gt, iou_thr=0.35)
                m3d_row = {
                    "scene_id": sid, "source": s["source"], "num_views": len(img_paths),
                    "route": "mask2d_to_3d", "pointmap_source": pm_src,
                    "vocab": chosen_vocab, "box_threshold": chosen_thr,
                    **m3d_ev, "elapsed_sec": m3d_elapsed, "peak_vram_gb": 0.0, "status": "ok", "error": "",
                }
                track_rows_csv.append(m3d_row)
                track_details_json.append(m3d_row)
                print(
                    f"  [Track:mask2d_to_3d] ID_Retain={m3d_ev['id_retention_rate_pct']:.1f}% | "
                    f"Switches={m3d_ev['temporal_id_switches']} | CrossSwaps={m3d_ev['cross_obj_swaps']} | src={pm_src} | {m3d_elapsed}s"
                )
            except Exception as exc:
                print(f"  [WARN] Route mask2d_to_3d failed on {sid}: {exc}")
                track_rows_csv.append({
                    "scene_id": sid, "source": s["source"], "num_views": len(img_paths),
                    "route": "mask2d_to_3d", "pointmap_source": pm_src,
                    "vocab": chosen_vocab, "box_threshold": chosen_thr,
                    "status": "failed", "error": f"{type(exc).__name__}: {exc}",
                })

            # Save 3-row color-coded ID comparison filmstrip (up to 6 views)
            n_show = min(6, len(rgb_list))
            show_idx = np.linspace(0, len(rgb_list) - 1, n_show, dtype=int)
            row_gt = [overlay_detections_on_rgb(rgb_list[i], per_frame_gt[i], f"GT | {view_names[i]}") for i in show_idx]
            row_s2 = [overlay_detections_on_rgb(rgb_list[i], s2_tracks[i], f"SAM2-Video | {view_names[i]}") for i in show_idx]
            row_3d = [overlay_detections_on_rgb(rgb_list[i], m3d_tracks[i], f"Mask2D->3D ({pm_src}) | {view_names[i]}") for i in show_idx]
            save_grid_png(
                [row_gt, row_s2, row_3d],
                vis_dir / f"{sid}_id_track_compare.png",
                header_text=f"Cross-View ID Tracking — {sid} | Vocab={chosen_vocab} thr={chosen_thr} | Row1:GT | Row2:SAM2-Video | Row3:Mask2D->3D",
                cell_w=280, cell_h=210,
            )

        except Exception as exc:
            print(f"[FAIL] Scene {sid} aborted cleanly: {type(exc).__name__}: {exc}")
            traceback.print_exc(limit=2)
            grid_rows_csv.append({"scene_id": sid, "source": s["source"], "status": "failed", "error": f"{type(exc).__name__}: {exc}"})

    gdino.unload()
    sam2_img.unload()

    # Save Track (a) grid CSV & aggregate summary
    grid_fields = [
        "scene_id", "source", "num_views", "vocab", "box_threshold", "text_threshold",
        "tp", "fp", "fn", "precision", "recall", "f1", "mean_box_iou", "mean_mask_iou",
        "avg_dets_per_frame", "elapsed_sec", "peak_vram_gb", "status", "error",
    ]
    grid_csv = out_dir / "seg_vocab_threshold_grid.csv"
    with grid_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=grid_fields)
        w.writeheader()
        for r in grid_rows_csv:
            w.writerow({k: r.get(k, "") for k in grid_fields})

    # Aggregate Track (a) by (vocab, box_threshold)
    agg_grid = []
    for vname in DEFAULT_VOCABS:
        for bthr in thresholds:
            sub = [r for r in grid_rows_csv if r.get("status") == "ok" and r.get("vocab") == vname and r.get("box_threshold") == bthr]
            if not sub:
                continue
            agg_grid.append({
                "vocab": vname,
                "box_threshold": bthr,
                "scenes": len(sub),
                "mean_precision": round(float(np.mean([r["precision"] for r in sub])), 4),
                "mean_recall": round(float(np.mean([r["recall"] for r in sub])), 4),
                "mean_f1": round(float(np.mean([r["f1"] for r in sub])), 4),
                "mean_box_iou": round(float(np.mean([r["mean_box_iou"] for r in sub])), 4),
                "mean_mask_iou": round(float(np.mean([r["mean_mask_iou"] for r in sub])), 4),
            })
    agg_grid_csv = out_dir / "seg_vocab_threshold_summary.csv"
    if agg_grid:
        with agg_grid_csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(agg_grid[0].keys()))
            w.writeheader()
            w.writerows(agg_grid)

    # Save Track (b) Cross-View ID comparison CSV
    track_fields = [
        "scene_id", "source", "num_views", "route", "pointmap_source", "vocab", "box_threshold",
        "gt_objects", "gt_objects_tracked", "gt_appearances", "matched_appearances",
        "id_retention_rate_pct", "id_retention_over_all_gt_pct",
        "temporal_id_switches", "cross_obj_swaps", "total_id_errors",
        "mean_track_iou", "elapsed_sec", "peak_vram_gb", "status", "error",
    ]
    track_csv = out_dir / "multiview_id_comparison.csv"
    with track_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=track_fields)
        w.writeheader()
        for r in track_rows_csv:
            w.writerow({k: r.get(k, "") for k in track_fields})

    # Route-level aggregate
    route_agg = []
    for rt in ("sam2_video", "mask2d_to_3d"):
        sub = [r for r in track_rows_csv if r.get("status") == "ok" and r.get("route") == rt]
        if sub:
            route_agg.append({
                "route": rt,
                "scenes": len(sub),
                "mean_id_retention_rate_pct": round(float(np.mean([r["id_retention_rate_pct"] for r in sub])), 2),
                "total_temporal_switches": int(sum(r["temporal_id_switches"] for r in sub)),
                "total_cross_obj_swaps": int(sum(r["cross_obj_swaps"] for r in sub)),
                "mean_track_iou": round(float(np.mean([r["mean_track_iou"] for r in sub])), 4),
                "mean_elapsed_sec": round(float(np.mean([r["elapsed_sec"] for r in sub])), 2),
            })

    (out_dir / "seg_multiview_summary.json").write_text(
        json.dumps({
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "gdino_id": args.gdino_id,
            "sam2_id": args.sam2_id,
            "vocab_threshold_aggregate": agg_grid,
            "route_aggregate": route_agg,
            "track_details": track_details_json,
        }, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"\n[DONE] Segmentation & cross-view ID benchmark finished -> {out_dir}")
    print(f"       Vocab x Thresh CSV : {grid_csv}")
    print(f"       Vocab Summary CSV  : {agg_grid_csv}")
    print(f"       Cross-View ID CSV  : {track_csv}")
    print(f"       Visual PNGs        : {vis_dir}")


if __name__ == "__main__":
    main()
