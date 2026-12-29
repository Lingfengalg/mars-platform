"""部件约束、直取扫掠和独立复核必须用相同物体，但不能互相信任通过标志。"""

import pytest

from mars_core.catalog import NewCabinet, NewObject, build_object, new_cabinet
from mars_core.poly import envelope_for, placed_parts, part_gap
from mars_core.stage_planner import PACK_SCHEMA, compute_storage_plan
from mars_preflight.audit import audit
from mars_preflight.motion import Box, blockers


def case(dims):
    scene = new_cabinet(NewCabinet(title="几何边界样例", inner_mm=dims, board_mm=20))
    scene.cabinet.compartments[0].back_wall_observed = True
    return scene


def put(scene, shape, dims, offset, name, *, movable=True, mass=100, limit=None, comp="comp_01"):
    item = build_object(scene, NewObject(
        name=name, comp_id=comp, profile=shape, dims_mm=dims, left_front_mm=offset, weight_g=mass,
        max_load_g=limit, support_verified=bool(limit)), name)
    item.review_status = "confirmed"
    item.movable = movable
    if item.attributes.no_stack_above.value is None:
        item.attributes.no_stack_above.value = True
    if item.attributes.movable_or_open_direction.value is None:
        item.attributes.movable_or_open_direction.value = "无需开合"
    scene.items.append(item)
    return item


def plan(scene, gap=12, strategy="balanced"):
    scene.plan = compute_storage_plan(scene.cabinet, scene.items, gap_mm=gap, strategy=strategy)
    assert scene.plan.audit["engine_schema"] == PACK_SCHEMA
    return scene.plan


def check(scene, gap=12):
    return audit(scene, gap_mm=gap, lid_mm=65, slots=2, search=True)


def failures(scene, gap=12):
    return {x["code"] for x in check(scene, gap)["failures"]}


def test_round_corners_and_exact_offset_survive_cpsat_and_pull():
    sc = case((180, 180, 200))
    fixed = put(sc, "cylinder", (100, 100, 75), (.17, 79.6), "a", movable=False)
    loose = put(sc, "cylinder", (100, 100, 75), (80, 0), "b")
    p = plan(sc)
    assert p.audit["status"] == "PREVIEW" and check(sc)["status"] == "PREVIEW"
    a, b = p.placements
    assert a.center_mm == fixed.geometry.center_before_mm and a.fixed_in_place
    assert all(abs(x-y) < 100 for x, y in zip(a.center_mm, b.center_mm))  # 外接长方体穿插
    assert part_gap(placed_parts(envelope_for(fixed), a.center_mm),
                    placed_parts(envelope_for(loose), b.center_mm)) >= 12
    assert p.collision_count == 0 and p.audit["steps_completed"] == 1
    assert p.utilization_after_pct < 19
    b.center_mm = (100., 50., 37.5)
    assert "COLLISION" in failures(sc)
    assert plan(sc, 16).audit["status"] == "PREVIEW"
    assert plan(sc, 16.2).unplaced_ids == ["b"]  # 不把固定件锚点截成 0, 80
    assert not sc.plan.move_steps


def test_spanner_grip_gap_is_real_but_the_head_is_not_free_space():
    sc = case((235, 64, 110))
    wrench = put(sc, "spanner", (235, 48, 10), (0, 16), "w", movable=False)
    put(sc, "case", (50, 22, 12), (90, 0), "parts")
    p = plan(sc, 10)
    assert check(sc, 10)["status"] == "PREVIEW"
    assert len(envelope_for(wrench).parts) == 3
    assert p.placements[1].center_mm[1] + 11 > 16
    assert not p.placements[0].rotated_90 and p.placements[0].center_mm[2] == 5
    assert p.audit["support"]["w"]["status"] == "forbidden"
    p.placements[1].center_mm = (40, 11, 6)
    assert "COLLISION" in failures(sc, 10)
    assert plan(sc, 12).unplaced_ids == ["parts"]


