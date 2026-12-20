"""多承托面：几何取面、分层限重、直取、原位校正与入库回放。"""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import main as bm
from backend.storage import MarsStore
from mars_core.catalog import NewObject, add_object
from mars_core.schemas import OpenSpace, PlanRequest
from mars_core.space_geometry import SpaceModel, separated
from mars_core.space_planner import compute_space_plan
from mars_core.space_replay import verify_space_plan
from mars_core.spaces import NewSpace, build_shelf_study, build_studio, new_space
from mars_core.support import height_above_base, shelf_geometry, top_info


def check(scene):
    return verify_space_plan(scene, gap_mm=scene.plan.gap_mm, lid_mm=scene.plan.lid_clearance_mm, slots=1)


def by_name(scene, name):
    return next(i for i in scene.items if i.attributes.name.value == name)


def goal(scene, key):
    return next(p for p in scene.plan.placements if p.item_id == key)


@pytest.fixture
def room():
    sc = new_space(NewSpace(title="层板", space=OpenSpace(width_mm=3300, depth_mm=3000)))
    rack = add_object(sc, NewObject(name="书架", profile="rack", comp_id="floor", group="书",
                                    dims_mm=(1210,480,1210), center_xy_mm=(1700,1800), weight_g=28000,
                                    max_load_g=10000,support_verified=True,shelf_limits_g={"lower":3500,"middle":2750}))
    rack.review_status = "confirmed"
    return sc


def add_box(room, x, y, *, name="资料箱", mass=1200, level="top", dims=(240,165,200), profile="case"):
    parent = "floor" if level == "top" else room.items[0].item_id
    it = add_object(room, NewObject(name=name, comp_id=parent, support_level=level, group="书",
                                    profile=profile, dims_mm=dims,center_xy_mm=(x,y),weight_g=mass))
    it.review_status = "confirmed"
    return it


def test_shelf_heights_come_from_real_parts_and_require_specific_ratings(room):
    rack = room.items[0]
    surfaces = shelf_geometry(rack)
    assert set(surfaces) == {"middle", "lower"}
    assert surfaces["lower"]["height_mm"] == pytest.approx(132, abs=.001)
    assert surfaces["lower"]["headroom_mm"] == pytest.approx(452, abs=.001)
    assert surfaces["middle"]["height_mm"] == pytest.approx(624, abs=.001)
    assert surfaces["middle"]["headroom_mm"] == pytest.approx(546, abs=.001)
    assert height_above_base(rack) == 1210
    box = add_box(room, 260, 450)
    room.plan = compute_space_plan(room)
    place = goal(room, box.item_id)
    assert place.support_level == "lower" and place.center_mm[2] == pytest.approx(232, abs=.001)
    assert check(room)["status"] == "PREVIEW"
    rack.shelf_limits_g.clear()
    assert top_info(rack)["shelves"]["lower"]["status"] == "pending"
    assert {"SUPPORT", "LEVEL_LOAD"} <= {r["code"] for r in check(room)["failures"]}
    room.plan = compute_space_plan(room)
    assert goal(room, box.item_id).support_level == "top"
    rack.geometry.support_verified = False
    room.plan = compute_space_plan(room)
    assert goal(room, box.item_id).comp_id == "floor"


def test_level_and_whole_rack_limits_are_different(room):
    rack = room.items[0]
    a = add_box(room, 250, 450, mass=1600)
    b = add_box(room, 650, 450, mass=1600)
    c = add_box(room, 1050, 450, mass=1400)
    room.plan = compute_space_plan(room)
    cap = room.plan.audit["support"][rack.item_id]
    assert cap["used_g"] == 4600
    assert cap["shelves"]["lower"]["used_g"] in {3000,3200}
    assert cap["shelves"]["middle"]["used_g"] in {1400,1600}
    rack.shelf_limits_g["lower"] = 2500
    assert "LEVEL_LOAD" in {v["code"] for v in check(room)["failures"]}
    rack.max_load_g = 3800
    assert "LOAD" in {v["code"] for v in check(room)["failures"]}
    room.plan = compute_space_plan(room)
    assert sum(goal(room, it.item_id).comp_id == "floor" for it in (a,b,c)) == 1


def test_lid_clearance_cannot_pass_through_a_board(room):
    box = add_box(room, 400, 390, dims=(285,255,405), profile="lidded_bin")
    room.plan = compute_space_plan(room)
    p = goal(room, box.item_id)
    assert p.support_level == "middle" and p.lid_clearance_mm == 65
    p.support_level = "lower"
    p.center_mm = (1700, 1800, 132 + 405/2)
    assert "HEADROOM" in {i["code"] for i in check(room)["failures"]}
    p.support_level = "top"
    assert "FLOAT" in {i["code"] for i in check(room)["failures"]}


