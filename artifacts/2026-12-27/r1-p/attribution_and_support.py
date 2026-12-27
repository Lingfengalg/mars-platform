# -*- coding: utf-8 -*-
"""
R1-P 分析：逐边归因 + 来源独立支持对照 + 留一视角复核
输入：R1-P 数据包（只读）
输出：edge_attribution.csv / two_source_comparison.csv / leave_one_view.csv / summary_stats.json
"""
import csv, json, os, sys, itertools, collections
import numpy as np

D = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else "."
os.makedirs(OUT, exist_ok=True)


def rd(name):
    with open(os.path.join(D, "baseline", name), encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def wr(name, rows, fields=None):
    with open(os.path.join(OUT, name), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields or list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


err = rd("edge_errors.csv")
ss = rd("source_support.csv")
review = rd("review_cases.csv")
missed = rd("missed.csv")

# ---------------- 相机光轴（视差代理） ----------------
_fwd = {}


def cam_fwd(scene):
    if scene not in _fwd:
        p = np.load(os.path.join(D, "pred", scene + ".npz"), allow_pickle=False)
        ext = p["ext"]
        _fwd[scene] = np.array([ext[i][:, :3].T @ np.array([0, 0, 1.0]) for i in range(ext.shape[0])])
    return _fwd[scene]


def angle_deg(scene, a, b):
    f = cam_fwd(scene)
    return float(np.degrees(np.arccos(np.clip(f[a] @ f[b], -1, 1))))


# 每条预测边的来源集合
by_edge = collections.defaultdict(list)
for r in ss:
    by_edge[(r["scene"], r["view0"], r["front"], r["back"])].append(r)

# ---------------- 逐边归因 ----------------
rows = []
for r in err:
    scene, v0 = r["scene"], r["view0"]
    key = (scene, v0, r["front"], r["back"])
    src = sorted({int(x["source_view0"]) for x in by_edge.get(key, [])})
    mx = 0.0
    for a, b in itertools.combinations(src, 2):
        mx = max(mx, angle_deg(scene, a, b))

    fg, bg = r["front_gt0"], r["back_gt0"]
    if fg == "" and bg == "":
        attr = "both_unmapped"
    elif fg == "":
        attr = "front_only_unmapped"
    elif bg == "":
        attr = "back_only_unmapped"
    else:
        attr = r["category"]          # correct / reverse / no_matching_annotation

    sp = float(r["support_px"])
    # 证据偏薄的标记：压着 40 px 门槛，或单来源且贴近门槛
    needs_review = (sp <= 49) or (len(src) == 1 and sp <= 59)

    rows.append({
        "scene": scene, "view0": v0, "frame_id": r["frame_id"],
        "front": r["front"], "back": r["back"],
        "front_gt0": fg, "back_gt0": bg,
        "support_px": r["support_px"], "delta_mm": r["delta_mm"],
        "category_raw": r["category"],
        "attribution": attr,
        "n_sources": len(src),
        "max_source_parallax_deg": round(mx, 1),
        "sources": "|".join(str(x) for x in src),
        "needs_review": "yes" if needs_review else "",
    })

wr("edge_attribution.csv", rows)

cnt = collections.Counter(r["attribution"] for r in rows)
print("逐边归因：", dict(cnt), "合计", sum(cnt.values()))

# ---------------- 全量与条件口径 ----------------
n = len(rows)
correct = sum(1 for r in rows if r["attribution"] == "correct")
both = [r for r in rows if r["front_gt0"] != "" and r["back_gt0"] != ""]
print(f"全量 precision {correct}/{n} = {correct/n:.4%}")
print(f"双端可映射 {len(both)} 条: correct {sum(1 for r in both if r['attribution']=='correct')}, "
      f"reverse {sum(1 for r in both if r['attribution']=='reverse')}, "
      f"noann {sum(1 for r in both if r['attribution']=='no_matching_annotation')}")
print(f"条件精确率 {sum(1 for r in both if r['attribution']=='correct')}/{len(both)} = "
      f"{sum(1 for r in both if r['attribution']=='correct')/len(both):.4%}")

# 标注边 272：召回的分母
lab = rd("labelled_edges.csv")
print("labelled_edges:", len(lab), " missed:", len(missed), " 272-57=", 272 - 57)
print("missed reasons:", collections.Counter(m["reason"] for m in missed))

# 双端可映射条件下的召回：先看标注边的两个 GT 对象在该机位有没有被映射（other7_map）
o7 = rd("other7_map.csv")
mapped = collections.defaultdict(set)
for r in o7:
    mapped[(r["scene"], r["view0"])].add(int(r["gt_index0"]))
coverable = 0
for r in lab:
    s = mapped.get((r["scene"], r["view0"]), set())
    if int(r["front_gt0"]) in s and int(r["back_gt0"]) in s:
        coverable += 1
print(f"标注边中，两端 GT 对象都被映射到的: {coverable}/{len(lab)}")

# ---------------- 来源独立支持对照 ----------------
def bucket(r, theta):
    if r["n_sources"] == 1:
        return "single_source"
    if r["max_source_parallax_deg"] >= theta:
        return "multi_parallax"
    return "multi_no_parallax"

comp = []
for theta in (5, 10, 15, 20, 30):
    for b in ("single_source", "multi_no_parallax", "multi_parallax"):
        sel = [r for r in rows if bucket(r, theta) == b]
        c = sum(1 for r in sel if r["attribution"] == "correct")
        comp.append({
            "theta_deg": theta, "bucket": b, "n": len(sel), "correct": c,
            "precision": round(c / len(sel), 4) if sel else "",
            "recall_of_272": round(c / 272, 4),
        })

# 主设定 theta=10：把"≥2 个有视差来源"当保留条件
theta = 10
kept = [r for r in rows if r["n_sources"] >= 2 and r["max_source_parallax_deg"] >= theta]
kept_c = sum(1 for r in kept if r["attribution"] == "correct")
lost = [r for r in rows if r not in kept and r["attribution"] == "correct"]
print(f"\ntheta={theta}: kept {len(kept)}, correct {kept_c}, precision {kept_c/len(kept):.4%}, "
      f"recall {kept_c/272:.4%}, lost_true {len(lost)}")
print("  丢掉的真边:", [(r["scene"], r["view0"], r["front"], r["back"], r["support_px"]) for r in lost][:30])

for theta in (5, 10, 15, 20, 30):
    k = [r for r in rows if r["n_sources"] >= 2 and r["max_source_parallax_deg"] >= theta]
    kc = sum(1 for r in k if r["attribution"] == "correct")
    print(f"  theta={theta:2d}: kept={len(k):3d} correct={kc:2d} precision={kc/len(k):.2%} "
          f"recall={kc/272:.2%} lost_true={57-kc}")

wr("two_source_comparison.csv", comp)

# ---------------- 留一视角复核 ----------------
lov = []
for r in review:
    if r["scene"] not in ("hope_000041", "ycbv_000049"):
        continue
    lov.append(r)

full = {r["scene"]: r for r in lov if r["removed_view0"] == "-1"}
out_lov = []
for r in lov:
    f = full[r["scene"]]
    out_lov.append({
        "scene": r["scene"], "removed_view0": r["removed_view0"], "removed_frame": r["removed_frame"],
        "observed_surface": r["observed_surface"],
        "d_observed_surface": int(r["observed_surface"]) - int(f["observed_surface"]),
        "conflict": r["conflict"],
        "d_conflict": int(r["conflict"]) - int(f["conflict"]),
        "occluded_unseen": r["occluded_unseen"],
        "d_occluded_unseen": int(r["occluded_unseen"]) - int(f["occluded_unseen"]),
        "unobserved": r["unobserved"],
        "d_unobserved": int(r["unobserved"]) - int(f["unobserved"]),
        "blocked": r["blocked"],
        "confirmed_free_coverage": r["confirmed_free_coverage"],
        "false_free": r["false_free"],
    })
wr("leave_one_view.csv", out_lov)
print("\n留一视角（相对完整 8 视角的差值）：")
for r in out_lov:
    print(f"  {r['scene']} 移除 v{r['removed_view0']:>2}: "
          f"Δsurface {r['d_observed_surface']:+6d}  Δconflict {r['d_conflict']:+5d}  "
          f"Δoccluded {r['d_occluded_unseen']:+5d}  Δunobserved {r['d_unobserved']:+7d}  blocked={r['blocked']}")

# ---------------- 汇总 json ----------------
summary = {
    "n_predicted": n, "n_labelled": len(lab),
    "attribution": dict(cnt),
    "precision_full": round(correct / n, 6),
    "recall_full": round(correct / len(lab), 6),
    "both_mapped_n": len(both),
    "both_mapped_correct": sum(1 for r in both if r["attribution"] == "correct"),
    "conditional_precision": round(sum(1 for r in both if r["attribution"] == "correct") / len(both), 6),
    "labelled_coverable": coverable,
    "needs_review_n": sum(1 for r in rows if r["needs_review"]),
    "multi_parallax_theta10": {"kept": len(kept), "correct": kept_c,
                               "precision": round(kept_c / len(kept), 6),
                               "recall": round(kept_c / len(lab), 6),
                               "lost_true": len(lost)},
    "missed_reasons": dict(collections.Counter(m["reason"] for m in missed)),
}
with open(os.path.join(OUT, "summary_stats.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
print("\n写出:", OUT)
