# -*- coding: utf-8 -*-
"""
L2：点云 → 简化几何（有向包围盒 OBB + 世界轴尺寸 + 支撑面 + 可见面统计）
只依赖 numpy。输入单位随意，输出与输入同单位（建议统一毫米）。

三个设计取舍：
1. 柜格里的日用品大多按柜体轴向摆放 → 先尝试"吸附世界轴"，成功即得到 宽/深/高；
   吸附失败（斜放）退回 PCA 主轴，输出局部尺寸 + 偏转角。
2. 尺寸用 min/max，不做事后裁剪：对"平面 + 高斯噪声"的点云，min/max 是最稳的
   支撑边界估计，但会因噪声系统性偏大（约 7σ，见 README）。偏大方向对收纳是安全的。
3. 质量指标不用"体积填充率"——表面点云本来就没有体积。改用"六个面各看到几个"，
   这才是判断有没有遮挡的正确口径。
"""

import numpy as np


# ----------------------------------------------------------------- 基础
def estimate_spacing(pts, sample=200, rng=None):
    """估计点间距：随机取样，量到最近邻的距离，取中位数。分块算，防爆内存。"""
    n = len(pts)
    if n < 10:
        return 0.0
    rng = rng or np.random.default_rng(0)
    idx = rng.choice(n, min(sample, n), replace=False)
    nn = np.empty(len(idx))
    for s in range(0, len(idx), 25):
        block = idx[s:s + 25]
        d = np.linalg.norm(pts[block][:, None, :] - pts[None, :, :], axis=2)
        for i, gi in enumerate(block):
            d[i, gi] = np.inf
        nn[s:s + len(block)] = d.min(axis=1)
    return float(np.median(nn))


def voxel_downsample(pts, voxel):
    """体素内取均值：既降采样，也能压一点噪声。"""
    keys = np.floor(pts / voxel).astype(np.int64)
    uniq, inv = np.unique(keys, axis=0, return_inverse=True)
    sums = np.zeros((len(uniq), 3))
    np.add.at(sums, inv, pts)
    counts = np.bincount(inv, minlength=len(uniq)).astype(float)
    return sums / counts[:, None]


def remove_sparse(pts, radius, min_count=3):
    """删掉孤立点：半径内邻居数少于 min_count 的视为噪声。用体素桶加速。"""
    if len(pts) == 0:
        return pts
    cells = np.floor(pts / radius).astype(np.int64)
    grid = {}
    for i in range(len(pts)):
        grid.setdefault(tuple(cells[i]), []).append(i)
    keep = []
    offs = [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)]
    for i in range(len(pts)):
        c = tuple(cells[i])
        cnt = 0
        for o in offs:
            nb = grid.get((c[0] + o[0], c[1] + o[1], c[2] + o[2]))
            if not nb:
                continue
            for j in nb:
                if j == i:
                    continue
                if np.linalg.norm(pts[j] - pts[i]) < radius:
                    cnt += 1
                    if cnt >= min_count:
                        break
            if cnt >= min_count:
                break
        if cnt >= min_count:
            keep.append(i)
    return pts[keep]


def pca_axes(pts):
    c = pts.mean(axis=0)
    X = pts - c
    cov = X.T @ X / max(len(X) - 1, 1)
    w, V = np.linalg.eigh(cov)
    order = np.argsort(w)[::-1]
    return c, V[:, order], w[order]


def snap_to_world(axes, tol_deg=10.0):
    """把三根主轴吸附到世界轴；任一根偏得太多就整体放弃吸附。"""
    tol = np.cos(np.deg2rad(tol_deg))
    out = axes.copy()
    used, devs = set(), []
    for i in range(3):
        v = axes[:, i]
        j = int(np.argmax(np.abs(v)))
        cos_dev = abs(v[j])
        devs.append(float(np.degrees(np.arccos(np.clip(cos_dev, -1, 1)))))
        if cos_dev < tol or j in used:
            return axes, False, devs
        e = np.zeros(3)
        e[j] = 1.0 if v[j] >= 0 else -1.0
        out[:, i] = e
        used.add(j)
    if np.linalg.det(out) < 0:
        out[:, 2] *= -1
    return out, True, devs


