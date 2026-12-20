"""Blind inference before scoring: no GT masks, names, counts or registered inventory in the estimator."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mars-platform"))
from mars_vision.study import capture_study
from mars_vision.report import inspect_capture
from mars_vision.volume import CLEAR
from mars_vision.occlusion import possible_stacks


def score(**options):
    cap, truth, items = capture_study(truth=True, **options)
    assoc, evidence, vol = inspect_capture(cap)
    # Only now compare IDs to ray-cast synthetic masks. One 3D track ID must work across the entire sequence.
    counts = np.zeros((len(items)+1, len(assoc.tracks)+1), dtype=np.int64)
    for f, found in zip(cap.frames, assoc.maps):
        labels = truth[f.view][0]
        np.add.at(counts, (labels, found), 1)
    n = counts[1:, 1:]
    union = counts[1:].sum(axis=1)[:, None] + counts[:, 1:].sum(axis=0) - n
    iou = n/np.maximum(union, 1)
    gt, pred = np.nonzero(iou > .5)
    match = dict(zip(map(int, pred+1), map(int, gt+1)))
    assert len(match) == len(gt) == len(set(match.values()))
    visible = np.where(counts[1:].sum(axis=1) > 0)[0]+1
    seen, strong, reported = set(), set(), set()
    unmatched = 0
    for f, ev in zip(cap.frames, evidence):
        labels, layers = truth[f.view]
        for j, z in enumerate(layers, 1):
            for front, pixels in enumerate(np.bincount(labels[np.isfinite(z)])):
                if front and front != j and pixels:
                    seen.add((f.view, front, j))
                    if pixels >= 40:
                        strong.add((f.view, front, j))
        for edge in ev.edges:
            a, b = edge["front"], edge["back"]
            if a in match and b in match:
                reported.add((f.view, match[a], match[b]))
            else:
                unmatched += 1
    # Cells inside the central part of the sealed archive shell must never be labelled free.
    z, y, x = (np.indices(vol.cells.shape)+.5)*cap.cell_mm
    sealed = (abs(x-245) < 70) & (abs(y-192) < 62) & (z > 20) & (z < 110)
    assert not ((vol.cells == CLEAR) & sealed).any()
    stacks = [(match.get(e["base"]), match.get(e["top"])) for e in possible_stacks(cap, assoc)]
    return {"options": options, "frames": len(cap.frames), "present": len(items), "visible": len(visible),
            "candidates": len(assoc.tracks), "matched_iou_over_half": len(match),
            "mean_iou_on_matches": round(float(iou[gt, pred].mean()), 4) if len(gt) else None,
            "tracks": [{"truth": item.label, "id": next((k for k, v in match.items() if v == j), None),
                        "pixels": int(counts[j].sum()), "best_iou": round(float(iou[j-1].max(initial=0.)), 4)}
                       for j, item in enumerate(items, 1)],
            "directed_edges": {"reported": len(reported)+unmatched, "has_overlap": len(reported & seen),
                               "strong_gt_40px": len(strong), "strong_detected": len(strong & reported)},
            "stack_pairs_by_gt": stacks, "sealed_cells": int(sealed.sum()), "sealed_clear": 0,
            "grid_counts": vol.summary(), "front_shadow_counts": vol.summary(vol.shadows[0] != 0),
            "alignment_warning": vol.blocked}


def main():
    with_hidden, without = capture_study(), capture_study(concealed=False)
    for a, b in zip(with_hidden.frames, without.frames):
        assert all(np.array_equal(getattr(a, k), getattr(b, k)) for k in ("depth_mm", "confidence", "rgb"))
        assert a.labels is None and b.labels is None
    return {"source": "CPU synthetic study only", "invisible_control_identical_frames": 8,
            "conditions": [score(**opts) for opts in (
                {"views": ["front"]}, {}, {"grayscale": True},
                {"shape": (216, 352), "jitter": .92, "dropout": .05},
                {"jitter": 1.8, "dropout": .11},
            )]}


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=2))
