"""Read-only BOP archive sampling. No extraction; no labels or depth sent to inference."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT/"local_only/bop-real"
DATASETS = {
    "hope": ("hope_test_vicon.zip", "b2ab49381c4aae7426f026295822dfd0cb7004ab1ca305ed5fc09de0a2962eb0"),
    "ycbv": ("ycbv_test_bop19.zip", "c0c11251849877e7b2f373f6c7acf54739dc69d0fb2649c20050ca977bf5513d"),
}


def image(z, path):
    pix = cv2.imdecode(np.frombuffer(z.read(path), np.uint8), cv2.IMREAD_UNCHANGED)
    if pix is None:
        raise ValueError(path)
    return pix


def scenes(name, z):
    for path in sorted(p for p in z.namelist() if p.endswith("/scene_camera.json")):
        folder = path.rsplit("/", 1)[0]
        cams = json.loads(z.read(path))
        ids = sorted(map(int, cams))
        take = [ids[j] for j in np.rint(np.linspace(0, len(ids)-1, 8)).astype(int)]
        yield name+"_"+folder.split("/")[-1], folder, cams, take


def prepare():
    out = DATA/"input"
    out.mkdir(exist_ok=True)
    index = {}
    for name, (filename, digest) in DATASETS.items():
        source = DATA/filename
        with source.open("rb") as fd:
            if hashlib.file_digest(fd, "sha256").hexdigest() != digest:
                raise ValueError("unexpected archive digest")
        with ZipFile(source) as z:
            for key, folder, cams, take in scenes(name, z):
                rgb = []
                for i in take:
                    im = image(z, f"{folder}/rgb/{i:06}.png")
                    h, w = im.shape[:2]
                    # Both public aspect ratios map exactly onto 14-pixel DA3 patches.
                    size = (448, round(h*448/w))
                    assert size[1] % 14 == 0
                    rgb.append(cv2.resize(im[:, :, :3], size, interpolation=cv2.INTER_AREA)[:, :, ::-1])
                np.savez_compressed(out/(key+".npz"), rgb=np.stack(rgb))
                index[key] = dict(frame_ids=take, num_views=len(cams))
    (DATA/"sampling.json").write_text(json.dumps(index, indent=2), "utf8")
    print(len(index), "scenes,", sum(len(s["frame_ids"]) for s in index.values()), "views")


if __name__ == "__main__":
    prepare()
