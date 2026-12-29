# -*- coding: utf-8 -*-
"""cand_no_level.py —— 单变量候选：只在 identity._edges 去掉 level 必须相同的限制。

基线：原封存 stages/associate（直接读）；候选：重算 fragments/_overlaps/_edges(改)/_resolve/_edges统计。
只读 R1B-4，不写回原包。

用法（服务器，venv 激活后）：
    cd ~/r1b/R1B-4 && python -B -X utf8 ~/r1b/work/cand_no_level.py | tee ~/r1b/work/cand_no_level.txt
"""
import argparse
import importlib.util
import json
import sys
import time
from itertools import combinations
from pathlib import Path

import numpy as np

FOCUS = ("hope_000041", "hope_000042", "ycbv_000049", "ycbv_000058")


def load_context(base: Path):
    spec = importlib.util.spec_from_file_location("r1breplay", str(base / "replay.py"))
    rp = importlib.util.module_from_spec(spec)
    sys.modules["r1breplay"] = rp
    spec.loader.exec_module(rp)
    rp.load_cpu()
    return rp


def edges_no_level(parts, votes, relaxed):
    """与原 identity._edges 相同，只去掉 a.level != b.level 这一条。"""
    edges = []
    for a, b in combinations(parts.values(), 2):
        if a.frame == b.frame:
            continue
        i, j = a.idx, b.idx
        forward, back = int(votes[i, j]), int(votes[j, i])
        loose = int(relaxed[i, j] + relaxed[j, i])
        both = forward + back
        support = both / min(len(a.xyz), len(b.xyz))
        if both >= 6 and (both >= 22 or support >= .055) and (
                min(forward, back) >= 2 or both >= 24 or loose >= 15 and support >= .4):
            edges.append((float(np.sqrt(both) * min(1, support)), i, j, both))
    return sorted(edges, reverse=True)


def eval_maps(maps, so):
    """按 replay.matches 口径逐视角一对一匹配；返回 hits, heavy_hit, heavy_total, cand, per_scene_hits."""
    H, W = int(so["hw"][0]), int(so["hw"][1]); n = H * W
    off = so["offsets"]; vis = so["visible"]; full_area = so["full_area"]
    hits = hh = ht = cand = 0
    for v in range(maps.shape[0]):
        amap = maps[v].astype(np.int64)
        bc = np.bincount(amap.ravel())
        labels = [l for l in range(1, len(bc)) if bc[l] > 0]
        cand += len(labels)
        rows = vis[int(off[v]):int(off[v + 1])]
        if len(rows) == 0:
            continue
        gt = {}
        for ri in range(len(rows)):
            m = np.unpackbits(rows[ri], count=n).reshape(H, W).astype(bool)
            if int(m.sum()) >= 80:
                gt[ri] = m
        heavy = {ri for ri, m in gt.items() if 2 * int(m.sum()) < int(full_area[int(off[v]) + ri])}
        ht += len(heavy)
        pairs = []
        for ri, m in gt.items():
            gs = int(m.sum())
            vals = amap[m]
            inter = np.bincount(vals, minlength=len(bc))
            for l in np.unique(vals):
                l = int(l)
                if l == 0:
                    continue
                inter = int(np.count_nonzero(vals == l))
                iou = inter / (gs + int(bc[l]) - inter)
                if iou >= 0.5:
                    pairs.append((iou, l, ri))
        taken = set(); found = {}
        for iou, l, ri in sorted(pairs, reverse=True):
            if l in taken or ri in found:
                continue
            found[ri] = (l, iou); taken.add(l)
        hits += len(found)
        hh += len(heavy & set(found))
    return hits, hh, ht, cand


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(Path.home() / "r1b" / "R1B-4"))
    args = ap.parse_args()
    base = Path(args.base)
    rp = load_context(base)
    from mars_vision import identity as idm
    from mars_vision import phone_geometry  # noqa

    scores = {r["scene"]: r for r in json.loads((base / "scores.json").read_text("utf8"))}
    tot = dict(base_hits=0, base_hh=0, base_ht=0, base_cand=0, c_hits=0, c_hh=0, c_ht=0, c_cand=0)
    per_scene = []
    for key in FOCUS:
        t0 = time.time()
        row = scores[key]
        with np.load(base / "pred" / (key + ".npz"), allow_pickle=False) as raw:
            batch = {k: raw[k] for k in raw.files}
        views = rp.geom.predictions(batch)
        with np.load(base / "reference" / (key + ".npz"), allow_pickle=False) as ref:
            first = ref["first_mm"]
        cap, fraction = rp.geom.from_da3(batch, first, key)
        cap, _ = rp.segment(cap, views)
        st = np.load(base / "stages" / (key + ".npz"))
        with np.load(base / "scoring_only" / (key + ".npz"), allow_pickle=False) as so:
            bh, bhh, bht, bc = eval_maps(st["associate"], so)
        # candidate: patch _edges
        orig = idm._edges
        idm._edges = edges_no_level
        try:
            res = idm.associate(cap, erode_px=1)
        finally:
            idm._edges = orig
        cmaps = np.stack(res.maps).astype(np.uint16)
        with np.load(base / "scoring_only" / (key + ".npz"), allow_pickle=False) as so:
            ch, chh, cht, cc = eval_maps(cmaps, so)
        per_scene.append((key, bh, bhh, bht, bc, ch, chh, cht, cc))
        print(f"{key}: base hits={bh} heavy={bhh}/{bht} cand={bc} -> candidate hits={ch} heavy={chh}/{cht} cand={cc}  ({time.time()-t0:.1f}s)", flush=True)
        for k, v in (("base_hits", bh), ("base_hh", bhh), ("base_ht", bht), ("base_cand", bc), ("c_hits", ch), ("c_hh", chh), ("c_ht", cht), ("c_cand", cc)):
            tot[k] += v
    print("\n== FOCUS TOTAL ==")
    print(f"baseline: hits={tot['base_hits']}/502 heavy={tot['base_hh']}/{tot['base_ht']} cand={tot['base_cand']}")
    print(f"candidate: hits={tot['c_hits']}/502 heavy={tot['c_hh']}/{tot['c_ht']} cand={tot['c_cand']}")
    print("per-scene:", per_scene)


if __name__ == "__main__":
    main()
