# -*- coding: utf-8 -*-
"""
验证"用柜格真值做三轴尺度校正"能否把上游各向异性误差压回去。
场景：重建结果整体被各向异性缩放（X 偏大 2%、Y 偏小 5%、Z 偏大 1%）。
运行：python demo_calibrate.py
"""

import numpy as np

import l2_obb
from demo_synthetic import box_surface, GT

# 柜格真值（卷尺实测，毫米）与物品真值
CABINET = (880.0, 400.0, 710.0)
ITEM = GT                      # 210 × 65 × 45


def scale_xyz(pts, s):
    return pts * np.asarray(s, dtype=float)


def main():
    rng = np.random.default_rng(3)
    s_true = np.array([1.02, 0.95, 1.01])      # 上游各向异性偏差

    # --- 物品点云：先按真值造，再叠加各向异性缩放与噪声 ---
    item = box_surface(ITEM, spacing=4.0) + rng.normal(0, 0.5, (len(box_surface(ITEM)), 3))
    item_obs = scale_xyz(item, s_true)

    # --- 柜格点云：外框盒（只要外壳），同样缩放 ---
    cab = box_surface(CABINET, spacing=10.0)
    cab = cab + rng.normal(0, 0.5, cab.shape)
    cab_obs = scale_xyz(cab, s_true)

    # --- 校正前 ---
    r_item = l2_obb.fit_obb(item_obs)
    before = r_item["dims_world"]
    err_before = np.array([before["X"], before["Y"], before["Z"]]) - np.array(ITEM)

    # --- 用柜格真值标定三轴尺度 ---
    s_est = l2_obb.fit_axis_scale(cab_obs, CABINET)
    if s_est is None:
        print("柜格未能吸附世界轴，无法标定")
        return

    corrected = l2_obb.apply_axis_scale(r_item, s_est)
    err_after = np.array([corrected["X"], corrected["Y"], corrected["Z"]]) - np.array(ITEM)

    print("上游各向异性偏差  :", np.round(s_true, 4))
    print("标定得到的修正系数:", np.round(s_est, 4))
    print("真实需要乘的系数  :", np.round(1.0 / s_true, 4))
    print()
    print(f"{'':14}{'宽 X':>10}{'深 Y':>10}{'高 Z':>10}")
    print(f"{'真值':14}{ITEM[0]:>10.1f}{ITEM[1]:>10.1f}{ITEM[2]:>10.1f}")
    print(f"{'校正前':14}{before['X']:>10.1f}{before['Y']:>10.1f}{before['Z']:>10.1f}")
    print(f"{'误差':14}{err_before[0]:>+10.1f}{err_before[1]:>+10.1f}{err_before[2]:>+10.1f}")
    print(f"{'校正后':14}{corrected['X']:>10.1f}{corrected['Y']:>10.1f}{corrected['Z']:>10.1f}")
    print(f"{'误差':14}{err_after[0]:>+10.1f}{err_after[1]:>+10.1f}{err_after[2]:>+10.1f}")
    print()
    print(f"最大误差：校正前 {np.abs(err_before).max():.1f} mm → "
          f"校正后 {np.abs(err_after).max():.1f} mm")


if __name__ == "__main__":
    main()