def test_clear_final_positions_but_front_extraction_is_blocked(room):
    rear = add_box(room, 1700, 1905, level="lower", dims=(230,100,160))
    front = add_box(room, 1700, 1695, level="lower", dims=(230,100,160))
    m = SpaceModel(room, PlanRequest())
    back = m.initial[rear.item_id]
    assert separated(back,m.initial[front.item_id],12)
    assert m.pull_blocker(back, m.initial) == front.item_id
    assert "PULL" in {i["code"] for i in m.audit(m.initial)[0]}
    room.plan = compute_space_plan(room)
    assert check(room)["status"] == "PREVIEW"
    assert room.plan.move_steps[0].item_id == front.item_id
    assert goal(room, rear.item_id).center_mm == rear.geometry.center_before_mm


def test_existing_table_and_cart_use_lower_surface_only_after_verification():
    studio = build_studio()
    for key, base in (("parts","bench"),("refill","care_stand")):
        v = goal(studio, key)
        assert (v.comp_id, v.support_level) == (base, "lower")
        assert studio.plan.audit["support"][base]["shelves"]["lower"]["used_g"] > 0
    assert goal(studio,"soap").support_level == "top"
    assert goal(studio,"wrench").dims_mm[2] == 22
    assert check(studio)["status"] == "PREVIEW"


@pytest.mark.parametrize("strategy",["balanced","compact","easy_access"])
def test_workroom_never_moves_furniture_or_pillar(strategy):
    sc = build_shelf_study()
    sc.plan = compute_space_plan(sc, PlanRequest(strategy=strategy))
    a = sc.plan.audit
    assert len(sc.items) == 31 and len(a["fixed"]) == 5
    assert len(sc.plan.move_steps) == 25
    assert not set(a["fixed"]).intersection(step.item_id for step in sc.plan.move_steps)
    assert a["metrics"]["before"]["in_lane"] == 8
    assert a["metrics"]["after"]["loose_small"] == 0 and a["metrics"]["after"]["in_lane"] == 0
    assert {"middle","lower","top"} == {p.support_level for p in sc.plan.placements}
    assert check(sc)["status"] == "PREVIEW"
    pillar = by_name(sc,"固定立柱")
    assert a["resting"][pillar.item_id]["status"] == "FIXTURE"
    assert a["support"][pillar.item_id]["status"] == "forbidden"


def test_record_and_undo_preserve_correct_tiers_and_angles(tmp_path, monkeypatch):
    sc = build_shelf_study()
    store = MarsStore(tmp_path/"test.sqlite")
    monkeypatch.setattr(bm,"store",store)
    store.save_scene(sc)
    client = TestClient(bm.app)
    url = "/api/scenes/"+sc.scene_id
    obstacle = url+"/items/"+by_name(sc,"固定立柱").item_id
    assert client.post(obstacle+"/inventory",json={"action":"take_out"}).status_code == 409
    response = client.post(url+"/record-layout?expected_revision=0")
    assert response.status_code == 200
    saved = store.get_scene(sc.scene_id)
    assert check(saved)["status"] == "PREVIEW" and not saved.plan.move_steps
    for it in saved.items:
        v = goal(sc, it.item_id)
        assert (it.geometry.comp_id_before, it.geometry.support_level) == (v.comp_id, v.support_level)
        assert it.geometry.center_before_mm == v.center_mm
    assert client.post(url+"/ledger/undo?expected_revision=1").status_code == 200
    assert store.get_scene(sc.scene_id).items == sc.items


def test_adjusting_rack_moves_its_recorded_children_with_board_height(room, tmp_path, monkeypatch):
    rack = room.items[0]
    child = add_box(room, 1860, 1800, level="middle", dims=(210,135,125))
    room.plan = compute_space_plan(room)
    store = MarsStore(tmp_path/"test.sqlite")
    monkeypatch.setattr(bm,"store",store)
    store.save_scene(room)
    api = TestClient(bm.app)
    path = "/api/scenes/"+room.scene_id+"/items/"
    assert api.patch(path+rack.item_id, json={"shelf_limits_g":{"lower":12000}}).status_code == 422
    result = api.patch(path+rack.item_id, json={"yaw_deg":90,"dims_mm":[1210,480,1452]})
    assert result.status_code == 200
    result = store.get_scene(room.scene_id)
    assert np.allclose(result.items[1].geometry.center_before_mm,(1700,1960,624*1.2+62.5))
    assert not result.items[0].geometry.support_verified
    assert api.patch(path+child.item_id, json={"support_level":"lower"}).status_code == 200
    assert store.get_scene(room.scene_id).items[1].geometry.center_before_mm[2] == pytest.approx(132*1.2+62.5, abs=.001)
    assert api.patch(path+rack.item_id,json={"profile":"desk"}).status_code == 422
    assert api.patch(path+child.item_id,json={"support_id":"floor","support_level":"middle"}).status_code == 422
