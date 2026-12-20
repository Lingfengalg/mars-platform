"""独立于 CP-SAT 结果标志的 P01–06 反例，并保留正向、变形和命令行测试。"""

from itertools import permutations
import json
from pathlib import Path

import pytest

from mars_core.schemas import MoveStep, PreferenceRule, SceneState
from mars_core.stage_planner import compute_storage_plan
from mars_preflight.__main__ import main
from mars_preflight.audit import audit
from mars_preflight.motion import Box, search_order, simulate

P06 = Path(__file__).resolve().parents[1] / "mars_preflight/examples/p06_scene.json"


def steps(*actions):
    return [MoveStep(step_no=i, item_id=key, action=op, item_name="", from_desc="", to_desc="")
            for i, (op, key) in enumerate(actions, 1)]


@pytest.fixture
def scene():
    return SceneState.model_validate_json(P06.read_bytes(), strict=True)


def inspect(scene, gap=10, slots=1):
    original = scene.model_dump_json()
    report = audit(scene, gap_mm=gap, lid_mm=65, slots=slots, search=True)
    assert scene.model_dump_json() == original
    assert not report["execution_authorized"]
    return report


def codes(report):
    return {item["code"] for item in report["failures"]}


def entries(report, code):
    return [item for item in report["failures"] if item["code"] == code]


def rule(kind, **kwargs):
    return PreferenceRule(rule_id="r", raw_text="fixture", constraint_type=kind, target_item_id="a", **kwargs)


def valid(scene):
    scene.plan.move_steps = steps(("place_direct", "a"), ("place_direct", "b"))
    scene.plan.buffer_peak_count = 0
    return scene


@pytest.mark.parametrize("width,center,expected", [
    (120, (380, 265, 120), "FIXED_MOVED"),
    (470, (226, 150, 27.5), "OUT_OF_BOUNDS"),
])
def test_p01_p02_actual_solver_fixed_translation_and_oversize(scene, width, center, expected):
    item = scene.items[0]
    scene.items = [item]
    item.movable = False
    item.geometry.center_before_mm = center
    item.geometry.dims_mm = (width, 65, 55)
    # 先保留历史错误候选的拒绝断言，再检查新版求解器会在原位矛盾时停止。
    bad = scene.plan.placements[0]
    bad.center_mm = (width / 2, 150, 27.5)
    bad.dims_mm = item.geometry.dims_mm
    bad.fixed_in_place = True
    scene.plan.placements = [bad]
    assert expected in codes(inspect(scene, 12))
    scene.plan = compute_storage_plan(scene.cabinet, scene.items)
    result = inspect(scene, 12)
    assert result["status"] == "BLOCKED" and "UNPLACED" in codes(result)
    assert not scene.plan.move_steps and not scene.plan.placements


def test_p03_minimum_is_not_rounded_to_grid(scene):
    valid(scene)
    result = inspect(scene, 12)
    assert entries(result, "GAP") == [dict(code="GAP", phase="after", items=["a", "b"], actual_mm=10,
                                          required_mm=12, deficit_mm=2)]
    assert inspect(scene, 10)["status"] == "PREVIEW"
    assert inspect(scene, 10.0001)["status"] == "BLOCKED"


def test_p04_unplaced_and_exact_lid_deficit(scene):
    item = scene.items[0]
    scene.items = [item]
    item.geometry.dims_mm = (180, 140, 310)
    item.geometry.center_before_mm = (120, 200, 155)
    item.attributes.movable_or_open_direction.value = "向上开盖"
    scene.plan = compute_storage_plan(scene.cabinet, scene.items)
    result = inspect(scene)
    assert result["status"] == "BLOCKED" and result["placed"] == 0
    assert entries(result, "UNPLACED")[0]["min_height_deficit_mm"] == 26.5
    assert result["frequent_item_blockers"]["a"]["after"] is None


def test_p05_declared_clearance_and_support_independent_of_flags(scene):
    scene.items[0].attributes.no_stack_above.value = False
    scene.rules = [rule("LID_CLEARANCE", value_mm=70, source="USER_CONFIRMED")]
    top = scene.plan.placements[1]
    top.center_mm = (35, 35, 76)
    top.stacked_on = "a"
    result = inspect(valid(scene))
    assert entries(result, "CLEARANCE")[0]["deficit_mm"] == 69
    assert "BAD_SUPPORT" in codes(result)
    top.center_mm = (35, 35, 75)
    assert "BAD_SUPPORT" not in codes(inspect(scene))
    scene.rules[0].source = "LLM_DRAFT"
    assert inspect(scene)["status"] == "NEEDS_REVIEW"  # load unverified
    scene.rules = [rule("NO_STACK_ABOVE", source="USER_CONFIRMED")]
    assert "STACK_FORBIDDEN" in codes(inspect(scene))


def test_p06_buffer_not_empty_and_15_mm_move_matters(scene):
    result = inspect(scene)
    assert codes(result) == {"BUFFER_NOT_EMPTY", "FINAL_MISMATCH"}
    assert entries(result, "FINAL_MISMATCH")[0]["items"] == ["a", "b"]
    assert result["alternative"] == {
        "status": "SIMULATED_ONLY", "actions": [("place_direct", "a"), ("place_direct", "b")], "peak": 0}
    assert inspect(valid(scene))["status"] == "PREVIEW"
    scene.plan.move_steps.reverse()
    assert "INVALID_STEP" in codes(inspect(scene))


def test_no_false_peak_mismatch_if_partial_replay(scene):
    scene.plan.move_steps = steps(("place_direct", "b"), ("move_to_buffer", "a"))
    result = inspect(scene)
    assert "PLACE_BLOCKED" in codes(result)
    assert "BUFFER_PEAK_MISMATCH" not in codes(result)
    assert "BUFFER_CAPACITY" in codes(inspect(SceneState.model_validate_json(P06.read_bytes()), slots=0))


