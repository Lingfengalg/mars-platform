"""固定邻接、操作净空、实量层高与顶面禁叠相互独立。"""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import main as bm
from backend.storage import MarsStore
from mars_core.catalog import NewObject, add_object
from mars_core.furnishings import furniture_name
from mars_core.object_models import item_mesh, template
from mars_core.poly import envelope_for, rotate_xy
from mars_core.schemas import OpenSpace, PlanRequest, PreferenceRule, RackMeasurements, SceneState
from mars_core.space_geometry import SpaceModel
from mars_core.space_planner import compute_space_plan
from mars_core.space_replay import verify_space_plan
from mars_core.space_sheet import MEASURE_HEAD, prepare
from mars_core.spaces import NewSpace, build_shared_stations, new_space
from mars_core.support import shelf_geometry, top_info


def room():
    return new_space(NewSpace(title="固定邻接", space=OpenSpace(width_mm=3900, depth_mm=3200)))


def check(s):
    return verify_space_plan(s, gap_mm=s.plan.gap_mm, lid_mm=s.plan.lid_clearance_mm, slots=1)


def add(sc, name, profile, xy, dims, mass, **kwargs):
    it = add_object(sc, NewObject(name=name, profile=profile, comp_id="floor", center_xy_mm=xy, dims_mm=dims,
                                  weight_g=mass, group="档案", **kwargs))
    it.review_status = "confirmed"
    return it


SPEC = {"lower_mm": 120, "middle_mm": 485, "board_mm": 18}


def station():
    sc = room()
    r = add(sc, "重型书架", "rack", (1200, 2100), (1200, 500, 1500), 31000, max_load_g=12000,
            support_verified=True, reserve_top=True, shelf_limits_g={"lower": 7500, "middle": 6000}, rack_mm=SPEC)
    c = add(sc, "衣柜（靠边）", "case", (2300, 2100), (1000, 500, 1900), 45000, front_clearance_mm=550)
    a = add(sc, "档案盒", "case", (2330, 1420), (290, 210, 335), 1250)
    b = add(sc, "资料册", "book", (1550, 690), (244, 156, 24), 152)
    sc.plan = compute_space_plan(sc)
    return sc, r, c, a, b


def find(sc, it):
    return next(p for p in sc.plan.placements if p.item_id == it.item_id)


@pytest.mark.parametrize("label", ["衣柜（靠窗）", "大沙发 #02", "床", "梳妆台2号", "金属陈列架", "餐边柜", "沙发床"])
def test_structural_name_including_suffix_and_annotation(label):
    assert furniture_name(label) == (True, True)
    for accessory in ("书桌上的笔盒", "衣柜把手", "金属陈列架安装说明", "双人沙发套", "抽屉柜用脚垫"):
        assert furniture_name(accessory) == (False, False)


@pytest.mark.parametrize("strategy", ["balanced", "compact", "easy_access"])
def test_existing_contact_is_not_a_proposal_to_move_or_rotate(strategy):
    sc, r, c, a, b = station()
    sc.plan = compute_space_plan(sc, PlanRequest(strategy=strategy))
    assert sc.plan.audit["fixed_joins"] == [[r.item_id, c.item_id]]
    assert SceneState.model_validate_json(sc.model_dump_json()) == sc
    assert not {step.item_id for step in sc.plan.move_steps} & {r.item_id, c.item_id}
    assert {step.item_id for step in sc.plan.move_steps} == {a.item_id, b.item_id}
    assert check(sc)["status"] == "PREVIEW"
    for it in r, c:
        p = find(sc, it)
        assert p.fixed_in_place and p.center_mm == it.geometry.center_before_mm and p.yaw_deg == 0
    find(sc, c).center_mm = (2299, 2100, 950)  # 真正穿插 1 mm，不能当成旧邻接关系
    assert {"FIXED", "COLLISION"} <= {e["code"] for e in check(sc)["failures"]}


