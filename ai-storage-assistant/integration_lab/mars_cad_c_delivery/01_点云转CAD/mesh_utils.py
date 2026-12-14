# -*- coding: utf-8 -*-
"""
网格工具：表面采样、真值尺寸、模拟"只拍前面几个视角"、加噪点。
只依赖 numpy。用于把 BOP/YCB-V/HOPE 这类**有真实尺寸的物体模型**
变成"带真值的点云测试集"。
"""

import numpy as np


# ----------------------------------------------------------------- 采样
def triangle_data(verts, faces):
    v0, v1, v2 = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    cross = np.cross(v1 - v0, v2 - v0)
    area = 0.5 * np.linalg.norm(cross, axis=1)
    nrm = cross / (np.linalg.norm(cross, axis=1, keepdims=True) + 1e-12)
    return v0, v1, v2, area, nrm


def sample_surface(verts, faces, n=40000, rng=None):
    """按面积加权在三角面上均匀撒点，返回 (点, 法向)。"""
    rng = rng or np.random.default_rng(0)
    v0, v1, v2, area, nrm = triangle_data(verts, faces)
    if area.sum() <= 0:
        raise ValueError("网格面积为 0")
    idx = rng.choice(len(faces), size=n, p=area / area.sum())
    r1 = np.sqrt(rng.random(n))
    r2 = rng.random(n)
    a = (1 - r1)[:, None]
    b = (r1 * (1 - r2))[:, None]
    c = (r1 * r2)[:, None]
    pts = a * v0[idx] + b * v1[idx] + c * v2[idx]
    return pts, nrm[idx]


def gt_dims(verts, faces, n=200000, rng=None):
    """
    真值尺寸：密集采样后按主轴取极值，返回从大到小排序的 (长, 中, 短)。
    没有噪声，极值即真值边界，不依赖任何精修。
    """
    rng = rng or np.random.default_rng(12345)
    pts, _ = sample_surface(verts, faces, n=n, rng=rng)
    c = pts.mean(0)
    X = pts - c
    w, V = np.linalg.eigh(X.T @ X / len(X))
    axes = V[:, np.argsort(w)[::-1]]
    proj = X @ axes
    ext = proj.max(0) - proj.min(0)
    return np.sort(ext)[::-1]


# ----------------------------------------------------------------- 模拟拍摄
def simulate_views(pts, normals, angles_deg, fov=75.0, dist=2.6, elev=0.30,
                   facing_thr=0.1):
    """
    模拟手机围着物体拍：每个角度放一台相机，只保留"朝向相机 + 落在视锥内"的点。
    angles_deg 里给几个角度就是几个视角。返回布尔掩码。
    """
    center = pts.mean(0)
    radius = float(np.linalg.norm(pts - center, axis=1).max()) + 1e-9
    keep = np.zeros(len(pts), dtype=bool)
    cos_half = np.cos(np.deg2rad(fov / 2.0))
    for a in angles_deg:
        t = np.deg2rad(a)
        cam = center + radius * dist * np.array([np.cos(t), np.sin(t), elev])
        to_cam = cam[None, :] - pts
        d = np.linalg.norm(to_cam, axis=1, keepdims=True) + 1e-12
        to_cam /= d
        facing = (normals * to_cam).sum(1) > facing_thr
        view_dir = (center - cam)
        view_dir = view_dir / (np.linalg.norm(view_dir) + 1e-12)
        # 视锥判断要用"相机→点"的方向，不是"点→相机"
        d_cp = pts - cam[None, :]
        d_cp /= (np.linalg.norm(d_cp, axis=1, keepdims=True) + 1e-12)
        inside = (d_cp * view_dir[None, :]).sum(1) > cos_half
        keep |= facing & inside
    return keep


def add_noise_outliers(pts, sigma=0.0, outlier_ratio=0.0, rng=None):
    """加高斯噪声 + 指定比例的场景外飞点（模拟重建里的噪声点）。"""
    rng = rng or np.random.default_rng(0)
    out = pts.copy()
    if sigma > 0:
        out = out + rng.normal(0, sigma, out.shape)
    if outlier_ratio > 0:
        k = int(outlier_ratio * len(out))
        lo, hi = out.min(0), out.max(0)
        pad = (hi - lo) * 0.6 + 1e-9
        out = np.vstack([out, rng.uniform(lo - pad, hi + pad, size=(k, 3))])
    return out


# ----------------------------------------------------------------- 合成网格
def make_box(l, w, h):
    v = np.array([[sx * l / 2, sy * w / 2, sz * h / 2]
                  for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5],
                  [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6],
                  [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return v, f


def make_cylinder(r, h, seg=64):
    th = np.linspace(0, 2 * np.pi, seg, endpoint=False)
    ring = np.c_[r * np.cos(th), r * np.sin(th)]
    v = np.vstack([np.c_[ring, np.full(seg, -h / 2)],
                   np.c_[ring, np.full(seg, h / 2)],
                   [[0, 0, -h / 2], [0, 0, h / 2]]])
    f = []
    for i in range(seg):
        j = (i + 1) % seg
        f += [[i, j, seg + j], [i, seg + j, seg + i]]
        f += [[2 * seg, j, i]]
        f += [[2 * seg + 1, seg + i, seg + j]]
    return v, np.array(f)


def make_cup(r_out, r_in, h, seg=64):
    """敞口杯：外壁 + 内壁 + 杯底 + 杯口环。用来测"凹形会不会被高估"。"""
    th = np.linspace(0, 2 * np.pi, seg, endpoint=False)
    o = np.c_[r_out * np.cos(th), r_out * np.sin(th)]
    i_ = np.c_[r_in * np.cos(th), r_in * np.sin(th)]
    v = np.vstack([
        np.c_[o, np.full(seg, -h / 2)],        # 0..seg-1 外底
        np.c_[o, np.full(seg, h / 2)],         # seg..2seg-1 外顶
        np.c_[i_, np.full(seg, h / 2)],        # 2seg..3seg-1 内顶
        np.c_[i_, np.full(seg, -h / 2 + 5)],   # 3seg..4seg-1 内底
    ])
    f = []
    for k in range(seg):
        j = (k + 1) % seg
        f += [[k, j, seg + j], [k, seg + j, seg + k]]                     # 外壁
        f += [[seg + k, seg + j, 2 * seg + j], [seg + k, 2 * seg + j, 2 * seg + k]]  # 顶环
        f += [[2 * seg + k, 2 * seg + j, 3 * seg + j], [2 * seg + k, 3 * seg + j, 3 * seg + k]]  # 内壁
        f += [[3 * seg + k, 3 * seg + j, k], [3 * seg + k, k, j]]         # 杯底
    return v, np.array(f)
