"""可作底座的实际顶面，与物品本身能否放稳是两件事。坐标、面积、载荷分别用 mm、mm²、g。"""

from __future__ import annotations

import cv2
import numpy as np

from .object_models import item_mesh
from .poly import rotate_xy, within_polygon
from .schemas import SceneItem

DENIED = {
    "sprayer": "泵头需自由回弹，按完全弹起的最高点占位，取出使用",
    "bottle": "瓶肩与瓶盖不能作为平台", "can": "易拉环和薄壁罐顶不作支座",
    "mug": "杯口中空，不能用杯沿搭桥", "pouch": "软袋可变形，不能承托",
    "dryer": "外壳有弧面和突出握柄", "strip": "不要覆盖插孔、开关与线缆",
    "lidded_bin": "活动盖需能打开", "sphere": "滚动曲面没有可靠平顶",
    "spanner": "两端触地、握柄减薄，没有连续平顶",
    "chair": "座面保留给人使用，椅背不是台面", "suitcase": "拉杆、提手和脚轮不作固定支座",
    "lamp": "灯罩与活动灯臂不承重", "laptop": "屏幕和转轴不能受压",
}
# 仅对已知构造的硬平面提取承托区。任意三角网格/视觉外壳的“平顶”不是承重证据。
PLATFORMS = frozenset({"drawers", "archive", "rack", "desk", "workbench", "stool", "cart", "crate", "book", "case", "cylinder"})


SHELVES = {"rack": ("lower", "middle"), "workbench": ("lower",), "cart": ("lower",)}
LEVEL_NAMES = {"lower": "下层", "middle": "中层", "top": "顶面"}


def _top_polygon(item, *, local_z=None, mesh=None):
    """取同一连通片的水平顶面，核对实际三角形覆盖量，不能用跨孔凸包。"""
    mesh = mesh or item_mesh(item)
    if local_z is None:
        local_z = item.geometry.dims_mm[2] / 2
    pts = np.asarray(mesh.vertices_mm)
    faces = np.asarray(mesh.triangles)
    cap = faces[np.all(np.abs(pts[faces, 2] - local_z) < 1e-4, axis=1)]
    pieces = []
    for triangle in cap.tolist():
        group = set(triangle)
        connected = [part for part in pieces if group & part[0]]
        group_faces = [triangle]
        for part in connected:
            group.update(part[0])
            group_faces.extend(part[1])
            pieces.remove(part)
        pieces.append((group, group_faces))
    w, d, _ = item.geometry.dims_mm
    for ids, triangles in sorted(pieces, key=lambda part: -len(part[0])):
        xy = pts[sorted(ids), :2].astype(np.float32)
        hull = cv2.convexHull(xy)[:, 0, :]
        area = cv2.contourArea(hull)
        covered = sum(cv2.contourArea(pts[t, :2].astype(np.float32)) for t in triangles)
        if area >= .50 * w * d and abs(covered - area) < .0001 * area:
            return hull.astype(float).tolist()
    return []


def shelf_geometry(item):
    """从已知结构的真实板件读相对底高、净高与连续承托多边形。没有板件就没有层。"""
    g = item.geometry
    levels = SHELVES.get(g.profile)
    if not levels:
        return {}
    mesh = item_mesh(item)
    w, d, h = g.dims_mm
    vertices = np.asarray(mesh.vertices_mm)
    plates, start = [], 0
    for end in mesh.component_ends:
        component = vertices[start:end]
        start = end
        dx, dy, dz = np.ptp(component, axis=0)
        if dx >= .65*w and dy >= .65*d and dz < .22*h:
            plates.append((float(component[:, 2].min()), float(component[:, 2].max())))
    if len(plates) != len(levels) + 1:
        return {}
    plates.sort()
    result = {}
    for level, (_, top), (ceiling, _) in zip(levels, plates, plates[1:]):
        poly = _top_polygon(item, local_z=top, mesh=mesh)
        if poly and ceiling > top:
            result[level] = {"name": LEVEL_NAMES[level], "height_mm": top + h / 2,
                             "headroom_mm": ceiling - top, "polygon_mm": poly}
    return result


