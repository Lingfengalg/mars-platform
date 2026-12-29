"""Isolated CUDA-only front-end ablation. Only reads RGB from prediction files."""
import os
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1",
                  OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false")
import argparse
import csv
import hashlib
import sys
import time
from pathlib import Path
import numpy as np
import torch
from torchvision.models.detection import maskrcnn_resnet50_fpn_v2, MaskRCNN_ResNet50_FPN_V2_Weights

SPEC = {"S0": (800, 1333, .5), "S1": (1200, 2000, .5),
        "S2": (800, 1333, .2), "S3": (1200, 2000, .2)}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "out"):
        ap.add_argument("--"+name, type=Path, required=True)
    ap.add_argument("--extra",type=Path)
    ap.add_argument("--r1",type=Path)
    ap.add_argument("--dev",type=Path)
    a=ap.parse_args()
    if not torch.cuda.is_available() or "4090" not in torch.cuda.get_device_name():
        raise RuntimeError("requires authorized remote GPU")
    if torch.cuda.mem_get_info()[0] < 12 * 1024**3:
        raise RuntimeError("insufficient free memory")
    sys.path.insert(0, str(a.root.resolve() / "mars-platform"))
    from mars_vision.phone_worker import DETECTOR
    if digest(DETECTOR) != "73cbd0190fcbe3ba339921fbce2c3a0b6bb9126c9a133c85e43a2a8e060a109e":
        raise ValueError("model revision mismatch")
    if a.extra:
        paths = [a.extra/(key+".npz") for key in ("icbin_000001","icbin_000002","icbin_000003","lmo_000002")]
    else:
        if a.r1 is None or a.dev is None:
            raise ValueError("both --r1 and --dev are required without --extra")
        paths = [a.r1/f"hope_{i:06}.npz" for i in range(41,48)]
        paths += [a.r1/f"ycbv_{i:06}.npz" for i in range(48,60)]
        paths += [a.dev/f"hopeval_{i:06}.npz" for i in range(1,11)]
    if not all(p.is_file() for p in paths):
        raise ValueError("missing prediction")
    a.out.mkdir(exist_ok=False, parents=True)
    torch.set_num_threads(4)
    torch.manual_seed(0)
    torch.cuda.reset_peak_memory_stats()
    start = time.monotonic()
    state = torch.load(DETECTOR, map_location="cpu", weights_only=True)
    categories = MaskRCNN_ResNet50_FPN_V2_Weights.COCO_V1.meta["categories"]
    with (a.out/"scale_manifest.csv").open("x",encoding="utf8",newline="") as f, torch.inference_mode():
        w = csv.writer(f,lineterminator="\n")
        w.writerow(["scene","variant","views","short","long","threshold","rgb_sha256",
                    "masks","pred_sha256","elapsed_s"])
        for tag,(short,long,thr) in SPEC.items():
            if a.extra and tag not in ("S2","S3"):
                continue
            net = maskrcnn_resnet50_fpn_v2(weights=None,weights_backbone=None,box_score_thresh=thr,
                                           box_detections_per_img=32,min_size=short,max_size=long)
            net.load_state_dict(state)
            net.to("cuda").eval()
            sub = a.out/tag
            sub.mkdir()
            for p in paths:
                t = time.monotonic()
                with np.load(p,allow_pickle=False) as z:
                    rgb = z["rgb"]
                views = 5 if p.parent == a.dev else 8
                height = 336 if p.stem.startswith(("ycbv_","icbin_","lmo_")) else 252
                if rgb.shape != (views,height,448,3) or rgb.dtype != np.uint8:
                    raise ValueError("unexpected input")
                names, scores, masks, ids = [], [], [], []
                for v,frame in enumerate(rgb):
                    img = torch.tensor(frame,device="cuda").permute(2,0,1).float()/255
                    pred = net([img])[0]
                    for label,score,mask in zip(pred["labels"],pred["scores"],pred["masks"],strict=True):
                        names.append(categories[int(label)])
                        scores.append(float(score))
                        masks.append(np.packbits(mask[0].cpu().numpy()>.55))
                        ids.append(v)
                torch.cuda.synchronize()
                dest = sub/p.name
                np.savez_compressed(dest,names=np.asarray(names,dtype="U64"),scores=scores,
                                    masks=masks,views=np.asarray(ids,dtype=int))
                w.writerow([p.stem,tag,views,short,long,thr,hashlib.sha256(rgb.tobytes()).hexdigest(),
                            len(ids),digest(dest),round(time.monotonic()-t,3)])
                f.flush()
            del net
            torch.cuda.empty_cache()
            print("DONE",tag,len(paths),round(time.monotonic()-start,2),flush=True)
    print("PEAK_MiB",round(torch.cuda.max_memory_allocated()/2**20),
          round(torch.cuda.max_memory_reserved()/2**20),flush=True)


if __name__=="__main__":
    main()
