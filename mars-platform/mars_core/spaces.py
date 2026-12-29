"""无柜体的场景建档、原位修正与可复现的散落工作室示例。"""

from datetime import datetime
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .furnishings import FURNITURE, is_furniture
from .support import height_above_base
from .poly import envelope_for, placed_parts, rotate_xy
from .schemas import (ItemL2Geometry, OpenSpace, ReconMetadata, ScaleCalibration, SceneItem, SceneState,
                      Zone)
from .shape_study import wrench_outline
from .silhouettes import from_silhouettes
from .space_geometry import FLOOR, SpaceModel, chain_for
from .space_planner import compute_space_plan
from .stage_c_vlm import demo_attributes


class NewSpace(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=64)
    space: OpenSpace


def new_space(body):
    scene = SceneState(
        scene_id="space_" + uuid4().hex[:12], input_kind="manual", title=body.title,
        description="地面坐标 · 可从任意物品或家具开始，不需要先建柜体。用途分区是建议，留空区禁止占用。",
        created_at=datetime.now().isoformat(timespec="seconds"), space=body.space,
        recon=ReconMetadata(model_name="开放区域 · 人工记录", units="mm", n_views=0),
        calibration=ScaleCalibration(method="manual_mm", scale_mm_per_unit=1,
                                     calibration_edges_note="工作范围已是毫米，无模型标定或独立评分"),
    )
    scene.plan = compute_space_plan(scene)
    return scene


def _check_bounds(space, item):
    g = item.geometry
    parts = placed_parts(envelope_for(item), g.center_before_mm, g.yaw_deg)
    if any(x < -1e-5 or x > space.width_mm + 1e-5 or y < -1e-5 or y > space.depth_mm + 1e-5
           for xy, _, _ in parts for x, y in xy):
        raise ValueError("物品超出地面工作范围，请调整位置、方向或范围")


def update_pose(scene, target, patch, old_center, old_angle):
    """重新登记原位，而不是执行候选。整座台面校正时，上方实物跟随相同的刚体变换。"""
    g = target.geometry
    parent = patch.support_id if patch.support_id is not None else g.comp_id_before
    items = {it.item_id: it for it in scene.items}
    if parent != FLOOR and (is_furniture(target) or target.role == "obstacle"):
        raise ValueError("家具和障碍请记录在地面上，不能当作上件")
    if parent != FLOOR and (parent not in items or items[parent].inventory_status != "stored"):
        raise ValueError("指定的承托物不在场")
    g.support_level = patch.support_level or (g.support_level if g.comp_id_before == parent else "top")
    g.comp_id_before = parent
    if parent == FLOOR and g.support_level != "top":
        raise ValueError("地面没有分层")
    g.yaw_deg = (patch.yaw_deg if patch.yaw_deg is not None else old_angle) % 360
    z0 = 0
    if parent != FLOOR:
        base = items[parent].geometry
        z0 = (base.center_before_mm[2] - base.dims_mm[2] / 2
              + height_above_base(items[parent], g.support_level))
    g.center_before_mm = (*(patch.center_xy_mm or old_center[:2]), z0 + g.dims_mm[2] / 2)
    _check_bounds(scene.space, target)
    seen = set()

    def follow(k, prev, after, angle):
        if k in seen:
            raise ValueError("不能将物品放在自身或其上件上")
        seen.add(k)
        for sub in items.values():
            child = sub.geometry
            if child.comp_id_before != k:
                continue
            old = child.center_before_mm
            dx, dy = rotate_xy(old[0] - prev[0], old[1] - prev[1], angle)
            z = after[2] - items[k].geometry.dims_mm[2] / 2 + height_above_base(items[k], child.support_level)
            child.center_before_mm = (after[0] + dx, after[1] + dy, z + child.dims_mm[2] / 2)
            child.yaw_deg = (child.yaw_deg + angle) % 360
            _check_bounds(scene.space, sub)
            follow(sub.item_id, old, child.center_before_mm, angle)

    follow(target.item_id, old_center, g.center_before_mm, g.yaw_deg - old_angle)


def verify_location(scene, keys):
    """记录原位允许占用待清通道或未知承重，但不能穿插、悬空或虚构支座。"""
    m = SpaceModel(scene, scene.plan)
    involved = set(keys)
    for k in m.items:
        if involved.intersection(chain_for(k, m.initial)):
            involved.add(k)
    issues, _ = m.audit(m.initial, initial=True)
    for issue in issues:
        if involved.isdisjoint(issue["items"]):
            continue
        detail = " / ".join(m.names[k] for k in issue["items"])
        if issue["code"] in ("COLLISION", "FLOAT", "OVERHANG", "PARENT", "BOUNDARY", "LEVEL", "HEADROOM"):
            from .space_planner import ISSUES
            raise ValueError(ISSUES[issue["code"]] + "：" + detail)
        if issue["code"] == "SUPPORT":
            k, base = issue["items"]
            p, parent = m.initial[k], m.initial[base]
            if (p.bounds[2] <= parent.bounds[0] or p.bounds[0] >= parent.bounds[2]
                    or p.bounds[3] <= parent.bounds[1] or p.bounds[1] >= parent.bounds[3]):
                raise ValueError("物品没有落在所选承托物上：" + detail)


