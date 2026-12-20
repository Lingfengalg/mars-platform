"""开放地面或单格建档，接收手量建模、外部网格和已对齐的毫米点集。"""

from datetime import datetime
from uuid import uuid4
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .low_poly import lightweight
from .furnishings import FURNITURE, STRUCTURAL, furniture_name
from .model_files import MeshFile, from_file
from .silhouettes import from_silhouettes
from .scan_surface import RegisteredScan, reconstruct
from .schemas import (
    CabinetL25Param, CompartmentL25, Coordinate, Dims, ItemL2Geometry, ItemVlmAttributes, Length,
    Level, LevelGroups, ShelfLimits, NonNegative, Point, Profile, RackMeasurements, ReconMetadata, SilhouetteSet, ScaleCalibration, SceneItem, SceneState, VlmField,
)
from .stage_planner import compute_storage_plan
from .support import check_limits, height_above_base


class NewCabinet(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=64)
    inner_mm: Dims
    board_mm: float = Field(gt=0, le=100, strict=True, allow_inf_nan=False)


class NewObject(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=64)
    role: Literal["object", "furniture", "obstacle"] | None = None
    group: str | None = Field(default=None, min_length=1, max_length=24)
    weight_g: Length | None = None
    max_load_g: NonNegative | None = None
    support_verified: bool = False
    reserve_top: bool = False
    rack_mm: RackMeasurements | None = None
    front_clearance_mm: NonNegative = Field(default=0, le=10000)
    support_level: Level = "top"
    shelf_limits_g: ShelfLimits = Field(default_factory=dict)
    level_groups: LevelGroups = Field(default_factory=dict)
    yaw_deg: Coordinate = 0
    comp_id: str
    color_hex: str = Field(default="#2B8491", pattern=r"^#[0-9a-fA-F]{6}$")
    profile: Profile | None = None
    dims_mm: Dims | None = None
    center_before_mm: Point | None = None
    center_xy_mm: tuple[NonNegative, NonNegative] | None = None
    scan: RegisteredScan | None = None
    asset: MeshFile | None = None
    outline: SilhouetteSet | None = None
    left_front_mm: tuple[NonNegative, NonNegative] | None = None


def new_cabinet(body: NewCabinet) -> SceneState:
    w, d, h = body.inner_mm
    if min(w, d, h) < 20 or max(w, d, h) > 10000:
        raise ValueError("柜格各轴需在 20–10000 mm 内")
    t = body.board_mm
    cab = CabinetL25Param(
        units="mm", outer_width_x=w + 2*t, outer_depth_y=d + t, outer_height_z=h + 2*t,
        board_thickness_mm=t, compartments=[CompartmentL25(
            comp_id="comp_01", label="主柜格", inner_width_x=w, inner_depth_y=d,
            clear_height_z=h, shelf_z_bottom=0, shelf_z_top=h, back_wall_observed=False,
        )],
    )
    return SceneState(
        scene_id="cab_" + uuid4().hex[:12], input_kind="manual", title=body.title,
        description="单格手量。可添加含突出件的参数外形，或导入本柜已分件的毫米点集。",
        created_at=datetime.now().isoformat(timespec="seconds"),
        recon=ReconMetadata(model_name="人工登记", units="mm", n_views=0),
        calibration=ScaleCalibration(method="manual_mm", scale_mm_per_unit=1,
                                     calibration_edges_note="已是毫米；无模型标定或独立评分"),
        cabinet=cab, plan=compute_storage_plan(cab, []),
    )


def add_object(scene: SceneState, body: NewObject) -> SceneItem:
    """单件建档；校验失败不能把半条记录留在调用者的场景中。"""
    item = build_object(scene, body)
    scene.items.append(item)
    if scene.space:
        from .spaces import verify_location
        try:
            verify_location(scene, [item.item_id])
        except ValueError:
            scene.items.pop()
            raise
    if body.scan or body.asset or scene.input_kind != "manual":
        scene.input_kind = "mixed"
    return item


