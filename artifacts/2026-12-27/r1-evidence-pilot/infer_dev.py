"""R1-E GPU job. No labels, downloads, training or CPU fallback.
Pass the authorized remote mars-scan root and a new output under a private job folder.
"""
import os
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1",
                  OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false")
import argparse
import csv
import gc
import hashlib
import sys
import time
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PIL import Image
import torch


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--extra",action="store_true",help="fixed IC-BIN + LM-O mode")
    a = ap.parse_args()
    expected = list(("icbin_000001","icbin_000002","icbin_000003","lmo_000002")) if a.extra else [f"hopeval_{i:06d}" for i in range(1,11)]
    n,h = (8,336) if a.extra else (5,252)
    manifest = "rgb_manifest.csv" if a.extra else "input_manifest.csv"
    if not torch.cuda.is_available() or "4090" not in torch.cuda.get_device_name():
        raise RuntimeError("requires the authorized remote 4090")
    if torch.cuda.mem_get_info()[0] < 12 * 1024**3:
        raise RuntimeError("insufficient free memory")
    sys.path.insert(0, str(a.root.resolve() / "mars-platform"))
    from depth_anything_3.api import DepthAnything3
    from mars_vision.phone_worker import WEIGHTS, DETECTOR, detect
    if (sha(WEIGHTS/"model.safetensors") != "739905c423cf0d6ccaf9e61a8401d82ba1ac32d7f4d3ee6dca8f92b377633f64"
            or sha(DETECTOR) != "73cbd0190fcbe3ba339921fbce2c3a0b6bb9126c9a133c85e43a2a8e060a109e"):
        raise ValueError("model revision mismatch")
    with (a.input / manifest).open(encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    if [r["scene"] for r in rows] != expected:
        raise ValueError("unexpected scene list")
    a.out.mkdir(exist_ok=False, parents=True)
    torch.set_num_threads(4)
    torch.manual_seed(0)
    torch.cuda.reset_peak_memory_stats()
    start = time.monotonic()
    model = DepthAnything3.from_pretrained(str(WEIGHTS)).eval().to("cuda")
    batches = []
    with torch.inference_mode():
        for row in rows:
            tick = time.monotonic()
            name = row["scene"]
            src = a.input/(name+".npz")
            if sha(src) != row["rgb_sha256"]:
                raise ValueError("input digest mismatch")
            with np.load(src,allow_pickle=False) as z:
                if z.files != ["rgb"]:
                    raise ValueError("RGB only")
                rgb = z["rgb"]
            if rgb.shape != (n,h,448,3) or rgb.dtype != np.uint8:
                raise ValueError("input size")
            pred = model.inference([Image.fromarray(x) for x in rgb], process_res=448, use_ray_pose=True)
            if pred.processed_images.shape != rgb.shape or not np.isfinite(pred.depth).all():
                raise ValueError("invalid DA3 result")
            torch.cuda.synchronize()
            batches.append(dict(rgb=pred.processed_images, depth=pred.depth, conf=pred.conf,
                                K=pred.intrinsics, ext=pred.extrinsics))
            row["geometry_s"] = round(time.monotonic()-tick,3)
            print("DEPTH",name,row["geometry_s"],flush=True)
    del model, pred
    gc.collect()
    torch.cuda.empty_cache()
    sequence = (SimpleNamespace(rgb=frame) for batch in batches for frame in batch["rgb"])
    stream = iter(detect(sequence,"cuda"))
    for row,batch in zip(rows,batches,strict=True):
        tick = time.monotonic()
        names, scores, masks, views = [], [], [], []
        for v in range(n):
            for label, score, mask in next(stream):
                names.append(label)
                scores.append(score)
                masks.append(np.packbits(mask))
                views.append(v)
        torch.cuda.synchronize()
        row["mask_s"] = round(time.monotonic()-tick,3)
        f = a.out/(row["scene"]+".npz")
        np.savez_compressed(f, **batch, names=np.asarray(names,dtype="U64"), scores=scores,
                            masks=masks, views=views)
        row["detections"] = len(names)
        row["pred_sha256"] = sha(f)
        print("MASK", row["scene"], len(names), flush=True)
    if next(stream,None) is not None:
        raise ValueError("unexpected frame count")
    with (a.out/"pred_manifest.csv").open("x",encoding="utf8",newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("COMPLETE", len(rows), "elapsed_s", round(time.monotonic()-start,2),
          "peak_allocated_MiB", round(torch.cuda.max_memory_allocated()/2**20),
          "peak_reserved_MiB", round(torch.cuda.max_memory_reserved()/2**20),flush=True)


if __name__ == "__main__":
    main()
