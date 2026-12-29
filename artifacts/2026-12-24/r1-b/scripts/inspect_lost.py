# -*- coding: utf-8 -*-
"""inspect_lost.py —— 查看候选把哪 2 条基线命中弄丢了（详细轨迹/掩码/segment）。

用法（服务器，R1B-19 已解压，venv 激活）：
    cd ~/r1b/R1B-19 && python -B -X utf8 ~/r1b/work/inspect_lost.py | tee ~/r1b/work/inspect_lost.txt
"""
import csv
import importlib.util
import json
import sys
from itertools import combinations
from pathlib import Path

import numpy as np


def load_context(base):
    spec = importlib.util.spec_from_file_location("r1breplay", str(base / "replay.py"))
    rp = importlib.util.module_from_spec(spec)
    sys.modules["r1breplay"] = rp
    spec.loader.exec_module(rp)
    rp.load_cpu()
    return rp


def edges_no_level(parts, votes, relaxed):
    out = []
    for a, b in combinations(parts.values(), 2):
        if a.frame == b.frame:
            continue
        i, j = a.idx, b.idx
        fwd, back = int(votes[i, j]), int(votes[j, i])
        loose = int(relaxed[i, j] + relaxed[j, i])
        both = fwd + back
        support = both / min(len(a.xyz), len(b.xyz))
        if both >= 6 and (both >= 22 or support >= .055) and (
                min(fwd, back) >= 2 or both >= 24 or loose >= 15 and support >= .4):
            out.append((float(np.sqrt(both) * min(1, support)), i, j, both))
    return sorted(out, reverse=True)


def case_match(amap, gts):
    bc = np.bincount(amap.ravel())
    pairs = []
    best = {}
    for ri, (g, px, full) in enumerate(gts):
        if px < 80:
            continue
        vals = amap[g]
        u, cnt = np.unique(vals, return_counts=True)
        for l, c in zip(u, cnt):
            l = int(l)
            if l == 0:
                continue
            iou = float(c) / float(px + bc[l] - c)
            if ri not in best or iou > best[ri][0]:
                best[ri] = (iou, l)
            if iou >= 0.5:
                pairs.append((iou, l, ri))
    taken = set(); found = {}
    for iou, l, ri in sorted(pairs, reverse=True):
        if l in taken or ri in found:
            continue
        taken.add(l); found[ri] = (l, iou)
    return found, best


def main():
    base = Path.home() / "r1b" / "R1B-19"
    rp = load_context(base)
    from mars_vision import identity as idm
    scores = {r["scene"]: r for r in json.loads((base / "scores.json").read_text("utf8"))}
    frames = {r["scene"]: r for r in csv.DictReader((base / "frames19.csv").open(encoding="utf-8-sig"))}
    for key in ("hope_000041", "hope_000042"):
        with np.load(base / "pred" / (key + ".npz"), allow_pickle=False) as raw:
            batch = {k: raw[k] for k in raw.files}
        views = rp.geom.predictions(batch)
        with np.load(base / "reference" / (key + ".npz"), allow_pickle=False) as ref:
            first = ref["first_mm"]
        cap, fraction = rp.geom.from_da3(batch, first, key)
        cap, _ = rp.segment(cap, views)
        orig = idm._edges; idm._edges = edges_no_level
        try:
            res = idm.associate(cap, erode_px=1)
        finally:
            idm._edges = orig
        cmaps = np.stack(res.maps).astype(np.int64)
        st = np.load(base / "stages" / (key + ".npz"))
        bmaps = st["associate"].astype(np.int64); segs = st["segment"].astype(np.int64)
        so = np.load(base / "scoring_only" / (key + ".npz"))
        H, W = int(so["hw"][0]), int(so["hw"][1]); n = H * W
        off = so["offsets"]; vis = so["visible"]; fa = so["full_area"]
        for v in range(cmaps.shape[0]):
            rows_v = vis[int(off[v]):int(off[v + 1])]
            gts = []
            for ri in range(len(rows_v)):
                g = np.unpackbits(rows_v[ri], count=n).reshape(H, W).astype(bool)
                gts.append((g, int(g.sum()), int(fa[int(off[v]) + ri])))
            bf, bb = case_match(bmaps[v], gts)
            cf, cb = case_match(cmaps[v], gts)
            lost = sorted(set(bf) - set(cf))
            for ri in lost:
                g, gpx, full = gts[ri]
                bl, biou = bf[ri]
                ciou, cl = cb.get(ri, (0.0, 0))
                A = bmaps[v] == bl; C = cmaps[v] == cl
                inter = int((A & C).sum()); uni = int((A | C).sum())
                print("=" * 70)
                print(f"{key} view={v} frame={frames[key].get('frame_' + str(v + 1))} gt_index0={ri} visible_px={gpx} full={full} heavy={int(2 * gpx < full)}")
                print(f"  baseline: label {bl}, iou {biou:.4f}, mask px {int(A.sum())}")
                print(f"  candidate best: label {cl}, iou {ciou:.4f}, mask px {int(C.sum())}")
                print(f"  baseline label mask vs candidate best mask: intersection {inter}, union {uni}, IoU {inter / uni:.4f}" if uni else "  empty")
                # baseline labels inside candidate best label
                bvals, bcnts = np.unique(bmaps[v][C], return_counts=True)
                print("  baseline labels inside candidate-best mask:", [(int(b), int(c)) for b, c in zip(bvals, bcnts) if b])
                # candidate labels inside baseline mask
                cvals, ccnts = np.unique(cmaps[v][A], return_counts=True)
                print("  candidate labels inside baseline mask:", [(int(c), int(m)) for c, m in zip(cvals, ccnts) if c])
                sids, sc = np.unique(segs[v][C], return_counts=True)
                print("  segment ids inside candidate-best mask:", [(int(s), int(c)) for s, c in zip(sids, sc) if s])
                # candidate-best mask overlap with other GTs
                for rj, (g2, px2, _) in enumerate(gts):
                    if rj == ri: continue
                    it = int((C & g2).sum())
                    iou = it / float(int(C.sum()) + px2 - it)
                    if it > 0:
                        print(f"    vs gt{rj}: intersection {it}, gtpx {px2}, IoU {iou:.4f}, baselineMatchedGT={rj in bf} candMatchedGT={rj in cf}")
                # which GT did candidate label cl match (if any)
                matched = [r for r, (l, _) in cf.items() if l == cl]
                print("  candidate label", cl, "matched to candidate GT rows:", matched)
                print("  baseline label", bl, "matched to baseline GT rows:", [r for r, (l, _) in bf.items() if l == bl])


if __name__ == "__main__":
    main()