def test_old_gap_exception_does_not_include_loose_items_or_new_destinations():
    sc = room()
    a = add(sc, "衣柜", "case", (700, 1500), (700, 500, 1350), 46000)
    b = add(sc, "资料箱", "case", (1201, 1500), (300, 230, 160), 740)
    b.movable = False
    sc.plan = compute_space_plan(sc)
    assert not sc.plan.audit["fixed_joins"]
    assert any(i["code"] == "GAP" and {a.item_id, b.item_id} == set(i["items"]) for i in check(sc)["failures"])
    b.movable = True
    sc.plan = compute_space_plan(sc)
    assert check(sc)["status"] == "PREVIEW" and find(sc, b).center_mm != b.geometry.center_before_mm


def test_top_ban_does_not_disable_independently_rated_shelves():
    sc, r, _, a, b = station()
    info = top_info(r)
    assert info["status"] == "forbidden" and info["usable_levels"] == ["lower", "middle"]
    assert [find(sc, it).support_level for it in (a, b)] == ["lower", "middle"]
    assert sc.plan.audit["support"][r.item_id]["used_g"] == 1402
    r.attributes.no_stack_above.value = False
    sc.rules.append(PreferenceRule(rule_id="clear_top", raw_text="顶板不叠放", target_item_id=r.item_id,
                                   constraint_type="NO_STACK_ABOVE", hardness="HARD", source="USER_CONFIRMED"))
    sc.plan = compute_space_plan(sc)
    assert check(sc)["status"] == "PREVIEW"
    assert all(find(sc, it).support_level != "top" for it in (a, b))
    wrong = find(sc, a)
    wrong.support_level = "top"
    wrong.center_mm = (1200, 2100, 1500 + 335/2)
    assert "SUPPORT" in {e["code"] for e in check(sc)["failures"]}
    r.geometry.support_verified = False
    sc.plan = compute_space_plan(sc)
    assert not sc.plan.audit["support"][r.item_id]["usable_levels"]
    assert all(find(sc, it).comp_id == "floor" for it in (a, b))


def test_measurements_change_mesh_collision_geometry_and_limit_but_not_global_template():
    reference = template("rack").model_dump()
    sc, r, _, a, _ = station()
    info = shelf_geometry(r)
    assert [info[l]["height_mm"] for l in ("lower", "middle")] == pytest.approx([120, 485])
    assert [info[l]["headroom_mm"] for l in ("lower", "middle")] == pytest.approx([347, 997])
    mesh = item_mesh(r)
    assert list(np.array(mesh.vertices_mm)[:, 2]) == pytest.approx(r.geometry.rack_z_mm)
    assert np.ptp(mesh.vertices_mm, axis=0) == pytest.approx(r.geometry.dims_mm)
    boards = envelope_for(r).parts[:3]
    assert [p.z1 + 750 for p in boards] == pytest.approx([120, 485, 1500])
    assert [p.z1 - p.z0 for p in boards] == pytest.approx([18]*3)
    assert find(sc, a).center_mm[2] == pytest.approx(120 + 335 / 2)
    r.geometry.rack_mm = RackMeasurements(**{**SPEC, "middle_mm": 484.9})
    sc.plan = compute_space_plan(sc)
    assert find(sc, a).support_level == "middle"  # 0.1 mm 不够也不得下放
    assert template("rack").model_dump() == reference


@pytest.mark.parametrize("angle", [0, 37, 90, 198])
def test_front_reservation_follows_measured_pose_even_with_no_lane(angle):
    sc = room()
    base = (1750, 1650)
    c = add(sc, "衣柜", "case", base, (900, 500, 1600), 29000, yaw_deg=angle, front_clearance_mm=520)
    dx, dy = rotate_xy(0, -500, angle)
    box = add(sc, "整理袋", "pouch", (base[0]+dx, base[1]+dy), (160, 110, 220), 150)
    m = SpaceModel(sc, PlanRequest())
    assert m.in_access(m.initial[box.item_id]) == c.item_id
    sc.plan = compute_space_plan(sc)
    assert check(sc)["status"] == "PREVIEW"
    assert find(sc, c).center_mm == c.geometry.center_before_mm and find(sc, c).yaw_deg == angle
    assert find(sc, box).center_mm != box.geometry.center_before_mm
    box.movable = False
    sc.plan = compute_space_plan(sc)
    assert "ACCESS" in {e["code"] for e in check(sc)["failures"]}
    assert not sc.plan.move_steps


