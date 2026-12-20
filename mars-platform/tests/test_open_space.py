"""开放地面回归：示例、用户录入、复合占位、分组、承托、步骤与撤回。无网络、照片或正式台账。"""

from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import main as bm
from backend.storage import MarsStore
from mars_core.catalog import NewObject, add_object
from mars_core.object_models import item_mesh
from mars_core.poly import contains_points, envelope_for, part_gap, placed_parts, polygon_gap, rotate_xy
from mars_core.schemas import OpenSpace, PlanRequest, PreferenceRule, SceneState, Zone
from mars_core.shape_study import build_shape_study, pitcher_scan
from mars_core.space_geometry import SpaceModel, chain_for, classify, separated
from mars_core.space_planner import compute_space_plan
from mars_core.spaces import NewSpace, build_studio, new_space
from mars_core.support import top_info
from mars_preflight.audit import audit


@pytest.fixture(scope="module")
def original():
    return build_studio()


@pytest.fixture
def scene(original):
    return original.model_copy(deep=True)


def by_id(scene, key):
    return next(it for it in scene.items if it.item_id == key)


def find(plan, key):
    return next(p for p in plan.placements if p.item_id == key)


def verify(scene, slots=2):
    return audit(scene, gap_mm=scene.plan.gap_mm, lid_mm=scene.plan.lid_clearance_mm, slots=slots)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "store", MarsStore(tmp_path / "studio.sqlite"))
    return TestClient(bm.app)


def test_open_studio_no_cabinet_or_imaginary_ceiling(scene):
    assert scene.cabinet is None and scene.space.coord_frame == "floor_xyz"
    assert len(scene.items) == 21
    assert sum(it.role == "furniture" for it in scene.items) == 5
    assert not scene.cameras and scene.input_kind == "demo"
    assert len(scene.plan.audit["groups"]) == 5
    assert scene.plan.audit["metrics"] == {
        "before": {"in_lane": 3, "loose_small": 11, "elevated": 3, "grouped": 6, "stacked": 0},
        "after": {"in_lane": 0, "loose_small": 0, "elevated": 14, "grouped": 20, "stacked": 1}}
    assert find(scene.plan, "chair").yaw_deg == -26  # 不能为配对桌椅而自动转动家具。
    assert find(scene.plan, "laptop").yaw_deg == 352  # 顺应书桌原始 -8° 朝向
    assert find(scene.plan, "wrench").yaw_deg == 12
    assert find(scene.plan, "lamp").center_mm[2] > 900
    assert find(scene.plan, "wrench").center_mm[2] == 861
    assert find(scene.plan, "soap").lid_clearance_mm == 0
    assert find(scene.plan, "soap").dims_mm[2] == 215
    assert find(scene.plan, "parts").lid_clearance_mm == 65
    assert set(scene.plan.audit["work_pads"]) == {"desk", "bench"}
    assert all(m["margin_mm"] > 0 for m in scene.plan.audit["balance"].values())
    assert not scene.plan.audit["execution_authorized"]
    assert SceneState.model_validate_json(scene.model_dump_json()) == scene


@pytest.mark.parametrize("strategy", ["balanced", "compact", "easy_access"])
def test_delivered_steps_replay_without_moving_furniture(scene, strategy):
    config = PlanRequest(strategy=strategy)
    old_geometry = [it.geometry.model_dump_json() for it in scene.items]
    p = scene.plan = compute_space_plan(scene, config)
    assert p.audit["status"] == "PREVIEW" and len(p.placements) == 21
    assert all(c.passed for c in p.constraint_checks)
    assert p.audit["metrics"]["after"]["in_lane"] == 0
    assert [it.geometry.model_dump_json() for it in scene.items] == old_geometry
    locked = {it.item_id for it in scene.items if it.role == "furniture"}
    assert locked == set(p.audit["fixed"]) and not locked.intersection(t.item_id for t in p.move_steps)
    assert len(p.move_steps) == 14 and p.buffer_peak_count == 0
    assert set(p.audit["retained"]) == {"lamp", "luggage"}
    assert not set(p.audit["retained"]).intersection(t.item_id for t in p.move_steps)
    for k in p.audit["retained"]:
        g = by_id(scene, k).geometry
        assert not find(p, k).fixed_in_place
        assert find(p, k).center_mm == g.center_before_mm and find(p, k).yaw_deg == g.yaw_deg
    for k in locked:
        g = by_id(scene, k).geometry
        assert find(p, k).center_mm == g.center_before_mm
        assert find(p, k).yaw_deg == g.yaw_deg and find(p, k).fixed_in_place
    checked = verify(scene)
    assert checked["status"] == "PREVIEW" and checked["movement"]["steps_completed"] == len(p.move_steps)
    assert p.placements == compute_space_plan(scene, config).placements


