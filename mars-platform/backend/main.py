"""
MARS 基础应用框架 FastAPI 服务入口（同时托管前端静态文件，单端口零跨域）。
默认启动：uvicorn backend.main:app --host 127.0.0.1 --port 8088
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from mars_core.pipeline import (
    SYN_IMG_DIR,
    build_dorm_35cm_triarm_scene,
    build_real_4090d_scene,
)
from mars_core.schemas import (
    InventoryActionRequest,
    ParseRuleRequest,
    PlanRequest,
    SceneItem,
    SceneState,
    UpdateItemRequest,
)
from mars_core.stage_planner import compute_storage_plan
from mars_core.stage_rules import parse_preference_rules, rule_type_label
from backend.storage import MarsStore

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"
DATA_DIR = ROOT_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.environ.get("MARS_DB_PATH", str(DATA_DIR / "mars_ledger.sqlite")))

store = MarsStore(DB_PATH)


def ensure_default_scenes() -> None:
    """首次启动时自动载入 3 个真实联调与标杆场景（包含 2 组真实 4090 D 实测点云）。"""
    existing = {s["scene_id"] for s in store.list_scene_summaries()}
    if "scene_4090d_da3large" not in existing:
        try:
            store.save_scene(build_real_4090d_scene("da3large"))
        except Exception:
            pass
    if "scene_4090d_vggt" not in existing:
        try:
            store.save_scene(build_real_4090d_scene("vggt"))
        except Exception:
            pass
    if "scene_dorm_35cm_triarm" not in existing:
        store.save_scene(build_dorm_35cm_triarm_scene())
    else:
        # Upgrade existing seeded scenes if created before OR-Tools CP-SAT + immobile item update
        dorm = store.get_scene("scene_dorm_35cm_triarm")
        if dorm and (len(dorm.items) < 6 or not dorm.plan or "CP-SAT" not in dorm.plan.solver_backend):
            store.save_scene(build_dorm_35cm_triarm_scene())
        for sid, m in (("scene_4090d_da3large", "da3large"), ("scene_4090d_vggt", "vggt")):
            sc = store.get_scene(sid)
            if sc and (not sc.plan or "CP-SAT" not in sc.plan.solver_backend):
                try:
                    store.save_scene(build_real_4090d_scene(m))  # type: ignore[arg-type]
                except Exception:
                    pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ensure_default_scenes()
    yield


app = FastAPI(title="MARS 智能收纳平台 API", version="0.2.0", lifespan=lifespan)


class RemoteGpuConfig(BaseModel):
    endpoint_url: str = ""
    recon_model: str = "DA3-LARGE-1.1(use_ray_pose=True)"
    seg_vocab: str = "box. bottle. can. bag. package. cup."
    vlm_model: str = "Qwen/Qwen2.5-VL-7B-Instruct"


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": "0.2.0",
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
    return {"scenes": store.list_scene_summaries()}


@app.get("/api/scenes/{scene_id}", response_model=SceneState)
def get_scene(scene_id: str) -> SceneState:
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail=f"未找到场景: {scene_id}")
    return st


@app.post("/api/scenes/{scene_id}/rerun-pipeline", response_model=SceneState)
def rerun_pipeline(scene_id: str) -> SceneState:
    """现场重新执行真实的 4090 D 点云三阶段滤波 → L2.5 柜体拟合 → Role D 标定 → C 清洗 → 规划器闭环。"""
    if scene_id == "scene_4090d_vggt":
        st = build_real_4090d_scene("vggt")
    elif scene_id == "scene_4090d_da3large":
        st = build_real_4090d_scene("da3large")
    elif scene_id == "scene_dorm_35cm_triarm":
        st = build_dorm_35cm_triarm_scene()
    else:
        raise HTTPException(status_code=404, detail="该场景不支持内置重跑")
    store.save_scene(st)
    return st


@app.post("/api/scenes/{scene_id}/plan", response_model=SceneState)
def replan_scene(scene_id: str, body: PlanRequest) -> SceneState:
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail="场景不存在")
    st.plan = compute_storage_plan(
        st.cabinet,
        st.items,
        strategy=body.strategy,
        lid_clearance_mm=body.lid_clearance_mm,
        gap_mm=body.gap_mm,
        rules=st.rules,
    )
    st.pipeline_logs.append(
        f"[Planner] {st.plan.solver_backend} 策略={body.strategy}（{st.plan.solve_time_ms} ms）：碰撞={st.plan.collision_count}，缓冲区峰值={st.plan.buffer_peak_count} 件"
    )
    store.save_scene(st)
    return st


@app.post("/api/scenes/{scene_id}/rules/parse")
def parse_rules_endpoint(scene_id: str, body: ParseRuleRequest) -> dict[str, Any]:
    """将中文自然语言收纳偏好解析为待确认草稿规则（LLM_DRAFT），不自动修改排布。"""
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail="场景不存在")
    new_rules = parse_preference_rules(body.text, st.items, st.rules)
    if not new_rules:
        raise HTTPException(
            status_code=400,
            detail="未识别到明确约束意图，可尝试输入如「水杯每天用放前排」「插排不要动」「收纳盒上面不能压」「药品盒上方留空120mm」",
        )
    st.rules.extend(new_rules)
    store.save_scene(st)
    summary = "；".join(f"{r.target_label}:{rule_type_label(r)}" for r in new_rules)
    store.add_ledger_event(scene_id, new_rules[0].target_item_id or "global", "add_rule", f"解析草稿规则：{summary}")
    return {
        "parsed_count": len(new_rules),
        "new_rules": [r.model_dump() for r in new_rules],
        "scene": st.model_dump(),
    }


@app.post("/api/scenes/{scene_id}/rules/{rule_id}/confirm", response_model=SceneState)
def confirm_rule_endpoint(scene_id: str, rule_id: str) -> SceneState:
    """人工确认草稿规则（LLM_DRAFT → USER_CONFIRMED），立即触发 OR-Tools CP-SAT 重新求解。"""
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail="场景不存在")
    target_rule = next((r for r in st.rules if r.rule_id == rule_id), None)
    if not target_rule:
        raise HTTPException(status_code=404, detail="规则不存在")
    target_rule.source = "USER_CONFIRMED"
    if target_rule.constraint_type == "IMMOBILE" and target_rule.target_item_id:
        for it in st.items:
            if it.item_id == target_rule.target_item_id:
                it.movable = False
    strategy = st.plan.strategy if st.plan else "balanced"
    st.plan = compute_storage_plan(st.cabinet, st.items, strategy=strategy, rules=st.rules)
    st.pipeline_logs.append(f"[Rules] 已确认生效规则「{target_rule.target_label} - {rule_type_label(target_rule)}」并触发 CP-SAT 重算")
    store.save_scene(st)
    store.add_ledger_event(
        scene_id,
        target_rule.target_item_id or "global",
        "confirm_rule",
        f"确认规则生效：{target_rule.target_label}（{rule_type_label(target_rule)}）",
    )
    return st


@app.delete("/api/scenes/{scene_id}/rules/{rule_id}", response_model=SceneState)
def delete_rule_endpoint(scene_id: str, rule_id: str) -> SceneState:
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail="场景不存在")
    removed = next((r for r in st.rules if r.rule_id == rule_id), None)
    if not removed:
        raise HTTPException(status_code=404, detail="规则不存在")
    st.rules = [r for r in st.rules if r.rule_id != rule_id]
    strategy = st.plan.strategy if st.plan else "balanced"
    st.plan = compute_storage_plan(st.cabinet, st.items, strategy=strategy, rules=st.rules)
    store.save_scene(st)
    store.add_ledger_event(
        scene_id,
        removed.target_item_id or "global",
        "delete_rule",
        f"移除规则：{removed.target_label}（{rule_type_label(removed)}）",
    )
    return st


@app.patch("/api/scenes/{scene_id}/items/{item_id}", response_model=SceneState)
def update_item(scene_id: str, item_id: str, body: UpdateItemRequest) -> SceneState:
    """草稿箱人工审核与属性/尺寸修正（修改后自动同步重算 3D 排布方案并写入可撤回台账）。"""
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail="场景不存在")
    target = next((it for it in st.items if it.item_id == item_id), None)
    if not target:
        raise HTTPException(status_code=404, detail=f"未找到物品: {item_id}")

    prev_snap = target.model_dump()
    changes: list[str] = []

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
        target.geometry.dims_mm = body.dims_mm
        changes.append(f"尺寸→{body.dims_mm[0]:.0f}×{body.dims_mm[1]:.0f}×{body.dims_mm[2]:.0f}mm")
    if body.movable is not None:
        target.movable = body.movable
        changes.append("锁定固定不可动" if not body.movable else "允许移动排布")
    if body.review_status is not None:
        target.review_status = body.review_status
        changes.append("草稿箱已人工确认入库" if body.review_status == "confirmed" else "退回草稿箱")

    strategy = st.plan.strategy if st.plan else "balanced"
    st.plan = compute_storage_plan(st.cabinet, st.items, strategy=strategy, rules=st.rules)
    store.save_scene(st)

    action = "confirm_draft" if body.review_status == "confirmed" and len(changes) == 1 else "update_item"
    detail = f"{target.attributes.name.value or item_id}：" + ("，".join(changes) if changes else "核对保存")
    store.add_ledger_event(scene_id, item_id, action, detail, prev_item_snapshot=prev_snap)
    return st


@app.post("/api/scenes/{scene_id}/items/{item_id}/inventory", response_model=SceneState)
def inventory_action(scene_id: str, item_id: str, body: InventoryActionRequest) -> SceneState:
    """存取与借出流水（取出、借给某人、归还入柜），自动重算空间并支持一键撤回。"""
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail="场景不存在")
    target = next((it for it in st.items if it.item_id == item_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="物品不存在")

    prev_snap = target.model_dump()
    nm = str(target.attributes.name.value or item_id)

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
        detail = f"归还「{nm}」入柜"

    strategy = st.plan.strategy if st.plan else "balanced"
    st.plan = compute_storage_plan(st.cabinet, st.items, strategy=strategy, rules=st.rules)
    store.save_scene(st)
    store.add_ledger_event(scene_id, item_id, body.action, detail, prev_item_snapshot=prev_snap, borrower=target.borrower)
    return st


@app.get("/api/scenes/{scene_id}/ledger")
def get_ledger(scene_id: str) -> dict[str, Any]:
    return {"events": [e.model_dump() for e in store.list_ledger(scene_id)]}


@app.post("/api/scenes/{scene_id}/ledger/undo")
def undo_ledger(scene_id: str) -> dict[str, Any]:
    st = store.get_scene(scene_id)
    if not st:
        raise HTTPException(status_code=404, detail="场景不存在")
    ok, msg, prev_item_dict = store.undo_last_event(scene_id)
    if not ok or prev_item_dict is None:
        raise HTTPException(status_code=400, detail=msg)
    restored = SceneItem.model_validate(prev_item_dict)
    st.items = [restored if it.item_id == restored.item_id else it for it in st.items]
    strategy = st.plan.strategy if st.plan else "balanced"
    st.plan = compute_storage_plan(st.cabinet, st.items, strategy=strategy, rules=st.rules)
    store.save_scene(st)
    return {"ok": True, "message": msg, "scene": st.model_dump()}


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
    batch_dir = UPLOAD_DIR / f"batch_{len(list(UPLOAD_DIR.glob('batch_*'))) + 1:03d}"
    batch_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for f in files:
        content = await f.read()
        out_p = batch_dir / Path(f.filename or "photo.jpg").name
        out_p.write_bytes(content)
        saved.append({"filename": out_p.name, "bytes": len(content)})
    return {
        "batch_dir": str(batch_dir),
        "count": len(saved),
        "files": saved,
        "remote_gpu_configured": bool(store.get_config("gpu_endpoint_url", "")),
        "next_step": "原图已无损落盘；配置校内 4090 D 或 Colab GPU 推理地址后即可一键触发全链路重建。",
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