def build_studio():
    space = OpenSpace(width_mm=4300, depth_mm=3300, zones=[
        Zone(zone_id="read", name="学习区", groups=["学习办公"], rect_mm=(1160, 1740, 1760, 1410)),
        Zone(zone_id="fix", name="维修区", groups=["工具维修"], rect_mm=(2620, 80, 1600, 1390)),
        Zone(zone_id="tea", name="饮水区", groups=["饮水餐具"], rect_mm=(65, 2110, 995, 1100)),
        Zone(zone_id="care", name="清洁区", groups=["清洁护理"], rect_mm=(3020, 1570, 1200, 1640)),
        Zone(zone_id="store", name="行李区", groups=["行李储物"], rect_mm=(65, 65, 1730, 1090)),
        Zone(zone_id="path", name="通道", kind="keep_clear", rect_mm=(1850, 0, 700, 1680)),
    ])
    scene = new_space(NewSpace(title="开放工作室 · 散落物品", space=space))
    scene.scene_id = "scene_open_studio"
    scene.input_kind = "demo"
    scene.description = "合成演示 · 4.3 × 3.3 m。家具留在原位，散件按用途归到已有桌面、推车或地面分区。重量与上限为演示给定值。"
    scene.recon.model_name = "合成工作室 · 非实测"

    def add(key, profile, name, dims, xy, color, grams, *, group=None, load=None, base=FLOOR,
            high=False, movable=True, angle=0, surface=None, lower=None):
        bottom = 0
        if base != FLOOR:
            geom = next(it.geometry for it in scene.items if it.item_id == base)
            bottom = geom.center_before_mm[2] + geom.dims_mm[2] / 2
        flat = profile in {"laptop", "book", "strip"} or key == "wrench"
        pose = "flat" if flat else "side" if profile == "dryer" else "upright"
        values = {
            "name": name, "category": group, "shape": "扁平" if flat else "不规则",
            "no_stack_above": load is None,
            "movable_or_open_direction": {"sprayer": "取出后使用", "lidded_bin": "向上开盖"}.get(profile, "无需开合"),
            "orientation_constraint": "保持平放" if flat else "侧躺" if pose == "side" else "必须直立",
            "stable_poses": [{"upright": "直立", "flat": "平躺", "side": "侧躺"}[pose]],
        }
        attrs = demo_attributes({"fields": {k: {"value": v} for k, v in values.items()}})
        g = ItemL2Geometry(
            item_id=key, profile=profile, surface=surface, dims_mm=dims, comp_id_before=base,
            center_before_mm=(*xy, bottom + dims[2] / 2), yaw_deg=angle, color_hex=color, rest_pose=pose,
            access_frequency="high" if high else "medium", support_verified=load is not None,
            weight_class="heavy" if profile in {"desk", "workbench"} or (profile not in FURNITURE and grams >= 3000)
            else "light" if profile in FURNITURE or grams < 400 else "medium",
        )
        scene.items.append(SceneItem(item_id=key, geometry=g, attributes=attrs, movable=movable and profile not in FURNITURE, weight_g=grams,
                                     role="furniture" if profile in FURNITURE else "object", group=group,
                                     max_load_g=load, review_status="confirmed",
                                     shelf_limits_g={"lower": lower} if lower else {}))

    add("desk", "desk", "书桌", (1460, 715, 750), (2020, 2260), "#BE8655", 22000, load=25000, angle=-8)
    add("chair", "chair", "办公椅", (510, 530, 835), (710, 1640), "#2C7378", 5100, angle=-26)
    add("bench", "workbench", "维修工作台", (1120, 570, 850), (3350, 780), "#437B83", 27000, load=40000, angle=12, lower=5000)
    add("stand", "stool", "饮水边几", (490, 490, 500), (540, 2730), "#348387", 3600, load=7000)
    add("care_stand", "cart", "清洁推车", (795, 485, 652), (3920, 2430), "#588464", 6500, load=6000, angle=90, lower=2200)
    add("luggage", "suitcase", "旅行箱", (440, 285, 670), (1080, 630), "#CA6646", 7600, angle=-19)
    add("chest", "crate", "换季硬箱", (605, 410, 350), (3040, 2840), "#55779A", 6800, load=3000, angle=8)
    add("parts", "lidded_bin", "零件盒", (340, 255, 202), (2070, 520), "#287B76", 1800, angle=14)
    add("lamp", "lamp", "阅读台灯", (208, 256, 440), (1540, 2400), "#D77638", 750, base="desk")
    add("laptop", "laptop", "笔记本电脑", (350, 242, 24), (3990, 1390), "#40556F", 1560, high=True, angle=-23)
    add("manual", "book", "精装工具书", (339, 255, 55), (580, 515), "#CD7543", 1240,
        load=800, group="学习办公", angle=29)
    add("notebook", "book", "课堂笔记", (253, 176, 23), (3480, 865), "#CA9840", 360, base="bench", angle=-5)
    add("mug", "mug", "马克杯", (130, 98, 119), (2440, 2130), "#B04C31", 330, base="desk", high=True)
    add("water", "bottle", "饮用水", (92, 92, 255), (1420, 1300), "#568BAF", 660, group="饮水餐具")
    add("soap", "sprayer", "按压洗手液", (115, 78, 215), (335, 1000), "#28A199", 540, high=True)
    add("refill", "pouch", "清洁补充袋", (196, 106, 254), (2200, 1420), "#D3A23F", 760, angle=23)
    add("dryer", "dryer", "吹风机", (305, 244, 92), (3170, 1700), "#5086AA", 610, angle=12)
    add("strip", "strip", "维修插排", (344, 70, 43), (1650, 880), "#93A5AD", 440, angle=32)
    add("wrench", None, "两用扳手", (195, 85, 22), (2640, 1550), "#607587", 290, high=True, angle=17,
        surface=from_silhouettes(wrench_outline(), (85, 22, 195)))
    add("tape", "can", "清洁剂", (86, 86, 215), (840, 1030), "#3A8281", 345)
    add("archive", "crate", "文件箱", (370, 265, 218), (3920, 420), "#698C83", 3160)
    scene.pipeline_logs = [
        "[开放空间] 全部坐标相对于同一地面左前角，单位 mm，无封闭墙体或顶板。",
        "[输入] 低面造型与扳手双视图。假设推车脚轮已锁止；重量、承重和原位均为演示设定，不是照片识别或实测。",
        "[承托] 工作台下层上限 5000 g，推车下层上限 2200 g。各层还要合计总载荷，检查正面直取。",
        "[用途] 词表与人工分组；保留家具原位，不靠移动重家具来腾空通道。",
        "[范围] 复核终态和承托依赖，不保证现实搬运路径或临时停放空间。",
    ]
    scene.plan = compute_space_plan(scene)
    return scene