def test_replay_rejects_phony_success_and_sequence(scene):
    p = scene.plan
    p.audit.clear()
    p.collision_count = 0
    p.move_steps[0].item_id = "desk"
    assert verify(scene)["movement"]["errors"][0]["code"] == "INVALID_STEP"
    p = scene.plan = compute_space_plan(scene)
    find(p, "notebook").dims_mm = (1, 1, 1)
    assert "SIZE_CHANGED" in {e["code"] for e in verify(scene)["failures"]}


def test_support_order_prevents_overload_and_unsupported(scene):
    a = scene.plan.audit
    assert a["support"]["manual"]["used_g"] == 360 and a["support"]["desk"]["used_g"] == 7070
    assert a["balance"]["desk"]["total_known_g"] == 29070
    assert find(scene.plan, "notebook").stacked_on == "manual"
    base = by_id(scene, "manual")
    base.max_load_g = 359
    assert "LOAD" in {e["code"] for e in verify(scene)["failures"]}
    p = compute_space_plan(scene)
    assert find(p, "notebook").stacked_on != "manual"
    by_id(scene, "notebook").weight_g = None
    p = compute_space_plan(scene)
    assert find(p, "notebook").comp_id == "floor"
    assert "重量未知" in p.audit["guide"]["notebook"]["why"]
    by_id(scene, "desk").max_load_g = 3500
    p = compute_space_plan(scene)
    assert p.audit["support"]["desk"]["used_g"] <= 3500


def test_never_use_a_hollow_or_flexible_top_even_if_checkbox_wrong(scene):
    for key in ("mug", "soap", "dryer", "laptop", "strip", "refill", "wrench", "chair", "parts", "luggage"):
        it = by_id(scene, key)
        it.geometry.support_verified = True
        it.max_load_g = 50_000
        it.attributes.no_stack_above.value = False
        assert top_info(it)["status"] != "eligible"
    base = by_id(scene, "desk")
    base.geometry.support_verified = False
    assert top_info(base)["status"] == "pending"
    base.geometry.support_verified = True
    for state, kind in (("draft", "pending"), ("confirmed", "eligible")):
        base.review_status = state
        assert top_info(base)["status"] == kind


def test_confirmed_rules_win_and_furniture_under_locked_item_cannot_move(scene):
    ban = PreferenceRule(rule_id="1", raw_text="工具书上面不叠", target_item_id="manual",
                         constraint_type="NO_STACK_ABOVE")
    scene.rules = [ban]
    assert find(compute_space_plan(scene), "notebook").stacked_on == "manual"
    ban.source = "USER_CONFIRMED"
    assert find(compute_space_plan(scene), "notebook").stacked_on != "manual"
    by_id(scene, "lamp").movable = False
    # 拟定的留空区穿过重型书桌；不得靠搬走家具来满足。
    scene.space.zones[-1].rect_mm = (1850, 0, 700, 3300)
    p = compute_space_plan(scene)
    assert find(p, "desk").fixed_in_place
    assert find(p, "desk").center_mm == by_id(scene, "desk").geometry.center_before_mm
    assert p.audit["status"] == "BLOCKED"
    assert any(f["code"] == "AISLE" and "desk" in f["items"] for f in p.audit["failures"])
    assert not p.move_steps


def test_zone_priority_and_unclassified_default(scene):
    it = by_id(scene, "soap")
    assert classify(it)[0] == "清洁护理"
    it.group = "摄影器材"
    assert classify(it)[0] == "摄影器材"
    it.group = None
    it.attributes.name.value = "物品 16"
    it.geometry.profile = "case"
    assert classify(it)[0] == "待分类"
    scene.space.zones = [scene.space.zones[-1]]
    p = compute_space_plan(scene)
    assert p.audit["suggested_zones"]
    assert p.audit["metrics"]["after"]["in_lane"] == 0
    assert not p.collision_count


