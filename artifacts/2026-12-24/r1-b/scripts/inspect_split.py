# -*- coding: utf-8 -*-
"""inspect_split.py —— 复现 R1B-4 中指定场景/视角/segment 编号的 fragments 分片与投票。

用法（在服务器上，激活 venv 后）：
    cd ~/r1b/R1B-4 && python -B -X utf8 ~/r1b/work/inspect_split.py --all | tee ~/r1b/work/inspect_split.txt
或只跑一个：
    cd ~/r1b/R1B-4 && python -B -X utf8 ~/r1b/work/inspect_split.py --scene hope_000041 --view 5 --seg 7

脚本只读 R1B-4，不写回原包。
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np


def load_context(base: Path):
    spec = importlib.util.spec_from_file_location("r1breplay", str(base / "replay.py"))
    rp = importlib.util.module_from_spec(spec)
    sys.modules["r1breplay"] = rp
    spec.loader.exec_module(rp)
    rp.load_cpu()
    return rp


def build_capture(rp, key):
    scores = {r["scene"]: r for r in json.loads((rp.BASE / "scores.json").read_text("utf8"))}
    row = scores[key]
    with np.load(rp.BASE / "pred" / (key + ".npz"), allow_pickle=False) as raw:
        batch = {k: raw[k] for k in raw.files}
    views = rp.geom.predictions(batch)
    with np.load(rp.BASE / "reference" / (key + ".npz"), allow_pickle=False) as ref:
        first = ref["first_mm"]
    cap, fraction = rp.geom.from_da3(batch, first, key)
    cap, _ = rp.segment(cap, views)
    return cap


def inspect(base: Path, rp, key: str, view: int, seg_id: int):
    from mars_vision import identity as idm

    print("=" * 78)
    print(f"===== {key}  view={view}  segment id={seg_id} =====")
    cap = build_capture(rp, key)
    planes = idm.interfaces(cap)
    layers = idm.fragments(cap, 1, planes)
    parts = {p.idx: p for layer in layers for p in layer.fragments}
    print(f"frames={len(cap.frames)} planes={len(planes)} parts={len(parts)}")

    f = cap.frames[view]
    layer = layers[view]
    segmask = (f.labels == seg_id)
    print(f"segment mask pixels={int(segmask.sum())}  (labels in this view: {np.unique(f.labels).tolist()[:12]})")
    frags = sorted(int(x) for x in np.unique(layer.ids[segmask]) if x)
    print(f"fragments inside this segment mask: {frags}")
    for fi in frags:
        p = parts[fi]
        flags = "in_uncertain" if fi in () else ""
        print(f"  frag {fi}: len(xyz)={len(p.xyz)} pixels={p.pixels} n_core={p.n_core} level={p.level} mask_no={p.mask_no} frame={p.frame}")

    # replicate associate internals
    votes, relaxed = idm._overlaps(layers, len(parts), cap.noise_mm)
    edges = idm._edges(parts, votes, relaxed)
    groups, used_links, uncertain = idm._resolve(parts, edges)
    print(f"edges total={len(edges)}  used_links={len(used_links)}  uncertain={len(uncertain)}")

    for fi in frags:
        gi = next((k for k, g in enumerate(groups) if fi in g), None)
        print(f"  frag {fi}: group #{gi} size={len(groups[gi]) if gi is not None else '-'}  uncertain_flag={fi in uncertain}")

    # pair votes among target fragments (same frame so _edges never uses them)
    if len(frags) >= 2:
        print("pairwise votes among target fragments (same frame -> _edges ignores):")
        for a_i in range(len(frags)):
            for b_i in range(a_i + 1, len(frags)):
                i, j = frags[a_i], frags[b_i]
                both_votes = int(votes[i, j]) + int(votes[j, i])
                print(f"  {i} <-> {j}: votes[{i},{j}]={int(votes[i,j])} votes[{j},{i}]={int(votes[j,i])} both={both_votes} relaxed={int(relaxed[i,j])+int(relaxed[j,i])}")

    # edges touching target fragments (or their groups)
    target_set = set(frags)
    group_of = {}
    for k, g in enumerate(groups):
        for fi in g:
            group_of[fi] = k
    print("edges touching target fragments (top 16 by weight):")
    shown = 0
    for score, i, j, both in edges:
        if i in target_set or j in target_set:
            other = j if i in target_set else i
            p = parts[other]
            print(f"  {i} <-> {j}: both={both} score={score:.3f} other_frame={p.frame} other_level={p.level} other_mask_no={p.mask_no} other_px={len(p.xyz)}")
            shown += 1
            if shown >= 16:
                break
    if shown == 0:
        print("  (none)")

    # edges between members of the different groups holding target fragments
    gset = sorted({group_of[fi] for fi in frags})
    if len(gset) > 1:
        print("edges crossing the groups that hold target fragments:")
        cnt = 0
        for score, i, j, both in edges:
            gi, gj = group_of.get(i), group_of.get(j)
            if gi != gj and (gi in gset or gj in gset):
                print(f"  {i}(g{gi}) <-> {j}(g{gj}): both={both} score={score:.3f}")
                cnt += 1
        print("  count:", cnt)

    # connected components ignoring _resolve
    parent = {}
    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for score, i, j, both in edges:
        ri, rj = find(i), find(j)
        if ri != rj: parent[rj] = ri
    print("connected via _edges graph (ignoring _resolve):", "SAME" if len({find(fi) for fi in frags}) == 1 else "DIFFERENT")

    # actual tracks from full associate()
    assoc = idm.associate(cap, erode_px=1)
    tracks = {tr.key: tr for tr in assoc.tracks}
    for fi in frags:
        pix = (layer.ids == fi)
        keys = [int(x) for x in np.unique(assoc.maps[view][pix]) if x]
        print(f"  frag {fi}: pixels={int(pix.sum())} -> associate track(s)={keys}")
        for k in keys:
            tr = tracks.get(k)
            if tr is not None:
                print(f"    track {k}: nodes={len(tr.nodes)} views={sorted(tr.views)} flags={tr.flags} n_points={len(tr.points)}")
    # verify reproduce equals stage maps
    st = np.load(base / "stages" / (key + ".npz"))
    print("reproduce associate == stages/associate:", bool(np.array_equal(assoc.maps[view].astype(np.uint16), st["associate"][view])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(Path.home() / "r1b" / "R1B-4"))
    ap.add_argument("--scene")
    ap.add_argument("--view", type=int)
    ap.add_argument("--seg", type=int)
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    base = Path(args.base)
    rp = load_context(base)
    if args.all or not args.scene:
        for key, view, seg in (("hope_000041", 5, 7), ("hope_000042", 7, 4)):
            inspect(base, rp, key, view, seg)
    else:
        inspect(base, rp, args.scene, args.view, args.seg)


if __name__ == "__main__":
    main()