def test_sweep_stops_at_real_blocker_not_empty_corner():
    sc = case((180, 180, 200))
    item = put(sc, "cylinder", (100, 100, 75), (0, 0), "a")

    def cylinder(x, y):
        return Box.at("c", (x, y, 37.5), item.geometry.dims_mm, envelope=envelope_for(item))

    front, rear = cylinder(130, 50), cylinder(50, 130)
    state = {"a": front, "b": rear}
    assert not blockers("a", front, state)
    assert blockers("b", rear, state) == ["a"]


def test_closed_pump_uses_highest_point_without_rounding_or_extra_clearance():
    sc = case((113.23, 70.25, 215.37))
    put(sc, "sprayer", (113.23, 70.25, 215.37), (0, 0), "pump")
    p = plan(sc)
    assert p.audit["status"] == "PREVIEW" and p.placements[0].lid_clearance_mm == 0
    assert p.audit["support"]["pump"]["status"] == "forbidden"
    sc.cabinet.compartments[0].shelf_z_top = sc.cabinet.compartments[0].clear_height_z = 215.36
    assert plan(sc).unplaced_ids == ["pump"]


def stack_case():
    sc = case((145, 110, 115.4))
    smaller = sc.cabinet.compartments[0].model_copy(update={
        "comp_id": "small", "inner_width_x": 65., "inner_depth_y": 60.,
        "shelf_z_bottom": 140., "shelf_z_top": 170., "clear_height_z": 30.,
    })
    sc.cabinet.outer_height_z = 210.
    sc.cabinet.compartments.append(smaller)
    put(sc, "book", (140, 100, 20.4), (0, 0), "base", mass=750, limit=220)
    lid = put(sc, "case", (60, 50, 30), (0, 0), "lid", mass=160, comp="small")
    lid.geometry.weight_class = "light"
    lid.attributes.movable_or_open_direction.value = "向上开盖"
    return sc


@pytest.mark.parametrize("strategy", ["compact", "balanced"])
def test_stack_load_edge_and_height_checked_without_trusting_candidate(strategy):
    sc = stack_case()
    p = plan(sc, strategy=strategy)
    assert p.audit["status"] == check(sc)["status"] == "PREVIEW"
    assert p.audit["support"]["base"]["used_g"] == 160
    assert p.placements[1].stacked_on == "base"
    assert p.placements[1].center_mm[2] == pytest.approx(35.4)
    assert check(sc)["alternative"]["status"] == "SIMULATED_ONLY"
    obj = p.placements[1]
    obj.center_mm = obj.dims_mm[0]/2, obj.center_mm[1], obj.center_mm[2]
    assert "UNSUPPORTED_EDGE" in failures(sc)
    obj.yaw_deg = 20
    obj.support_level = "lower"
    assert "INVALID_POSE" in failures(sc)
    sc.items[1].weight_g = 221
    assert "OVERLOAD" in failures(sc)
    assert plan(sc).unplaced_ids
    sc.items[1].weight_g = None
    assert plan(sc).unplaced_ids
    sc.items[1].weight_g = 160
    sc.items[0].geometry.support_verified = False
    assert plan(sc).unplaced_ids


def test_larger_than_workspace_does_not_poison_other_candidates():
    sc = case((110, 110, 150))
    put(sc, "case", (50, 45, 40), (0, 0), "fit")
    put(sc, "case", (190, 100, 80), (0, 0), "oversize")
    p = plan(sc)
    assert p.unplaced_ids == ["oversize"] and p.placements[0].item_id == "fit"
    assert p.audit["status"] == "BLOCKED" and not p.move_steps


def test_old_preview_recomputed_on_read_not_committed(monkeypatch, tmp_path):
    from backend import main as bm
    from backend.storage import MarsStore

    sc = case((185, 190, 150))
    put(sc, "cylinder", (100, 100, 75), (0, 90), "a", movable=False)
    put(sc, "cylinder", (100, 100, 75), (85, 0), "b")
    sc.plan.audit = {"status": "PREVIEW"}
    db = MarsStore(tmp_path / "preview.sqlite")
    monkeypatch.setattr(bm, "store", db)
    db.save_scene(sc)
    candidate = bm.get_scene(sc.scene_id)
    assert candidate.plan.audit["engine_schema"] == PACK_SCHEMA and len(candidate.plan.placements) == 2
    assert db.get_scene(sc.scene_id) == sc and not db.list_ledger(sc.scene_id)