def test_desk_legs_are_not_a_filled_box(scene):
    m = SpaceModel(scene, scene.plan)
    desk = m.pose("desk", "floor", (1000, 1000, 375), 0)
    under = m.pose("archive", "floor", (1000, 1000, 109), 0)
    assert under.bounds[0] > desk.bounds[0] and under.bounds[2] < desk.bounds[2]
    assert separated(desk, under, 12)
    leg = m.pose("archive", "floor", (360, 725, 109), 0)
    assert not separated(desk, leg, 0)
    board = m.pose("archive", "floor", (1000, 1000, 710), 0)
    assert not separated(desk, board, 0)
    assert m.env["desk"].volume_mm3 / m.env["desk"].box_mm3 < .1


def test_conservative_polygons_protect_samples_triangles_and_declared_extents(scene):
    study = build_shape_study()
    for it in [*scene.items, *study.items]:
        mesh, env = item_mesh(it), envelope_for(it)
        pts = np.asarray(mesh.vertices_mm)
        tri = pts[np.asarray(mesh.triangles)]
        assert contains_points(env, pts).all()
        for weights in ((.5, .5, 0), (.8, .1, .1), (1/3, 1/3, 1/3)):
            assert contains_points(env, np.einsum("ijk,j->ik", tri, weights)).all()
        assert env.volume_mm3 <= env.box_mm3 * 1.001
        if it.role != "furniture":
            assert env.facets <= 30
        if mesh.source != "parametric":
            assert mesh.detail_faces > 10000 and len(mesh.triangles) <= 300
    pitcher = study.items[0]
    samples = np.asarray(pitcher_scan().points) - pitcher.geometry.center_before_mm
    assert contains_points(envelope_for(pitcher), samples).all()
    e = envelope_for(study.items[2])
    assert e.volume_mm3 < .61 * e.box_mm3
    study.items[2].geometry.dims_mm = (220, 85, 22)
    assert envelope_for(study.items[2]).basis == "guard"


def test_separation_is_not_rectangle_even_for_non_axis_yaw(scene):
    env = envelope_for(by_id(scene, "stand"))
    a = placed_parts(env, (600, 600, 250))
    b = placed_parts(env, (1000, 1000, 250), 27)
    assert part_gap(a, b) > 12  # 占位宽 490，两个外接盒在 XY 重叠
    xy = [(0, 0), (1, 0), (1, 1), (0, 1)]
    assert polygon_gap(xy, xy) == -1
    assert rotate_xy(2, 5, 90) == (-5, 2)


def test_overhang_cycle_and_stability_are_independently_blocked(scene):
    p = find(scene.plan, "notebook")
    x, y, z = p.center_mm
    p.center_mm = (x + 120, y, z)
    assert any(f["code"] == "OVERHANG" for f in verify(scene)["failures"])
    p.center_mm = (x, y, z + 5)
    assert any(f["code"] == "FLOAT" for f in verify(scene)["failures"])
    p.comp_id = p.stacked_on = "notebook"
    assert any(f["code"] == "PARENT" for f in verify(scene)["failures"])
    m = SpaceModel(scene, scene.plan)
    m.initial["manual"].parent = "notebook"
    m.initial["notebook"].parent = "manual"
    with pytest.raises(ValueError, match="成环"):
        list(chain_for("manual", m.initial))


def test_top_load_moment_not_just_projected_area(scene):
    desk = by_id(scene, "desk")
    desk.weight_g = 1  # 有意构造极轻底座和偏载
    weight = by_id(scene, "soap")
    weight.weight_g = 120
    weight.geometry.dims_mm = (16, 16, 30)
    weight.geometry.profile = "case"
    m = SpaceModel(scene, scene.plan)
    base = m.pose("desk", "floor", (1000, 1000, 375), 0)
    tilted = m.pose("soap", "desk", (1000, 1327, 765), 0)
    assert not m.stable_with({"desk": base}, tilted)
    assert m.stable_with({"desk": base}, m.pose("soap", "desk", (1000, 1050, 765), 0))


