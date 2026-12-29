"""共享工位对照：保持原位、类别和物理参数不变，仅中下层的指定用途不同。"""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mars-platform"))

from mars_core.object_models import item_mesh
from mars_core.poly import contains_points, envelope_for
from mars_core.schemas import PlanRequest
from mars_core.space_geometry import SpaceModel
from mars_core.space_planner import compute_space_plan
from mars_core.space_replay import verify_space_plan
from mars_core.spaces import build_shared_stations


def measure(original, strategy, separate, slots):
    sc = original.model_copy(deep=True)
    rack = sc.items[0]
    if not separate:
        rack.level_groups = {}
    cfg = PlanRequest(strategy=strategy)
    p = sc.plan = compute_space_plan(sc, cfg)
    check = verify_space_plan(sc, gap_mm=p.gap_mm, lid_mm=p.lid_clearance_mm, slots=slots)
    m = SpaceModel(sc, cfg)
    after = {v.item_id: m.pose(v.item_id, v.comp_id, v.center_mm, v.yaw_deg, v.support_level)
             for v in p.placements}
    held = {s.item_id for s in p.move_steps}
    cap = p.audit["support"][rack.item_id]

    def front(items):
        return [m.names[k] for k, t in items.items() if m.in_access(t)]
    return {
        "strategy": strategy, "uses": "by_level" if separate else "one_per_station",
        "audit": check["status"], "execution_authorized": False,
        "fixed": [m.names[k] for k in m.items if k in m.locked],
        "fixed_changed_or_in_steps": [m.names[k] for k in m.items if k in m.locked and
                                      (after.get(k) != m.initial[k] or k in held)],
        "fixed_joins": len(p.audit["fixed_joins"]),
        "front_before": front(m.initial), "front_after": front(after),
        "placed": len(after), "original_count": len(m.items), "steps": len(p.move_steps),
        "buffer_peak": p.buffer_peak_count, "metrics": p.audit["metrics"],
        "top_after": [m.names[k] for k, t in after.items() if t.parent == rack.item_id and t.level == "top"],
        "total_g": cap["used_g"], "rating_g": cap["max_load_g"],
        "levels": {level: {"group": data["group"], "load_g": data["used_g"], "limit_g": data["max_load_g"],
                           "height_mm": data["height_mm"], "clear_mm": data["headroom_mm"],
                           "items": [m.names[k] for k, t in after.items() if t.parent == rack.item_id and t.level == level]}
                   for level, data in cap["shelves"].items()},
        "failures": check["failures"], "review": check["review"],
    }


def shapes(scene):
    for it in scene.items:
        if it.geometry.profile not in ("spanner", "drawers", "archive"):
            continue
        mesh, env = item_mesh(it), envelope_for(it)
        yield {"profile": it.geometry.profile, "mm": it.geometry.dims_mm, "triangles": len(mesh.triangles),
               "envelope_parts": len(env.parts), "facets": env.facets,
               "smaller_than_box_pct": round((1-env.volume_mm3/env.box_mm3) * 100, 3),
               "outside_vertices": int((~contains_points(env, mesh.vertices_mm)).sum())}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--slots", type=int, choices=(0, 1), default=0)
    options = parser.parse_args()
    sample = build_shared_stations()
    runs = [measure(sample, s, separate, options.slots) for s in ("balanced", "easy_access", "compact")
            for separate in (False, True)]
    print(json.dumps({"input": "synthetic fixed_stations.csv", "physical_tests": 0,
                      "models": list(shapes(sample)), "runs": runs}, ensure_ascii=False, indent=2))
