"""合成柜 2×2×2 单因素对照 + P06 搬移回放。完整快照留在新目录，不修改提交档。"""

import argparse
import json
from pathlib import Path
import sys

APP = Path(__file__).resolve().parents[3] / "mars-platform"
sys.path.insert(0, str(APP))

from mars_core.schemas import SceneState
from mars_preflight.audit import audit
from mars_preflight.evidence import GroundTruth, evaluate
from mars_preflight.replay import ROLE_A, RUNS, replay

EXAMPLES = APP / "mars_preflight/examples"


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def summarize(snapshot, gt):
    report = evaluate(snapshot, gt)
    meta = snapshot["payload"]["replay"]
    edges = {}
    for r in report["rows"]:
        entry = edges.setdefault(r["object"], {"pred_mm": [], "error_mm": [], "review": []})
        entry["pred_mm"].append(r["pred_mm"])
        entry["error_mm"].append(round(r["error_mm"], 1) if r["error_mm"] is not None else None)
        if r["review"]:
            entry["review"].append(r["axis"])
    for k, data in meta["items"].items():
        edges[k]["kept_points"] = data["points"]
    return {
        "run": report["run_id"], "prediction_sha256": report["prediction_sha256"],
        "cabinet_mre_pct": round(report["cabinet"]["mre_pct"], 4),
        "item_edges": report["items"]["measured"], "item_mae_mm": round(report["items"]["mae_mm"], 4),
        "max_underestimate_mm": round(report["items"]["max_underestimate_mm"], 1),
        "objects": edges,
    }


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    snapshots = []
    for name in RUNS:
        for fit in ("app", "lab"):
            for erosion in (1, 2):
                frozen = replay(ROLE_A / "outputs" / name, fit=fit, erode_px=erosion)
                path = output / (frozen["payload"]["prediction"]["run_id"] + ".json")
                save(path, frozen)
                snapshots.append(path)
    # 仅在全部冻结以后打开比较表。
    truth = GroundTruth.model_validate_json((EXAMPLES / "synthetic_truth.json").read_bytes())
    rows = [summarize(json.loads(p.read_text(encoding="utf-8")), truth) for p in snapshots]
    for row in rows:
        print(row["run"], row["cabinet_mre_pct"], row["item_mae_mm"], row["max_underestimate_mm"])
    scene = SceneState.model_validate_json((EXAMPLES / "p06_scene.json").read_bytes(), strict=True)
    motion = audit(scene, gap_mm=10, lid_mm=65, slots=1, search=True)
    save(output / "benchmark.json", {
        "scope": "synthetic_gt_masks_known_ids", "capture": truth.capture_id, "truth_mm": truth.boxes,
        "settings": {"conf_quantile": 0.2, "jump_mm": 28, "axes": "XYZ"},
        "variants": rows, "motion_p06": motion,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="不存在的新输出目录")
    run(parser.parse_args().output)