def test_add_items_without_a_cabinet_and_status_recovery(api):
    response = api.post("/api/spaces", json={"title":"共享操作区", "space":{"width_mm":3000, "depth_mm":2100}})
    assert response.status_code == 200 and not response.json()["cabinet"]
    path = "/api/scenes/" + response.json()["scene_id"]
    body = dict(name="学习书桌", comp_id="floor", profile="desk", dims_mm=[1300,650,720],
                left_front_mm=[1050,1360], max_load_g=5000, weight_g=6000, support_verified=True)
    assert api.post(path + "/model-preview", json=body).status_code == 200
    assert not api.get(path).json()["items"]
    st = api.post(path + "/items?expected_revision=0", json=body).json()
    desk = st["items"][0]["item_id"]
    assert st["items"][0]["role"] == "furniture"
    assert st["plan"]["audit"]["support"][desk]["status"] == "pending"
    assert api.post(path + "/items?expected_revision=0", json=body).status_code == 409
    key = path + "/items/" + desk
    st = api.patch(key, json={"review_status":"confirmed"}).json()
    assert st["plan"]["audit"]["support"][desk]["status"] == "eligible"
    child = dict(name="笔记本", comp_id=desk, profile="book", dims_mm=[220,160,20], left_front_mm=[1500,1600],
                 weight_g=200)
    st = api.post(path + "/items", json=child).json()
    book = st["items"][1]["item_id"]
    assert st["items"][1]["geometry"]["center_before_mm"] == [1610,1680,730]
    assert api.post(key + "/inventory", json={"action":"take_out"}).status_code == 409
    assert api.patch(key, json={"support_id":book}).status_code == 422
    assert api.patch(key, json={"center_xy_mm":[20,40]}).status_code == 422
    st = api.patch(key, json={"center_xy_mm":[1200,1100], "yaw_deg":90}).json()
    assert st["items"][1]["geometry"]["center_before_mm"] == [1205,1010,730]
    assert api.post(path + "/ledger/undo?expected_revision=3").status_code == 409
    st = api.post(path + "/ledger/undo?expected_revision=4").json()["scene"]
    assert st["items"][1]["geometry"]["center_before_mm"] == [1610,1680,730]
    assert api.put(path + "/space?expected_revision=5", json={"width_mm":900, "depth_mm":900}).status_code == 422
    assert api.get(path + "/items/" + book + "/model.glb").content[:4] == b"glTF"


def test_heavy_furniture_cannot_be_planned_even_with_legacy_movable_or_stale_permission(scene, api):
    desk = by_id(scene, "desk")
    desk.movable = True
    desk.allow_furniture_move = True
    scene.plan = compute_space_plan(scene)
    assert find(scene.plan, "desk").fixed_in_place
    assert not any(t.item_id == "desk" for t in scene.plan.move_steps)
    bm.store.save_scene(scene)
    path = "/api/scenes/" + scene.scene_id
    assert api.patch(path + "/items/desk", json={"allow_furniture_move":True}).status_code == 422
    assert api.post(path + "/items/bench/inventory", json={"action":"take_out"}).status_code == 409
    tampered = find(scene.plan, "desk")
    tampered.yaw_deg = 0
    assert "FIXED" in {e["code"] for e in verify(scene)["failures"]}
    bm.store.save_scene(scene)
    assert api.post(path + "/record-layout?expected_revision=0").status_code == 409


def test_only_a_light_piece_explicitly_opted_in_can_move(scene, api):
    bm.store.save_scene(scene)
    path = "/api/scenes/" + scene.scene_id + "/items/chair"
    assert api.patch(path, json={"movable":True}).json()["plan"]["audit"]["fixed"]["chair"]
    st = api.patch(path, json={"allow_furniture_move":True}).json()
    assert "chair" not in st["plan"]["audit"]["fixed"]
    assert next(it for it in st["items"] if it["item_id"] == "chair")["movable"]
    st = api.patch(path, json={"weight_class":"heavy"}).json()
    assert "chair" in st["plan"]["audit"]["fixed"]
    assert not next(it for it in st["items"] if it["item_id"] == "chair")["allow_furniture_move"]