def estimate_sigma(rel, extents, band=0.10, min_pts=30):
    """
    估点云噪声 σ：贴着一个面的那批点，在法向的散布基本就来自噪声。
    取六个面各自的标准差，再取中位数。
    """
    sig = []
    for i in range(3):
        half = extents[i] / 2.0
        for sgn in (-1, 1):
            v = rel[:, i]
            m = np.abs(v - sgn * half) < band * extents[i]
            if m.sum() >= min_pts:
                sig.append(float(np.std(v[m])))
    return float(np.median(sig)) if sig else 0.0


def corner_support(pts, center, axes, extents, radius):
    """
    8 个包围盒角点里，有几个附近真的有点。
    方块类（书、盒子、收纳箱）棱角上有真实点 → 靠近 1.0；
    圆柱、球这类凸曲面，包围盒的角悬在空气里 → 接近 0。
    用来判断"能不能用六面平面中位数做精修"。
    """
    signs = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    corners = center + (signs * extents / 2.0) @ axes.T
    hit = 0
    for c in corners:
        if np.linalg.norm(pts - c, axis=1).min() <= radius:
            hit += 1
    return hit / 8.0


def refine_extents(pts, center, axes, extents, iters=4,
                   min_face_frac=0.15, flat_max=0.10):
    """
    用"六个面的平面位置"替代 min/max，消掉噪声带来的系统性偏大。

    原理：min/max 取的是极值点，噪声会把每个方向各推出去 ~3σ；
    而真正属于某个面的点，其在该轴的法向坐标围绕真实平面位置对称分布，
    取中位数就是无偏估计（方差还随点数下降）。
    对曲面（圆柱、球）这个假设不成立，所以先用 MAD 判断"这一面平不平"，
    不平就退回 min/max。
    """
    rel = (pts - center) @ axes
    for _ in range(iters):
        half = extents / 2.0
        targets = np.array([-half[0], half[0], -half[1], half[1], -half[2], half[2]])
        cols = np.array([0, 0, 1, 1, 2, 2])
        dist = np.abs(rel[:, cols] - targets[None, :])
        assign = np.argmin(dist, axis=1)
        counts = np.bincount(assign, minlength=6)
        thr = max(20, int(min_face_frac * counts.max()))
        lo, hi = np.empty(3), np.empty(3)
        for i in range(3):
            for k, sgn in ((0, -1), (1, 1)):
                fi = i * 2 + k
                m = assign == fi
                use_plane = counts[fi] >= thr
                if use_plane:
                    vals = rel[m, i]
                    mad = float(np.median(np.abs(vals - np.median(vals))))
                    if mad > flat_max * extents[i]:
                        use_plane = False        # 这一面不平（曲面），不能用中位数
                v = float(np.median(rel[m, i])) if use_plane else \
                    (float(rel[:, i].min()) if sgn < 0 else float(rel[:, i].max()))
                if sgn < 0:
                    lo[i] = v
                else:
                    hi[i] = v
        extents = hi - lo
        delta = (hi + lo) / 2.0
        center = center + axes @ delta
        rel = rel - delta
    return center, extents


def analyze_faces(ptsl, extents, tol, axis_names=("X", "Y", "Z"), asym_thr=0.25):
    """
    统计六个面各有多少点，并用"同一根轴两侧点数是否对等"判断遮挡。
    这样比拿绝对点数比阈值稳：细长物体的端面天然点数少，但两端对等。
    返回 (可见面数, 每面点数, 每根轴的不对称轴名列表)
    """
    half = extents / 2.0
    counts = {}
    asymmetric_axes = []
    for i, name in enumerate(axis_names):
        for sgn in (-1, 1):
            counts[(name, sgn)] = int((np.abs(ptsl[:, i] - sgn * half[i]) <= tol).sum())
        a, b = counts[(name, -1)], counts[(name, 1)]
        hi = max(a, b, 1)
        if min(a, b) / hi < asym_thr:
            asymmetric_axes.append(name)
    seen = 6 - len(asymmetric_axes)
    return seen, counts, asymmetric_axes