def build_object(scene: SceneState, body: NewObject, key: str | None = None) -> SceneItem:
    """仅构造局部模型。整批建档时由调用者在提交前校验所有姿态。"""
    if not scene.space and (body.front_clearance_mm or body.rack_mm or body.reserve_top or body.level_groups):
        raise ValueError("原位家具的量测和操作区仅用于开放空间")
    if body.support_level != "top" and (not scene.space or body.comp_id == "floor"):
        raise ValueError("必须选择现有家具才能指定层板")
    if scene.space:
        z0 = 0
        if body.comp_id != "floor":
            base = next((it for it in scene.items
                         if it.item_id == body.comp_id and it.inventory_status == "stored"), None)
            if not base:
                raise ValueError("承托物不在当前空间")
            z0 = (base.geometry.center_before_mm[2] - base.geometry.dims_mm[2] / 2
                  + height_above_base(base, body.support_level))
    else:
        comp = next((c for c in scene.cabinet.compartments if c.comp_id == body.comp_id), None)
        if comp is None:
            raise ValueError("目标柜格不存在")
        if body.yaw_deg:
            raise ValueError("柜体手量录入只接受正向尺寸")
        z0 = comp.shelf_z_bottom
    key = key or "obj_" + uuid4().hex[:12]
    if sum(x is not None for x in (body.scan, body.profile, body.outline, body.asset)) != 1:
        raise ValueError("请选择且只选择一种建模方式")
    if body.scan is not None:
        if body.dims_mm or body.center_before_mm or body.left_front_mm or body.center_xy_mm:
            raise ValueError("点集提面不能混入模板轮廓、尺寸和中心")
        scan = body.scan
        if scan.coordinate_frame != ("floor_xyz" if scene.space else "cabinet_l25") or body.yaw_deg:
            raise ValueError("点集必须使用当前空间的坐标系，不可重复添加转角")
        for other in scene.items:
            g = other.geometry
            if g.capture_id and (g.capture_id != scan.capture_id or g.input_scale_mm_per_unit != scan.scale_mm_per_unit):
                raise ValueError("点集的采集批次或标定比例不同，请新建场景")
        geom = reconstruct(np.asarray(scan.points), key, body.comp_id, resolution=scan.resolution)
        geom.capture_id = scan.capture_id
        geom.input_scale_mm_per_unit = scan.scale_mm_per_unit
    else:
        dims = body.dims_mm
        surface = None
        if body.asset:
            if dims:
                raise ValueError("三维文件按声明的模型单位读取，请勿覆盖尺寸")
            surface, dims = from_file(body.asset)
            surface = lightweight(surface, dims, budget=640)
        elif dims is None:
            raise ValueError("请给出包含突出部件的毫米外包络")
        elif body.outline:
            surface = from_silhouettes(body.outline, dims)
            if body.outline.placement == "broad_face_down":
                dims = dims[2], dims[0], dims[1]
        if sum(v is not None for v in (body.center_before_mm, body.left_front_mm, body.center_xy_mm)) != 1:
            raise ValueError("请提供原位中心或距左壁、前沿的距离，不能同时给出")
        center = body.center_before_mm
        if body.center_xy_mm is not None:
            if not scene.space:
                raise ValueError("以地面中心坐标建档需要开放空间")
            center = (*body.center_xy_mm, z0 + dims[2] / 2)
        if body.left_front_mm is not None:
            left, front = body.left_front_mm
            center = left + dims[0] / 2, front + dims[1] / 2, z0 + dims[2] / 2
        geom = ItemL2Geometry(
            item_id=key, profile=body.profile, surface=surface, comp_id_before=body.comp_id,
            center_before_mm=center, dims_mm=dims, unreliable_axes=["X", "Y", "Z"] if body.asset else [],
        )
    if min(geom.dims_mm) < 1 or max(geom.dims_mm) > 10000:
        raise ValueError("物品尺寸超出建模范围")
    x, y, z = geom.center_before_mm
    if scene.space:
        geom.yaw_deg = body.yaw_deg % 360
        if abs(z - z0 - geom.dims_mm[2] / 2) > (max(5, (geom.surface.pitch_mm or 0) * 2) if body.scan else .05):
            raise ValueError("物品未落在所选支撑面上，请核对地面坐标和底高")
        geom.center_before_mm = x, y, z0 + geom.dims_mm[2] / 2
    elif not (0 <= x <= comp.inner_width_x and 0 <= y <= comp.inner_depth_y
            and comp.shelf_z_bottom <= z <= comp.shelf_z_top):
        raise ValueError("物品中心不在目标柜格内，请检查单位与 L2.5 变换")
    if body.outline:
        geom.rest_pose = "flat" if body.outline.placement == "broad_face_down" else "upright"
    if body.asset and body.asset.placement == "broad_face_down":
        geom.rest_pose = "flat"
    if body.profile:
        geom.rest_pose = ("side" if body.profile == "dryer" else "flat" if body.profile in {"book", "strip", "laptop", "spanner"}
                          else "unknown" if body.profile == "sphere" else "upright")
    by_name, heavy_name = furniture_name(body.name)
    if body.profile in STRUCTURAL or heavy_name:
        geom.weight_class = "heavy"
    geom.color_hex = body.color_hex
    geom.support_level = body.support_level
    geom.rack_mm = body.rack_mm
    geom.front_clearance_mm = body.front_clearance_mm
    geom.check_rack()
    attrs = ItemVlmAttributes(
        name=VlmField(value=body.name, evidence="手工登记", source_type="user"),
        category=VlmField(), shape=VlmField(), movable_or_open_direction=VlmField(),
        no_stack_above=VlmField(), orientation_constraint=VlmField(),
        stable_poses=VlmField(), center_of_mass_hint=VlmField(),
        review_fields=["movable_or_open_direction", "no_stack_above", "orientation_constraint", "stable_poses"],
        model_used="新建草稿 · 未调用 VLM",
    )
    def by_model(value):
        return VlmField(value=value, evidence="依据所选造型，需人工核对", source_type="model_inferred")

    if body.profile:
        from .support import DENIED
        shape = {"sphere": "球状", "can": "圆柱", "cylinder": "圆柱", "case": "长方体", "crate": "长方体"}
        attrs.shape = by_model(shape.get(body.profile, "扁平" if geom.rest_pose == "flat" else "不规则"))
        if body.profile in DENIED:
            attrs.no_stack_above = by_model(True)
        if body.profile == "sprayer":
            attrs.movable_or_open_direction = by_model("取出后使用")
        elif body.profile == "lidded_bin":
            attrs.movable_or_open_direction = by_model("向上开盖")
        elif body.profile in FURNITURE or body.profile in {"book", "can", "mug", "strip", "dryer", "spanner", "archive"}:
            attrs.movable_or_open_direction = by_model("无需开合")
    if geom.rest_pose != "unknown":
        attrs.orientation_constraint = by_model({"upright": "必须直立", "flat": "保持平放", "side": "侧躺"}[geom.rest_pose])
        attrs.stable_poses = by_model([{"upright": "直立", "flat": "平躺", "side": "侧躺"}[geom.rest_pose]])
    if body.support_verified:
        from .support import PLATFORMS
        if body.profile not in PLATFORMS or not body.max_load_g:
            raise ValueError("核对承托需要支持的平顶造型和正的载荷上限")
        geom.support_verified = True
        attrs.no_stack_above = VlmField(value=False, source_type="user", evidence="已核对顶面承托")
    if body.reserve_top:
        attrs.no_stack_above = VlmField(value=True, source_type="user", evidence="要求顶面留空")
    if body.profile in FURNITURE and body.role == "object":
        raise ValueError("家具造型不能按一般散件搬动，请登记为家具或固定障碍")
    role = body.role or ("furniture" if body.profile in FURNITURE or by_name else "object")
    if by_name and role == "object":
        role = "furniture"
    if role in {"furniture", "obstacle"} and scene.space and body.comp_id != "floor":
        raise ValueError("家具和障碍请记录在地面上，不能当作上件")
    item = SceneItem(item_id=key, geometry=geom, attributes=attrs, weight_g=body.weight_g, group=body.group,
                     max_load_g=body.max_load_g, role=role, shelf_limits_g=body.shelf_limits_g,
                     level_groups=body.level_groups,
                     movable=role == "object" and body.profile not in FURNITURE)
    check_limits(item)
    return item
