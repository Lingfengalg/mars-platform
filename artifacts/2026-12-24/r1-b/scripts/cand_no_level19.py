# -*- coding: utf-8 -*-
"""cand_no_level19.py —— 在完整 R1B-19 包上检验单变量候选（_edges 去掉 level 相同限制）。

用法（服务器，venv 激活后，先解压 R1B-19.zip 到 ~/r1b/R1B-19）：
    cd ~/r1b/R1B-19 && python -B -X utf8 ~/r1b/work/cand_no_level19.py | tee ~/r1b/work/cand_no_level19.txt
只读 R1B-19；结果另写 ~/r1b/work/cand_no_level19_summary.csv。
"""
import argparse
import csv
import importlib.util
import json
import sys
import time
from itertools import combinations
from pathlib import Path

import numpy as np


def load_context(base: Path):
    spec = importlib.util.spec_from_file_location("r1breplay", str(base / "replay.py"))
    rp = importlib.util.module_from_spec(spec)
    sys.modules["r1breplay"] = rp
    spec.loader.exec_module(rp)
    rp.load_cpu()
    return rp


def edges_no_level(parts, votes, relaxed):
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
    ap.add_argument("--base", default=str(Path.home() / "r1b" / "R1B-19"))
    ap.add_argument("--out", default=str(Path.home() / "r1b" / "work" / "cand_no_level19_summary.csv"))
    args = ap.parse_args()
    base = Path(args.base)
    rp = load_context(base)
    from mars_vision import identity as idm

    scores = {r["scene"]: r for r in json.loads((base / "scores.json").read_text("utf8"))}
    keys = list(scores.keys())
    rows_out = []
    totals = dict(bh=0, bhh=0, bht=0, bc=0, ch=0, chh=0, cht=0, cc=0)
    for key in keys:
        t0 = time.time()
        stage_file = base / "stages" / (key + ".npz")
        rejected = ""
        if not stage_file.exists():
            # 工作面拒绝组：无 segment/associate 输出，基线按 0 命中计入全量分母
            rejected = str(scores[key].get("failure", "rejected"))
            with np.load(base / "scoring_only" / (key + ".npz"), allow_pickle=False) as so:
                H, W = int(so["hw"][0]), int(so["hw"][1])
                zero = np.zeros((len(so["offsets"]) - 1, H, W), dtype=np.uint16)
                bh, bhh, bht, bc = eval_maps(zero, so)
                ch, chh, cht, cc = bh, bhh, bht, bc
            rows_out.append([key, bh, bhh, bht, bc, ch, chh, cht, cc, rejected])
            for k, v in (("bh", bh), ("bhh", bhh), ("bht", bht), ("bc", bc), ("ch", ch), ("chh", chh), ("cht", cht), ("cc", cc)):
                totals[k] += v
            print(f"{key}: REJECTED ({rejected}) -> baseline/candidate hits=0 heavy=0/{bht} cand=0", flush=True)
            continue
        st = np.load(stage_file)
        with np.load(base / "scoring_only" / (key + ".npz"), allow_pickle=False) as so:
            bh, bhh, bht, bc = eval_maps(st["associate"], so)
        try:
            with np.load(base / "pred" / (key + ".npz"), allow_pickle=False) as raw:
                batch = {k: raw[k] for k in raw.files}
            views = rp.geom.predictions(batch)
            with np.load(base / "reference" / (key + ".npz"), allow_pickle=False) as ref:
                first = ref["first_mm"]
            cap, fraction = rp.geom.from_da3(batch, first, key)
            cap, _ = rp.segment(cap, views)
            orig = idm._edges
            idm._edges = edges_no_level
            try:
                res = idm.associate(cap, erode_px=1)
            finally:
                idm._edges = orig
            cmaps = np.stack(res.maps).astype(np.uint16)
        except ValueError as exc:
            rejected = str(exc)
            cmaps = np.zeros_like(st["associate"])
        with np.load(base / "scoring_only" / (key + ".npz"), allow_pickle=False) as so:
            ch, chh, cht, cc = eval_maps(cmaps, so)
        rows_out.append([key, bh, bhh, bht, bc, ch, chh, cht, cc, rejected])
        for k, v in (("bh", bh), ("bhh", bhh), ("bht", bht), ("bc", bc), ("ch", ch), ("chh", chh), ("cht", cht), ("cc", cc)):
            totals[k] += v
        print(f"{key}: base hits={bh} heavy={bhh}/{bht} cand={bc} -> candidate hits={ch} heavy={chh}/{cht} cand={cc} rejected={rejected!r} ({time.time()-t0:.1f}s)", flush=True)

    print("\n== FULL 19 TOTAL ==")
    print(f"baseline : hits={totals['bh']}/1594  heavy={totals['bhh']}/{totals['bht']}  cand={totals['bc']}")
    print(f"candidate: hits={totals['ch']}/1594  heavy={totals['chh']}/{totals['cht']}  cand={totals['cc']}")
    print(f"per-scene delta hits: " + ", ".join(f"{r[0]}:{r[5]-r[1]:+d}" for r in rows_out))
    outp = Path(args.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    with outp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scene", "base_hits", "base_heavy_hit", "base_heavy_total", "base_candidates", "cand_hits", "cand_heavy_hit", "cand_heavy_total", "cand_candidates", "rejected_reason"])
        w.writerows(rows_out)
    print("saved:", outp)


if __name__ == "__main__":
    main()
