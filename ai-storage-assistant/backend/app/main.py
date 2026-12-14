import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .geometry import validate_layout
from .models import (
    ActivateSceneRequest,
    ApplyRequest,
    ConfirmRulesRequest,
    CreateItemRequest,
    CreateSceneResponse,
    InventoryRequest,
    Item,
    LockRequest,
    PerceptionCandidateResponse,
    PerceptionSimulateRequest,
    Plan,
    PlanRequest,
    RuleDraftRequest,
    RuleDraftResponse,
    Scene,
    SceneLibrary,
    SceneSummary,
    Shelf,
    Size,
    StructureRequest,
    UpdateItemAttributesRequest,
)
from .perception import simulate_perception_candidates
from .planning import plan_scene
from .rules import detect_rule_conflicts, infer_rules_draft
from .store import DomainError, Store


def _structure_shelves(body: StructureRequest) -> list[Shelf]:
    """Derive a multi-column cabinet skeleton from the external dimensions."""
    inner_width = body.width - 2 * body.board
    inner_depth = body.depth - body.board
    net_height = (body.height - (body.rows + 1) * body.board) // body.rows
    if inner_width <= 0 or inner_depth <= 0:
        raise DomainError("外部尺寸不足以容纳板厚", 422)
    if net_height < 100:
        raise DomainError("每层净高不足 100 mm，请增加外高或减少层数", 422)
    if inner_width - (body.columns - 1) * body.divider <= 0:
        raise DomainError("内部宽度不足以容纳竖向隔板", 422)
    return [
        Shelf(
            id=f"row-{index + 1}",
            name=f"第 {index + 1} 层",
            size=Size(width=inner_width, depth=inner_depth, height=net_height),
            elevation=body.board + index * (net_height + body.board),
            columns=body.columns,
            divider=body.divider,
        )
        for index in range(body.rows)
    ]


def _relocate_stored_items(source: Scene, shelves: list[Shelf]) -> tuple[list[Item], list[str]]:
    """Copy stored items into a new skeleton and keep whatever the greedy planner can fit.

    Locks describe the old physical home, so trial layouts treat copies as movable; the
    copied records keep their original flags. plan_scene returns no partial layout, so
    unplaceable items are dropped from the input and the rest is planned again.
    """
    candidates = sorted(
        (item.model_copy(deep=True) for item in source.items if item.status == "stored"),
        key=lambda item: (-item.size.width * item.size.depth, item.id),
    )
    remaining = candidates
    skipped: list[str] = []
    placements = {}
    while remaining:
        trial = Scene(
            id="planning-trial",
            name="planning-trial",
            version=1,
            source="user",
            shelves=shelves,
            items=[item.model_copy(update={"movable": True}) for item in remaining],
        )
        plan = plan_scene(trial)
        if plan.status == "FEASIBLE":
            placements = plan.placements
            break
        failed_ids = set(plan.unplaced_item_ids)
        failed = [item.id for item in remaining if item.id in failed_ids]
        if not failed:
            skipped.extend(item.id for item in remaining)
            break
        skipped.extend(failed)
        remaining = [item for item in remaining if item.id not in failed_ids]
    return (
        [
            item.model_copy(update={"placement": placements[item.id]})
            for item in source.items
            if item.status == "stored" and item.id in placements
        ],
        skipped,
    )


def _scene_summary(scene: Scene, active_id: str) -> SceneSummary:
    return SceneSummary(
        id=scene.id,
        name=scene.name,
        version=scene.version,
        shelves=len(scene.shelves),
        columns=max(shelf.columns for shelf in scene.shelves),
        items=len(scene.items),
        active=scene.id == active_id,
    )


