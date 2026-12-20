"""
MARS 基础应用框架 FastAPI 服务入口（同时托管前端静态文件，单端口零跨域）。
默认启动：uvicorn backend.main:app --host 127.0.0.1 --port 8088
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, get_args
from uuid import uuid4
import logging

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from mars_core.pipeline import (
    SYN_IMG_DIR,
    build_dorm_35cm_triarm_scene,
    build_real_4090d_scene,
)
from mars_core.schemas import (
    InventoryActionRequest,
    OpenSpace,
    ParseRuleRequest,
    PlanRequest,
    Profile, VlmField,
    SceneState,
    UpdateItemRequest,
)
from mars_core.stage_planner import PACK_SCHEMA, compute_storage_plan
from mars_core.low_poly import lightweight
from mars_core.stage_rules import parse_preference_rules, rule_type_label
from mars_core.catalog import NewCabinet, NewObject, add_object, new_cabinet
from mars_core.glb import glb_bytes
from mars_core.shape_study import build_shape_study
from mars_core.spaces import (NewSpace, build_studio, build_shelf_study, build_shared_stations,
                              new_space, update_pose, verify_location)
from mars_core.furnishings import FURNITURE, furniture_lock, is_furniture, structural
from mars_core.support import check_limits
from mars_core.space_sheet import HEAD, SHELF_HEAD, MEASURE_HEAD, GROUP_HEAD, MAX_ROWS, Sheet, prepare
from mars_core.space_replay import verify_space_plan
from mars_core.space_planner import PLAN_SCHEMA, compute_space_plan
from mars_core.object_models import item_mesh, stl_bytes, template
from backend.storage import MarsStore, SceneConflict
from backend.vision import router as vision_router

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"
DATA_DIR = ROOT_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.environ.get("MARS_DB_PATH", str(DATA_DIR / "mars_ledger.sqlite")))

store = MarsStore(DB_PATH)


unavailable = {}


def ensure_default_scenes() -> None:
    """只填缺失示例，不按件数重置用户的借出、审核或规则。"""
    existing = {s["scene_id"] for s in store.list_scene_summaries()}
    for sid, build in (
        ("scene_open_studio", build_studio),
        ("scene_tiered_workroom", build_shelf_study),
        ("scene_shared_stations", build_shared_stations),
        ("scene_dorm_35cm_triarm", build_dorm_35cm_triarm_scene),
        ("scene_shape_study", build_shape_study),
        ("scene_4090d_da3large", lambda: build_real_4090d_scene("da3large")),
        ("scene_4090d_vggt", lambda: build_real_4090d_scene("vggt")),
    ):
        if sid in existing:
            continue
        try:
            store.save_scene(build(), create_only=True)
            unavailable.pop(sid, None)
        except SceneConflict:
            continue
        except (OSError, ValueError, RuntimeError, ImportError) as exc:
            logging.exception("无法初始化示例 %s", sid)
            unavailable[sid] = type(exc).__name__


@asynccontextmanager
async def lifespan(_app: FastAPI):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ensure_default_scenes()
    yield


app = FastAPI(title="MARS 空间整理平台 API", version="0.6.0", lifespan=lifespan)
app.include_router(vision_router)


class RemoteGpuConfig(BaseModel):
    endpoint_url: str = ""
    recon_model: str = "DA3-LARGE-1.1(use_ray_pose=True)"
    seg_vocab: str = "box. bottle. can. bag. package. cup."
    vlm_model: str = "Qwen/Qwen2.5-VL-7B-Instruct"


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": app.version,
        "unavailable_examples": unavailable,
        "scenes": len(store.list_scene_summaries()),
        "locked_stack": {
            "recon_primary": "DA3-LARGE-1.1 (use_ray_pose=True)",
            "recon_commercial_backup": "VGGT-1B",
            "segmentation": "GroundingDINO + SAM 2.1 (6-class, thr=0.25) + 3D PointCloud ID",
            "calibration": "Role D Tri-Arm 120x90x60 mm",
            "geometry": "3-Stage Filter + L2.5 Cabinet Planes + L2 Vectorized OBB",
            "vlm": "Qwen2.5-VL-7B-Instruct (3x Vote + P1.1 Post-Process)",
        },
    }


@app.get("/api/scenes")
def list_scenes() -> dict[str, Any]:
    rows = store.list_scene_summaries()
    rows.sort(key=lambda row: (row["scene_id"] != "scene_open_studio", row["kind"] != "space"))
    return {"scenes": rows, "unavailable_examples": unavailable}


def _load(scene_id: str) -> SceneState:
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail=f"未找到场景: {scene_id}")
    return st


def _refresh(st: SceneState, *, display: bool) -> SceneState:
    """旧候选可能包含搬桌子、直立扳手或矩形占位。只在内存更新，不写库或生成流水。

    旧版本存的高模还在原记录里。只对独立的响应对象减面，写事务始终读取原始网格。
    """
    reduced = False
    if display:
        for item in st.items:
            g = item.geometry
            m = g.surface
            if (m and not m.detail_faces and len(m.triangles) > 640 and len(m.sections) == 1
                    and m.source != "parametric"):
                lightweight(m, g.dims_mm, samples=m.preview_mm or None,
                            budget=640 if m.source == "asset" else 288)
                reduced = True
    schema = PLAN_SCHEMA if st.space else PACK_SCHEMA
    if reduced or not st.plan or st.plan.audit.get("engine_schema") != schema:
        _plan(st)
    return st


@app.get("/api/scenes/{scene_id}", response_model=SceneState)
def get_scene(scene_id: str) -> SceneState:
    return _refresh(_load(scene_id), display=True)


@app.exception_handler(SceneConflict)
async def scene_conflict(_request, exc: SceneConflict):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


def _plan(st: SceneState, request: PlanRequest | None = None):
    config = request or st.plan or PlanRequest()
    if st.space:
        st.plan = compute_space_plan(st, config)
        return
    st.plan = compute_storage_plan(st.cabinet, st.items, strategy=config.strategy,
                                   lid_clearance_mm=config.lid_clearance_mm,
                                   gap_mm=config.gap_mm, rules=st.rules)


def _writable(scene_id, expected_revision):
    scene = _load(scene_id)
    if expected_revision is not None and expected_revision != scene.revision:
        raise SceneConflict("画面已过期，请刷新后再操作")
    return _refresh(scene, display=False)


@app.post("/api/spaces", response_model=SceneState)
def create_space(body: NewSpace):
    scene = new_space(body)
    store.save_scene(scene, create_only=True)
    return scene


@app.put("/api/scenes/{scene_id}/space", response_model=SceneState)
def set_space(scene_id: str, body: OpenSpace, expected_revision: int):
    scene = _writable(scene_id, expected_revision)
    if not scene.space:
        raise HTTPException(409, "柜体不能直接转换为空间坐标")
    scene.space = body
    _plan(scene)
    if any(i["code"] == "BOUNDARY" for i in scene.plan.audit["before_issues"]):
        raise HTTPException(422, "新范围不能截掉现有物品")
    store.commit_change(scene, "global", "update_space", "调整工作范围与分区")
    return scene


@app.post("/api/scenes/{scene_id}/record-layout", response_model=SceneState)
def record_layout(scene_id: str, expected_revision: int):
    """用户现场核对并确认搬完后，记录为新的原位；仅预览、重新求解不会改原位。"""
    scene = _writable(scene_id, expected_revision)
    if not scene.space or not scene.plan:
        raise HTTPException(409, "需要开放空间候选方案")
    audit = scene.plan.audit
    if audit.get("status") != "PREVIEW" or audit["review_ids"] or not scene.plan.move_steps:
        raise HTTPException(409, "仍有待核对项、未放置物品或没有变化")
    checked = verify_space_plan(scene, gap_mm=scene.plan.gap_mm, lid_mm=scene.plan.lid_clearance_mm,
                                slots=scene.plan.buffer_peak_count)
    if checked["status"] != "PREVIEW":
        raise HTTPException(409, "原位约束、承托或搬移顺序复核失败")
    placements = {p.item_id: p for p in scene.plan.placements}
    for item in scene.items:
        p = placements.get(item.item_id)
        if p and not p.fixed_in_place:
            item.geometry.center_before_mm = p.center_mm
            item.geometry.comp_id_before = p.comp_id
            item.geometry.support_level = p.support_level
            item.geometry.yaw_deg = p.yaw_deg or 0
    _plan(scene)
    if scene.plan.audit["before_issues"]:
        raise HTTPException(409, "候选位置二次复核未通过")
    store.commit_change(scene, "global", "record_layout", "经人工确认，将整理后的位置记为当前状态")
    return scene


@app.get("/api/model-library")
def model_library():
    return {key: template(key).model_dump() for key in get_args(Profile)}


@app.get("/api/scenes/{scene_id}/items/{item_id}/model.{kind}")
def export_mesh(scene_id: str, item_id: str, kind: str):
    st = get_scene(scene_id)
    item = next((x for x in st.items if x.item_id == item_id), None)
    if not item:
        raise HTTPException(404, "找不到物品")
    model = item_mesh(item)
    if kind == "glb":
        return Response(content=glb_bytes(model, item.geometry.color_hex), media_type="model/gltf-binary", headers={
            "Content-Disposition": f'attachment; filename="MARS-{model.source}.glb"',
            "X-MARS-Geometry": model.source,
        })
    if kind != "stl":
        raise HTTPException(404, "仅支持 STL 和 GLB")
    return Response(content=stl_bytes(model), media_type="model/stl", headers={
        "Content-Disposition": f'attachment; filename="MARS-{model.source}-mm.stl"',
        "X-MARS-Geometry": model.source,
    })


@app.get("/api/scenes/{scene_id}/export.json")
def export_scene(scene_id: str):
    return Response(content=_refresh(_load(scene_id), display=False).model_dump_json(), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="MARS-local-scene.json"'})


@app.post("/api/scenes", response_model=SceneState)
def create_cabinet(body: NewCabinet):
    try:
        scene = new_cabinet(body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    store.save_scene(scene, create_only=True)
    return scene


@app.post("/api/scenes/{scene_id}/model-preview")
def preview_object(scene_id: str, body: NewObject):
    """只操作临时场景副本，允许检查三角网格后再写入库存。"""
    scene = get_scene(scene_id)
    try:
        return add_object(scene, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/scenes/{scene_id}/items", response_model=SceneState)
def create_object(scene_id: str, body: NewObject, expected_revision: int | None = None):
    scene = _writable(scene_id, expected_revision)
    try:
        item = add_object(scene, body)
        _plan(scene)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    store.commit_change(scene, item.item_id, "add_item", f"新增建模草稿：{body.name}")
    return _refresh(scene, display=True)


@app.get("/api/examples/fixed-stations.csv")
def station_example():
    # 只提供指定的随仓合成样例，不接受本地路径参数。
    csv = (DATA_DIR / "examples" / "fixed_stations.csv").read_text(encoding="utf-8")
    return Response(content="\ufeff" + csv, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="MARS-stations-example.csv"'})


@app.get("/api/space-sheet")
def sheet_template():
    return {"columns": HEAD, "shelf_columns": SHELF_HEAD, "measurement_columns": MEASURE_HEAD,
            "group_columns": GROUP_HEAD,
            "limit": MAX_ROWS, "profiles": get_args(Profile)}


@app.post("/api/scenes/{scene_id}/batch-preview")
def preview_batch(scene_id: str, body: Sheet, expected_revision: int):
    scene = _writable(scene_id, expected_revision)
    try:
        _, report = prepare(scene, body.text)
        return report
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/scenes/{scene_id}/batch", response_model=SceneState)
def import_batch(scene_id: str, body: Sheet, expected_revision: int):
    scene = _writable(scene_id, expected_revision)
    if not body.confirmed or not body.preview_id:
        raise HTTPException(409, "请先预览，再核对位置、用途与承重")
    try:
        result, report = prepare(scene, body.text)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if report["preview_id"] != body.preview_id:
        raise HTTPException(409, "清单或场景已变化，请重新预览")
    store.commit_change(result, "global", "add_batch", f"人工核对盘点清单：新增 {len(report['rows'])} 件")
    return result


@app.post("/api/scenes/{scene_id}/rerun-pipeline", response_model=SceneState)
def rerun_pipeline(scene_id: str, expected_revision: int | None = None) -> SceneState:
    """刷新演示参考；保留物品、库存、审核和规则。"""
    st = _writable(scene_id, expected_revision)
    if scene_id in ("scene_4090d_vggt", "scene_4090d_da3large"):
        reference = build_real_4090d_scene("vggt" if scene_id.endswith("vggt") else "da3large")
        st.pointcloud_preview = reference.pointcloud_preview
        st.pipeline_logs = reference.pipeline_logs
    elif scene_id != "scene_dorm_35cm_triarm":
        raise HTTPException(400, "仅内置示例支持刷新参考")
    _plan(st)
    st.pipeline_logs.append("[复算] 保留原物品模型、库存与规则，按现有约束重排。")
    store.commit_change(st, "global", "rerun", "刷新示例参考并复算")
    return _refresh(st, display=True)


@app.post("/api/scenes/{scene_id}/plan", response_model=SceneState)
def replan_scene(scene_id: str, body: PlanRequest, expected_revision: int | None = None) -> SceneState:
    st = _writable(scene_id, expected_revision)
    _plan(st, body)
    st.pipeline_logs.append(
        f"[Planner] {st.plan.solver_backend} 策略={body.strategy}（{st.plan.solve_time_ms} ms）：碰撞={st.plan.collision_count}，缓冲区峰值={st.plan.buffer_peak_count} 件"
    )
    store.commit_change(st, "global", "replan", "调整规划参数")
    return _refresh(st, display=True)


@app.post("/api/scenes/{scene_id}/rules/parse")
def parse_rules_endpoint(scene_id: str, body: ParseRuleRequest, expected_revision: int | None = None) -> dict[str, Any]:
    """将中文自然语言收纳偏好解析为待确认草稿规则（LLM_DRAFT），不自动修改排布。"""
    st = _writable(scene_id, expected_revision)
    new_rules = parse_preference_rules(body.text, st.items, st.rules)
    if not new_rules:
        raise HTTPException(
            status_code=400,
            detail="未识别到明确约束意图，可尝试输入如「水杯每天用放前排」「插排不要动」「收纳盒上面不能压」「药品盒上方留空120mm」",
        )
    st.rules.extend(new_rules)
    summary = "；".join(f"{r.target_label}:{rule_type_label(r)}" for r in new_rules)
    store.commit_change(st, new_rules[0].target_item_id or "global", "add_rule", f"解析草稿规则：{summary}")
    return {
        "parsed_count": len(new_rules),
        "new_rules": [r.model_dump() for r in new_rules],
        "scene": _refresh(st, display=True).model_dump(),
    }


@app.post("/api/scenes/{scene_id}/rules/{rule_id}/confirm", response_model=SceneState)
def confirm_rule_endpoint(scene_id: str, rule_id: str, expected_revision: int | None = None) -> SceneState:
    """人工确认草稿规则（LLM_DRAFT → USER_CONFIRMED），立即按所在空间重新求解。"""
    st = _writable(scene_id, expected_revision)
    target_rule = next((r for r in st.rules if r.rule_id == rule_id), None)
    if not target_rule:
        raise HTTPException(status_code=404, detail="规则不存在")
    if (target_rule.source != "LLM_DRAFT" or target_rule.conflict_note
            or target_rule.target_item_id not in {item.item_id for item in st.items}):
        raise HTTPException(409, "规则未绑定、冲突或已确认，请重新核对")
    target_rule.source = "USER_CONFIRMED"
    _plan(st)
    st.pipeline_logs.append(f"[Rules] 已确认生效规则「{target_rule.target_label} - {rule_type_label(target_rule)}」并重新规划")
    store.commit_change(
        st,
        target_rule.target_item_id or "global",
        "confirm_rule",
        f"确认规则生效：{target_rule.target_label}（{rule_type_label(target_rule)}）",
    )
    return _refresh(st, display=True)


@app.delete("/api/scenes/{scene_id}/rules/{rule_id}", response_model=SceneState)
def delete_rule_endpoint(scene_id: str, rule_id: str, expected_revision: int | None = None) -> SceneState:
    st = _writable(scene_id, expected_revision)
    removed = next((r for r in st.rules if r.rule_id == rule_id), None)
    if not removed:
        raise HTTPException(status_code=404, detail="规则不存在")
    st.rules = [r for r in st.rules if r.rule_id != rule_id]
    _plan(st)
    store.commit_change(
        st,
        removed.target_item_id or "global",
        "delete_rule",
        f"移除规则：{removed.target_label}（{rule_type_label(removed)}）",
    )
    return _refresh(st, display=True)


@app.patch("/api/scenes/{scene_id}/items/{item_id}", response_model=SceneState)
def update_item(scene_id: str, item_id: str, body: UpdateItemRequest, expected_revision: int | None = None) -> SceneState:
    """草稿箱人工审核与属性/尺寸修正（修改后自动同步重算 3D 排布方案并写入可撤回台账）。"""
    st = _writable(scene_id, expected_revision)
    target = next((it for it in st.items if it.item_id == item_id), None)
    if not target:
        raise HTTPException(status_code=404, detail=f"未找到物品: {item_id}")

    changes: list[str] = []
    g = target.geometry
    old_center, old_angle, old_height = g.center_before_mm, g.yaw_deg, g.dims_mm[2]
    old_limits = target.max_load_g, target.shelf_limits_g
    move_request = any(v is not None for v in (body.center_xy_mm, body.support_id, body.support_level, body.yaw_deg))
    if move_request and not st.space:
        raise HTTPException(422, "地面位置仅适用于开放空间")
    if move_request and target.inventory_status != "stored":
        raise HTTPException(409, "不在场的物品不能更改位置")
    for key, label in (("role", "角色"), ("group", "分组"), ("weight_g", "自重 g"), ("max_load_g", "承重 g")):
        val = getattr(body, key)
        if key in body.model_fields_set and getattr(target, key) != val:
            if key == "role" and val is None:
                raise HTTPException(422, "请选择物品角色")
            setattr(target, key, val)
            changes.append(f"{label}→{val if val is not None else '未指定'}")
    if target.role == "obstacle":
        target.movable = False
    if body.support_verified is not None and body.support_verified != g.support_verified:
        g.support_verified = body.support_verified
        changes.append("已核对顶面" if g.support_verified else "取消顶面核对")
    profile_changed = body.profile is not None and body.profile != target.geometry.profile
    if profile_changed:
        if target.geometry.surface is not None:
            raise HTTPException(409, "不能用模板覆盖直接模型")
        target.geometry.profile = body.profile
        target.geometry.rest_pose = "unknown"
        target.shelf_limits_g = {}
        target.level_groups = {}
        g.rack_mm = None
        g.support_verified = False
        changes.append(f"造型→{body.profile}")
    for key in ("name", "shape", "movable_or_open_direction", "orientation_constraint", "no_stack_above"):
        val = getattr(body, key)
        if val is not None and val != getattr(target.attributes, key).value:
            setattr(target.attributes, key, VlmField(value=val, source_type="user", evidence="人工修改"))
            target.attributes.unknown_reason.pop(key, None)
            target.attributes.review_fields = [f for f in target.attributes.review_fields if f != key]

    if body.name is not None:
        target.attributes.name.value = body.name
        changes.append(f"名称→{body.name}")
    if body.shape is not None:
        target.attributes.shape.value = body.shape
        target.geometry.is_curved_skipped = body.shape in ("圆柱", "球状")
        changes.append(f"形状→{body.shape}")
    if body.movable_or_open_direction is not None:
        target.attributes.movable_or_open_direction.value = body.movable_or_open_direction
        changes.append(f"开合→{body.movable_or_open_direction}")
    if body.no_stack_above is not None:
        target.attributes.no_stack_above.value = body.no_stack_above
        changes.append(f"上方禁叠→{'是' if body.no_stack_above else '否'}")
    if body.orientation_constraint is not None:
        target.attributes.orientation_constraint.value = body.orientation_constraint
        changes.append(f"朝向→{body.orientation_constraint}")
    if body.access_frequency is not None:
        target.geometry.access_frequency = body.access_frequency
        changes.append(f"频次→{body.access_frequency}")
    if body.weight_class is not None:
        target.geometry.weight_class = body.weight_class
        changes.append(f"重量→{body.weight_class}")
    if body.dims_mm is not None:
        if min(body.dims_mm) < 1 or max(body.dims_mm) > 10000:
            raise HTTPException(422, "请核对包络尺寸")
        if target.geometry.surface and any(
            abs(v) > d / 2 + 1e-5 for point in target.geometry.surface.vertices_mm for v, d in zip(point, body.dims_mm)
        ):
            raise HTTPException(422, "不能缩小至已观测网格以内")
        if body.dims_mm != g.dims_mm:
            g.support_verified = body.support_verified is True and not profile_changed
        target.geometry.dims_mm = body.dims_mm
        if not st.space:
            g.center_before_mm = (*old_center[:2], old_center[2] + (body.dims_mm[2] - old_height) / 2)
        changes.append(f"尺寸→{body.dims_mm[0]:.0f}×{body.dims_mm[1]:.0f}×{body.dims_mm[2]:.0f}mm")
    levels_changed = "rack_mm" in body.model_fields_set and body.rack_mm != g.rack_mm
    if not st.space and (body.rack_mm or body.front_clearance_mm or body.level_groups):
        raise HTTPException(422, "原位家具的量测和操作区仅用于开放空间")
    if levels_changed:
        g.rack_mm = body.rack_mm
        g.support_verified = body.support_verified is True
        changes.append("校正层板离地高度和板厚" if g.rack_mm else "恢复模板层高")
    if body.front_clearance_mm is not None and g.front_clearance_mm != body.front_clearance_mm:
        g.front_clearance_mm = body.front_clearance_mm
        changes.append(f"正面留空→{body.front_clearance_mm:g} mm")
    if body.level_groups is not None and body.level_groups != target.level_groups:
        target.level_groups = body.level_groups
        changes.append("更新层板用途")
    if body.shelf_limits_g is not None and target.shelf_limits_g != body.shelf_limits_g:
        target.shelf_limits_g = body.shelf_limits_g
        changes.append("更新层板上限")
    if (old_limits != (target.max_load_g, target.shelf_limits_g)
            and body.support_verified is not True and g.support_verified):
        g.support_verified = False
        changes.append("载荷已变更，待重新核实")
    if is_furniture(target) and target.role == "object":
        if body.role == "object" and g.profile in FURNITURE:
            raise HTTPException(422, "家具造型不能登记为散件，请选择家具或固定障碍")
        target.role = "furniture"
    if structural(target):
        g.weight_class = "heavy"
    if st.space and target.role in ("furniture", "obstacle") and (body.support_id or g.comp_id_before) != "floor":
        raise HTTPException(422, "家具和障碍请记录在地面上，不能当作上件")
    if body.allow_furniture_move is not None:
        if body.allow_furniture_move and (not is_furniture(target) or g.weight_class != "light"):
            raise HTTPException(422, "只有标为轻便且单独允许的家具可以挪动，重型家具始终保留原位")
        if target.allow_furniture_move != body.allow_furniture_move:
            changes.append("允许移动轻便家具" if body.allow_furniture_move else "家具保留原位")
        target.allow_furniture_move = body.allow_furniture_move
        if is_furniture(target):
            target.movable = target.allow_furniture_move
    if not is_furniture(target) or g.weight_class != "light":
        target.allow_furniture_move = False
    if furniture_lock(target):
        target.movable = False
    elif body.movable is not None and target.role != "obstacle":
        target.movable = body.movable
        changes.append("锁定固定不可动" if not body.movable else "允许移动排布")
    if body.review_status is not None:
        target.review_status = body.review_status
        changes.append("草稿箱已人工确认入库" if body.review_status == "confirmed" else "退回草稿箱")

    try:
        check_limits(target)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if st.space and (move_request or levels_changed or profile_changed or g.dims_mm[2] != old_height):
        try:
            update_pose(st, target, body, old_center, old_angle)
            if move_request:
                changes.append("校正原位")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    if st.space and (move_request or levels_changed or body.dims_mm is not None or body.profile is not None):
        try:
            verify_location(st, [item_id])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    _plan(st)

    action = "confirm_draft" if body.review_status == "confirmed" and len(changes) == 1 else "update_item"
    detail = f"{target.attributes.name.value or item_id}：" + ("，".join(changes) if changes else "核对保存")
    store.commit_change(st, item_id, action, detail)
    return _refresh(st, display=True)


@app.post("/api/scenes/{scene_id}/items/{item_id}/inventory", response_model=SceneState)
def inventory_action(scene_id: str, item_id: str, body: InventoryActionRequest, expected_revision: int | None = None) -> SceneState:
    """存取与借出流水（取出、借给某人、归还入柜），自动重算空间并支持一键撤回。"""
    st = _writable(scene_id, expected_revision)
    target = next((it for it in st.items if it.item_id == item_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="物品不存在")

    nm = str(target.attributes.name.value or item_id)

    if (body.action == "return_item") == (target.inventory_status == "stored"):
        raise HTTPException(409, "库存状态不支持本次操作")
    if st.space and body.action != "return_item" and any(
        it.inventory_status == "stored" and it.geometry.comp_id_before == item_id for it in st.items
    ):
        raise HTTPException(409, "上方还有物品，请先移走再取出支座")
    if st.space and body.action != "return_item" and target.role == "obstacle":
        raise HTTPException(409, "固定障碍不参加存取，请核对角色")
    if st.space and body.action != "return_item" and furniture_lock(target):
        raise HTTPException(409, "原位保留的家具不作为散件取出或借出")
    if body.action == "take_out":
        target.inventory_status = "taken_out"
        target.borrower = None
        detail = f"取出「{nm}」" + (f"（{body.note}）" if body.note else "")
    elif body.action == "lend":
        who = (body.borrower or "同学").strip()
        target.inventory_status = "lent"
        target.borrower = who
        detail = f"将「{nm}」借给 {who}"
    else:
        target.inventory_status = "stored"
        target.borrower = None
        detail = f"归还「{nm}」至原位"
        if st.space:
            try:
                verify_location(st, [item_id])
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc

    _plan(st)
    store.commit_change(st, item_id, body.action, detail, borrower=target.borrower)
    return _refresh(st, display=True)


@app.get("/api/scenes/{scene_id}/ledger")
def get_ledger(scene_id: str) -> dict[str, Any]:
    return {"events": [e.model_dump() for e in store.list_ledger(scene_id)]}


@app.post("/api/scenes/{scene_id}/ledger/undo")
def undo_ledger(scene_id: str, expected_revision: int | None = None) -> dict[str, Any]:
    try:
        message, previous = store.undo_last_event(scene_id, expected_revision)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _refresh(previous, display=True)
    return {"ok": True, "message": message, "scene": previous.model_dump()}


@app.get("/api/gpu/config")
def get_gpu_config() -> RemoteGpuConfig:
    return RemoteGpuConfig(
        endpoint_url=store.get_config("gpu_endpoint_url", ""),
        recon_model=store.get_config("recon_model", "DA3-LARGE-1.1(use_ray_pose=True)"),
        seg_vocab=store.get_config("seg_vocab", "box. bottle. can. bag. package. cup."),
        vlm_model=store.get_config("vlm_model", "Qwen/Qwen2.5-VL-7B-Instruct"),
    )


@app.post("/api/gpu/config")
def save_gpu_config(cfg: RemoteGpuConfig) -> RemoteGpuConfig:
    store.set_config("gpu_endpoint_url", cfg.endpoint_url.strip())
    store.set_config("recon_model", cfg.recon_model.strip())
    store.set_config("seg_vocab", cfg.seg_vocab.strip())
    store.set_config("vlm_model", cfg.vlm_model.strip())
    return cfg


@app.post("/api/scenes/upload-photos")
async def upload_photos(files: list[UploadFile] = File(...)) -> dict[str, Any]:
    """接收手机多视角原图（保留原始字节不经压缩），落盘至 data/uploads/ 供远程 4090 D / Colab A100 批跑。"""
    batch_dir = UPLOAD_DIR / f"batch_{uuid4().hex}"
    batch_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for f in files:
        content = await f.read()
        out_p = batch_dir / Path(f.filename or "photo.jpg").name
        out_p.write_bytes(content)
        saved.append({"filename": out_p.name, "bytes": len(content)})
    return {
        "batch_dir": batch_dir.name,
        "count": len(saved),
        "files": saved,
        "remote_gpu_configured": bool(store.get_config("gpu_endpoint_url", "")),
        "next_step": "原图已接收，尚未执行推理。请离线完成重建、分件与标定。",
    }


@app.get("/api/assets/syn_img_001.jpg")
def serve_syn_photo():
    p = SYN_IMG_DIR / "00_raw_images" / "img_001.jpg"
    if not p.exists():
        p = SYN_IMG_DIR / "img_001.jpg"
    if not p.exists():
        raise HTTPException(status_code=404, detail="参考实拍图不存在")
    return FileResponse(str(p), media_type="image/jpeg")


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))
