# -*- coding: utf-8 -*-
"""
BOP / 任意网格 → 带真值的点云测试集 → 跑 L2 → 出误差表。

用法：
    python bop_benchmark.py --synthetic          # 先用合成形体自检（不需要下载任何数据）
    python bop_benchmark.py --models path\\to\\models_eval   # 跑 BOP 的物体模型

输出：
    控制台表格 + bop_benchmark.csv

为什么要这么做：BOP 的物体模型带真实毫米尺寸，采样成点云后就有**真值**，
可以回答"点云 → 尺寸"这条链到底差多少。Redwood 那类整场景扫描做不到这一点。
"""

import argparse
import csv
import glob
import os
import sys
from datetime import datetime

import numpy as np

import l2_obb
import mesh_utils
import ply_io

# 三种拍摄条件：单视角 / 三视角 / 八视角
VIEW_SETS = {
    "1视角": [90.0],
    "3视角": [60.0, 90.0, 120.0],
    "8视角": [0, 45, 90, 135, 180, 225, 270, 315],
}
NOISE = {"σ=0.5": 0.5, "σ=1.5": 1.5}


def to_mm(v):
    diag = float(np.linalg.norm(v.max(0) - v.min(0)))
    return (v * 1000.0, "m→mm") if diag < 10.0 else (v, "mm")


def est_dims(res):
    if not res.get("ok"):
        return None
    if res.get("snapped") and res.get("dims_world"):
        d = res["dims_world"]
        return np.sort([d["X"], d["Y"], d["Z"]])[::-1]
    return np.sort(res["extents"])[::-1]


def run_one(name, verts, faces, n_pts=40000, seed=0):
    rng = np.random.default_rng(seed)
    gt = mesh_utils.gt_dims(verts, faces, rng=np.random.default_rng(99))
    base, nrm = mesh_utils.sample_surface(verts, faces, n=n_pts, rng=rng)

    rows = []
    for vname, angles in VIEW_SETS.items():
        mask = mesh_utils.simulate_views(base, nrm, angles)
        if mask.sum() < 200:
            continue
        vis = base[mask]
        for nname, sigma in NOISE.items():
            pts = mesh_utils.add_noise_outliers(vis, sigma=sigma, rng=rng)
            res = l2_obb.fit_obb(pts)
            est = est_dims(res)
            if est is None:
                rows.append([name, vname, nname, mask.sum(), "失败", "", "", "", "", ""])
                continue
            err = est - gt
            rows.append([
                name, vname, nname, int(mask.sum()),
                "{:.1f} × {:.1f} × {:.1f}".format(*gt),
                "{:.1f} × {:.1f} × {:.1f}".format(*est),
                "{:+.1f} / {:+.1f} / {:+.1f}".format(*err),
                "{:.2f}%".format(float(np.abs(err / gt).mean() * 100)),
                "{:+.1f}%".format(float((np.prod(est) / np.prod(gt) - 1) * 100)),
                "精修" if res["quality"].get("refined") else "未精修",
            ])
    return rows


def synthetic_cases():
    cases = []
    v, f = mesh_utils.make_box(210.0, 65.0, 45.0)
    cases.append(("box_210x65x45", v, f))
    v, f = mesh_utils.make_cylinder(40.0, 100.0)
    cases.append(("cyl_r40_h100", v, f))
    v, f = mesh_utils.make_cup(38.0, 32.0, 90.0)
    cases.append(("cup_r38_h90", v, f))
    return cases


def bop_cases(model_dir):
    files = sorted(glob.glob(os.path.join(model_dir, "*.ply")))
    if not files:
        sys.exit(f"{model_dir} 下没有 .ply 模型")
    cases = []
    for p in files:
        try:
            v, f = ply_io.read_ply_mesh(p)
        except Exception as e:                                    # noqa: BLE001
            print(f"  跳过 {os.path.basename(p)}：{type(e).__name__}: {e}")
            continue
        if len(f) == 0:
            print(f"  跳过 {os.path.basename(p)}：没有面数据")
            continue
        v, unit = to_mm(v)
        cases.append((os.path.splitext(os.path.basename(p))[0], v, f))
        print(f"  载入 {os.path.basename(p)}：{len(v)} 顶点 / {len(f)} 面（{unit}）")
    return cases


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="用内置合成形体自检")
    ap.add_argument("--models", help="BOP models_eval 目录")
    ap.add_argument("--out", default="bop_benchmark.csv")
    args = ap.parse_args()

    if args.synthetic:
        cases = synthetic_cases()
        print(f"合成用例 {len(cases)} 个\n")
    elif args.models:
        print(f"从 {args.models} 载入模型：")
        cases = bop_cases(args.models)
    else:
        ap.print_help()
        return

    all_rows = []
    for name, v, f in cases:
        print(f"  跑 {name} ...")
        all_rows += run_one(name, v, f)

    head = ["模型", "视角", "噪声", "可见点数", "真值 长×中×短 (mm)",
            "估计 长×中×短 (mm)", "误差 (mm)", "平均相对误差", "体积膨胀", "精修"]
    w = [18, 8, 8, 9, 24, 24, 26, 11, 10, 8]
    line = "".join(h.ljust(x) for h, x in zip(head, w))
    print("\n" + line)
    print("-" * len(line))
    for r in all_rows:
        print("".join(str(c).ljust(x) for c, x in zip(r, w)))

    with open(args.out, "w", newline="", encoding="utf-8-sig") as fp:
        wr = csv.writer(fp)
        wr.writerow(head + ["生成时间"])
        for r in all_rows:
            wr.writerow(r + [datetime.now().strftime("%Y-%m-%d %H:%M")])
    print(f"\n已写出 {args.out}（{len(all_rows)} 行）")


if __name__ == "__main__":
    main()