def test_two_scattered_objects_swap_via_real_clear_ground_and_offline_replay():
    room = new_space(NewSpace(title="换位", space=OpenSpace(width_mm=1700, depth_mm=1100, zones=[
        Zone(zone_id="l",name="左",groups=["A"],rect_mm=(0,0,250,220)),
        Zone(zone_id="r",name="右",groups=["B"],rect_mm=(1400,0,250,220)),
    ])))
    for tag, x in (("A",1400), ("B",0)):
        item = add_object(room, NewObject(name=tag, comp_id="floor", group=tag, profile="case",
                                         dims_mm=(250,220,50), left_front_mm=(x,0)))
        item.review_status = "confirmed"
    room.plan = compute_space_plan(room)
    assert room.plan.buffer_peak_count == 1
    assert verify(room, slots=1)["status"] == "PREVIEW" and verify(room, slots=0)["status"] == "BLOCKED"
    temp = next(t for t in room.plan.move_steps if t.action == "move_to_buffer")
    assert temp.staging_center_mm
    temp.staging_center_mm = (1000, 100, 10)
    assert verify(room)["movement"]["errors"][0]["code"] == "BUFFER_OCCUPIED"


def test_record_requires_explicit_revision_and_undo_restores_original(scene, api):
    bm.store.save_scene(scene)
    path = "/api/scenes/" + scene.scene_id
    assert api.post(path + "/record-layout?expected_revision=3").status_code == 409
    result = api.post(path + "/record-layout?expected_revision=0")
    assert result.status_code == 200
    st = result.json()
    assert st["plan"]["audit"]["metrics"]["before"] == scene.plan.audit["metrics"]["after"]
    assert st["plan"]["audit"]["status"] == "PREVIEW"
    assert not st["plan"]["move_steps"]
    assert api.post(path + "/record-layout?expected_revision=1").status_code == 409
    restored = api.post(path + "/ledger/undo?expected_revision=1").json()["scene"]
    assert restored["items"][0]["geometry"]["center_before_mm"] == list(scene.items[0].geometry.center_before_mm)


def test_space_schema_and_input_frame(scene):
    with pytest.raises(ValidationError):
        OpenSpace(width_mm=999, depth_mm=800, zones=[Zone(zone_id="a", name="区", rect_mm=(0,0,2000,500))])
    with pytest.raises(ValidationError):
        SceneState.model_validate({**scene.model_dump(), "cabinet":build_shape_study().cabinet})
    room = new_space(NewSpace(title="实验区", space=OpenSpace(width_mm=1200, depth_mm=800)))
    with pytest.raises(ValueError, match="坐标系"):
        add_object(room, NewObject(name="曲面饮水壶", comp_id="floor", scan=pitcher_scan()))
    scan = pitcher_scan().model_copy(update={"coordinate_frame":"floor_xyz"})
    obj = add_object(room, NewObject(name="曲面饮水壶", comp_id="floor", scan=scan))
    assert obj.geometry.point_count == 28860
    assert obj.geometry.center_before_mm[2] == pytest.approx(obj.geometry.dims_mm[2]/2)
    assert compute_space_plan(room).audit["review_ids"] == [obj.item_id]


def test_already_sorted_items_prefer_original_pose_but_are_not_locks(scene):
    desk = by_id(scene, "desk")
    # 用途变了，原位不再合适；台灯可以搬，桌子不能搬。
    by_id(scene, "lamp").group = "工具维修"
    plan = compute_space_plan(scene)
    assert "lamp" not in plan.audit["retained"]
    assert find(plan, "lamp").comp_id == "bench"
    assert find(plan, "desk").center_mm == desk.geometry.center_before_mm
    # 人工划出的硬留空区优先于原本合用的行李区。
    scene.space.zones.append(Zone(zone_id="exit", name="出口", kind="keep_clear", rect_mm=(1080, 600, 160, 100)))
    plan = compute_space_plan(scene)
    assert "luggage" not in plan.audit["retained"]
    assert any(step.item_id == "luggage" for step in plan.move_steps)
    assert plan.audit["metrics"]["after"]["in_lane"] == 0