# ----------------------------------------------------------------- 主函数
def fit_obb(points, voxel=None, snap_deg=10.0, min_points=20, unit_name="mm",
            clean=True, refine=True):
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    pts = pts[np.isfinite(pts).all(axis=1)]
    res = {"ok": False, "reason": "", "warnings": [], "unit": unit_name, "quality": {}}

    if len(pts) < min_points:
        res["reason"] = f"点数不足（{len(pts)} < {min_points}）"
        return res

    diag = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
    if diag <= 0:
        res["reason"] = "所有点重合"
        return res

    spacing = estimate_spacing(pts)
    if voxel is None:
        voxel = max(2.0 * spacing, diag / 500.0, 1e-9)

    work = pts
    if clean:
        before = len(work)
        work = remove_sparse(work, radius=3.0 * max(spacing, 1e-9), min_count=2)
        if len(work) < min_points:
            work = pts
            res["warnings"].append("去噪后点太少，已改用原始点")
        elif len(work) < 0.5 * before:
            res["warnings"].append(f"去噪删掉了 {1 - len(work) / before:.0%} 的点，点云可能很稀疏")

    work_ds = voxel_downsample(work, voxel)

    center, axes, _eig = pca_axes(work_ds)
    axes_s, snapped, devs = snap_to_world(axes, snap_deg)

    def ext_along(ax):
        pr = (work_ds - center) @ ax
        lo, hi = pr.min(axis=0), pr.max(axis=0)
        return hi - lo, center + ax @ ((lo + hi) / 2.0)

    ext_p, c_p = ext_along(axes_s)
    ext_w, c_w = ext_along(np.eye(3))
    # 部分视角会让 PCA 朝向偏斜，而柜格里物品大多正放。
    # 把"PCA 朝向"和"世界轴"都试一遍，取体积更小的那个。
    if np.prod(ext_w) < np.prod(ext_p) * 0.98:
        axes_s, extents, new_center = np.eye(3), ext_w, c_w
        snapped, basis = True, "world"
    else:
        extents, new_center = ext_p, c_p
        basis = "world" if snapped else "pca"

    refined = False
    if refine:
        rel0 = (work - new_center) @ axes_s
        sigma_est = estimate_sigma(rel0, extents)
        rad = max(2.5 * spacing, 5.5 * sigma_est, 0.05 * float(np.min(extents)))
        support = corner_support(work, new_center, axes_s, extents, rad)
        if support >= 0.6:
            new_center, extents = refine_extents(work, new_center, axes_s, extents)
            refined = True
        else:
            res["warnings"].append(
                f"角点支撑仅 {support:.0%}，判定为非方块（曲面/球），"
                f"已跳过平面精修，改用极值（尺寸偏保守）")

    # ---- 质量 ----
    rel = (work - new_center) @ axes_s
    margin = max(3.0 * spacing, 0.02 * float(np.max(extents)))
    inside = np.all(np.abs(rel) <= (extents / 2.0) + margin, axis=1)
    inlier_ratio = float(inside.mean())
    if snapped:
        axis_names = ["XYZ"[int(np.argmax(np.abs(axes_s[:, i])))] for i in range(3)]
    else:
        axis_names = ["U", "V", "W"]
    seen, face_counts, asym_axes = analyze_faces(
        rel, extents, tol=max(1.5 * spacing, 0.01 * float(np.min(extents))),
        axis_names=axis_names)

    # ---- 角点与支撑面 ----
    signs = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    corners = new_center + (signs * extents / 2.0) @ axes_s.T

    # ---- 世界轴尺寸 ----
    dims_world, yaw = None, None
    if snapped:
        order = [int(np.argmax(np.abs(axes_s[:, i]))) for i in range(3)]
        dims_world = {a: float(extents[order.index(k)]) for k, a in enumerate("XYZ")}
    else:
        v = axes_s[:, 0] if abs(axes_s[2, 0]) < 0.5 else axes_s[:, 1]
        yaw = float(np.degrees(np.arctan2(v[1], v[0])))
        if yaw > 90:
            yaw -= 180
        elif yaw <= -90:
            yaw += 180

    # ---- 警告 ----
    if min(extents) < 3 * voxel:
        res["warnings"].append(
            f"最薄方向仅 {min(extents):.1f}{unit_name}，接近体素精度，该轴不可信")
    if asym_axes:
        res["warnings"].append(
            "{} 方向有一侧几乎没有点（可见面 {}/6），该方向尺寸靠边界推断，可能偏小"
            .format("/".join(asym_axes), seen))
    if inlier_ratio < 0.90:
        res["warnings"].append(f"内点率 {inlier_ratio:.0%}，点云里可能混入了别的物体")
    if not snapped:
        res["warnings"].append(f"未能吸附世界轴（偏转 {yaw:.1f}°），尺寸为局部轴长")

    res.update({
        "ok": True,
        "center": new_center,
        "axes": axes_s,
        "extents": extents,
        "dims_world": dims_world,
        "snapped": snapped,
        "yaw_deg": yaw,
        "corners": corners,
        "bottom_z": float(corners[:, 2].min()),
        "quality": {
            "n_points": int(len(pts)), "n_used": int(len(work)),
            "voxel": float(voxel), "spacing": spacing,
            "inlier_ratio": inlier_ratio, "sigma_est": sigma_est if refine else 0.0, "faces_seen": seen, "refined": refined, "asym_axes": asym_axes,
            "face_counts": face_counts, "axis_dev_deg": devs,
        },
    })
    return res


