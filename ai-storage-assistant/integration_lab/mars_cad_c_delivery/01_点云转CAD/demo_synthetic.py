# -*- coding: utf-8 -*-
"""
L2 自检：合成点云（有真值）验证 OBB 拟合。
真值箱体 210 × 65 × 45 mm（宽 X / 深 Y / 高 Z）。
运行：python demo_synthetic.py
"""

import numpy as np

import l2_obb
import ply_io

GT = (210.0, 65.0, 45.0)


def box_surface(dims, spacing=4.0):
    L, W, H = dims
    pts = []
    for (a, b, axis, val) in [
        (L, W, 2, -H / 2), (L, W, 2, H / 2),
        (L, H, 1, -W / 2), (L, H, 1, W / 2),
        (W, H, 0, -L / 2), (W, H, 0, L / 2),
    ]:
        na, nb = max(int(a / spacing), 2), max(int(b / spacing), 2)
        U, V = np.meshgrid(np.linspace(-a / 2, a / 2, na),
                           np.linspace(-b / 2, b / 2, nb))
        P = np.zeros((U.size, 3))
        free = [i for i in range(3) if i != axis]
        P[:, free[0]] = U.ravel()
        P[:, free[1]] = V.ravel()
        P[:, axis] = val
        pts.append(P)
    return np.vstack(pts)


def yaw_rotate(pts, deg):
    t = np.deg2rad(deg)
    R = np.array([[np.cos(t), -np.sin(t), 0], [np.sin(t), np.cos(t), 0], [0, 0, 1]])
    return pts @ R.T


def cylinder(r=40.0, h=100.0, spacing=4.0):
    """圆柱侧面 + 两个端面，用来验证"曲面不会被过度收缩"。"""
    n_th = max(int(2 * np.pi * r / spacing), 12)
    n_z = max(int(h / spacing), 3)
    th = np.linspace(0, 2 * np.pi, n_th, endpoint=False)
    z = np.linspace(-h / 2, h / 2, n_z)
    TH, Z = np.meshgrid(th, z)
    side = np.c_[r * np.cos(TH).ravel(), r * np.sin(TH).ravel(), Z.ravel()]
    rr = np.linspace(0, r, max(int(r / spacing), 3))
    tt = np.linspace(0, 2 * np.pi, n_th, endpoint=False)
    RR, TT = np.meshgrid(rr, tt)
    cap = np.c_[RR.ravel() * np.cos(TT.ravel()), RR.ravel() * np.sin(TT.ravel())]
    caps = np.vstack([np.c_[cap, np.full(len(cap), h / 2)],
                      np.c_[cap, np.full(len(cap), -h / 2)]])
    return np.vstack([side, caps])


def sphere(r=40.0, spacing=4.0):
    """球面，用来验证"曲面不会被过度收缩"。"""
    n_th = max(int(2 * np.pi * r / spacing), 16)
    n_ph = max(int(np.pi * r / spacing), 8)
    th = np.linspace(0, 2 * np.pi, n_th, endpoint=False)
    ph = np.linspace(0, np.pi, n_ph)
    TH, PH = np.meshgrid(th, ph)
    return np.c_[r * np.sin(PH).ravel() * np.cos(TH).ravel(),
                 r * np.sin(PH).ravel() * np.sin(TH).ravel(),
                 r * np.cos(PH).ravel()]


def dims_of(res):
    if not res.get("ok"):
        return None
    if res["snapped"] and res["dims_world"]:
        d = res["dims_world"]
        return np.array([d["X"], d["Y"], d["Z"]])
    return np.sort(res["extents"])[::-1]


def sorted_dims(res):
    d = dims_of(res)
    return None if d is None else np.sort(d)[::-1]


def run_case(name, pts, rotated=False, note=""):
    res = l2_obb.fit_obb(pts, snap_deg=10.0)
    got = sorted_dims(res) if rotated else dims_of(res)
    print(f"\n[{name}]  {note}")
    print(f"  GT      {GT[0]:.1f} × {GT[1]:.1f} × {GT[2]:.1f} mm")
    if got is None:
        print(f"  失败    {res.get('reason')}")
        return res
    gt = np.sort(GT)[::-1] if rotated else np.array(GT)
    err = got - gt
    tag = "已吸附世界轴" if res["snapped"] else f"未吸附 {res['yaw_deg']:+.1f}°"
    print(f"  拟合    {got[0]:.1f} × {got[1]:.1f} × {got[2]:.1f} mm   ({tag})")
    print(f"  误差    {err[0]:+.1f} / {err[1]:+.1f} / {err[2]:+.1f} mm")
    print(f"  质量    可见面 {res['quality']['faces_seen']}/6, "
          f"内点 {res['quality']['inlier_ratio']:.0%}, "
          f"点距 {res['quality']['spacing']:.1f} mm")
    for w in res["warnings"]:
        print(f"  ⚠ {w}")
    return res