def test_seat_and_desk_keep_floor_space_without_moving_furniture(scene):
    a = scene.plan.audit
    assert set(a["floor_pads"]) == {"desk", "chair", "bench"}
    model = SpaceModel(scene, scene.plan)
    for k in ("desk", "chair", "bench"):
        x, y = np.mean(a["floor_pads"][k], axis=0)
        p = model.pose("water", "floor", (x, y, 127.5), 0)
        assert model.in_access(p) == k
    for v in scene.plan.placements:
        assert not model.in_access(model.pose(v.item_id, v.comp_id, v.center_mm, v.yaw_deg))
    # 伪造手写终态时，独立复核也检查活动区。
    v = find(scene.plan, "chest")
    v.center_mm = (*np.mean(a["floor_pads"]["chair"], axis=0), v.center_mm[2])
    assert "ACCESS" in {i["code"] for i in verify(scene)["failures"]}


def test_auto_zones_wrap_actual_work_surfaces_instead_of_rearranging_them(scene):
    scene.space.zones = [scene.space.zones[-1]]
    p = scene.plan = compute_space_plan(scene)
    m = SpaceModel(scene, p)
    assert p.audit["status"] == "PREVIEW"
    m.zones = [Zone.model_validate(z) for z in p.audit["suggested_zones"]]
    assert len(m.zones) == 5
    for k in ("desk", "bench", "stand", "care_stand"):
        assert m.tags[k] in m.zone(m.initial[k]).groups
        assert find(p, k).center_mm == m.initial[k].center
    from mars_core.space_geometry import rect_xy
    for i, z in enumerate(m.zones):
        assert all(polygon_gap(rect_xy(z.rect_mm), rect_xy(other.rect_mm)) >= -1e-4
                   for other in m.zones[:i] + m.lanes)


def test_bulk_translation_matches_scalar_sat_on_skewed_objects(scene, monkeypatch):
    import mars_core.space_planner as planner
    expected = scene.plan
    monkeypatch.setattr(planner, "filter_sites", lambda *args: args[-1])
    reference = compute_space_plan(scene)
    assert reference.placements == expected.placements
    assert reference.move_steps == expected.move_steps


def test_new_furniture_uses_center_angle_and_does_not_leak_failed_addition():
    room = new_space(NewSpace(title="原位登记", space=OpenSpace(width_mm=2300, depth_mm=2000)))
    body = NewObject(name="实验桌", comp_id="floor", profile="desk", dims_mm=(1300, 650, 720),
                     center_xy_mm=(1150, 1000), yaw_deg=-15, weight_g=21500)
    desk = add_object(room, body)
    assert desk.geometry.center_before_mm == (1150, 1000, 360)
    assert desk.geometry.yaw_deg == 345
    assert desk.geometry.weight_class == "heavy" and not desk.movable
    assert desk.attributes.shape.value == "不规则"
    with pytest.raises(ValueError, match="家具造型"):
        add_object(room, body.model_copy(update={"role":"object"}))
    with pytest.raises(ValueError, match="相交"):
        add_object(room, body)
    assert room.items == [desk]
    with pytest.raises(ValueError, match="同时"):
        add_object(room, body.model_copy(update={"left_front_mm":(0,0)}))


def test_custom_furniture_and_legacy_movable_bits_cannot_hide_structural_anchors(scene, api):
    desk = by_id(scene, "desk")
    desk.geometry.weight_class = "light"  # 历史脏数据不使结构性家具变成轻便散件
    desk.allow_furniture_move = desk.movable = True
    assert find(compute_space_plan(scene), "desk").fixed_in_place
    bm.store.save_scene(scene)
    patch = api.patch("/api/scenes/scene_open_studio/items/desk",
                      json={"allow_furniture_move": True, "weight_class": "light"})
    assert patch.status_code == 422
    room = new_space(NewSpace(title="定位", space=OpenSpace(width_mm=2600, depth_mm=2000)))
    cabinet = add_object(room, NewObject(name="大衣柜 02", profile="case", dims_mm=(1100, 530, 1800),
                                         comp_id="floor", center_xy_mm=(1300, 930), yaw_deg=33))
    assert cabinet.role == "furniture" and cabinet.geometry.weight_class == "heavy"
    assert find(compute_space_plan(room), cabinet.item_id).fixed_in_place
    pen = add_object(room, NewObject(name="书桌上的笔盒", profile="case", dims_mm=(210, 55, 24),
                                     comp_id="floor", center_xy_mm=(210, 270)))
    assert pen.role == "object" and pen.movable