def build_shelf_study():
    """从随仓库提供的匿名合成盘点表复现带立柱及多层架的开放区域。"""
    from pathlib import Path
    from .space_sheet import prepare

    space = OpenSpace(width_mm=5700, depth_mm=4300, zones=[
        Zone(zone_id="walk", name="通道", kind="keep_clear", rect_mm=(2490, 0, 700, 4280)),
    ])
    root = new_space(NewSpace(title="开放工坊 · 原位分层收纳", space=space))
    root.scene_id = "scene_tiered_workroom"
    path = Path(__file__).resolve().parents[1] / "data" / "examples" / "open_inventory.csv"
    result, _ = prepare(root, path.read_text(encoding="utf-8"))
    result.input_kind = "demo"
    result.recon.model_name = "合成工坊 · 非实测"
    result.description = "合成盘点表 · 5.7 × 4.3 m。两座原位层架、绘图桌、推车与固定立柱。中下层分别核算限重与直取。"
    result.pipeline_logs = [
        "[来源] data/examples/open_inventory.csv 合成盘点，模型按造型生成。未运行图像识别或真实承重测试。",
        "[空间] 地面坐标 mm，人工留空区，工作区围绕原位家具自动生成。假设推车已可靠制动。",
        "[层板] 从组件提取平面、横梁与相邻板净高；层内不再二次叠放。单层上限不替代整架总上限。",
        "[范围] 检查层内物品沿家具正面直线取放的一段路径，不保证手部可达、连续搬运路径或实际安全。",
    ]
    for it in result.items:
        it.attributes.model_used = "合成盘点 · 未调用 VLM"
    return result

def build_shared_stations():
    """有两件重家具贴邻，架顶须清空；中、下层各收一组，固定抽屉前留空。"""
    from pathlib import Path
    from .space_sheet import prepare

    space = OpenSpace(width_mm=3800, depth_mm=3000, zones=[
        Zone(zone_id="walk", name="通道", kind="keep_clear", rect_mm=(1160, 0, 640, 1630)),
    ])
    root = new_space(NewSpace(title="共享工位 · 同架分组与顶面留空", space=space))
    root.scene_id = "scene_shared_stations"
    path = Path(__file__).resolve().parents[1] / "data" / "examples" / "fixed_stations.csv"
    result, _ = prepare(root, path.read_text(encoding="utf-8"))
    result.input_kind = "demo"
    result.recon.model_name = "合成共享工位 · 非实测"
    result.description = "合成盘点表 · 3.8 × 3 m。保留两件家具的贴邻界面和阅读桌的 88° 朝向；清空架顶和抽屉前方。"
    result.pipeline_logs = [
        "[来源] data/examples/fixed_stations.csv。合成场景，未识别实物；量测栏、重量和限重均为预设示例。",
        "[位置] 原位家具相邻但不穿插；抽屉前留 520 mm。右侧阅读桌原始角度为 88°。",
        "[层板] 用给定板面离地高度 120、485 和等板厚 18 mm 实例化网格；上层腾空，中层归档，下层放工具。",
        "[范围] 不假定抽屉内部可用；未评价连续路径、材质、人手可达性或实际承载。",
    ]
    for it in result.items:
        it.attributes.model_used = "合成盘点 · 未调用 VLM"
    return result
