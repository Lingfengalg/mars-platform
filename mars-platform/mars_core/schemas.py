"""
MARS 全链路统一数据契约（严格对齐 2026-12-13 六大跨模块接口规范）。
所有空间尺寸一律采用毫米（mm），坐标系统一为规范柜体右手系：
X=向右（内宽），Y=向内（内深），Z=向上（净高），原点=底层内腔前左底角。
"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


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
    use_ray_pose: bool = False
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
    method: Literal["tri_arm_3d", "a4_2d"] = "a4_2d"
    scale_mm_per_unit: float
    s_x: float
    s_y: float
    s_z: float
    anisotropy_pct: float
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
    source_type: Literal["photo_visible", "model_inferred", "unknown"] = "unknown"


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
    model_used: str = "Qwen2.5-VL-7B-Instruct (BF16 + 3次投票)"
    vote_runs: int = 3
    flip_count: int = 0
    postprocess_fixes: list[str] = Field(default_factory=list)


class ItemL2Geometry(BaseModel):
    item_id: str
    dims_mm: tuple[float, float, float]  # (width_x, depth_y, height_z)
    center_before_mm: tuple[float, float, float]
    comp_id_before: str = "comp_01"
    yaw_deg: float = 0.0
    is_curved_skipped: bool = False
    unreliable_axes: list[Literal["X", "Y", "Z"]] = Field(default_factory=list)
    symmetry_completed: bool = False
    open_side_clear: list[str] = Field(default_factory=lambda: ["front", "top"])
    color_hex: str = "#3B82F6"
    access_frequency: Literal["high", "medium", "low"] = "medium"
    weight_class: Literal["heavy", "medium", "light"] = "medium"
    point_count: int = 0


class SceneItem(BaseModel):
    item_id: str
    geometry: ItemL2Geometry
    attributes: ItemVlmAttributes
    movable: bool = True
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


class Placement3D(BaseModel):
    item_id: str
    comp_id: str
    center_mm: tuple[float, float, float]
    dims_mm: tuple[float, float, float]
    rotated_90: bool = False
    fixed_in_place: bool = False
    lid_clearance_mm: float = 0.0
    zone: Literal["front", "back"] = "front"
    stacked_on: str | None = None
    move_instruction: str = ""


class ConstraintCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class StoragePlan(BaseModel):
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
        "add_rule",
        "confirm_rule",
        "delete_rule",
        "undo",
    ]
    detail: str
    borrower: str | None = None
    created_at: str
    reverted: bool = False


class SceneState(BaseModel):
    scene_id: str
    title: str
    description: str
    created_at: str
    recon: ReconMetadata
    calibration: ScaleCalibration
    cabinet: CabinetL25Param
    cameras: list[CameraSpec] = Field(default_factory=list)
    items: list[SceneItem] = Field(default_factory=list)
    rules: list[PreferenceRule] = Field(default_factory=list)
    plan: StoragePlan | None = None
    pointcloud_preview: list[list[float]] = Field(default_factory=list)  # Downsampled [[x,y,z,r,g,b], ...] in mm
    pipeline_logs: list[str] = Field(default_factory=list)


class PlanRequest(BaseModel):
    strategy: Literal["balanced", "compact", "easy_access"] = "balanced"
    lid_clearance_mm: float = 65.0
    gap_mm: float = 12.0


class ParseRuleRequest(BaseModel):
    text: str


class UpdateItemRequest(BaseModel):
    name: str | None = None
    shape: str | None = None
    movable_or_open_direction: str | None = None
    no_stack_above: bool | None = None
    orientation_constraint: str | None = None
    access_frequency: Literal["high", "medium", "low"] | None = None
    weight_class: Literal["heavy", "medium", "light"] | None = None
    dims_mm: tuple[float, float, float] | None = None
    movable: bool | None = None
    review_status: Literal["draft", "confirmed"] | None = None


class InventoryActionRequest(BaseModel):
    action: Literal["take_out", "lend", "return_item"]
    borrower: str | None = None
    note: str | None = None
