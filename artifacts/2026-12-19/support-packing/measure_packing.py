"""CPU only. No camera frames, GT files, databases or network. Run from repository root."""

from __future__ import annotations

import json
from pathlib import Path
from random import Random
import sys

from ortools.sat.python import cp_model

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mars-platform"))
from mars_core.catalog import NewCabinet, NewObject, build_object, new_cabinet
from mars_core.packing import constrain_pair, profile_pieces
from mars_core.poly import envelope_for, part_gap, placed_parts
from mars_core.stage_planner import compute_storage_plan
from mars_preflight.audit import audit


def fixture(dims, specs):
    sc = new_cabinet(NewCabinet(title="合成承托面", inner_mm=dims, board_mm=16))
    sc.cabinet.compartments[0].back_wall_observed = True
    for i, (profile, size, origin) in enumerate(specs):
        it = build_object(sc, NewObject(name=profile, comp_id="comp_01", profile=profile, dims_mm=size,
                                       left_front_mm=origin, weight_g=150), str(i))
        it.review_status = "confirmed"
        it.movable = i != 0
        it.attributes.no_stack_above.value = True
        it.attributes.movable_or_open_direction.value = "无需开合"
        sc.items.append(it)
    return sc


def fixtures():
    for dims, specs, gaps in (
        ((235, 64, 110), (("spanner", (235, 48, 10), (0, 16)), ("case", (50, 22, 12), (90, 0))), (10, 12)),
        ((180, 180, 200), (("cylinder", (100, 100, 75), (.17, 79.6)),
                           ("cylinder", (100, 100, 75), (80, 0))), (16, 16.2)),
    ):
        sc = fixture(dims, specs)
        for gap in gaps:
            plan = sc.plan = compute_storage_plan(sc.cabinet, sc.items, gap_mm=gap)
            result = audit(sc, gap_mm=gap, lid_mm=65, slots=2)
            row = {"bounds_mm": dims, "input": specs, "gap_mm": gap, "status": result["status"],
                   "placed": len(plan.placements), "errors": sorted({v["code"] for v in result["failures"]}),
                   "steps_replayed": result["steps_completed"], "buffer_peak": result["buffer_peak"]}
            if len(plan.placements) == 2:
                a, b = plan.placements
                solids = [placed_parts(envelope_for(it), p.center_mm, 90*p.rotated_90)
                          for it, p in zip(sc.items, (a, b))]
                row["centers_mm"] = [a.center_mm, b.center_mm]
                row["aabb_gap_mm"] = max(abs(x-y)-(u+v)/2 for x, y, u, v in
                                          zip(a.center_mm[:2], b.center_mm, a.dims_mm, b.dims_mm))
                row["poly_gap_mm"] = round(part_gap(*solids), 4)
                row["fixed_unchanged"] = a.center_mm == sc.items[0].geometry.center_before_mm and not a.rotated_90
            yield row


def differential():
    rng = Random(5211)
    shapes = [("spanner", (235, 48, 10)), ("mug", (126, 98, 108)), ("cylinder", (110, 110, 73)),
              ("sprayer", (120, 80, 215)), ("dryer", (220, 108, 85)), ("case", (60, 40, 35))]
    objects = fixture((700, 700, 400), [(p, d, (0, 0)) for p, d in shapes]).items
    pieces = [profile_pieces(it, 5, False, 0) for it in objects]
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    count = boxes = polys = false_pass = false_reject = 0
    for i, a in enumerate(objects):
        for j, b in enumerate(objects):
            for ra, rb in ((0, 0), (0, 1), (1, 0), (1, 1)):
                for gap in (0., 6., 12.7):
                    model = cp_model.CpModel()
                    modes = [model.NewBoolVar("a"), model.NewBoolVar("b")]
                    model.Add(modes[0] == ra)
                    model.Add(modes[1] == rb)
                    x, y = [40, rng.randrange(4, 77)], [40, rng.randrange(4, 77)]
                    constrain_pair(model, 0, 1, [pieces[i], pieces[j]], x, y, modes, [[], []], 5, gap, [])
                    status = solver.Solve(model)
                    assert status in (cp_model.OPTIMAL, cp_model.INFEASIBLE)
                    solved = status == cp_model.OPTIMAL
                    actual = []
                    dims = []
                    for k, (it, rot) in enumerate(((a, ra), (b, rb))):
                        w, d, h = it.geometry.dims_mm
                        if rot:
                            w, d = d, w
                        dims.append((w, d))
                        xyz = (x[k]*5+w/2, y[k]*5+d/2, h/2)
                        actual.append(placed_parts(envelope_for(it), xyz, rot*90))
                    valid = part_gap(*actual) >= gap-1e-6
                    rect = max(axis[k]*5 - (axis[1-k]*5+dims[1-k][l])
                               for l, axis in enumerate((x, y)) for k in (0, 1)) >= gap-1e-6
                    count += 1
                    boxes += rect
                    polys += valid
                    false_pass += solved and not valid
                    false_reject += not solved and valid
    return {"pairs": count, "box_admitted": boxes, "poly_admitted": polys,
            "false_pass_vs_poly": false_pass, "false_reject_vs_poly": false_reject}


if __name__ == "__main__":
    print(json.dumps({"synthetic_only": True, "grid_mm": 5, "seed": 5211, "cases": list(fixtures()),
                      "pairwise": differential()}, indent=2, ensure_ascii=False))
