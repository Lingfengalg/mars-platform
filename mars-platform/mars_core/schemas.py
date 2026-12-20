"""
MARS 全链路统一数据契约（严格对齐 2026-12-13 六大跨模块接口规范）。
所有空间尺寸一律采用毫米（mm）。X 向右，Y 向内，Z 向上；
开放空间原点为地面工作范围左前角，柜体原点为底层内腔前左底角。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


Length = Annotated[float, Field(gt=0, allow_inf_nan=False, strict=True)]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False, strict=True)]
Coordinate = Annotated[float, Field(allow_inf_nan=False, strict=True)]
Dims = tuple[Length, Length, Length]
Point = tuple[Coordinate, Coordinate, Coordinate]
Level = Literal["top", "middle", "lower"]
ShelfLimits = dict[Literal["middle", "lower"], Length]
LevelGroups = dict[Level, Annotated[str, Field(min_length=1, max_length=24, pattern=r"^\S(?:.*\S)?$")]]
Profile = Literal[
    "case", "lidded_bin", "book", "mug", "sprayer", "dryer", "strip",
    "bottle", "can", "sphere", "pouch", "cylinder",
    "desk", "workbench", "chair", "stool", "cart", "rack", "laptop", "lamp", "suitcase", "crate",
    "drawers", "archive", "spanner",
]


class Prism(BaseModel):
    """局部、逆时针凸多边形在指定高度区间的扫掠体。"""
    xy: list[tuple[Coordinate, Coordinate]] = Field(min_length=3, max_length=24)
    z0: Coordinate
    z1: Coordinate


class PolyEnvelope(BaseModel):
    parts: list[Prism] = Field(min_length=1, max_length=24)
    basis: Literal["surface", "components", "profile", "legacy_dimensions", "guard"]
    volume_mm3: Length
    box_mm3: Length
    facets: int = Field(gt=0)


class MeshSection(BaseModel):
    material: Literal["body", "rim", "light", "dark", "metal", "switch", "rubber", "wood", "fabric", "screen"]
    faces: int = Field(gt=0)


class SilhouetteSet(BaseModel):
    """256² bit mask with the top row first. Images and metadata are not stored."""
    model_config = ConfigDict(extra="forbid")
    method: Literal["extrude", "dual", "revolve"]
    placement: Literal["as_drawn", "broad_face_down"] = "as_drawn"
    front: str = Field(min_length=10924, max_length=10924)
    side: str | None = Field(default=None, min_length=10924, max_length=10924)

    @model_validator(mode="after")
    def side_view(self):
        if (self.method == "dual") != (self.side is not None):
            raise ValueError("双视图需同时提供正视和右视轮廓，其他方式只需正视图")
        return self


class ObjectMesh(BaseModel):
    """局部坐标与柜体系同向，原点为物品包络中心。三角形按材质段依次存放。"""
    model_config = ConfigDict(extra="forbid")
    units: Literal["mm"] = "mm"
    source: Literal["parametric", "point_surface", "synthetic_point_surface", "asset", "silhouette"]
    vertices_mm: list[Point] = Field(min_length=3, max_length=24000)
    triangles: list[tuple[int, int, int]] = Field(min_length=1, max_length=48000)
    sections: list[MeshSection]
    detail_faces: int = Field(default=0, ge=0)
    envelope: PolyEnvelope | None = None
    component_ends: list[int] = Field(default_factory=list)
    sample_count: int = Field(default=0, ge=0)
    pitch_mm: Length | None = None
    notes: list[str] = Field(default_factory=list)
    # 局部、未平滑的原始采样预览，非完整输入；只作为复核证据，不参与第二次拟合。
    preview_mm: list[Point] = Field(default_factory=list, max_length=4096)
    observed_span_mm: Dims | None = None
    source_digest: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    outline: SilhouetteSet | None = None

    @model_validator(mode="after")
    def check_topology(self):
        n = len(self.vertices_mm)
        if bool(self.outline) != (self.source == "silhouette"):
            raise ValueError("请保留原始轮廓与投影假设")
        if len(self.preview_mm) > self.sample_count:
            raise ValueError("采样预览不能超过输入点数")
        if sum(s.faces for s in self.sections) != len(self.triangles):
            raise ValueError("材质段与面数不一致")
        if any(min(t) < 0 or max(t) >= n or len(set(t)) < 3 for t in self.triangles):
            raise ValueError("网格索引越界或退化")
        return self


class CameraSpec(BaseModel):
    view_id: str
    image_path: str
    orig_wh: tuple[int, int]
    model_wh: tuple[int, int]
    crop_xyxy_in_orig: tuple[float, float, float, float]
    fx: float = 0.0
    fy: float = 0.0
    cx: float = 0.0
    cy: float = 0.0
    cam_pos_cab_mm: tuple[float, float, float] = (440.0, -780.0, 380.0)
    cam_target_cab_mm: tuple[float, float, float] = (440.0, 160.0, 355.0)


class ReconMetadata(BaseModel):
    model_name: str
    units: Literal["relative", "mm"] = "relative"
    use_ray_pose: bool | None = None
    n_views: int = 8
    n_points_raw: int = 0
    n_points_filtered: int = 0
    sky_filter_removed_pct: float = 0.0
    runtime_s: float = 0.0
    vram_gb: float = 0.0
    source_run_dir: str | None = None


class VerificationEdge(BaseModel):
    name: str
    axis: Literal["X", "Y", "Z"]
    gt_mm: float
    pred_mm: float
    abs_err_mm: float
    rel_err_pct: float
    passed: bool


class ScaleCalibration(BaseModel):
    method: Literal["tri_arm_3d", "a4_2d", "manual_mm"] = "a4_2d"
    scale_mm_per_unit: Length
    s_x: Length | None = None
    s_y: Length | None = None
    s_z: Length | None = None
    anisotropy_pct: NonNegative | None = None
    anisotropy_alert: bool = False
    calibration_edges_note: str = "标定边与验算边严格分离"
    mae_mm: float | None = None
    max_abs_err_mm: float | None = None
    rmse_mm: float | None = None
    mre_pct: float | None = None
    pass_rate_2pct: float | None = None
    independent_checks: list[VerificationEdge] = Field(default_factory=list)


class CompartmentL25(BaseModel):
    comp_id: str
    label: str
    inner_width_x: float
    inner_depth_y: float
    clear_height_z: float
    shelf_z_bottom: float
    shelf_z_top: float
    plane_rmse_mm: dict[str, float] = Field(default_factory=dict)
    back_wall_observed: bool = True
    confidence_warning: str | None = None


class CabinetL25Param(BaseModel):
    cabinet_id: str = "cabinet_01"
    units: Literal["mm"] = "mm"
    coord_frame: str = "X=向右(内宽), Y=向内(内深), Z=向上(净高), 原点=底层内腔前左底角"
    outer_width_x: float
    outer_depth_y: float
    outer_height_z: float
    board_thickness_mm: float = 20.0
    tilt_corrected_deg: float = 0.0
    compartments: list[CompartmentL25]


class VlmField(BaseModel):
    value: Any = None
    evidence: str = ""
    source_type: Literal["photo_visible", "model_inferred", "unknown", "demo", "user"] = "unknown"


class ItemVlmAttributes(BaseModel):
    name: VlmField
    category: VlmField
    shape: VlmField
    movable_or_open_direction: VlmField
    no_stack_above: VlmField
    orientation_constraint: VlmField
    stable_poses: VlmField
    center_of_mass_hint: VlmField
    unknown_reason: dict[str, str] = Field(default_factory=dict)
    notes: str = ""
    model_used: str = "未运行 VLM"
    vote_runs: int = 0
    review_fields: list[str] = Field(default_factory=list)
    flip_count: int = 0
    postprocess_fixes: list[str] = Field(default_factory=list)


class RackMeasurements(BaseModel):
    """三块等厚实板，记录离地板面高而不是格内净高。只描述现有开放架。"""
    model_config = ConfigDict(extra="forbid", frozen=True)
    lower_mm: Length
    middle_mm: Length
    board_mm: Length

    def check(self, height):
        t = self.board_mm
        if (not 1 <= t < .2 * height or self.lower_mm < t
                or self.middle_mm - self.lower_mm < t + 1 or height - self.middle_mm < t + 1):
            raise ValueError("实测架需按下层板面、中层板面、总高递增，给每块板厚与层内净空留出位置")


class ItemL2Geometry(BaseModel):
    item_id: str
    dims_mm: Dims  # 规划用外包络，含把手、喷嘴等突出部分
    center_before_mm: Point
    comp_id_before: str = "comp_01"
    support_level: Level = "top"
    yaw_deg: Coordinate = 0.0
    rest_pose: Literal["upright", "flat", "side", "unknown"] = "unknown"
    profile: Profile | None = None
    surface: ObjectMesh | None = None
    is_curved_skipped: bool = False
    unreliable_axes: list[Literal["X", "Y", "Z"]] = Field(default_factory=list)
    symmetry_completed: bool = False
    open_side_clear: list[str] = Field(default_factory=lambda: ["front", "top"])
    color_hex: str = Field(default="#3B82F6", pattern=r"^#[0-9a-fA-F]{6}$")
    access_frequency: Literal["high", "medium", "low"] = "medium"
    weight_class: Literal["heavy", "medium", "light"] = "medium"
    point_count: int = 0
    support_verified: bool = False
    rack_mm: RackMeasurements | None = None
    # 家具正面明确要求保留的地面操作深度（如抽屉拉出距离）。不推测未给出的尺寸。
    front_clearance_mm: NonNegative = Field(default=0, le=10000)
    view_point_counts: list[int] = Field(default_factory=list)
    capture_id: str | None = None
    input_scale_mm_per_unit: Length | None = None

    @computed_field
    @property
    def rack_z_mm(self) -> tuple[float, ...] | None:
        """只读派生坐标。浏览器使用同一组顶点，不自行插值或猜层高。"""
        if self.rack_mm is None:
            return None
        from .object_models import measured_rack_z
        return measured_rack_z(self.dims_mm[2], self.rack_mm)

    def check_rack(self):
        if self.rack_mm is not None:
            if self.profile != "rack":
                raise ValueError("只有三层开放架可以登记实测层高")
            self.rack_mm.check(self.dims_mm[2])

    @model_validator(mode="after")
    def check_surface_extent(self):
        self.check_rack()
        if self.surface and self.profile:
            raise ValueError("直接模型不能同时指定参数造型")
        if self.surface and any(
            abs(x) > size / 2 + 1e-5
            for points in (self.surface.vertices_mm, self.surface.preview_mm) for vertex in points for x, size in zip(vertex, self.dims_mm)
        ):
            raise ValueError("规划包络不能小于已观测网格")
        return self


class SceneItem(BaseModel):
    item_id: str
    geometry: ItemL2Geometry
    attributes: ItemVlmAttributes
    movable: bool = True
    allow_furniture_move: bool = False  # 仅显式允许的轻便家具。旧记录的 movable=True 不代表授权。
    role: Literal["object", "furniture", "obstacle"] = "object"
    group: str | None = Field(default=None, min_length=1, max_length=24)
    weight_g: Length | None = None
    max_load_g: NonNegative | None = None
    level_groups: LevelGroups = Field(default_factory=dict)
    shelf_limits_g: ShelfLimits = Field(default_factory=dict)  # 下层另核上限，所有层合计仍受 max_load_g 限制
    review_status: Literal["draft", "confirmed"] = "draft"
    inventory_status: Literal["stored", "taken_out", "lent"] = "stored"
    borrower: str | None = None


class PreferenceRule(BaseModel):
    rule_id: str
    raw_text: str
    target_item_id: str | None = None
    target_label: str = ""
    constraint_type: Literal[
        "IMMOBILE",
        "NO_STACK_ABOVE",
        "PREFER_FRONT",
        "PREFER_BOTTOM",
        "PREFER_TOP_COMP",
        "LID_CLEARANCE",
    ]
    hardness: Literal["HARD", "SOFT"] = "SOFT"
    source: Literal["LLM_DRAFT", "USER_CONFIRMED", "GEOMETRY_DERIVED"] = "LLM_DRAFT"
    value_mm: float | None = None
    conflict_note: str | None = None
    created_at: str = ""


class MoveStep(BaseModel):
    step_no: int
    action: Literal["keep_fixed", "move_to_buffer", "place_direct", "place_from_buffer"]
    item_id: str
    item_name: str
    from_desc: str
    to_desc: str
    reason: str = ""
    staging_center_mm: Point | None = None
    staging_yaw_deg: Coordinate | None = None


class Placement3D(BaseModel):
    item_id: str
    comp_id: str
    center_mm: tuple[float, float, float]
    dims_mm: tuple[float, float, float]
    rotated_90: bool = False
    yaw_deg: Coordinate | None = None
    fixed_in_place: bool = False
    lid_clearance_mm: float = 0.0
    zone: Literal["front", "back"] = "front"
    stacked_on: str | None = None
    support_level: Level = "top"
    move_instruction: str = ""


class ConstraintCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class StoragePlan(BaseModel):
    gap_mm: NonNegative = 12.0
    lid_clearance_mm: Length = 65.0
    audit: dict[str, Any] = Field(default_factory=dict)
    strategy: Literal["balanced", "compact", "easy_access"] = "balanced"
    solver_backend: str = "OR-Tools CP-SAT"
    solve_time_ms: float = 0.0
    buffer_peak_count: int = 0
    placements: list[Placement3D] = Field(default_factory=list)
    unplaced_ids: list[str] = Field(default_factory=list)
    collision_count: int = 0
    constraint_checks: list[ConstraintCheck] = Field(default_factory=list)
    utilization_before_pct: float = 0.0
    utilization_after_pct: float = 0.0
    front_access_before_pct: float = 0.0
    front_access_after_pct: float = 0.0
    lid_clear_before_pct: float = 0.0
    lid_clear_after_pct: float = 0.0
    move_steps: list[MoveStep] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)


class LedgerEvent(BaseModel):
    event_id: int
    scene_id: str
    item_id: str
    action: Literal[
        "confirm_draft",
        "take_out",
        "lend",
        "return_item",
        "update_item",
        "update_space",
        "record_layout",
        "add_rule",
        "confirm_rule",
        "delete_rule",
        "add_item",
        "add_batch",
        "replan",
        "rerun",
        "undo",
    ]
    detail: str
    borrower: str | None = None
    created_at: str
    reverted: bool = False


class Zone(BaseModel):
    """地面分区仅定义偏好或通道，不假设房间有封闭四壁。"""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    zone_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,50}$")
    name: str = Field(min_length=1, max_length=36)
    kind: Literal["landing", "keep_clear"] = "landing"
    rect_mm: tuple[NonNegative, NonNegative, Length, Length]  # x, y, width, depth
    groups: list[Annotated[str, Field(min_length=1, max_length=24)]] = Field(default_factory=list, max_length=20)


class OpenSpace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    units: Literal["mm"] = "mm"
    width_mm: Length
    depth_mm: Length
    zones: list[Zone] = Field(default_factory=list, max_length=40)
    coord_frame: Literal["floor_xyz"] = "floor_xyz"

    @model_validator(mode="after")
    def validate_extent(self):
        if not 300 <= min(self.width_mm, self.depth_mm) or max(self.width_mm, self.depth_mm) > 50000:
            raise ValueError("工作范围需在 300–50000 mm 内")
        if len({z.zone_id for z in self.zones}) != len(self.zones):
            raise ValueError("地面分区 ID 重复")
        for z in self.zones:
            x, y, w, d = z.rect_mm
            if x + w > self.width_mm + 1e-6 or y + d > self.depth_mm + 1e-6:
                raise ValueError("分区超出工作范围")
        return self


class SceneState(BaseModel):
    scene_id: str
    input_kind: Literal["legacy", "demo", "synthetic_replay", "manual", "mixed", "registered_scan"] = "legacy"
    revision: int = Field(default=0, ge=0)
    title: str
    description: str
    created_at: str
    recon: ReconMetadata
    calibration: ScaleCalibration
    cabinet: CabinetL25Param | None = None
    space: OpenSpace | None = None
    cameras: list[CameraSpec] = Field(default_factory=list)
    items: list[SceneItem] = Field(default_factory=list)
    rules: list[PreferenceRule] = Field(default_factory=list)
    plan: StoragePlan | None = None
    pointcloud_preview: list[list[float]] = Field(default_factory=list)  # Downsampled [[x,y,z,r,g,b], ...] in mm
    pipeline_logs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def work_area(self):
        if (self.space is None) == (self.cabinet is None):
            raise ValueError("请指定开放空间或柜体，二者不得混用")
        return self


class PlanRequest(BaseModel):
    strategy: Literal["balanced", "compact", "easy_access"] = "balanced"
    lid_clearance_mm: Length = Field(default=65.0, le=1000)
    gap_mm: NonNegative = Field(default=12.0, le=1000)


class ParseRuleRequest(BaseModel):
    text: str


class UpdateItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: Literal["object", "furniture", "obstacle"] | None = None
    group: str | None = Field(default=None, min_length=1, max_length=24)
    weight_g: Length | None = None
    max_load_g: NonNegative | None = None
    support_verified: bool | None = None
    allow_furniture_move: bool | None = None
    rack_mm: RackMeasurements | None = None
    front_clearance_mm: NonNegative | None = Field(default=None, le=10000)
    # 开放空间的水平坐标是物品中心相对于工作范围左前角的位置，高度由承托面派生。
    center_xy_mm: tuple[Coordinate, Coordinate] | None = None
    support_id: str | None = None
    support_level: Level | None = None
    shelf_limits_g: ShelfLimits | None = None
    level_groups: LevelGroups | None = None
    yaw_deg: Coordinate | None = None
    profile: Profile | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    shape: str | None = None
    movable_or_open_direction: str | None = None
    no_stack_above: bool | None = None
    orientation_constraint: str | None = None
    access_frequency: Literal["high", "medium", "low"] | None = None
    weight_class: Literal["heavy", "medium", "light"] | None = None
    dims_mm: Dims | None = None
    movable: bool | None = None
    review_status: Literal["draft", "confirmed"] | None = None


class InventoryActionRequest(BaseModel):
    action: Literal["take_out", "lend", "return_item"]
    borrower: str | None = None
    note: str | None = None
