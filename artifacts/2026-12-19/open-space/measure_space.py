"""Run with Python from the repository root. No live inventories or images are read."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "object-twins"
sys.path.insert(0, str(BASE))
import measure_models as baseline

from mars_core.poly import contains_points, envelope_for
from mars_core.space_replay import verify_space_plan
from mars_core.spaces import build_studio


def shell(item):
    e = envelope_for(item)
    mesh = baseline.item_mesh(item)
    return {
        "basis": e.basis, "parts": len(e.parts), "facets": e.facets,
        "box_mm3": round(e.box_mm3, 2), "sum_prism_mm3": round(e.volume_mm3, 2),
        "reduction_pct": round(100 * (1 - e.volume_mm3 / e.box_mm3), 2),
        "vertices_outside": int((~contains_points(e, mesh.vertices_mm)).sum()),
    }


def contrast(scene, reference):
    old = {r["id"]: r for r in reference[scene.scene_id]}
    items = {it.item_id: it for it in scene.items}
    now = baseline.measure(scene)
    assert set(old) == set(items)
    for r in now:
        previous = old[r["id"]]
        r["faces_before"] = previous["faces"]
        r["stl_bytes_before"] = previous["stl_bytes"]
        r["euler_before"] = previous["euler"]
        r["shell"] = shell(items[r["id"]])
    return now


def run():
    ref = json.loads((BASE / "full-resolution.json").read_text(encoding="utf-8"))
    comparisons = {s.scene_id: contrast(s, ref["examples"]) for s in (
        baseline.build_dorm_35cm_triarm_scene(), baseline.build_shape_study(),
        baseline.build_real_4090d_scene("da3large"), baseline.build_real_4090d_scene("vggt"),
    )}
    s = build_studio()
    p = s.plan
    plan = p.audit
    placed = {v.item_id: v for v in p.placements}
    records = {}
    for it in s.items:
        k, g = it.item_id, it.geometry
        v = placed.get(k)
        records[k] = {
            "role": it.role, "weight_g": it.weight_g, "group": plan["guide"][k]["group"],
            "before": [g.comp_id_before, *g.center_before_mm, g.yaw_deg],
            "after": [v.comp_id, *(round(a, 4) for a in v.center_mm), v.yaw_deg] if v else None,
            "faces": len(baseline.item_mesh(it).triangles), "shell": shell(it),
            "lock": plan["fixed"].get(k), "support": plan["support"][k],
        }
    return {
        "inputs": "synthetic_only", "units": "mm / g / deg", "physical_trials": 0,
        "profiles": {k: len(baseline.template(k).triangles) for k in baseline.get_args(baseline.Profile)},
        "comparisons": comparisons, "studio": {
            "items": records, "metrics": plan["metrics"], "flags": plan["failures"],
            "groups": plan["groups"], "balance": plan["balance"],
            "moves": [[a.item_id, a.action] for a in p.move_steps],
            "staging_peak": p.buffer_peak_count,
            "recheck": verify_space_plan(s, gap_mm=p.gap_mm, lid_mm=p.lid_clearance_mm, slots=1),
        },
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, ensure_ascii=False, allow_nan=False))