def check_limits(item):
    item.geometry.check_rack()
    if item.geometry.profile == "spanner":
        w, d, h = item.geometry.dims_mm
        if w <= d or h >= d:
            raise ValueError("扳手必须宽面平放，请按总长、最大头宽、厚度填写")
    if item.geometry.front_clearance_mm and (item.role != "furniture" or item.geometry.comp_id_before != "floor"):
        raise ValueError("只有原位家具可以指定正面留空距离")
    if item.level_groups:
        if item.role != "furniture" or item.geometry.profile not in PLATFORMS:
            raise ValueError("只有可承托的家具造型才能设定分层用途")
        if set(item.level_groups) - {"top", *SHELVES.get(item.geometry.profile, ())}:
            raise ValueError("家具没有对应层板，不能登记该层用途")
    if not item.shelf_limits_g:
        return
    if not set(item.shelf_limits_g) <= set(shelf_geometry(item)):
        raise ValueError("当前造型没有对应层板，不能登记该层承重")
    if not item.max_load_g or any(g > item.max_load_g for g in item.shelf_limits_g.values()):
        raise ValueError("必须登记总承重，单层上限不能超过整件总承重")
    if item.role != "furniture":
        raise ValueError("只有家具可以登记分层承重")


def height_above_base(item, level="top"):
    if level == "top":
        return item.geometry.dims_mm[2]
    layer = shelf_geometry(item).get(level)
    if not layer:
        raise ValueError("承托物上没有所选层板")
    return layer["height_mm"]


def top_info(item: SceneItem, rules=()):
    g = item.geometry
    confirmed = {r.constraint_type for r in rules if r.target_item_id == item.item_id
                 and r.source == "USER_CONFIRMED" and not r.conflict_note
                 and (r.constraint_type != "LID_CLEARANCE" or (r.value_mm or 0) > 0)}
    result = {"status": "forbidden", "polygon_mm": [], "max_load_g": item.max_load_g, "used_g": 0.0,
              "verified": g.support_verified, "clearance_mm": 0}
    if "NO_STACK_ABOVE" in confirmed:
        reason = "已确认规则禁止叠放"
    elif "LID_CLEARANCE" in confirmed or item.attributes.movable_or_open_direction.value == "向上开盖":
        reason = "上方需留出净空"
    elif item.role == "obstacle":
        reason = "障碍区不安排物品"
    elif g.profile in DENIED:
        reason = DENIED[g.profile]
    elif item.attributes.no_stack_above.value is True or item.max_load_g == 0:
        reason = "已标记上方不可压放"
    elif g.profile not in PLATFORMS:
        result["status"] = "pending"
        reason = "缺少已核实的连续平顶；不从轮廓猜承重"
    elif not (polygon := _top_polygon(item)):
        reason = "没有足够大的连续水平顶面"
    else:
        result["polygon_mm"] = polygon
        if (item.attributes.no_stack_above.value is not False or not g.support_verified
                or not item.max_load_g or item.review_status != "confirmed"):
            result["status"] = "pending"
            reason = "有平顶；还需确认承托、上限和物品记录"
        else:
            result["status"] = "eligible"
            reason = "平顶与承重已登记；须在边缘以内，逐层合计上方重量"
    result["reason"] = reason
    # 已核实能承重，但用户要求清空的家具顶面：仅用于核对既有上件能否卸下。
    if (result["status"] == "forbidden" and item.role == "furniture" and g.profile in PLATFORMS
            and item.review_status == "confirmed" and g.support_verified and item.max_load_g
            and "LID_CLEARANCE" not in confirmed and item.attributes.movable_or_open_direction.value != "向上开盖"
            and ("NO_STACK_ABOVE" in confirmed or item.attributes.no_stack_above.value is True)):
        result["unload_only_mm"] = _top_polygon(item)
    for level, layer in shelf_geometry(item).items():
        limit = item.shelf_limits_g.get(level)
        # 顶面禁叠不是禁用整座架子。层板各自核对，同时受整件总额限制。
        ready = (g.support_verified and item.review_status == "confirmed" and item.role == "furniture"
                 and limit and item.max_load_g and 0 < limit <= item.max_load_g)
        result.setdefault("shelves", {})[level] = {
            **layer, "status": "eligible" if ready else "pending", "max_load_g": limit,
            "reason": "已核实层板和限重" if ready else "未核对该层净高或承重，不自动放入",
            "used_g": 0., "before_g": 0.,
        }
    result["usable_levels"] = (["top"] if result["status"] == "eligible" else []) + [
        key for key, layer in result.get("shelves", {}).items() if layer["status"] == "eligible"]
    return result


def platform_xy(info, center, yaw):
    return [(center[0] + x, center[1] + y)
            for x, y in (rotate_xy(*p, yaw) for p in info["polygon_mm"])]


def supported_by(polygon, parts, margin):
    # 保守检查整个投影而非仅检查中心；不允许上件外壳探出台面。
    return bool(polygon) and all(within_polygon(polygon, xy, margin) for xy, _, _ in parts)
