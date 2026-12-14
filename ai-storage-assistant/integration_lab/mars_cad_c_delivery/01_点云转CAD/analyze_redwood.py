# -*- coding: utf-8 -*-
"""
在真实扫描点云（Redwood 3D Scan）上跑 L2，做两件事：
  1. 看它能不能稳定给出一个合理的包围盒（无真值，只能看合理性）
  2. 遮挡鲁棒性：只留前半部分点，再拟合一次，比较两次尺寸差多少

运行：python analyze_redwood.py
"""

import glob
import os

import numpy as np

import l2_obb
import ply_io

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(HERE, "redwood_samples")


def to_mm(pts):
    """Redwood 的点云单位通常是米；跨度量级小于 10 时按米处理。"""
    diag = float(np.linalg.norm(pts.max(0) - pts.min(0)))
    if diag < 10.0:
        return pts * 1000.0, "m→mm"
    return pts, "已是 mm"


def dims_of(res):
    if not res.get("ok"):
        return None
    if res.get("snapped") and res.get("dims_world"):
        d = res["dims_world"]
        return np.array([d["X"], d["Y"], d["Z"]])
    return np.sort(res["extents"])[::-1]


def main():
    files = sorted(glob.glob(os.path.join(SAMPLE_DIR, "*.ply")))
    if not files:
        print(f"{SAMPLE_DIR} 里没有 .ply")
        return

    print(f"找到 {len(files)} 个点云\n")
    for f in files:
        name = os.path.basename(f)
        try:
            pts = ply_io.read_ply(f)
        except PermissionError:
            print(f"\n{name}: 文件正在下载中，跳过")
            continue
        except Exception as e:                                    # noqa: BLE001
            print(f"\n{name}: 读取失败 {type(e).__name__}: {e}")
            continue
        pts, unit_note = to_mm(pts)
        lo, hi = pts.min(0), pts.max(0)
        print("=" * 74)
        print(f"{name}   {len(pts)} 点   {unit_note}")
        print(f"  原始包围盒  {hi[0]-lo[0]:.1f} × {hi[1]-lo[1]:.1f} × {hi[2]-lo[2]:.1f} mm")

        res = l2_obb.fit_obb(pts, unit_name="mm")
        d = dims_of(res)
        if d is None:
            print(f"  拟合失败：{res.get('reason')}")
            continue
        print(f"  OBB 拟合    {d[0]:.1f} × {d[1]:.1f} × {d[2]:.1f} mm   "
              f"(吸附={'是' if res['snapped'] else '否'}, "
              f"可见面 {res['quality']['faces_seen']}/6, "
              f"角点支撑 {'高' if res['quality'].get('refined') else '低→未精修'})")
        for w in res["warnings"]:
            print(f"    ⚠ {w}")

        # ---- 遮挡鲁棒性：只保留 Y 轴前半 ----
        cut = np.median(pts[:, 1])
        front = pts[pts[:, 1] <= cut]
        if len(front) < 50:
            print("  遮挡测试跳过（点太少）")
            continue
        res2 = l2_obb.fit_obb(front, unit_name="mm")
        d2 = dims_of(res2)
        if d2 is None:
            print(f"  遮挡后方拟合失败：{res2.get('reason')}")
            continue
        dd = d2 - d
        print(f"  留前半 {len(front)} 点   {d2[0]:.1f} × {d2[1]:.1f} × {d2[2]:.1f} mm   "
              f"差 {dd[0]:+.1f} / {dd[1]:+.1f} / {dd[2]:+.1f} mm")
        for w in res2["warnings"]:
            print(f"    ⚠ {w}")


if __name__ == "__main__":
    main()
