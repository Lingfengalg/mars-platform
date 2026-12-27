"""Form a 10 x 5 real RGB-only development set. Never open scoring masks here."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile

os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
import cv2
import numpy as np

DEV = "25c75bb2daad4ad7e143b3f8d5bdff793fadb65463492792e822dbb36245a49f"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(rgb):
    raw = hashlib.sha256(rgb.tobytes()).hexdigest()
    small = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), (17,16), interpolation=cv2.INTER_AREA)
    dh = int.from_bytes(np.packbits(small[:, :-1] > small[:, 1:]).tobytes(), "big")
    return raw, dh


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--r1-input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if sha(args.archive) != DEV:
        raise ValueError("HOPE validation archive SHA mismatch")
    old = []
    for path in sorted(args.r1_input.glob("*.npz")):
        with np.load(path, allow_pickle=False) as z:
            old.extend(fingerprint(a) for a in z["rgb"])
    if len(old) != 152:
        raise ValueError("R1 expected 152 input frames")
    dest = args.output
    dest.mkdir(parents=True, exist_ok=False)
    records, used = [], set()
    with ZipFile(args.archive) as z:
        paths = sorted(p for p in z.namelist() if p.endswith("/scene_camera.json"))
        if len(paths) != 10:
            raise ValueError("wrong split")
        for path in paths:
            folder = path.rsplit("/", 1)[0]
            key = "hopeval_" + folder.split("/")[-1]
            take = sorted(map(int, json.loads(z.read(path))))
            if take != list(range(5)):
                raise ValueError("do not pad or copy views")
            rgb, distances = [], []
            for v in take:
                im = cv2.imdecode(np.frombuffer(z.read(f"{folder}/rgb/{v:06}.png"), np.uint8), cv2.IMREAD_COLOR)
                if im.shape != (1080,1920,3):
                    raise ValueError("unexpected dimensions")
                frame = cv2.resize(im,(448,252),interpolation=cv2.INTER_AREA)[:, :, ::-1].copy()
                digest, dh = fingerprint(frame)
                distances.append(min((dh ^ b).bit_count() for _, b in old))
                if digest in used or any(digest == a for a,_ in old) or distances[-1] <= 8:
                    raise ValueError("possible repeated frame, manual review required")
                used.add(digest)
                rgb.append(frame)
            p = dest/(key+".npz")
            np.savez_compressed(p, rgb=np.stack(rgb))
            records.append(dict(scene=key, frames=";".join(map(str,take)), role="external_development",
                                rgb_sha256=sha(p), exact_duplicate=0, min_dhash_distance_256=min(distances)))
    with (dest/"input_manifest.csv").open("x",encoding="utf8",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(records[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(records)
    print(len(records), len(used), min(r["min_dhash_distance_256"] for r in records))


if __name__ == "__main__":
    main()
