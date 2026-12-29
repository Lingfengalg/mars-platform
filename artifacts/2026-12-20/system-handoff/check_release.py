"""Offline consistency check for the R1 handoff. No images, inference or network."""
from pathlib import Path
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DOCS = ("README.md", "mars-platform/README.md", "docs/system-architecture.md",
        "team/2026-12-21-real-scenes.md", "artifacts/2026-12-20/system-handoff/RESULT.md")


def main():
    for file in DOCS:
        doc = ROOT/file
        for url in re.findall(r"\]\(([^)]+)\)", doc.read_text("utf8")):
            if url.startswith(("https://", "http://", "#")):
                continue
            target = (doc.parent/url.split("#")[0]).resolve()
            assert target.is_relative_to(ROOT) and target.exists(), (file, url)
    rows = json.loads((HERE.parent/"real-occlusion/scores.json").read_text("utf8"))
    assert len({r["scene"] for r in rows}) == len(rows) == 19
    for row in rows:
        assert len(set(row["frame_ids"])) == 8
        assert row["frame_ids"] == [v["frame"] for v in row["views"]]
        for key in ("eligible", "matched", "heavy", "heavy_hit", "pred_visible"):
            assert row[key] == sum(v[key] for v in row["views"]), (row["scene"], key)
        if "failure" in row:
            assert not row["matched"] and not row["pred_visible"]
        else:
            assert row["alignment_warning"] and row["cells"][3] == 0
    assert sum("failure" in r for r in rows) == 4
    for dataset, expected in (("hope", [7, 261, 1154, 6, 141]), ("ycbv", [12, 214, 440, 3, 14])):
        subset = [r for r in rows if r["dataset"] == dataset]
        assert [len(subset)] + [sum(r[k] for r in subset)
                                for k in ("matched", "eligible", "heavy_hit", "heavy")] == expected
    assert [sum(r.get(k, 0) for r in rows) for k in ("edge_hit", "edges", "edge_pred")] == [57, 272, 705]
    print("R1 links and evidence verified: 19 scenes, 152 frames, 475/1594, 9/155, 57/272.")


if __name__ == "__main__":
    main()
