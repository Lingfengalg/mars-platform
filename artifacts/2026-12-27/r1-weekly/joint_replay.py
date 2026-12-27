"""Offline R1 B × P audit, on an authorized, unmodified R1-P package.

Only the cross-level gate in _edges changes for B. P is a fixed post-filter
from PR 16, not a new threshold search. Scene IDs are the statistical units.
"""
import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[key] = "1"
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
import numpy as np


def require(ok, name):
    if not ok:
        raise ValueError(name)


def predict(scene, cross, cap, stages, task, identity, volume):
    """No scoring labels here. Recompute IDs, occlusions, pixel owners and guards."""
    if cap is None:
        return None, [], 0, Counter()
    if cross:
        original = identity._edges

        def cross_level(parts, votes, relaxed):
            # At d015e24 _edges uses level only for a.level != b.level.
            # Suppress just that test. Preserve original nodes for all other calls.
            proxy = {k: replace(v, level=0) for k, v in parts.items()}
            return original(proxy, votes, relaxed)

        with patch.object(identity, "_edges", cross_level):
            assoc = identity.associate(cap)
    else:
        assoc = identity.associate(cap)
        require(np.array_equal(assoc.maps, stages["associate"]), scene + ": maps")
        require(np.array_equal(assoc.core_maps, stages["core"]), scene + ": cores")
    grid = volume.volume(cap, assoc)
    require(grid.blocked and not np.any(grid.cells == volume.CLEAR), scene + ": unsafe free")
    records = []
    if scene.startswith("ycbv"):
        occ = task.occlusions(cap, assoc)
        for v, obs in enumerate(occ):
            edges = {(e["front"], e["back"]): e for e in obs.edges if e["support_px"] >= 40}
            evidence = task.sources(cap, assoc, v, edges, {"scene": scene})
            owners = defaultdict(set)
            for item in evidence:
                owners[item["front"], item["back"]].add(item["source_view0"])
            require(set(owners) == set(edges), "missing source")
            records.append([(a, b, len(owners[a, b]) == 1 and e["support_px"] <= 59)
                            for (a, b), e in edges.items()])
    # A downstream reader uses nodes[0].level. Check ordering sensitivity
    # without changing any image, point, track membership or ground truth.
    from mars_vision.occlusion import possible_stacks
    mixed = [t for t in assoc.tracks if len({n.level for n in t.nodes}) > 1]
    alternate = replace(assoc, tracks=[replace(t, nodes=t.nodes[::-1]) for t in assoc.tracks])
    normal = possible_stacks(cap, assoc)
    reversed_nodes = possible_stacks(cap, alternate)
    diagnostic = Counter(tracks=len(assoc.tracks), mixed=len(mixed),
                         mixed_unflagged=sum(not t.flags and len(t.views) >= 2 for t in mixed),
                         stack_suggestions=len(normal), reversed_suggestions=len(reversed_nodes),
                         order_changed=int(normal != reversed_nodes))
    return assoc.maps, records, int(grid.blocked), diagnostic


def score(scene, result, run, task):
    """Match in each view; direction mapping always excludes the target view."""
    maps, records, blocked, diagnostic = result
    ann = run.npz("scoring_only", scene)
    h, w = map(int, ann["hw"])
    counts = Counter(blocked=blocked, refused=int(maps is None))
    counts.update(diagnostic)
    hits = []
    detected = set()
    for v in range(8):
        lo, hi = ann["offsets"][v:v + 2]
        seen = np.unpackbits(ann["visible"][lo:hi], axis=1, count=h*w).reshape(-1, h, w).astype(bool)
        size = seen.sum(axis=(1, 2))
        eligible = size >= 80
        heavy = eligible & (2 * size < ann["full_area"][lo:hi])
        matches = {} if maps is None else task.match(maps[v], seen)
        hits.append(matches)
        detected.update((v, idx) for idx in matches.values())
        counts.update(eligible=int(eligible.sum()), matched=len(matches), heavy=int(heavy.sum()),
                      heavy_hit=sum(int(heavy[j]) for j in matches.values()),
                      visible=0 if maps is None else int(np.count_nonzero(np.unique(maps[v]))))
    correct = set()
    kept = set()
    if scene.startswith("ycbv"):
        gt = json.loads((run.ROOT / "scoring_only" / (scene + ".json")).read_text("utf8"))
        require(gt["frame_ids"] == run.scores[scene]["frame_ids"], scene + ": frames")
        for v in range(8):
            mp = task.mapping(hits, v)
            labels = {tuple(pair) for pair in gt["edges"][v]}
            counts.update(reidentified=sum(mp.get(t) == g for t, g in hits[v].items()),
                          ycb_matched=len(hits[v]), labelled=len(labels))
            for a, b, drop in (records[v] if records else []):
                counts.update(predicted=1, filtered_predictions=int(not drop))
                x, y = mp.get(a), mp.get(b)
                if x is None or y is None:
                    counts.update(unmapped=1, back_missing=int(y is None))
                elif (x, y) in labels:
                    correct.add((v, x, y))
                    if not drop:
                        kept.add((v, x, y))
                elif (y, x) in labels:
                    counts.update(reverse=1)
                else:
                    counts.update(no_annotation=1)
    counts.update(edge_hit=len(correct), filtered_hit=len(kept))
    return counts, detected, correct, kept