def test_measured_sheet_retains_existing_tier_atomic_errors_and_annotations():
    sc = room()
    raw = ",".join(MEASURE_HEAD) + "\n" + "\n".join([
        "R,资料架,rack,1200,500,1500,1200,2100,0,地面,31000,12000,档案,重型家具,7500,6000,120,485,18,是,420",
        "T,项目册,book,200,150,20,1200,2100,0,R:中层,400,,档案,物品,,,,,,,",
    ])
    result, report = prepare(sc, raw)
    first, second = report["rows"]
    assert first["support"] == "forbidden" and first["usable_levels"] == ["lower", "middle"]
    assert first["rack_mm"] == SPEC and first["front_clearance_mm"] == 420
    assert second["center_mm"][2] == 495
    assert check(result)["status"] == "PREVIEW"
    for replacement in ("120,110,18,是", "120,485,,是", "120,485,18,否否", "120,1485,18,是"):
        with pytest.raises(ValueError):
            prepare(sc, raw.replace("120,485,18,是", replacement))
        assert not sc.items


def test_api_edits_keep_anchored_xy_and_recompute_child_z_and_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "store", MarsStore(tmp_path / "stations.sqlite"))
    api = TestClient(bm.app)
    sc, r, c, a, _ = station()
    bm.store.save_scene(sc)
    path = "/api/scenes/" + sc.scene_id
    assert api.post(path + "/record-layout?expected_revision=0").status_code == 200
    url = path + "/items/" + r.item_id + "?expected_revision=1"
    for body in ({"support_id": c.item_id}, {"rack_mm": {**SPEC, "board_mm": 500}},
                 {"allow_furniture_move": True, "weight_class": "light"}):
        assert api.patch(url, json=body).status_code == 422
    assert api.get(path).json()["revision"] == 1
    ok = api.patch(url, json={"rack_mm": {**SPEC, "lower_mm": 95}, "support_verified": True})
    assert ok.status_code == 200
    post = SceneState.model_validate(ok.json())
    assert find(post, r).center_mm == r.geometry.center_before_mm
    assert next(it for it in post.items if it.item_id == a.item_id).geometry.center_before_mm[2] == 95 + 335/2
    assert "lower" in post.plan.audit["support"][r.item_id]["usable_levels"]
    restored = api.post(path + "/ledger/undo?expected_revision=2").json()["scene"]
    assert restored["items"][0]["geometry"]["rack_mm"] == SPEC
    assert restored["items"][2]["geometry"]["center_before_mm"][2] == 120 + 335/2

@pytest.mark.parametrize("strategy", ["balanced", "compact", "easy_access"])
def test_occupied_but_verified_top_can_be_cleared_to_separate_groups(strategy):
    sc = build_shared_stations()
    sc.plan = compute_space_plan(sc, PlanRequest(strategy=strategy))
    rack, cabinet, desk, record = sc.items[:4]
    assert rack.level_groups == {"middle": "资料归档", "lower": "工具维修"}
    assert len(sc.plan.audit["fixed_joins"]) == 1
    assert sc.plan.audit["fixed_joins"][0] == [rack.item_id, cabinet.item_id]
    assert sc.plan.audit["metrics"]["after"]["in_lane"] == sc.plan.audit["metrics"]["after"]["loose_small"] == 0
    assert sc.plan.move_steps[0].item_id == record.item_id
    assert "顶面留空" in sc.plan.move_steps[0].reason
    assert sc.plan.buffer_peak_count == 0 and len(sc.plan.move_steps) == 11
    assert find(sc, desk).yaw_deg == 88 and len(sc.plan.audit["fixed"]) == 3
    assert check(sc)["status"] == "PREVIEW"
    by_id = {it.item_id: it for it in sc.items}
    assigned = [p for p in sc.plan.placements if p.comp_id == rack.item_id]
    assert len(assigned) == 6
    for p in assigned:
        assert p.support_level != "top"
        assert rack.level_groups[p.support_level] == by_id[p.item_id].group
        assert "指定用途" in sc.plan.audit["guide"][p.item_id]["why"]
    rack.level_groups["middle"] = "考试用具"
    assert "LEVEL_GROUP" in {e["code"] for e in check(sc)["failures"]}
    sc.plan = compute_space_plan(sc)
    assert all(p.support_level != "middle" for p in sc.plan.placements)


