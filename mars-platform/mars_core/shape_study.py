"""可复跑的非盒形样例。点集由解析曲面采样；两幅轮廓由几何图形生成，不是实拍或推理。"""

from __future__ import annotations

import numpy as np

from .catalog import NewCabinet, NewObject, add_object, new_cabinet
from .scan_surface import RegisteredScan, reconstruct
from .schemas import SceneItem, SceneState, SilhouetteSet
from .silhouettes import SIZE, pack_mask
from .stage_c_vlm import demo_attributes
from .stage_planner import compute_storage_plan


def pitcher_scan() -> RegisteredScan:
    """开放壶口、偏置流嘴、弧形提耳。只采表层，不给重建器传网格、法向或目标尺寸。"""
    z, phi = np.meshgrid(np.linspace(0, 173, 120), np.linspace(0, 2*np.pi, 208, endpoint=False), indexing="ij")
    # 圆腹收腰，左侧局部抬高为壶嘴。
    radius = np.interp(z, [0, 4, 17, 52, 85, 121, 148, 159, 170, 173],
                       [39, 43, 52, 57, 54, 42, 35, 37, 42, 43])
    spout = np.exp(-((phi - np.pi) / 0.32)**2) * np.clip((z - 148) / 25, 0, 1)**2
    neck = np.column_stack([v.ravel() for v in (
        (radius + 22 * spout) * np.cos(phi), radius * np.sin(phi), z + 9 * spout,
    )])
    t, a = np.meshgrid(np.linspace(0, np.pi, 130), np.linspace(0, np.pi * 2, 30, endpoint=False), indexing="ij")
    ear = np.column_stack([v.ravel() for v in (
        41 + (44 + 7*np.cos(a)) * np.sin(t) - 8*np.cos(t), 7*np.sin(a),
        105 + (45 + 7*np.cos(a)) * np.cos(t),
    )])
    points = np.concatenate((neck, ear)) + [118, 110, 4]
    return RegisteredScan(capture_id="synthetic_pitcher_v1", units="mm", coordinate_frame="cabinet_l25",
                          scale_mm_per_unit=1, points=points.round(4).tolist(), resolution=68)


def vase_outline() -> SilhouetteSet:
    row, col = np.indices((SIZE, SIZE))
    h = 234 - row
    r = np.interp(h, [0, 6, 12, 32, 54, 83, 109, 139, 175, 203, 214, 220],
                  [45, 47, 44, 61, 72, 77, 73, 58, 28, 24, 32, 33])
    return SilhouetteSet(method="revolve", front=pack_mask((abs(col - 127.5) < r) & (h >= 0) & (h <= 220)))


def wrench_outline() -> SilhouetteSet:
    row, col = np.indices((SIZE, SIZE))
    x = col - 128
    ring = x**2 + (row - 206)**2
    jaw = (x**2 + (row - 65)**2 <= 49**2) & ((abs(x) >= 24) | (row >= 70))
    handle = (row >= 83) & (row <= 193) & (abs(x) <= 13 + 0.002 * (row - 138)**2)
    front = (jaw | handle | (ring < 34**2)) & (ring > 15**2)
    side = (row >= 22) & (row < 240) & (abs(x) < np.where((row < 94) | (row > 187), 21, 13))
    return SilhouetteSet(method="dual", placement="broad_face_down", front=pack_mask(front), side=pack_mask(side))


def build_shape_study() -> SceneState:
    scene = new_cabinet(NewCabinet(title="直接建模 · 弧柄壶、花瓶与扳手", inner_mm=(475, 276, 260), board_mm=16))
    scene.scene_id = "scene_shape_study"
    scene.description = "合成单件点集和两种手量剪影的对照展示，不是实物测量或视觉推理。"
    scan = pitcher_scan()
    g = reconstruct(np.asarray(scan.points), "pitcher", "comp_01", synthetic=True, resolution=scan.resolution)
    g.capture_id = scan.capture_id
    g.input_scale_mm_per_unit = scan.scale_mm_per_unit
    g.rest_pose = "upright"
    g.color_hex = "#16878A"
    attrs = demo_attributes({"fields": {
        "name": {"value": "弧柄水壶"}, "category": {"value": "壶"}, "shape": {"value": "不规则"},
        "movable_or_open_direction": {"value": "无需开合"}, "no_stack_above": {"value": True},
        "orientation_constraint": {"value": "必须直立"}, "stable_poses": {"value": ["直立"]},
    }})
    scene.items.append(SceneItem(item_id="pitcher", geometry=g, attributes=attrs))
    for key, name, outline, dims, pos, color in (
        ("vase", "束颈花瓶", vase_outline(), (138, 138, 204), (270, 121), "#CC6943"),
        ("wrench", "两用扳手", wrench_outline(), (85, 22, 195), (230, 16), "#526F99"),
    ):
        item = add_object(scene, NewObject(
            name=name, outline=outline, color_hex=color, comp_id="comp_01", dims_mm=dims, left_front_mm=pos,
        ))
        item.item_id = item.geometry.item_id = key
        flat = key == "wrench"
        item.geometry.rest_pose = "flat" if flat else "upright"
        item.attributes = demo_attributes({"fields": {
            "name": {"value": name}, "category": {"value": "工具" if flat else "花瓶"},
            "shape": {"value": "扁平" if flat else "不规则"},
            "movable_or_open_direction": {"value": "无需开合"}, "no_stack_above": {"value": True},
            "orientation_constraint": {"value": "可任意朝向" if flat else "必须直立"},
            "stable_poses": {"value": ["平躺" if flat else "直立"]},
        }})
    scene.input_kind = "demo"
    scene.recon.model_name = "合成几何验证 · 非实拍"
    scene.pipeline_logs = [
        f"[弧柄水壶] {g.point_count} 个解析采样点 → {len(g.surface.triangles)} 个三角面。未输入类别、把手或尺寸。",
        "[束颈花瓶] 单幅剪影按近圆截面回转；[两用扳手] 两幅剪影取交集，贯穿孔来自正面遮罩。",
        "[限制] 合成几何，不验证真实配准、重力稳定或抓取。扳手宽面平放，头尾着板；规划只允许沿板面转向。",
    ]
    scene.plan = compute_storage_plan(scene.cabinet, scene.items)
    return scene