FIELDS = ("eligible matched heavy heavy_hit visible matched_added matched_lost "
          "refused blocked ycb_matched reidentified labelled predicted edge_hit "
          "edge_added edge_lost unmapped back_missing reverse no_annotation "
          "filtered_predictions filtered_hit filtered_added filtered_lost "
          "tracks mixed mixed_unflagged stack_suggestions reversed_suggestions order_changed").split()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--package", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True, help="new folder outside package")
    args = ap.parse_args()
    pkg = args.package.resolve()
    require(not args.out.exists() and not args.out.resolve().is_relative_to(pkg), "choose a new external folder")
    sys.path.insert(0, str(pkg))
    import run
    require(run.ROLE == "P" and run.ROOT == pkg, "expected R1-P")
    run.verify()
    import task
    from mars_vision import identity, volume
    rows = []
    totals = [Counter(), Counter()]
    for scene, reference in run.scores.items():
        cap = stages = None
        if "failure" not in reference:
            cap, _ = task.from_da3(run.npz("pred", scene), run.npz("reference", scene)["first_mm"], scene)
            stages = run.npz("stages", scene)
            cap = replace(cap, frames=tuple(replace(f, labels=m) for f, m in zip(cap.frames, stages["segment"])))
        predictions = [predict(scene, cross, cap, stages, task, identity, volume) for cross in (False, True)]
        scores = [score(scene, res, run, task) for res in predictions]
        _, base_ids, base_edges, _ = scores[0]
        for i, (c, ids, edges, filtered) in enumerate(scores):
            c.update(matched_added=len(ids-base_ids), matched_lost=len(base_ids-ids),
                     edge_added=len(edges-base_edges), edge_lost=len(base_edges-edges),
                     filtered_added=len(filtered-base_edges), filtered_lost=len(base_edges-filtered))
            if i == 0:
                for k, src in [("matched","matched"), ("visible","pred_visible"), ("heavy_hit","heavy_hit"),
                               ("eligible","eligible"), ("heavy","heavy"), ("edge_hit","edge_hit"),
                               ("predicted","edge_pred"), ("labelled","edges"), ("reidentified","reuse_id")]:
                    require(c[k] == reference.get(src,0), f"{scene}: {k} {c[k]} != {reference.get(src,0)}")
            require(c["predicted"] == sum(c[j] for j in ("edge_hit", "unmapped", "reverse", "no_annotation")),
                    scene + ": partition")
            totals[i].update(c)
            rows.append(dict(scene=scene, association=("base","cross_level")[i], **{k:c[k] for k in FIELDS}))
        print(scene, "ok", flush=True)
    for i, c in enumerate(totals):
        expected = [1594, 475, 155, 9, 2633, 4, 15, 272] if i == 0 else [1594, 521, 155, 10, 2340, 4, 15, 272]
        require([c[k] for k in "eligible matched heavy heavy_hit visible refused blocked labelled".split()]
                == expected, "totals: " + str(c))
        rows.append(dict(scene="ALL", association=("base","cross_level")[i], **{k:c[k] for k in FIELDS}))
    require([totals[0][k] for k in "edge_hit predicted reidentified filtered_hit filtered_predictions".split()]
            == [57,705,203,57,654], "P baseline mismatch")
    require((totals[1]["matched_added"], totals[1]["matched_lost"]) == (48,2), "B churn mismatch")
    args.out.mkdir(parents=True)
    with (args.out / "joint_by_scene.csv").open("x", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    for row in rows[-2:]:
        print(row)


if __name__ == "__main__":
    main()
