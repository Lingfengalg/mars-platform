# -*- coding: utf-8 -*-
"""audit_gains.py —— 复核候选新增命中（基线未命中→候选命中）的来源，并检查潜在误合。

用法（服务器，R1B-19 已解压，venv 激活）：
    cd ~/r1b/R1B-19 && python -B -X utf8 ~/r1b/work/audit_gains.py | tee ~/r1b/work/audit_gains.txt
输出 ~/r1b/work/gains_audit.csv。只读 R1B-19。
"""
import argparse
import csv
import importlib.util
import json
import sys
from collections import Counter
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


def case_match(amap, gts):
    """gts: list of (mask, px, full). return found {ri:(label,iou)} and best {ri:(iou,label)}"""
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(Path.home() / "r1b" / "R1B-19"))
    ap.add_argument("--out", default=str(Path.home() / "r1b" / "work" / "gains_audit.csv"))
    args = ap.parse_args()
    base = Path(args.base)
    rp = load_context(base)
    from mars_vision import identity as idm

    scores = {r["scene"]: r for r in json.loads((base / "scores.json").read_text("utf8"))}
    frames = {r["scene"]: r for r in csv.DictReader((base / "frames19.csv").open(encoding="utf-8-sig"))}
    rows = []
    lost_rows = []
    totals = Counter()
    redflags = []
    low_rows = []
    flag_rows = []
    for key in scores:
        stage_file = base / "stages" / (key + ".npz")
        if not stage_file.exists():
            continue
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
        cmaps = np.stack(res.maps).astype(np.int64)
        with np.load(stage_file) as st:
            bmaps = st["associate"].astype(np.int64)
            segs = st["segment"].astype(np.int64)
        with np.load(base / "scoring_only" / (key + ".npz"), allow_pickle=False) as so:
            H, W = int(so["hw"][0]), int(so["hw"][1]); n = H * W
            off = so["offsets"]; vis = so["visible"]; fa = so["full_area"]
            for v in range(cmaps.shape[0]):
                rows_v = vis[int(off[v]):int(off[v + 1])]
                gts = []
                for ri in range(len(rows_v)):
                    g = np.unpackbits(rows_v[ri], count=n).reshape(H, W).astype(bool)
                    gts.append((g, int(g.sum()), int(fa[int(off[v]) + ri])))
                bfound, bbest = case_match(bmaps[v], gts)
                cfound, cbest = case_match(cmaps[v], gts)
                gained = sorted(set(cfound) - set(bfound))
                lost = sorted(set(bfound) - set(cfound))
                totals["base_hits"] += len(bfound); totals["cand_hits"] += len(cfound)
                totals["gained"] += len(gained); totals["lost"] += len(lost)
                for ri in gained:
                    g, gpx, full = gts[ri]
                    heavy = int(2 * gpx < full)
                    C = cfound[ri][0]; T = (cmaps[v] == C)
                    tpx = int(T.sum())
                    # IoU of candidate track with all GTs
                    best_other = (0.0, -1)
                    for rj, (g2, px2, _) in enumerate(gts):
                        if rj == ri: continue
                        inter = int((T & g2).sum())
                        iou = inter / float(tpx + px2 - inter)
                        if iou > best_other[0]:
                            best_other = (iou, rj)
                    # segment ids inside candidate track
                    sid = np.unique(segs[v][T]); sid = sid[sid > 0]
                    # baseline labels inside candidate track
                    bvals, bcnts = np.unique(bmaps[v][T], return_counts=True)
                    bparts = []
                    for b, c in zip(bvals, bcnts):
                        if b == 0: continue
                        bm = (bmaps[v] == b)
                        bpx = int(bm.sum()); inter = int((bm & g).sum())
                        biou = inter / float(bpx + gpx - inter) if (bpx + gpx - inter) else 0.0
                        # is this baseline label matched to some GT in this view?
                        bmatch = [r for r, (l, _) in bfound.items() if l == int(b)]
                        bparts.append(f"{int(b)}:inT{int(c)}/px{bpx}/IoU{biou:.3f}/baseMatch{bmatch[0] if bmatch else '-'}")
                    rows.append([key, v, frames[key].get("frame_" + str(v + 1), ""), ri, gpx, int(full), heavy, C, round(cfound[ri][1], 4),
                                 round(bbest.get(ri, (0, 0))[0], 4), len(bvals) - 1 if 0 in bvals else len(bvals),
                                 ",".join(map(str, sid.tolist())), round(best_other[0], 4), best_other[1],
                                 int(np.count_nonzero((cmaps == C).any(axis=1).any(axis=1))),
                                 " ; ".join(bparts)])
                for ri in lost:
                    g, gpx, full = gts[ri]
                    lost_rows.append([key, v, frames[key].get("frame_" + str(v + 1), ""), ri, gpx, int(full), int(2 * gpx < full), round(bfound[ri][1], 4), round(cbest.get(ri, (0, 0))[0], 4)])
                # red flags: candidate tracks containing baseline-matched labels of >=2 distinct GT rows (same view)
                lab_to_gt = {l: ri for ri, (l, _) in bfound.items()}
                for C in [int(x) for x in np.unique(cmaps[v]) if x]:
                    T = (cmaps[v] == C)
                    bl = [int(x) for x in np.unique(bmaps[v][T]) if x]
                    rset = {lab_to_gt[b] for b in bl if b in lab_to_gt}
                    if len(rset) >= 2:
                        redflags.append((key, v, C, sorted(rset), [b for b in bl if b in lab_to_gt]))
                        tsz = int(T.sum())
                        iou_info = []
                        for rr in sorted(rset):
                            g2, px2, _ = gts[rr]
                            it = int((T & g2).sum())
                            iou_info.append(f"gt{rr}:inter{it}/gtpx{px2}/iou{it / float(tsz + px2 - it):.3f}")
                            f2 = cfound.get(rr)
                            if f2 is not None:
                                iou_info.append(f"(candidateMatchedGT{rr}->label{f2[0]})")
                        flag_rows.append([key, v, C, tsz, ";".join(map(str, sorted(rset))),
                                          ";".join(f"{b}:{lab_to_gt[b]}" for b in bl if b in lab_to_gt),
                                          " | ".join(iou_info)])
                # unchanged matches: how much overlap between baseline matched mask and candidate matched mask
                for ri in (set(bfound) & set(cfound)):
                    bl = bfound[ri][0]; cl = cfound[ri][0]
                    A = bmaps[v] == bl; B = cmaps[v] == cl
                    inter = int((A & B).sum()); uni = int((A | B).sum())
                    totals["common"] += 1
                    if uni and inter / uni < 0.5:
                        totals["common_low_overlap"] += 1
                        g, gpx, full = gts[ri]
                        low_rows.append([key, v, frames[key].get("frame_" + str(v + 1), ""), ri, gpx, int(full), int(2 * gpx < full),
                                         bl, cl, round(float(bfound[ri][1]), 4), round(float(cfound[ri][1]), 4),
                                         round(inter / float(uni), 4), int(A.sum()), int(B.sum()), inter])
        print(key, "done", flush=True)

    out = Path(args.out)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scene", "view0", "frame_id", "gt_index0", "visible_px", "full_px", "heavy", "cand_track_id",
                    "cand_iou", "base_best_iou", "n_base_tracks_in_cand", "segment_ids_in_cand", "best_other_gt_iou",
                    "best_other_gt_index", "views_where_cand_track_appears", "base_tracks_inside"])
        w.writerows(rows)
    lost_out = out.with_name("gains_audit_lost.csv")
    with lost_out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scene", "view0", "frame_id", "gt_index0", "visible_px", "full_px", "heavy", "base_iou", "cand_best_iou"])
        w.writerows(lost_rows)
    low_out = out.with_name("gains_audit_low_overlap.csv")
    with low_out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scene", "view0", "frame_id", "gt_index0", "visible_px", "full_px", "heavy", "base_label", "cand_label",
                    "base_iou", "cand_iou", "base_vs_cand_mask_iou", "base_mask_px", "cand_mask_px", "intersection_px"])
        w.writerows(low_rows)
    flag_out = out.with_name("gains_audit_redflags.csv")
    with flag_out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scene", "view0", "cand_track_id", "cand_track_px", "gt_rows", "base_label_to_gt", "iou_detail"])
        w.writerows(flag_rows)
    print("\n== SUMMARY ==")
    print(dict(totals))
    print("gained rows:", len(rows), " lost rows:", len(lost_rows))
    print("gained heavy:", sum(r[6] for r in rows), " gained same-segment-single-id:", sum(1 for r in rows if "," not in str(r[11]) and str(r[11]) != ""))
    print("gained with best_other_gt_iou>=0.5:", sum(1 for r in rows if r[12] >= 0.5), " >=0.3:", sum(1 for r in rows if r[12] >= 0.3))
    print("candidate tracks merging baseline-matched different GTs (red flags):", len(redflags))
    for x in redflags[:20]: print("  ", x)
    print("redflag details:")
    for r in flag_rows: print("  ", r)
    print("low-overlap common matches:")
    for r in low_rows: print("  ", r)
    print("n_base_tracks distribution (gained):", dict(Counter(r[10] for r in rows)))
    print("gained rows with heavy or best_other_gt_iou>=0.1 or cand_iou<0.55:")
    for r in rows:
        if r[6] or r[12] >= 0.1 or r[8] < 0.55:
            print("  G:", r)
    print("lost rows:")
    for r in lost_rows: print("  L:", r)
    print("saved:", out, lost_out, low_out, flag_out)


if __name__ == "__main__":
    main()