def fit_labeled(points, labels, **kw):
    """按标签分别拟合；-1 视为背景跳过。"""
    points = np.asarray(points, dtype=np.float64)
    labels = np.asarray(labels)
    return {int(lab): fit_obb(points[labels == lab], **kw)
            for lab in np.unique(labels) if lab >= 0}


def box_mesh(center, axes, extents):
    """
    由 OBB 参数生成 8 个角点和 12 个三角面（可直接写成 STL）。
    三角面索引沿用角点编号：signs 顺序 (-,-,-)(-,-,+)(-,+,-)...
    """
    signs = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    verts = center + (signs * extents / 2.0) @ axes.T
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
             (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = []
    for a, b, c, d in quads:
        tris += [(a, b, c), (a, c, d)]
    return verts, np.array(tris, dtype=int)


def save_stl(path, res, name="obb"):
    """把包围盒写成 ASCII STL，任何看图软件 / 切片软件都能打开。不需要 CAD。"""
    if not res.get("ok"):
        raise ValueError("结果不可用，无法导出")
    verts, tris = box_mesh(res["center"], res["axes"], res["extents"])
    with open(path, "w", encoding="ascii") as f:
        f.write(f"solid {name}\n")
        for a, b, c in tris:
            f.write("  facet normal 0 0 0\n    outer loop\n")
            for idx in (a, b, c):
                x, y, z = verts[idx]
                f.write(f"      vertex {x:.6f} {y:.6f} {z:.6f}\n")
            f.write("    endloop\n  endfacet\n")
        f.write(f"endsolid {name}\n")


def save_box_ply(path, res, per_edge=20):
    """
    把包围盒的 12 条棱采样成点云写出，用来和原始点云叠在一起看
    （CloudCompare / MeshLab 里同时载入两个文件即可）。
    """
    if not res.get("ok"):
        raise ValueError("结果不可用，无法导出")
    verts, _ = box_mesh(res["center"], res["axes"], res["extents"])
    edges = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3),
             (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]
    pts = []
    for a, b in edges:
        t = np.linspace(0, 1, per_edge)[:, None]
        pts.append(verts[a] * (1 - t) + verts[b] * t)
    cloud = np.vstack(pts)
    import ply_io
    ply_io.write_ply(path, cloud)