def test_draft_confirmation_and_unknowns(scene):
    valid(scene)
    scene.rules = [rule("IMMOBILE", source="LLM_DRAFT")]
    assert inspect(scene)["status"] == "PREVIEW"
    scene.rules[0].source = "USER_CONFIRMED"
    assert {"FIXED_MOVED", "FIXED_ACTION"} <= codes(inspect(scene))
    scene.rules.clear()
    scene.items[0].attributes.no_stack_above.value = None
    scene.items[1].review_status = "draft"
    scene.items[1].geometry.unreliable_axes = ["Y"]
    report = inspect(scene)
    assert {x["code"] for x in report["review"]} == {"DRAFT", "VERIFY_ACTION", "VERIFY_AXES"}
    assert report["status"] == "NEEDS_REVIEW"


def test_missing_and_lent_are_not_equivalent(scene):
    scene.plan.placements.pop()
    scene.plan.move_steps = steps(("place_direct", "a"))
    scene.plan.buffer_peak_count = 0
    assert "UNPLACED" in codes(inspect(scene))
    scene.items[1].inventory_status = "lent"
    assert inspect(scene)["status"] == "PREVIEW"
    scene.plan.placements.append(SceneState.model_validate_json(P06.read_bytes()).plan.placements[1])
    assert "DESTINATIONS" in codes(inspect(scene))


def test_fixed_orientation_and_size_are_not_trusted(scene):
    valid(scene)
    item = scene.items[0]
    item.movable = False
    p = scene.plan.placements[0]
    p.center_mm = item.geometry.center_before_mm
    p.fixed_in_place = True
    p.rotated_90 = True
    p.dims_mm = (10, 10, 50)
    assert {"FIXED_MOVED", "SIZE_CHANGED", "COLLISION"} <= codes(inspect(scene))


def test_valid_rotation_and_swap_requires_a_slot(scene):
    a, b = scene.plan.placements
    a.center_mm, b.center_mm = scene.items[1].geometry.center_before_mm, scene.items[0].geometry.center_before_mm
    scene.items[0].geometry.dims_mm = (50, 40, 50)
    a.dims_mm = (40, 50, 50)
    a.rotated_90 = True
    assert inspect(scene, slots=0)["alternative"]["status"] == "NO_ORDER_IN_MODEL"
    alternative = inspect(scene)["alternative"]
    assert alternative["peak"] == 1 and len(alternative["actions"]) == 3
    scene.plan.move_steps = steps(*alternative["actions"])
    assert inspect(scene)["status"] == "PREVIEW"


def test_front_blocker_can_step_aside_even_if_already_at_target(scene):
    a, b = scene.plan.placements
    scene.items[1].geometry.center_before_mm = (50, 120, 25)
    a.center_mm = (50, 35, 25)
    b.center_mm = (50, 200, 25)
    scene.plan.move_steps = steps(("place_direct", "b"))
    result = inspect(scene)
    assert entries(result, "PICK_BLOCKED")[0]["blocked_by"] == ["a"]
    assert result["alternative"]["actions"] == [
        ("move_to_buffer", "a"), ("place_direct", "b"), ("place_from_buffer", "a")]
    scene.items[0].movable = False
    a.fixed_in_place = True
    assert inspect(scene)["alternative"]["status"] == "NO_ORDER_IN_MODEL"


def test_buffer_source_is_strict(scene):
    valid(scene)
    scene.plan.move_steps[0].action = "place_from_buffer"
    assert "BUFFER_STATE" in codes(inspect(scene))


def test_structural_checks(scene):
    valid(scene)
    scene.items[0].geometry.dims_mm = (-10, 0, 10)
    with pytest.raises(ValueError):
        inspect(scene)
    scene.items[0].geometry.dims_mm = (50, 50, 50)
    scene.items[0].geometry.comp_id_before = "missing"
    with pytest.raises(ValueError):
        inspect(scene)
    scene.plan.placements.append(scene.plan.placements[0])
    with pytest.raises(ValueError, match="重复"):
        inspect(scene)


def test_all_side_by_side_permutations_use_one_buffer_or_less():
    # 每个非平凡置换环至少要多一次暂存。用此下界查找漏步和冗余动作。
    initial = {str(i): Box.at("c", (40 + i * 80, 35, 25), (50, 50, 50)) for i in range(5)}
    for perm in permutations(initial):
        goal = {k: initial[j] for k, j in zip(initial, perm)}
        seen = set()
        optimum = 0
        for k in initial:
            if k in seen or perm[int(k)] == k:
                continue
            optimum += 1
            while k not in seen:
                optimum += 1
                seen.add(k)
                k = perm[int(k)]
        path = search_order(initial, goal, set(), 1)
        assert path is not None and len(path) == optimum
        assert not simulate(initial, goal, set(), {}, steps(*path), 1)["failures"]


def test_cli_rejects_coercion_and_does_not_echo_private_data(tmp_path, scene, capsys):
    opts = ["audit", "--gap-mm", "10", "--lid-mm", "65", "--slots", "1", "--input"]
    assert main([*opts, str(P06)]) == 1
    raw = scene.model_dump()
    raw["items"][0]["movable"] = "false"
    raw["items"][0]["borrower"] = "placeholder-not-for-report"
    inp = tmp_path / "input.json"
    inp.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(SystemExit) as err:
        main([*opts, str(inp)])
    assert err.value.code == 2
    captured = capsys.readouterr()
    assert "placeholder-not-for-report" not in captured.err + captured.out
