"""视图与导出均使用轻量网格。包络先保留未减面输入，再覆盖低模，绝不靠缩小物品换空间。"""

from __future__ import annotations

from threading import Lock

import fast_simplification
import numpy as np

from .poly import fit_envelope
from .schemas import MeshSection, ObjectMesh

# 原生简化器内部使用共享缓冲。线程池内只串行这一小段，结果复制后再离开锁。
_LOCK = Lock()


def _topology(vertices, faces):
    """闭合、反向配对、Euler 数。只能检测这些离散不变量，不代表没有自交。"""
    edges = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2).astype(np.int64)
    count = len(vertices)
    forward = edges[:, 0] * count + edges[:, 1]
    reverse = edges[:, 1] * count + edges[:, 0]
    paired = np.unique(forward).size == len(forward) and np.array_equal(np.sort(forward), np.sort(reverse))
    return paired, count - len(faces) // 2


def _valid(original, xyz, faces):
    if len(faces) < 4 or not np.isfinite(xyz).all() or min(np.ptp(xyz, axis=0)) <= 1e-5:
        return False
    if _topology(xyz, faces) != original:
        return False
    tri = xyz[faces]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    return np.min(np.linalg.norm(cross, axis=1)) > 1e-9


def _guarded_replay(points, faces, target):
    """窄带网格的细孔容易在激进减面时粘连。仅重放满足局部 link 条件的边折叠。

    跳过不相邻的端点、共享邻居不为 2 的边以及四面体终态。保留未能安全收缩的局部，
    而非强求固定面数。以沿原边的二次误差最小点作为新顶点，避免离开局部凸包。
    """
    with _LOCK:
        _, _, collapses = fast_simplification.simplify(points, faces, target_count=target,
                                                       return_collapses=True, preserve_border=True)
        order = collapses.tolist()
    n = len(points)
    adjacent = [set() for _ in range(n)]
    for a, b, c in faces.tolist():
        adjacent[a].update((b, c))
        adjacent[b].update((a, c))
        adjacent[c].update((a, b))
    tri = points[faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals /= np.maximum(1e-20, np.linalg.norm(normals, axis=1)[:, None])
    planes = np.column_stack((normals, -np.einsum("ij,ij->i", tri[:, 0], normals)))
    terms = planes[:, :, None] * planes[:, None, :]
    quadric = np.zeros((n, 4, 4))
    for col in faces.T:
        np.add.at(quadric, col, terms)
    parent = np.arange(n)
    position = np.column_stack((points, np.ones(n)))
    for a, b in order:
        if b not in adjacent[a] or len(adjacent[a] & adjacent[b]) != 2:
            continue
        if len(adjacent[a]) == len(adjacent[b]) == 3:
            continue
        parent[b] = a
        for v in adjacent[b]:
            adjacent[v].discard(b)
            if v != a:
                adjacent[v].add(a)
                adjacent[a].add(v)
        adjacent[b].clear()
        quadric[a] += quadric[b]
        delta = position[b] - position[a]
        slope = delta @ quadric[a]
        curvature = slope @ delta
        ratio = min(1., max(0., -(slope @ position[a]) / curvature)) if curvature > 1e-10 else .5
        position[a] += delta * ratio
    while not np.array_equal(parent, parent[parent]):
        parent = parent[parent]
    mapped = parent[faces]
    mapped = mapped[np.all(mapped != np.roll(mapped, 1, axis=1), axis=1)]
    ids, flat = np.unique(mapped, return_inverse=True)
    return position[ids, :3], flat.reshape(-1, 3)


def _restore_contact(points, xyz, pitch):
    """仅对确有宽底平面的人工轮廓，在半格以内把简化误差投回原接触面。

    不把瓶底的孤立极点、手柄、扫描噪声或模型上其它悬空结构拍扁。
    """
    base = points[:, 2].min()
    foot = points[points[:, 2] <= base + 1e-5, :2]
    if len(foot) < 16:
        return
    tol = min(pitch * 0.5, np.ptp(points[:, 2]) * 0.035)
    for i in np.flatnonzero(xyz[:, 2] < base + tol):
        if np.min(np.sum((foot - xyz[i, :2]) ** 2, axis=1)) <= (2 * pitch)**2:
            xyz[i, 2] = base


def _simplify(points, faces, target, contact_pitch=None):
    if len(faces) <= target:
        return points, faces
    topo = _topology(points, faces)
    # 非闭合文件无法仅按 Euler 数断言孔洞保留，不将它交给盲目删面的路径。
    if not topo[0]:
        return points, faces
    low, high = points.min(0), points.max(0)
    for count, aggressiveness in ((target, 7), (target, 8), (target, None), (target * 2, None),
                                  (target * 3, 5)):
        if count >= len(faces):
            break
        if aggressiveness is None:
            vertices, reduced = _guarded_replay(points, faces, count)
        else:
            with _LOCK:
                vertices, reduced = fast_simplification.simplify(
                    points, faces, target_count=count, agg=aggressiveness, preserve_border=True)
                vertices, reduced = vertices.copy(), reduced.copy()
        if len(reduced) >= len(faces) or not len(vertices):
            continue
        # 限制误差和外接跨度漂移，保持同一件的物理尺寸和落板高度。
        span = np.ptp(vertices, axis=0)
        if np.any(np.abs(span / (high - low) - 1) > 0.07):
            continue
        xyz = low + (vertices - vertices.min(0)) / span * (high - low)
        xyz = xyz.round(6)
        if contact_pitch:
            _restore_contact(points, xyz, contact_pitch)
        if _valid(topo, xyz, reduced):
            return xyz, reduced
    return points, faces


def lightweight(mesh: ObjectMesh, dims, *, samples=None, budget=288) -> ObjectMesh:
    """点集及导入网格只有一个材质。多材质示意件由放样器直接按低分段构造。"""
    points = np.asarray(mesh.vertices_mm, dtype=np.float64)
    faces = np.asarray(mesh.triangles, dtype=np.int32)
    low, reduced = _simplify(points, faces, budget, mesh.pitch_mm if mesh.outline else None)
    mesh.detail_faces = len(faces)
    mesh.envelope = fit_envelope(low, reduced, dims=dims, extra=samples,
                                 details=(points, faces) if len(faces) != len(reduced) else None)
    if len(reduced) < len(faces):
        mesh.vertices_mm = [tuple(v) for v in low.tolist()]
        mesh.triangles = [tuple(v) for v in reduced.tolist()]
        mesh.sections = [MeshSection(material="body", faces=len(reduced))]
    elif len(faces) > budget:
        mesh.notes.append("未找到保留边配对与拓扑特征的减面结果，保留输入网格。")
    return mesh
