"""Shared domain contract. Lengths are integer millimetres, x=right/y=back/z=up."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MeasurementSource = Literal["synthetic", "manual", "sensor", "visual_est"]
UsageFreq = Literal["high", "medium", "low"]
CategorySource = Literal["synthetic", "manual", "llm_draft", "user_confirmed"]
ConstraintType = Literal[
    "IMMOBILE",
    "CLEARANCE_ABOVE",
    "ACCESS_PREFERENCE",
    "SHELF_PREFERENCE",
    "FORBIDDEN_STACK",
]
RuleHardness = Literal["HARD", "SOFT"]
RuleSource = Literal["LLM_DRAFT", "USER_CONFIRMED", "GEOMETRY_DERIVED"]
PlanMode = Literal["access_first", "min_move"]
PlanAlgorithm = Literal["greedy-shelf-v1", "cpsat-interface-v1"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Size(Model):
    width: int = Field(gt=0, le=10000, strict=True)
    depth: int = Field(gt=0, le=10000, strict=True)
    height: int = Field(gt=0, le=10000, strict=True)


class Placement(Model):
    shelf_id: str
    # Compartment index within the shelf; x is the horizontal offset inside that compartment.
    column: int = Field(default=0, ge=0, le=3, strict=True)
    x: int = Field(ge=0, strict=True)
    y: int = Field(ge=0, strict=True)
    rotated: bool = False


class Shelf(Model):
    id: str
    name: str
    size: Size
    elevation: int = Field(ge=0, strict=True)
    columns: int = Field(default=1, ge=1, le=4, strict=True)
    divider: int = Field(default=18, ge=0, le=100, strict=True)


class Item(Model):
    id: str
    name: str
    category: str
    size: Size
    placement: Placement
    movable: bool = True
    allow_rotation: bool = True
    status: Literal["stored", "taken_out"] = "stored"
    measurement_source: MeasurementSource = "synthetic"
    usage_freq: UsageFreq = "medium"
    clearance_above_mm: int = Field(default=0, ge=0, le=2000, strict=True)
    category_source: CategorySource = "synthetic"


class PreferenceRule(Model):
    """Structured storage rule derived from natural language or user confirmation."""

    id: str = Field(min_length=1, max_length=64)
    target_scope: Literal["item", "category"] = "item"
    target_id: str = Field(min_length=1, max_length=100)
    constraint_type: ConstraintType
    hardness: RuleHardness = "SOFT"
    source: RuleSource = "LLM_DRAFT"
    raw_text: str = Field(min_length=1, max_length=300)
    params: dict[str, int | float | bool | str] = Field(default_factory=dict)


class RuleConflict(Model):
    conflict_id: str
    rule_ids: list[str]
    item_ids: list[str]
    reason: str
    suggested_resolutions: list[str]


class Scene(Model):
    id: str
    name: str
    version: int = Field(ge=1)
    unit: Literal["mm"] = "mm"
    source: Literal["synthetic", "user"] = "synthetic"
    shelves: list[Shelf] = Field(min_length=1, max_length=10)
    items: list[Item] = Field(max_length=100)
    rules: list[PreferenceRule] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def unique_ids(self):
        for records in [self.shelves, self.items, self.rules]:
            if len({r.id for r in records}) != len(records):
                raise ValueError("IDs must be unique")
        return self


class VersionedRequest(Model):
    expected_version: int = Field(ge=1, strict=True)


class PlanRequest(VersionedRequest):
    mode: PlanMode = "access_first"
    algorithm: PlanAlgorithm = "greedy-shelf-v1"


class Mutation(VersionedRequest):
    request_id: str = Field(min_length=8, max_length=100)


class InventoryRequest(Mutation):
    item_id: str
    action: Literal["take", "return"]


class LockRequest(Mutation):
    movable: bool


class CreateItemRequest(Mutation):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    category: str = Field(min_length=1, max_length=50)
    size: Size
    placement: Placement
    movable: bool = True
    allow_rotation: bool = True
    usage_freq: UsageFreq = "medium"
    clearance_above_mm: int = Field(default=0, ge=0, le=2000, strict=True)
    measurement_source: MeasurementSource = "manual"
    category_source: CategorySource = "user_confirmed"


class UpdateItemAttributesRequest(Mutation):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    category: str | None = Field(default=None, min_length=1, max_length=50)
    size: Size | None = None
    movable: bool | None = None
    allow_rotation: bool | None = None
    usage_freq: UsageFreq | None = None
    clearance_above_mm: int | None = Field(default=None, ge=0, le=2000, strict=True)
    measurement_source: MeasurementSource | None = None
    category_source: CategorySource | None = None


class RuleDraftRequest(Model):
    """Natural language utterance + optional TidyBot-style few-shot placement examples."""

    text: str = Field(min_length=1, max_length=2000)
    example_placements: list[list[str]] = Field(default_factory=list, max_length=20)


class RuleDraftResponse(Model):
    summary: str
    extracted_categories: list[str]
    draft_rules: list[PreferenceRule]
    conflicts: list[RuleConflict]
    provider: str
    cache_hit: bool


class ConfirmRulesRequest(Mutation):
    rules: list[PreferenceRule] = Field(max_length=100)
    sync_item_attributes: bool = True


class PerceptionSimulateRequest(Model):
    preset: Literal["desk_three_items", "supplement_stationery"] = "desk_three_items"
    calibration_edge_mm: int = Field(default=210, ge=10, le=2000, strict=True)


class PerceptionCandidate(Model):
    candidate_id: str
    name: str
    suggested_category: str
    size: Size
    suggested_placement: Placement
    movable: bool = True
    usage_freq: UsageFreq = "medium"
    clearance_above_mm: int = Field(default=0, ge=0, le=2000, strict=True)
    confidence: float = Field(ge=0.0, le=1.0)
    measurement_source: MeasurementSource = "visual_est"
    pose_yaw_deg: int = 0
    notes: str = ""


class PerceptionCandidateResponse(Model):
    provider: str
    calibrated: bool
    calibration_edge_mm: int
    extracted_categories: list[str]
    ignored_static_regions: list[str]
    candidates: list[PerceptionCandidate]


class ApplyRequest(Mutation):
    execution_confirmed: Literal[True]


class StructureRequest(Model):
    """External cabinet dimensions in mm; the backend derives the shelf Scene."""

    name: str = Field(min_length=1, max_length=100)
    rows: int = Field(ge=1, le=10, strict=True)
    columns: int = Field(ge=1, le=4, strict=True)
    width: int = Field(gt=0, le=10000, strict=True)
    depth: int = Field(gt=0, le=10000, strict=True)
    height: int = Field(gt=0, le=10000, strict=True)
    board: int = Field(default=18, ge=0, le=100, strict=True)
    divider: int = Field(default=18, ge=0, le=100, strict=True)


class ActivateSceneRequest(Mutation):
    scene_id: str


class SceneSummary(Model):
    """Bounded library entry; counts keep the list light even with many scenes."""

    id: str
    name: str
    version: int
    shelves: int
    columns: int
    items: int
    active: bool


class SceneLibrary(Model):
    active: Scene
    library: list[SceneSummary]


class CreateSceneResponse(Model):
    scene: Scene
    skipped_item_ids: list[str]


class MoveStep(Model):
    step_index: int = Field(ge=1, strict=True)
    item_id: str
    item_name: str
    action: Literal["move_to_buffer", "move_to_target"]
    from_desc: str
    to_desc: str
    reason: str


class Plan(Model):
    id: str
    input_version: int
    algorithm: PlanAlgorithm = "greedy-shelf-v1"
    mode: PlanMode = "access_first"
    status: Literal["FEASIBLE", "NO_SOLUTION_FOUND"]
    placements: dict[str, Placement]
    unplaced_item_ids: list[str]
    moved_count: int
    steps: list[MoveStep] = Field(default_factory=list)
    notes: list[str]