def largest_component(pts, voxel, min_voxels=10):
    """
    体素连通域取最大团（26 邻接），用来从整场景点云里粗分出主体物体。
    不需要 scipy / open3d。返回属于最大连通域的点。

    说明：这是"够用"的分群，不是分割算法。两个物体贴在一起会被连成一团，
    最终仍应以 B 方向的实例掩码为准。
    """
    if len(pts) < min_voxels:
        return pts
    keys = np.floor(pts / voxel).astype(np.int64)
    uniq, inv = np.unique(keys, axis=0, return_inverse=True)
    n = len(uniq)
    if n < min_voxels:
        return pts

    idx = {tuple(u): i for i, u in enumerate(uniq)}
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for v in uniq:
        i = idx[tuple(v)]
        for dx in (0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    if dx == 0 and (dy < 0 or (dy == 0 and dz <= 0)):
                        continue
                    j = idx.get((v[0] + dx, v[1] + dy, v[2] + dz))
                    if j is not None:
                        union(i, j)

    roots = np.array([find(i) for i in range(n)])
    # 每个连通域覆盖多少个原始点
    counts = np.bincount(roots[inv], minlength=n)
    best = int(np.argmax(counts))
    keep = roots[inv] == best
    return pts[keep]


def fit_axis_scale(ref_points, known_dims, snap_deg=10.0):
    """
    用"已知内径的柜格"标定点云的三个轴向尺度。
    ref_points：柜格点云；known_dims：(宽, 深, 高) 毫米，由卷尺实测（统筹保管）。
    返回 (sx, sy, sz)，把它们乘到物品的世界轴尺寸上即可校正。
    若柜格没吸附上世界轴，返回 None——不要硬用。
    """
    res = fit_obb(ref_points, snap_deg=snap_deg, refine=False)
    if not res.get("ok") or not res.get("snapped"):
        return None
    d = res["dims_world"]
    got = np.array([d["X"], d["Y"], d["Z"]], dtype=float)
    known = np.asarray(known_dims, dtype=float)
    if np.any(got <= 0):
        return None
    return known / got


def apply_axis_scale(res, scales):
    """把三轴尺度套到物品尺寸上，返回校正后的 {X,Y,Z}。"""
    if not res.get("ok") or not res.get("dims_world"):
        return None
    s = dict(zip("XYZ", np.asarray(scales, dtype=float)))
    return {k: float(res["dims_world"][k] * s[k]) for k in "XYZ"}


# ----------------------------------------------------------------- 输出
def summary(res, label="item"):
    if not res.get("ok"):
        return f"{label}: 失败 —— {res.get('reason')}"
    q = res["quality"]
    if res["snapped"] and res["dims_world"]:
        d = res["dims_world"]
        s = (f"{label}: {d['X']:.1f} × {d['Y']:.1f} × {d['Z']:.1f} "
             f"(宽×深×高, {res['unit']})，已对齐世界轴")
    else:
        e = np.sort(res["extents"])[::-1]
        s = (f"{label}: {e[0]:.1f} × {e[1]:.1f} × {e[2]:.1f} "
             f"(局部, {res['unit']})，偏转 {res['yaw_deg']:.1f}°")
    s += (f"｜点 {q['n_used']}｜内点 {q['inlier_ratio']:.0%}"
          f"｜可见面 {q['faces_seen']}/6")
    for w in res["warnings"]:
        s += f"\n    ⚠ {w}"
    return s