def test_existing_top_exemption_never_bypasses_geometry_or_load_checks():
    sc = build_shared_stations()
    rack = sc.items[0]
    rack.geometry.support_verified = False
    sc.plan = compute_space_plan(sc)
    assert not sc.plan.move_steps
    assert "SUPPORT" in {i["code"] for i in sc.plan.audit["before_issues"]}
    rack.geometry.support_verified = True
    rack.max_load_g = 400
    sc.plan = compute_space_plan(sc)
    assert not sc.plan.move_steps
    assert "LOAD" in {i["code"] for i in sc.plan.audit["before_issues"]}
    rack.max_load_g = 22000
    sc.items[3].movable = False
    sc.plan = compute_space_plan(sc)
    assert not sc.plan.move_steps and sc.plan.audit["status"] == "BLOCKED"


def test_shared_station_csv_download_and_confirm_then_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "store", MarsStore(tmp_path / "stations.sqlite"))
    client = TestClient(bm.app)
    sc = build_shared_stations()
    bm.store.save_scene(sc)
    url = "/api/scenes/" + sc.scene_id
    csv = client.get("/api/examples/fixed-stations.csv")
    assert csv.status_code == 200
    data = csv.content.decode("utf-8-sig")
    assert data.splitlines()[0].split(",") == client.get("/api/space-sheet").json()["group_columns"]
    assert prepare(room(), data)[1]["status"] == "PREVIEW"
    after = client.post(url + "/record-layout?expected_revision=0")
    assert after.status_code == 200
    st = SceneState.model_validate(after.json())
    assert st.items[3].geometry.support_level == "middle"
    assert st.items[0].geometry.rack_mm == RackMeasurements(**SPEC)
    for old, new in zip(sc.items[:3], st.items[:3]):
        assert old.geometry == new.geometry
    assert not st.plan.audit["before_issues"]
    restored = client.post(url + "/ledger/undo?expected_revision=1").json()["scene"]
    assert restored["items"][3]["geometry"]["support_level"] == "top"
    assert restored["items"][0]["level_groups"] == sc.items[0].level_groups


def test_spanner_geometry_both_ends_on_surface_without_a_box_or_vertical_option():
    from mars_core.resting import check_resting_pose
    sc = build_shared_stations()
    it = next(it for it in sc.items if it.geometry.profile == "spanner")
    mesh = item_mesh(it)
    xyz, faces = np.asarray(mesh.vertices_mm), np.asarray(mesh.triangles)
    touching = xyz[xyz[:, 2] < -4.99]
    assert touching[:, 0].min() < -105 and touching[:, 0].max() > 105
    assert np.all(np.abs(touching[:, 0]) > 65)
    # 一块带单孔的闭合板，欧拉特征应为 0。
    assert len(xyz) * 2 == len(faces) <= 200
    assert top_info(it)["status"] == "forbidden"
    envelope = envelope_for(it)
    assert envelope.volume_mm3 < envelope.box_mm3 * .7 and envelope.facets <= 30
    assert find(sc, it).dims_mm[2] == 10 and check_resting_pose(it)["status"] == "CONTACT"
    with pytest.raises(ValueError, match="扳手必须宽面平放"):
        add(sc, "错误朝向", "spanner", (620, 110), (48, 10, 235), 270)