def create_app(db_path: Path | None = None) -> FastAPI:
    store = Store(db_path or Path(os.getenv("STORAGE_DB_PATH", "data/local/storage.sqlite3")))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store.initialize()
        yield

    app = FastAPI(title="AI 收纳辅助系统 · 开发 API", version="0.1.0", lifespan=lifespan)
    app.state.store = store

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        return JSONResponse(status_code=exc.status, content={"detail": exc.message})

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": "local-development"}

    @app.get("/api/scene", response_model=Scene)
    def read_scene():
        return store.scene()

    @app.get("/api/scenes", response_model=SceneLibrary)
    def list_scenes():
        active = store.scene()
        return SceneLibrary(
            active=active,
            library=[_scene_summary(scene, active.id) for scene in store.list_scenes()],
        )

    @app.post("/api/scenes", response_model=CreateSceneResponse)
    def create_scene(body: StructureRequest):
        """Create a new inactive library scene by copying the active inventory."""
        source = store.scene()
        shelves = _structure_shelves(body)
        items, skipped = _relocate_stored_items(source, shelves)
        scene = Scene(
            id=f"structure-{uuid4()}",
            name=body.name,
            version=1,
            source="user",
            shelves=shelves,
            items=items,
        )
        store.create_scene(scene)
        return CreateSceneResponse(scene=scene, skipped_item_ids=skipped)

    @app.post("/api/scenes/activate", response_model=Scene)
    def activate_scene(body: ActivateSceneRequest):
        return store.activate_scene(body.scene_id, body.request_id, body.expected_version)

    @app.post("/api/plans", response_model=Plan)
    def create_plan(body: PlanRequest):
        scene = store.scene()
        if body.expected_version != scene.version:
            raise DomainError("场景版本已变化，请刷新后重试")
        plan = plan_scene(scene, mode=body.mode, algorithm=body.algorithm)
        store.save_plan(plan)
        return plan

    def mutate(body, route: str, change):
        signature = json.dumps({"route": route, **body.model_dump()}, sort_keys=True)
        return store.mutate(body.request_id, body.expected_version, signature, change)

    @app.post("/api/items", response_model=Scene)
    def create_item(body: CreateItemRequest):
        def change(scene: Scene):
            if any(i.id == body.id for i in scene.items):
                raise DomainError(f"物品 ID {body.id} 已存在")
            scene.items.append(
                Item(
                    id=body.id,
                    name=body.name,
                    category=body.category,
                    size=body.size,
                    placement=body.placement,
                    movable=body.movable,
                    allow_rotation=body.allow_rotation,
                    status="stored",
                    measurement_source=body.measurement_source,
                    usage_freq=body.usage_freq,
                    clearance_above_mm=body.clearance_above_mm,
                    category_source=body.category_source,
                )
            )

        return mutate(body, "items/create", change)

    @app.patch("/api/items/{item_id}/attributes", response_model=Scene)
    def update_item_attributes(item_id: str, body: UpdateItemAttributesRequest):
        def change(scene: Scene):
            item = next((i for i in scene.items if i.id == item_id), None)
            if item is None:
                raise DomainError("物品不存在", 404)
            if body.name is not None:
                item.name = body.name
            if body.category is not None:
                item.category = body.category
            if body.size is not None:
                item.size = body.size
            if body.movable is not None:
                if item.status != "stored":
                    raise DomainError("取出中的物品不能修改锁定状态")
                item.movable = body.movable
            if body.allow_rotation is not None:
                item.allow_rotation = body.allow_rotation
            if body.usage_freq is not None:
                item.usage_freq = body.usage_freq
            if body.clearance_above_mm is not None:
                item.clearance_above_mm = body.clearance_above_mm
            if body.measurement_source is not None:
                item.measurement_source = body.measurement_source
            if body.category_source is not None:
                item.category_source = body.category_source

        return mutate(body, f"items/attributes/{item_id}", change)

    @app.post("/api/rules/infer-draft", response_model=RuleDraftResponse)
    def create_rules_draft(body: RuleDraftRequest):
        scene = store.scene()
        return infer_rules_draft(scene, body, store=store)

    @app.post("/api/rules/confirm", response_model=Scene)
    def confirm_rules(body: ConfirmRulesRequest):
        def change(scene: Scene):
            confirmed = [
                r.model_copy(update={"source": "USER_CONFIRMED"}) for r in body.rules
            ]
            conflicts = detect_rule_conflicts(scene, confirmed)
            hard_conflicts = [
                c
                for c in conflicts
                if all(
                    any(r.id == rid and r.hardness == "HARD" for r in confirmed)
                    for rid in c.rule_ids
                )
            ]
            if hard_conflicts:
                raise DomainError(f"存在未消解的硬约束冲突：{hard_conflicts[0].reason}")
            scene.rules = confirmed
            if body.sync_item_attributes:
                items_by_id = {i.id: i for i in scene.items}
                for rule in confirmed:
                    if rule.target_scope != "item" or rule.target_id not in items_by_id:
                        continue
                    target = items_by_id[rule.target_id]
                    if rule.constraint_type == "IMMOBILE" and target.status == "stored":
                        target.movable = False
                    elif rule.constraint_type == "CLEARANCE_ABOVE":
                        clearance = int(rule.params.get("clearance_mm", 120))
                        target.clearance_above_mm = clearance
                    elif rule.constraint_type == "ACCESS_PREFERENCE":
                        target.usage_freq = "high"

        return mutate(body, "rules/confirm", change)

    @app.post("/api/perception/simulate-candidates", response_model=PerceptionCandidateResponse)
    def simulate_perception(body: PerceptionSimulateRequest):
        scene = store.scene()
        return simulate_perception_candidates(scene, body)

    @app.post("/api/inventory/events", response_model=Scene)
    def inventory_event(body: InventoryRequest):
        def change(scene):
            item = next((i for i in scene.items if i.id == body.item_id), None)
            if item is None:
                raise DomainError("物品不存在", 404)
            if body.action == "take":
                if item.status != "stored" or not item.movable:
                    raise DomainError("物品已取出或已锁定")
                item.status = "taken_out"
            else:
                if item.status != "taken_out":
                    raise DomainError("物品已在库")
                # The saved home may now be occupied. Full layout validation prevents conflicts.
                item.status = "stored"

        return mutate(body, "inventory", change)

    @app.patch("/api/items/{item_id}/movable", response_model=Scene)
    def set_movable(item_id: str, body: LockRequest):
        def change(scene):
            item = next((i for i in scene.items if i.id == item_id), None)
            if item is None:
                raise DomainError("物品不存在", 404)
            if item.status != "stored":
                raise DomainError("取出中的物品不能修改锁定状态")
            item.movable = body.movable

        return mutate(body, f"movable/{item_id}", change)

    @app.post("/api/plans/{plan_id}/apply", response_model=Scene)
    def apply_plan(plan_id: str, body: ApplyRequest):
        plan = store.plan(plan_id)

        def change(scene):
            if plan.input_version != scene.version:
                raise DomainError("方案已过期，请基于当前场景重新规划")
            if plan.status != "FEASIBLE":
                raise DomainError("不能执行未找到可行解的方案")
            # Compare against the original scene before assigning proposed placements.
            # Otherwise a modified locked placement would become its own reference.
            errors = validate_layout(scene, plan.placements)
            if errors:
                raise DomainError("；".join(errors))
            for item in scene.items:
                if item.status == "stored":
                    if item.id not in plan.placements:
                        raise DomainError("方案缺少物品")
                    item.placement = plan.placements[item.id]

        return mutate(body, f"apply/{plan_id}", change)

    @app.get("/api/inventory/events")
    def events():
        return store.events()

    @app.get("/api/perception/capabilities")
    def perception_capabilities():
        return {
            "available": False,
            "provider": None,
            "reason": (
                "真实视觉模型尚未在当前进程加载；可通过 /api/perception/simulate-candidates "
                "与 /api/rules/infer-draft 联调全链路接口。"
            ),
            "interfaces": [
                "/api/perception/simulate-candidates",
                "/api/items",
                "/api/items/{item_id}/attributes",
                "/api/rules/infer-draft",
                "/api/rules/confirm",
            ],
        }

    return app


app = create_app()
