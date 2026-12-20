"""Synthetic desk + loose objects. Times are indicative, not regression thresholds."""
import json
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mars-platform"))
from mars_core.schemas import OpenSpace, PlanRequest
from mars_core.space_planner import compute_space_plan
from mars_core.space_replay import verify_space_plan
from mars_core.space_sheet import HEAD, prepare
from mars_core.spaces import NewSpace, build_studio, new_space


def sheet(n):
    rows = [",".join(HEAD)]
    for i in range(3):
        rows.append(f"D{i},工作桌{i},desk,1450,680,720,{865+i*1700},3710,0,地面,21000,13000,组{i},重型家具")
    profiles = [("book",240,160,35),("can",90,90,120),("strip",290,85,40),
                ("case",210,175,85),("mug",140,110,105)]
    for i in range(n):
        kind,w,d,h = profiles[i % len(profiles)]
        x,y = 100+400*(i%12)+w/2, 100+330*(i//12)+d/2
        rows.append(f"P{i},物件{i},{kind},{w},{d},{h},{x},{y},0,地面,{250+i*3},,组{i%4},物品")
    return "\n".join(rows)


def record(scene):
    p = scene.plan
    a = p.audit
    check = verify_space_plan(scene, gap_mm=p.gap_mm, lid_mm=p.lid_clearance_mm, slots=1)
    original = {it.item_id: it.geometry for it in scene.items}
    return {
        "n":len(scene.items), "strategy": p.strategy, "placed": len(p.placements),
        "status": check["status"], "failures": check["failures"], "metrics": a["metrics"],
        "fixed": len(a["fixed"]), "retained": len(a["retained"]),
        "fixed_pose_changed": sum((v.center_mm,v.yaw_deg,v.comp_id) !=
                                  (original[v.item_id].center_before_mm,original[v.item_id].yaw_deg,
                                   original[v.item_id].comp_id_before)
                                  for v in p.placements if v.item_id in a["fixed"]),
        "steps": len(p.move_steps), "replay": check["movement"], "ms": p.solve_time_ms,
    }


def run():
    result = {"inputs": "synthetic_only", "measurements": "one run, CPU; ms is compute_space_plan only",
              "physical_trials": 0, "studio": [], "sheet": []}
    studio = build_studio()
    for strategy in ("balanced", "compact", "easy_access"):
        studio.plan = compute_space_plan(studio, PlanRequest(strategy=strategy))
        result["studio"].append({**record(studio), "retained_ids": studio.plan.audit["retained"]})
    studio.space.zones = [studio.space.zones[-1]]
    studio.plan = compute_space_plan(studio)
    result["studio_auto"] = record(studio)
    for n in (24,60,96,117):
        room = new_space(NewSpace(title="合成盘点",space=OpenSpace(width_mm=5300,depth_mm=4250)))
        room.scene_id = "bench_" + str(n)
        t = perf_counter()
        populated, _ = prepare(room, sheet(n))
        elapsed = round((perf_counter()-t)*1000, 1)
        data = dict(record(populated), sheet_and_plan_ms=elapsed)
        if n in (24,96):
            with patch("mars_core.space_planner.filter_sites", lambda *args: args[-1]):
                slow = compute_space_plan(populated)
            data.update(scalar_ms=slow.solve_time_ms, equal_positions=slow.placements == populated.plan.placements,
                        equal_steps=slow.move_steps == populated.plan.move_steps)
        result["sheet"].append(data)
    return result


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2, allow_nan=False))
