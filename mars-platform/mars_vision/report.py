"""只导出观测和推断状态，不将诊断候选写入库存或视作规划空位。"""

from __future__ import annotations

from base64 import b64encode

import cv2
import numpy as np

from .identity import associate
from .occlusion import occlusions, possible_stacks
from .volume import CLEAR, SINGLE, SURFACE, TITLES, volume


def _bytes(array):
    return b64encode(array.tobytes()).decode("ascii")


def _hint(track):
    """仅按观测跨度给出粗几何描述，不把几何类别当成语义名称。"""
    x, y, z = track.extent
    w, d = max(x, y), min(x, y)
    if track.flags:
        return "待核对片段"
    if z < .25*w:
        return "薄长件" if w > 2.6*d else "扁平件"
    if z > 1.25*w:
        pts = track.points
        lo, hi = np.percentile(pts[:, 2], [1, 99])
        top = pts[pts[:, 2] > lo + .8*(hi-lo)]
        if len(top) > 10 and np.ptp(top[:, :2], axis=0).min() < d*.72:
            return "细颈立件"
        return "柱形立件"
    return "宽体件" if w > 1.45*z else "小型容器状"


def inspect_capture(cap, *, erode_px=1):
    assoc = associate(cap, erode_px)
    if len(assoc.tracks) > 120:
        raise ValueError("候选超过 120 个，请缩小分析范围或提供分件掩码")
    occ = occlusions(cap, assoc)
    vol = volume(cap, assoc)
    return assoc, occ, vol


def _classification(tr, categories):
    # Count each view at most once. A single detection is a clue, not a confirmed name.
    votes = {}
    for node in tr.nodes:
        hit = categories.get((node.frame, node.mask_no))
        if hit and (node.frame not in votes or votes[node.frame][1] < hit[1]):
            votes[node.frame] = hit
    if not votes:
        return {}
    counts = {}
    for name, score in votes.values():
        counts.setdefault(name, []).append(score)
    winner = max(counts, key=lambda name: (len(counts[name]), sum(counts[name])))
    support = len(counts[winner])
    if support * 2 <= len(votes):
        return {"category_conflict": True}
    return {"category": winner, "category_views": support, "category_conflict": len(counts) > 1}


def report(cap, *, erode_px=1, categories=None):
    association, occ, vol = inspect_capture(cap, erode_px=erode_px)
    tracks, frames = [], []
    for tr in association.tracks:
        counts = [v.visible.get(tr.key, 0) for v in occ]
        tracks.append({
            "id": tr.key, "hint": _hint(tr), "flags": tr.flags, "views": len(tr.views),
            "observed_span_mm": np.round(tr.extent, 1).tolist(),
            "rgb": tr.color.astype(int).tolist(), "observations": counts, "best": int(np.argmax(counts)),
            "points": len(tr.points),
            **(_classification(tr, categories) if categories else {}),
        })
    for i, f in enumerate(cap.frames):
        ok, jpg = cv2.imencode(".jpg", f.rgb[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 94])
        if not ok:
            raise ValueError("预览生成失败")
        shadow = vol.shadows[i] != 0
        # 以实际补到的通视或表面单元数选复核角度，而非用物体名称选视图。
        covered = [int(np.count_nonzero(shadow & ((state == SURFACE) | (state == SINGLE))))
                   for state in vol.per_view]
        others = [j for j in range(len(covered)) if j != i and covered[j] > 0]
        frames.append({
            "view": f.view, "photo": _bytes(jpg), "labels": _bytes(association.maps[i].astype("u1")),
            "visible": sorted(occ[i].visible), "edges": occ[i].edges,
            "ghosts": {k: _bytes(x.astype("<u4")) for k, x in occ[i].ghosts.items()},
            "single": _bytes(vol.per_view[i]), "shadow": _bytes(np.where(shadow, vol.shadows[i], 0).astype("i1")),
            "behind": vol.summary(shadow), "other": max(others, key=covered.__getitem__, default=None),
            "rejected_px": association.layers[i].rejected,
        })
    return {
        "scope": "occlusion_preview", "execution_authorized": False,
        "input": "local_masks" if cap.frames[0].labels is not None else "rgbd",
        "width": cap.frames[0].rgb.shape[1], "height": cap.frames[0].rgb.shape[0],
        "shape": cap.shape, "cell_mm": cap.cell_mm, "noise_mm": cap.noise_mm,
        "tracks": tracks, "frames": frames, "levels": possible_stacks(cap, association),
        "cells": _bytes(vol.cells), "states": TITLES, "totals": vol.summary(),
        "alignment_warning": vol.blocked, "clear_cells": int((vol.cells == CLEAR).sum()),
        "view_order": [f.view for f in cap.frames],
    }