def main():
    rng = np.random.default_rng(7)
    base = box_surface(GT, spacing=4.0)
    print(f"合成点云：{len(base)} 点，{GT[0]:.0f}×{GT[1]:.0f}×{GT[2]:.0f} mm，表面采样间距 4 mm")

    run_case("1 轴对齐 · 无噪声", base, note="基准")

    for sig in (0.5, 1.5):
        run_case(f"2 轴对齐 · 噪声 σ={sig} mm",
                 base + rng.normal(0, sig, base.shape),
                 note="检验噪声对尺寸的系统性影响")

    front = base[base[:, 1] <= GT[1] / 2 * 0.7]
    run_case("3 背面缺失（遮挡 30%）",
             front + rng.normal(0, 0.5, front.shape),
             note="深度方向应有可见的偏小")

    run_case("4 斜放 15°", yaw_rotate(base, 15) + rng.normal(0, 0.5, base.shape),
             rotated=True, note="应吸附失败，输出局部轴长")
    run_case("5 旋转 90°", yaw_rotate(base, 90) + rng.normal(0, 0.5, base.shape),
             rotated=True, note="仍是轴对齐，但宽深互换，比对时按排序")

    idx = rng.choice(len(base), size=len(base) // 8, replace=False)
    run_case("6 稀疏点云（1/8）",
             base[idx] + rng.normal(0, 0.5, (len(idx), 3)),
             note="模拟远处/小物体")

    # ---- 曲面：检验精修不会把凸曲面缩掉 ----
    print("\n--- 曲面回归：角点支撑低时应跳过精修 ---")
    for name, pts, truth in [
        ("7 圆柱 r=40 h=100", cylinder(), [100.0, 80.0, 80.0]),
        ("8 球 r=40", sphere(), [80.0, 80.0, 80.0]),
    ]:
        p2 = pts + rng.normal(0, 0.5, pts.shape)
        r = l2_obb.fit_obb(p2)
        got = sorted_dims(r)
        if got is None:
            print(f"\n[{name}] 失败：{r.get('reason')}")
            continue
        err = got - np.array(truth)
        print(f"\n[{name}]  真值外包盒 {truth[0]:.0f} × {truth[1]:.0f} × {truth[2]:.0f} mm")
        print(f"  拟合    {got[0]:.1f} × {got[1]:.1f} × {got[2]:.1f} mm   "
              f"(偏差 {err[0]:+.1f} / {err[1]:+.1f} / {err[2]:+.1f})")
        print(f"  精修    {'已启用' if r['quality'].get('refined') else '已跳过'}")

    print("\n[PLY 往返]")
    noisy = base + rng.normal(0, 0.5, base.shape)
    for binary in (True, False):
        ply_io.write_ply("_t.ply", noisy, binary=binary)
        back = ply_io.read_ply("_t.ply")
        d = float(np.abs(back - noisy).max())
        ok = "OK" if (len(back) == len(noisy) and d < 1e-3) else "FAIL"
        print(f"  {'binary' if binary else 'ascii ':7s} 写 {len(noisy)} 读 {len(back)}，最大偏差 {d:.2e} mm  {ok}")

    print("\n[多物体 · 按标签分组]")
    pts2 = box_surface((80.0, 60.0, 30.0), spacing=4.0) + np.array([300.0, 0, 0])
    allp = np.vstack([noisy, pts2])
    labs = np.r_[np.zeros(len(noisy), int), np.ones(len(pts2), int)]
    for k, r in l2_obb.fit_labeled(allp, labs).items():
        print("  " + l2_obb.summary(r, f"item_{k:02d}"))

    print("\n[最终给规划器的样子]")
    print("  " + l2_obb.summary(l2_obb.fit_obb(noisy), "item_01"))


if __name__ == "__main__":
    main()
