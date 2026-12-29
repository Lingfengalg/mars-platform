"""Generate an offline, initially blank six-scene RGB annotation sheet. Never publish the output."""
import argparse
import base64
import csv
import hashlib
import json
import os
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
import cv2
import numpy as np

SCENES = ["hope_000044","ycbv_000051","hope_000045","hope_000042","ycbv_000052","hope_000043"]
FIELDS = ("scene,frame_id,grid_wh,x_px,y_px,manual_label,manual_source,sensor_depth_mm,"
          "candidate0,plane_residual_mm,acceptance,reason")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--package", type=Path, required=True, help="R1-D")
    ap.add_argument("--out", type=Path, required=True, help="nonexistent local HTML outside any repository")
    args = ap.parse_args()
    path, out = args.package.resolve(), args.out.resolve()
    if out.suffix.lower() != ".html" or any((p/".git").exists() for p in out.parents):
        raise ValueError("Keep the private HTML outside Git")
    if (path / "ROLE.txt").read_text("utf8").strip() != "D":
        raise ValueError("Expect R1-D")
    with (path / "templates/plane_checks.csv").open(encoding="utf-8-sig") as f:
        if f.readline().strip() != FIELDS:
            raise ValueError("different template")
    predlist = {f:h for h,f in (s.split() for s in (path/"pred.sha256").read_text().splitlines())}
    with (path / "frames19.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = {r["scene"]:r for r in csv.DictReader(f)}
    frames = []
    for scene in SCENES:
        row = rows[scene]
        src = path / "pred" / (scene + ".npz")
        with src.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        if digest != predlist[src.name] or digest != row["pred_sha256"]:
            raise ValueError("prediction mismatch")
        with np.load(src, allow_pickle=False) as z:
            rgb = z["rgb"]
        if rgb.shape not in ((8,252,448,3), (8,336,448,3)) or rgb.dtype != np.uint8:
            raise ValueError("unexpected RGB shape")
        for i, frame in enumerate(rgb):
            h, w = frame.shape[:2]
            ok, data = cv2.imencode(".png", frame[:, :, ::-1])
            if not ok or not np.array_equal(frame, cv2.imdecode(data, cv2.IMREAD_COLOR)[:, :, ::-1]):
                raise ValueError("PNG is not lossless")
            frames.append(dict(scene=scene, frame=int(row["frame_"+str(i+1)]), w=w, h=h,
                               img=base64.b64encode(data).decode("ascii")))
    if len({(r["scene"],r["frame"]) for r in frames}) != 48:
        raise ValueError("scene/frame mismatch")
    tpl = Path(__file__).with_name("blind_sheet.html.in").read_text("utf8")
    with out.open("x", encoding="utf-8", newline="\n") as f:
        f.write(tpl.replace("__HEADER__",FIELDS).replace("__FRAMES__",json.dumps(frames,separators=(",",":"))))
    print("48 RGB frames, lossless, no prefilled labels, no predictions in HTML")


if __name__ == "__main__":
    main()
