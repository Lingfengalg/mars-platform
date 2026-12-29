"""Run from the repository root. Synthetic examples only: no database, camera files, or network."""
import json
from pathlib import Path
import sys
from typing import get_args

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mars-platform"))
from mars_core.object_models import item_mesh, stl_bytes, template
from mars_core.pipeline import build_dorm_35cm_triarm_scene, build_real_4090d_scene
from mars_core.resting import check_resting_pose
from mars_core.schemas import Profile
from mars_core.shape_study import build_shape_study


def measure(scene):
    results = []
    for item in scene.items:
        m = item_mesh(item)
        check = check_resting_pose(item)
        faces = np.asarray(m.triangles)
        directed = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
        edges, counts = np.unique(np.sort(directed, axis=1), return_counts=True, axis=0)
        results.append({
            "id": item.item_id, "source": m.source, "points": m.sample_count, "faces": len(m.triangles),
            "vertices": len(m.vertices_mm), "stl_bytes": len(stl_bytes(m)), "euler": len(m.vertices_mm)-len(edges)+len(faces),
            "edges_not_used_twice": int(np.count_nonzero(counts != 2)),
            "span_mm": np.round(np.ptp(m.vertices_mm, axis=0), 3).tolist(),
            "dims_mm": list(item.geometry.dims_mm), "pose": check["pose"],
            "support_status": check["status"], "contact_margin_mm": check.get("margin_mm"),
        })
    return results


def run():
    return {
        "source": "synthetic_only", "physical_trials": 0, "units": "mm",
        "profiles": {name: len(template(name).triangles) for name in get_args(Profile)},
        "examples": {scene.scene_id: measure(scene) for scene in (
            build_dorm_35cm_triarm_scene(), build_shape_study(),
            build_real_4090d_scene("da3large"), build_real_4090d_scene("vggt"),
        )},
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2, allow_nan=False))
