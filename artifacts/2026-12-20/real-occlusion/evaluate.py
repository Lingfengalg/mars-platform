"""Freeze MARS predictions before reading instance annotations. No 2D tracking."""
import argparse
import json
from base64 import b64decode
from collections import Counter, defaultdict
from zipfile import ZipFile

import cv2
import numpy as np

from prepare import DATA, DATASETS, image, scenes
from geometry import from_da3, predictions
from mars_vision.phone_geometry import segment
from mars_vision.io import pack
from mars_vision.report import report

OUT = DATA/"review"


def sensor(z, folder, i, cameras, size):
    factor = float(cameras[str(i)]["depth_scale"])
    if factor <= 0:
        raise ValueError("depth_scale missing")
    raw = image(z, f"{folder}/depth/{i:06}.png")
    return cv2.resize(raw, size, interpolation=cv2.INTER_NEAREST_EXACT).astype(float)*factor


def truth(z, folder, frame, size, count):
    seen, whole = [], []
    for j in range(count):
        for group, target in (("mask_visib", seen), ("mask", whole)):
            a = image(z, f"{folder}/{group}/{frame:06}_{j:06}.png")
            b = cv2.resize(a, size, interpolation=cv2.INTER_NEAREST_EXACT) > 0
            target.append(b)
    return seen, whole


def match(pred, seen):
    counts = np.bincount(pred.ravel())
    scores = []
    for j, mask in enumerate(seen):
        n = int(mask.sum())
        if n < 80:
            continue
        overlaps = np.bincount(pred[mask], minlength=len(counts))
        for t in np.flatnonzero(overlaps[1:])+1:
            iou = float(overlaps[t]/(counts[t]+n-overlaps[t]))
            if iou >= .50:
                scores.append((iou, int(t), j))
    pairs = {}
    for iou, t, j in sorted(scores, reverse=True):
        if t not in pairs and j not in pairs.values():
            pairs[t] = j
    return pairs


def visible_pairs(seen, whole):
    # Same-pixel evidence: front mask covers a hidden part of the back object's silhouette.
    edges = set()
    for i, front in enumerate(seen):
        if front.sum() < 80:
            continue
        for j, full in enumerate(whole):
            if i != j and np.count_nonzero(front & full & ~seen[j]) >= 40:
                edges.add((i, j))
    return edges


def evaluate(z, name, key, folder, cam, take, count_by_frame):
    with np.load(DATA/"pred"/(key+".npz"), allow_pickle=False) as batch:
        rgb = batch["rgb"]
        n, h, w, _ = rgb.shape
        assert n == len(take)
        size = (w, h)
        ref = sensor(z, folder, take[0], cam, size)
        rec = dict(dataset=name, scene=key, frame_ids=take)
        doc = None
        try:
            cap, support = from_da3(batch, ref, key)
            cap, cats = segment(cap, predictions(batch))
            doc = report(cap, categories=cats)
            # Predictions are never changed after the annotation archive is opened below.
            (OUT/(key+".npz")).write_bytes(pack(cap))
            (OUT/(key+".json")).write_text(json.dumps(doc, ensure_ascii=False, allow_nan=False), "utf8")
            rec.update(plane_fraction=support, scale_mm_per_unit=cap.scale_mm_per_unit,
                       tracks=len(doc["tracks"]), named=sum("category" in t for t in doc["tracks"]),
                       alignment_warning=doc["alignment_warning"], cells=doc["totals"])
        except ValueError as exc:
            rec.update(failure=str(exc))
    if name == "ycbv":
        # This split uses one instance per object class, stable indices over the sequence.
        gt = json.loads(z.read(folder+"/scene_gt.json"))
        orders = {tuple(row["obj_id"] for row in gt[str(i)]) for i in take}
        assert len(orders) == 1 and len(set(next(iter(orders)))) == len(next(iter(orders)))
    totals = Counter()
    depths, by_view, hits, directed, traces = [], [], [], [], []
    for view, i in enumerate(take):
        count = count_by_frame[f"{folder}/mask_visib/{i:06}"]
        if not count:
            raise ValueError("missing masks")
        seen, full = truth(z, folder, i, size, count)
        if doc:
            frame = doc["frames"][view]
            labels = np.frombuffer(b64decode(frame["labels"]), "u1").reshape(h, w)
            if view:
                obs = sensor(z, folder, i, cam, size)
                f = cap.frames[view]
                ok = f.valid & (obs > 0)
                if ok.sum() >= 500:
                    depths.append(float(np.median(np.abs(f.depth_mm[ok]-obs[ok])/obs[ok])))
        else:
            labels = np.zeros((h, w), "u1")
        eligible = {j for j, s in enumerate(seen) if s.sum() >= 80}
        heavy = {j for j in eligible if seen[j].sum() < .5*full[j].sum()}
        pairs = match(labels, seen)
        hit = set(pairs.values())
        areas = np.bincount(labels.ravel())[1:]
        tally = dict(eligible=len(eligible), matched=len(hit), heavy=len(heavy), heavy_hit=len(hit & heavy),
                     pred_visible=int((areas > 0).sum()))
        totals.update(tally)
        by_view.append(dict(frame=i, **tally))
        hits.append(pairs)
        if name == "ycbv":
            directed.append(visible_pairs(seen, full))
            traces.append({(int(e["front"]), int(e["back"])) for e in doc["frames"][view]["edges"]
                           if int(e["support_px"]) >= 40} if doc else set())
    if name == "ycbv":
        # Derive an ID mapping from the OTHER views only. Unassigned predictions get no credit.
        for v in range(n):
            votes = defaultdict(Counter)
            for j, pairs in enumerate(hits):
                if j != v:
                    for track, obj in pairs.items():
                        votes[track][obj] += 1
            mapping = {}
            candidates = sorted(((cnt, track, obj) for track, scores in votes.items()
                                 for obj, cnt in scores.items() if cnt*2 > sum(scores.values())), reverse=True)
            for _, track, obj in candidates:
                if obj not in mapping.values():
                    mapping[track] = obj
            totals["reuse_id"] += sum(mapping.get(t) == obj for t, obj in hits[v].items())
            projected = {(mapping.get(i), mapping.get(j)) for i, j in traces[v]}
            totals["edges"] += len(directed[v])
            totals["edge_hit"] += len(directed[v] & projected)
            totals["edge_pred"] += len(traces[v])
    rec.update(**dict(totals), views=by_view, depth_views=len(depths),
               median_relative_depth_error=round(float(np.median(depths)), 5) if depths else None)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--partial", action="store_true")
    ap.add_argument("--output", type=str, default="scores.json")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    results = []
    for name, (archive, _) in DATASETS.items():
        with ZipFile(DATA/archive) as z:
            counts = Counter(f.rsplit("_", 1)[0] for f in z.namelist() if "/mask_visib/" in f and f.endswith(".png"))
            for key, folder, cam, take in scenes(name, z):
                if args.partial and not (DATA/"pred"/(key+".npz")).exists():
                    continue
                item = evaluate(z, name, key, folder, cam, take, counts)
                results.append(item)
                print(key, item["matched"], "/", item["eligible"], item.get("failure", ""),
                      "alignment warning:", item.get("alignment_warning"), flush=True)
    if not args.partial:
        assert len(results) == 19
    (DATA/args.output).write_text(json.dumps(results, ensure_ascii=False, indent=2,
                                             allow_nan=False)+"\n", "utf8")


if __name__ == "__main__":
    main()
