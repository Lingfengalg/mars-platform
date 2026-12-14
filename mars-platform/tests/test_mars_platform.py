"""MARS 基础应用框架全链路单元测试与真实 4090 D 点云集成测试。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient

from mars_core.stage_a_recon import infer_resize_crop_spec, lookup_3d_point
from mars_core.stage_b_segment import Mask3DCluster, match_cross_view_3d_ids, project_mask_to_3d_points
from mars_core.stage_c_vlm import aggregate_vlm_runs, sanitize_single_vlm_output
from mars_core.stage_d_calibrate import calibrate_from_tri_arm
from mars_core.stage_geom_l2_l25 import fit_item_l2_obb
from mars_core.ingest_real_scene import ingest_real_scene_from_files
from mars_core.pipeline import build_dorm_35cm_triarm_scene, build_real_4090d_scene
from mars_core.stage_planner import compute_storage_plan
from mars_core.stage_rules import parse_preference_rules


def test_stage_a_crop_and_boundary_clamp():
    # VGGT portrait 3024x4032 -> 518x518 crops 12.5% top/bottom
    spec = infer_resize_crop_spec(3024, 4032, 518, 518, mode="vggt_crop")
    assert spec.crop_y0 == pytest.approx(504.0, abs=1.0)
    # Out-of-crop top pixel must report in_crop=False
    _, _, in_top = spec.orig_to_model(1500.0, 100.0)
    assert not in_top
    # Boundary v=479.88 on 640x480 must NOT crash
    spec43 = infer_resize_crop_spec(640, 480, 504, 378, mode="da3_scale")
    pm = np.ones((378, 504, 3), dtype=np.float64)
    pt, ok = lookup_3d_point(pm, spec43, 320.0, 479.88)
    assert ok and pt is not None


def test_stage_b_3d_projection_and_cross_view_id():
    pm = np.zeros((40, 40, 3), dtype=np.float64)
    pm[:, :, 2] = 500.0
    # Inject a flying background spike at mask border
    pm[10, 10:30, 2] = 1800.0
    mask = np.zeros((40, 40), dtype=bool)
    mask[10:30, 10:30] = True
    pts = project_mask_to_3d_points(mask, pm, erode_px=1, max_jump_mm=30.0)
    assert len(pts) > 50
    assert float(pts[:, 2].max()) < 600.0  # border spike removed

    # 3 views of 2 distinct objects -> 100% consistent IDs
    c_views = []
    for v in range(3):
        c1 = Mask3DCluster(v, 0, np.zeros((10, 3)), np.array([100.0 + v * 3, 120.0, 50.0]), np.array([50, 70, 0]), np.array([150, 170, 100]))
        c2 = Mask3DCluster(v, 1, np.zeros((10, 3)), np.array([340.0 - v * 2, 130.0, 50.0]), np.array([290, 80, 0]), np.array([390, 180, 100]))
        c_views.append([c1, c2] if v % 2 == 0 else [c2, c1])  # scrambled detection order!
    tracks = match_cross_view_3d_ids(c_views)
    assert len(tracks) == 2
    assert all(len(hist) == 3 for hist in tracks.values())


def test_stage_d_tri_arm_and_anisotropy_alert():
    cal_ok = calibrate_from_tri_arm((120.0, 90.0, 60.0), (0.120, 0.0902, 0.0598), [("宽", "X", 450.0, 0.451)])
    assert not cal_ok.anisotropy_alert
    assert cal_ok.mre_pct is not None and cal_ok.mre_pct < 1.0

    cal_bad = calibrate_from_tri_arm((120.0, 90.0, 60.0), (0.120, 0.090, 0.052))
    assert cal_bad.anisotropy_alert
    assert cal_bad.anisotropy_pct > 10.0


def test_stage_geom_l2_obb_and_cylinder_symmetry():
    rng = np.random.default_rng(0)
    # Noisy 200x100x80 mm box surface
    pts = []
    for x in (0.0, 200.0):
        pts.append(np.column_stack([np.full(300, x), rng.uniform(0, 100, 300), rng.uniform(0, 80, 300)]))
    for y in (0.0, 100.0):
        pts.append(np.column_stack([rng.uniform(0, 200, 300), np.full(300, y), rng.uniform(0, 80, 300)]))
    for z in (0.0, 80.0):
        pts.append(np.column_stack([rng.uniform(0, 200, 300), rng.uniform(0, 100, 300), np.full(300, z)]))
    box_pts = np.vstack(pts) + rng.normal(0, 1.5, (1800, 3))
    res = fit_item_l2_obb(box_pts)
    assert res["ok"]
    assert abs(res["dims_mm"][0] - 200.0) < 3.0
    assert abs(res["dims_mm"][1] - 100.0) < 3.0
    assert abs(res["dims_mm"][2] - 80.0) < 3.0

    # Front-half cylinder (r=40mm -> diameter 80mm, back missing -> depth ~40mm) completed via C cylinder hint!
    theta = rng.uniform(-np.pi / 2, np.pi / 2, 1200)
    z = rng.uniform(0, 100, 1200)
    cyl_pts = np.column_stack([40.0 * np.sin(theta), 40.0 * (1.0 - np.cos(theta)), z])
    res_cyl = fit_item_l2_obb(cyl_pts, shape_hint="圆柱")
    assert res_cyl["ok"] and res_cyl["is_curved_skipped"]
    assert "Y" in res_cyl["unreliable_axes"]
    assert res_cyl["symmetry_completed"]
    assert res_cyl["dims_mm"][1] == pytest.approx(res_cyl["dims_mm"][0], abs=1.0)


def test_stage_c_postprocess_and_3run_vote():
    # Reproduce exact two Qwen2.5-VL-7B bugs caught on Colab L4
    buggy = {
        "fields": {
            "name": {"value": "牛奶盒", "evidence": "红色包装盒", "source_type": "photo_visible"},
            "category": {"value": "饮品", "evidence": "乳制品盒", "source_type": "photo_visible"},
            "shape": {"value": "长方体", "evidence": "方形", "source_type": "photo_visible"},
            "movable_or_open_direction": {"value": "向上开盖", "evidence": "顶盖", "source_type": "photo_visible"},
            "no_stack_above": {"value": None, "evidence": "不确定", "source_type": "unknown"},
            "orientation_constraint": {"value": "必须直立", "evidence": "盒口在上", "source_type": "photo_visible"},
            "stable_poses": {"value": ["直立"], "evidence": "平底", "source_type": "photo_visible"},
            "center_of_mass_hint": {"value": "偏下", "evidence": "液体", "source_type": "photo_visible"},
        },
        "unknown_reason": {},
    }
    cleaned, fixes = sanitize_single_vlm_output(buggy)
    assert cleaned["fields"]["orientation_constraint"]["source_type"] == "model_inferred"
    assert "no_stack_above" in cleaned["unknown_reason"]
    assert len(fixes) >= 4

    alt = {**buggy, "fields": {**buggy["fields"], "movable_or_open_direction": {"value": "无法判断", "evidence": "反光", "source_type": "unknown"}}}
    agg = aggregate_vlm_runs([buggy, buggy, alt])
    assert agg.movable_or_open_direction.value == "向上开盖"
    assert agg.flip_count == 1


def test_real_4090d_vggt_and_da3large_pipeline_e2e():
    for m in ("vggt", "da3large"):
        sc = build_real_4090d_scene(m)
        c0 = sc.cabinet.compartments[0]
        assert abs(c0.inner_width_x - 880.0) < 15.0
        assert abs(c0.inner_depth_y - 320.0) < 15.0
        assert sc.calibration.mre_pct is not None and sc.calibration.mre_pct < 2.0
        assert sc.plan is not None and sc.plan.collision_count == 0
        assert len(sc.pointcloud_preview) > 500


def test_planner_all_strategies_zero_collision():
    sc = build_dorm_35cm_triarm_scene()
    for strat in ("balanced", "compact", "easy_access"):
        pl = compute_storage_plan(sc.cabinet, sc.items, strategy=strat, rules=sc.rules)
        assert "CP-SAT" in pl.solver_backend
        assert pl.collision_count == 0
        assert len(pl.unplaced_ids) == 0
        assert all(ck.passed for ck in pl.constraint_checks)
        # Fixed immobile power strip (item_06) must stay pinned in comp_01 near original spot
        p6 = next(p for p in pl.placements if p.item_id == "item_06")
        assert p6.fixed_in_place and p6.comp_id == "comp_01"
        assert abs(p6.center_mm[0] - 380.0) <= 10.0 and abs(p6.center_mm[1] - 265.0) <= 10.0


def test_rules_parse_confirm_and_running_buffers():
    sc = build_dorm_35cm_triarm_scene()
    parsed = parse_preference_rules("马克杯每天用放最前排，药品盒上方留空120mm", sc.items, sc.rules)
    assert len(parsed) == 2
    assert all(r.source == "LLM_DRAFT" for r in parsed)
    r_cup = next(r for r in parsed if r.constraint_type == "PREFER_FRONT")
    r_lid = next(r for r in parsed if r.constraint_type == "LID_CLEARANCE")
    assert r_cup.target_item_id == "item_02"
    assert r_lid.target_item_id == "item_01" and r_lid.value_mm == pytest.approx(120.0)

    # Confirm rules and verify CP-SAT enforces 120mm lid clearance strictly
    for r in parsed:
        r.source = "USER_CONFIRMED"
    pl = compute_storage_plan(sc.cabinet, sc.items, strategy="balanced", rules=sc.rules + parsed)
    assert pl.collision_count == 0 and len(pl.unplaced_ids) == 0
    p1 = next(p for p in pl.placements if p.item_id == "item_01")
    assert p1.lid_clearance_mm == pytest.approx(120.0)
    assert len(pl.move_steps) >= 2


def test_offline_real_scene_ingest_cli():
    gt_tpl = Path(__file__).resolve().parent.parent / "docs" / "scene_real_v1_gt_template.json"
    st, rep = ingest_real_scene_from_files(
        scene_id="scene_real_test",
        title="真实宿舍测试",
        gt_json_path=gt_tpl,
    )
    assert st.plan is not None and st.plan.collision_count == 0
    assert rep["mre_pct"] is not None and rep["mre_pct"] < 2.0
    p_fix = next(p for p in st.plan.placements if p.item_id == "real_03")
    assert p_fix.fixed_in_place


def test_fastapi_full_lifecycle():
    with tempfile.TemporaryDirectory() as td:
        os.environ["MARS_DB_PATH"] = str(Path(td) / "test.sqlite")
        # Import app with isolated test store
        from backend import main as bm
        from backend.storage import MarsStore

        bm.store = MarsStore(Path(td) / "test.sqlite")
        bm.ensure_default_scenes()
        client = TestClient(bm.app)

        r = client.get("/api/health")
        assert r.status_code == 200 and r.json()["status"] == "ok"

        scenes = client.get("/api/scenes").json()["scenes"]
        assert len(scenes) >= 3

        sid = "scene_dorm_35cm_triarm"
        st = client.get(f"/api/scenes/{sid}").json()
        assert st["plan"]["collision_count"] == 0

        # Draft confirm + edit item
        upd = client.patch(f"/api/scenes/{sid}/items/item_01", json={"review_status": "confirmed", "access_frequency": "high"})
        assert upd.status_code == 200
        it1 = next(x for x in upd.json()["items"] if x["item_id"] == "item_01")
        assert it1["review_status"] == "confirmed"

        # Lend & undo
        lend = client.post(f"/api/scenes/{sid}/items/item_02/inventory", json={"action": "lend", "borrower": "杜晟铭"})
        assert lend.status_code == 200
        it2 = next(x for x in lend.json()["items"] if x["item_id"] == "item_02")
        assert it2["inventory_status"] == "lent" and it2["borrower"] == "杜晟铭"

        undo = client.post(f"/api/scenes/{sid}/ledger/undo")
        assert undo.status_code == 200
        it2_restored = next(x for x in undo.json()["scene"]["items"] if x["item_id"] == "item_02")
        assert it2_restored["inventory_status"] == "stored"

        # Natural language preference rule parse -> confirm -> delete lifecycle
        pr = client.post(f"/api/scenes/{sid}/rules/parse", json={"text": "药品盒上方留空110mm"})
        assert pr.status_code == 200 and pr.json()["parsed_count"] == 1
        rid = pr.json()["new_rules"][0]["rule_id"]
        assert pr.json()["new_rules"][0]["source"] == "LLM_DRAFT"
        cf = client.post(f"/api/scenes/{sid}/rules/{rid}/confirm")
        assert cf.status_code == 200 and cf.json()["plan"]["collision_count"] == 0
        dl = client.delete(f"/api/scenes/{sid}/rules/{rid}")
        assert dl.status_code == 200

        # Reference photo asset must load cleanly for camera overlay mode
        photo = client.get("/api/assets/syn_img_001.jpg")
        assert photo.status_code == 200 and photo.headers["content-type"].startswith("image/")

        # GPU config save & read
        g = client.post("/api/gpu/config", json={"endpoint_url": "https://demo.trycloudflare.com"})
        assert g.status_code == 200
        assert client.get("/api/gpu/config").json()["endpoint_url"] == "https://demo.trycloudflare.com"
