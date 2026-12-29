"""On the authorised Linux GPU node only. Input: RGB arrays. Output: raw DA3 and COCO masks."""
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import traceback

os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1")
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"mars-platform"))
from mars_vision.phone_worker import predict, detect


def run(source, out):
    start = time.monotonic()
    with np.load(source, allow_pickle=False) as batch:
        assert batch.files == ["rgb"]
        rgb = batch["rgb"]
    pred = predict([Image.fromarray(a) for a in rgb], "cuda")
    assert pred.processed_images.shape == rgb.shape
    detections = list(detect((SimpleNamespace(rgb=a) for a in pred.processed_images), "cuda"))
    names, scores, masks, views = [], [], [], []
    for view, boxes in enumerate(detections):
        for name, score, mask in boxes:
            names.append(name)
            scores.append(score)
            masks.append(np.packbits(mask))
            views.append(view)
    tmp = out/(source.stem+".tmp.npz")
    np.savez_compressed(tmp, rgb=pred.processed_images, depth=pred.depth, conf=pred.conf,
                        K=pred.intrinsics, ext=pred.extrinsics, names=np.array(names, dtype="U64"),
                        scores=scores, masks=masks, views=views)
    tmp.replace(out/source.name)
    print(source.stem, len(names), round(time.monotonic()-start, 2), flush=True)


if __name__ == "__main__":
    import torch
    assert sys.platform == "linux" and torch.cuda.is_available()
    torch.set_num_threads(5)
    out = ROOT/"local_only/bop-real/pred"
    out.mkdir(exist_ok=True)
    jobs = sorted((out.parent/"input").glob("*.npz"))
    if not jobs:
        raise RuntimeError("No RGB inputs")
    errors = []
    for job in jobs:
        if (out/job.name).exists():
            continue
        try:
            torch.manual_seed(0)
            run(job, out)
        except Exception:
            if not errors:
                traceback.print_exc()
            errors.append(job.stem)
            if len(errors) == 3:
                break
    if errors:
        raise RuntimeError("failed: "+",".join(errors))
