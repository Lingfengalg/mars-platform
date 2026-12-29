"""几何落板检查。只用于排除明显不可靠的自由放置，并不替代重心、支架和材料实测。"""

from __future__ import annotations

import cv2
import numpy as np


def centroid(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray | None:
    """以有向四面体体积求均质近似；多部件相交、内部载荷会使该近似失准。"""
    origin = (vertices.min(0) + vertices.max(0)) * 0.5
    tri = vertices[faces] - origin
    six_v = np.einsum("ij,ij->i", np.cross(tri[:, 0], tri[:, 1]), tri[:, 2])
    volume = six_v.sum()
    if abs(volume) < 1e-10:
        return None
    center = (tri.sum(1) * six_v[:, None]).sum(0) / (4 * volume) + origin
    if np.any(center < vertices.min(0)) or np.any(center > vertices.max(0)):
        return None
    return center


def _basis(up):
    x = np.array([1., 0., 0.]) if abs(up[0]) < 0.95 else np.array([0., 1., 0.])
    x -= np.dot(up, x) * up
    x /= np.linalg.norm(x)
    return np.stack([x, np.cross(up, x), up])


def settle_side(vertices, faces, up=(0., -1., 0.)):
    """从指定宽面开始，局部降低均质几何中心到支撑平面的高度。只对模板或明确选择的文件调用。

    不自动扭转相机实测坐标、固定件或要求直立的物品。所得接触仍由独立下游检查。
    """
    points = np.asarray(vertices, dtype=float)
    center = centroid(points, np.asarray(faces))
    if center is None:
        raise ValueError("无法估计模型中心，需指定可靠的底面")
    shifted = points - center
    initial = np.asarray(up, dtype=float)
    normal = initial.copy()
    angle, step = np.arange(16) * np.pi / 8, 0.14
    tangent = np.stack([np.cos(angle), np.sin(angle)], axis=1)
    for _ in range(100):
        changes = (tangent @ _basis(normal)[:2]) * step
        directions = np.vstack((normal, normal + changes))
        directions /= np.linalg.norm(directions, axis=1)[:, None]
        heights = (-shifted @ directions.T).max(axis=0)
        heights[directions @ initial < 0.82] = np.inf
        best = int(heights.argmin())
        normal = directions[best]
        if best == 0:
            step *= 0.42
            if step < 1e-9:
                break
    return shifted @ _basis(normal).T


def contact_patch(vertices, faces, tolerance_mm=0.2):
    """取真实网格最低层的接触点凸包；不使用外包络底矩形冒充支撑区域。"""
    xyz = np.asarray(vertices, dtype=np.float64)
    indices = np.asarray(faces, dtype=int)
    bottom = float(xyz[:, 2].min())
    near = xyz[xyz[:, 2] <= bottom + tolerance_mm, :2]
    hull = cv2.convexHull(near.astype(np.float32))[:, 0, :]
    center = centroid(xyz, indices)
    area = cv2.contourArea(hull)
    margin = None
    if center is not None and len(hull) >= 3 and area > 0:
        margin = cv2.pointPolygonTest(hull, (float(center[0]), float(center[1])), True)
    return {
        "bottom_mm": round(bottom, 5), "tolerance_mm": round(tolerance_mm, 3),
        "n_contact": len(near), "area_mm2": round(float(area), 3),
        "hull_mm": np.round(hull.astype(float), 3).tolist(),
        "centroid_mm": None if center is None else np.round(center, 3).tolist(),
        "margin_mm": None if margin is None else round(margin, 3),
    }


def check_resting_pose(item) -> dict:
    """检测自由落板的滚动、点/线接触、窄边竖放和明显倾覆风险。未建模的旧记录不虚构接触面。"""
    from .object_models import item_mesh
    g = item.geometry
    if not g.profile and not g.surface:
        return {"status": "UNMODELED", "pose": "unknown"}
    mesh = item_mesh(item)
    scan = mesh.sample_count > 0
    w, d, h = g.dims_mm
    tolerance = min(2., mesh.pitch_mm * 0.45) if scan else min(0.2, h * 0.005)
    patch = contact_patch(mesh.vertices_mm, mesh.triangles, tolerance)
    pose = g.rest_pose
    if pose == "unknown":
        if mesh.outline and mesh.outline.placement == "broad_face_down":
            pose = "flat"
        elif g.profile in {"book", "strip", "dryer", "spanner"}:
            pose = "side" if g.profile == "dryer" else "flat"
        elif g.profile in {"mug", "sprayer", "bottle", "can", "lidded_bin"}:
            pose = "upright"
    result = {**patch, "status": "CONTACT", "pose": pose, "basis": "uniform_geometry"}
    margin = patch["margin_mm"]
    stable = item.attributes.stable_poses.value
    only_flat = isinstance(stable, list) and bool(stable) and all(pose == "平躺" for pose in stable)
    rigid_flat = pose == "flat" or only_flat or item.attributes.shape.value == "扁平"
    if g.profile == "spanner" and (h >= d or w <= d or pose != "flat"):
        result.update(status="UNSTABLE", reason="EDGE_STANDING")
    elif g.profile == "sphere" or item.attributes.shape.value == "球状":
        result.update(status="UNSTABLE", reason="ROLLING")
    elif pose in ("side", "flat") and item.attributes.orientation_constraint.value == "必须直立":
        result.update(status="UNSTABLE", reason="POSE_CONFLICT")
    elif (rigid_flat and h > min(w, d) * 1.1) or (h > 6 * min(w, d) and pose not in ("flat", "side")):
        result.update(status="UNSTABLE", reason="EDGE_STANDING")
    elif scan:
        # 窄带的底面和几何中心并非真实底面和重心；只作提示，不输出肯定判断。
        result.update(status="CHECK", reason="OBSERVED_BASE_UNKNOWN")
    elif abs(patch["bottom_mm"] + h / 2) > max(0.05, tolerance):
        result.update(status="UNSTABLE", reason="FLOATING_MESH")
    elif patch["area_mm2"] < 0.01:
        result.update(status="UNSTABLE", reason="NO_SUPPORT_PATCH")
    elif margin is None:
        result.update(status="CHECK", reason="CENTER_UNKNOWN")
    elif margin <= 0:
        result.update(status="UNSTABLE", reason="TIPPING")
    elif margin < h * 0.05:
        result.update(status="CHECK", reason="SLIM_MARGIN")
    elif mesh.source == "asset":
        result.update(status="CHECK", reason="ASSET_MASS_UNKNOWN")
    return result
