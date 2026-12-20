"""Validate all saved sessions and derive micro counts without dropping rejected scenes."""
import hashlib
import json
import sys
from statistics import median

from prepare import DATA, ROOT

sys.path.insert(0, str(ROOT/"mars-platform"))
from mars_vision.io import unpack


def main():
    scores = json.loads((DATA/"scores.json").read_text("utf8"))
    sampling = json.loads((DATA/"sampling.json").read_text("utf8"))
    hashes = {name: sha for sha, name in
              (line.split() for line in (DATA/"pred.sha256").read_text("ascii").splitlines())}
    assert len(hashes) == len(scores) == len(sampling) == len({r["scene"] for r in scores}) == 19
    for r in scores:
        key = r["scene"]
        file = key+".npz"
        with (DATA/"pred"/file).open("rb") as f:
            assert hashlib.file_digest(f, "sha256").hexdigest() == hashes[file]
        assert sampling[key]["frame_ids"] == r["frame_ids"] and len(set(r["frame_ids"])) == 8
        assert r["matched"] <= min(r["pred_visible"], r["eligible"])
        assert r["heavy_hit"] <= min(r["heavy"], r["matched"])
        for field in ("matched", "eligible", "pred_visible", "heavy_hit", "heavy"):
            assert r[field] == sum(v[field] for v in r["views"])
        if "failure" in r:
            assert r["matched"] == r["pred_visible"] == 0
            continue
        cap = unpack((DATA/"review"/file).read_bytes())
        assert cap.capture_id == key and len(cap.frames) == 8
        assert sum(r["cells"]) == cap.shape[0]*cap.shape[1]*cap.shape[2]
        if r["alignment_warning"]:
            assert r["cells"][3] == 0
    for dataset in ("hope", "ycbv", "both"):
        subset = [r for r in scores if dataset == "both" or r["dataset"] == dataset]
        totals = {k: sum(r.get(k, 0) for r in subset) for k in (
            "eligible", "matched", "heavy", "heavy_hit", "pred_visible", "alignment_warning",
            "reuse_id", "edges", "edge_hit", "edge_pred", "depth_views")}
        totals["rejected"] = sum("failure" in r for r in subset)
        totals["depth_scene_median"] = median(r["median_relative_depth_error"] for r in subset if r["depth_views"])
        print(dataset, len(subset), totals)


if __name__ == "__main__":
    main()
