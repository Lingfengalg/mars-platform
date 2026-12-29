"""Paired open-space trials with the same initial inventory, roles and observed furniture."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mars-platform"))
from mars_core.schemas import PlanRequest
from mars_core.space_planner import compute_space_plan
from mars_core.space_replay import verify_space_plan
from mars_core.spaces import build_shelf_study, build_studio


def record(sc, strategy, keep_levels):
    trial = sc.model_copy(deep=True)
    # 已放有档案的中层需要保留原有核实记录。对照只取消未占用层的授权，不改变真实原位。
    occupied = {(i.geometry.comp_id_before, i.geometry.support_level) for i in trial.items}
    if not keep_levels:
        for i in trial.items:
            i.shelf_limits_g = {k:v for k,v in i.shelf_limits_g.items() if (i.item_id,k) in occupied}
    p = trial.plan = compute_space_plan(trial, PlanRequest(strategy=strategy))
    check = verify_space_plan(trial,gap_mm=p.gap_mm,lid_mm=p.lid_clearance_mm,slots=1)
    a = p.audit
    placements = {v.item_id:v for v in p.placements}
    names = {i.item_id:i.attributes.name.value for i in trial.items}
    stations, moved = {}, []
    for it in trial.items:
        key, g = it.item_id, it.geometry
        cap = a["support"][key]
        if key in a["fixed"]:
            v = placements[key]
            if (v.center_mm, v.yaw_deg, v.comp_id, v.support_level) != (
                    g.center_before_mm, g.yaw_deg, g.comp_id_before, g.support_level):
                moved.append(names[key])
        if cap.get("shelves"):
            layers = {}
            for level, data in cap["shelves"].items():
                layers[level] = {
                    "height_mm":round(data["height_mm"],3), "headroom_mm":round(data["headroom_mm"],3),
                    "max_g":data["max_load_g"], "before_g":data["before_g"], "after_g":data["used_g"],
                    "objects":[names[v.item_id] for v in p.placements if v.comp_id == key and v.support_level == level],
                }
            stations[names[key]] = {"total_g":cap["used_g"], "total_limit_g":cap["max_load_g"], "layers":layers}
    return {
        "scene":sc.scene_id, "strategy":strategy, "case":"verified" if keep_levels else "occupied_tiers_only",
        "inventory":len(sc.items), "placed":len(placements), "locked_count":len(a["fixed"]),
        "locked_moved":moved, "metrics":a["metrics"], "shelves":stations,
        "lower_count":sum(v.support_level=="lower" for v in p.placements),
        "middle_count":sum(v.support_level=="middle" for v in p.placements),
        "steps":len(p.move_steps), "status":check["status"], "movement":check["movement"],
        "failures":check["failures"], "review":check["review"], "execution_authorized":False,
    }


if __name__ == "__main__":
    results = [record(s, strategy, enabled) for s in (build_studio(),build_shelf_study())
               for enabled in (False, True) for strategy in ("balanced","compact","easy_access")]
    print(json.dumps({"inputs":"synthetic_only","physical_trials":0,"runs":results},
                     ensure_ascii=False, allow_nan=False, indent=2))
