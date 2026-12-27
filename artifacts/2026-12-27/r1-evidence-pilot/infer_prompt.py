"""Inference-only ablation on RGB and frozen detector masks. No scoring inputs."""
import os
os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1",
                  OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false")
import argparse
import csv
import hashlib
from pathlib import Path
import time
import numpy as np
import torch
from torch.nn.functional import interpolate
from transformers import Sam2Model, Sam2Processor

HASHES = {
    "model.safetensors":"48c14467e5cf9e51870511feb72c89688e82dd74523142c0538b663e193ac2a7",
    "config.json":"860aff9751b139d83a4ad7df1e5535416fded533e0ead02625edbefcb9953cce",
    "preprocessor_config.json":"6ebf229ee259368ce4a8d4f2fe893a72b053023710853e257253939e601f583d",
    "processor_config.json":"f8a68e865cfad115c1c2763f3d93eca7b1c622da06da2a9273eb437fb2389b6d",
}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def mask_inputs(masks,views):
    acc=hashlib.sha256()
    acc.update(masks.astype("u1").tobytes())
    acc.update(views.astype("<i8").tobytes())
    return acc.hexdigest()


def infer_one(img,original,model,processor):
    h,w=img.shape[:2]
    encoded=processor(images=img,return_tensors="pt")
    pixels=encoded["pixel_values"].to("cuda")
    H,W=pixels.shape[-2:]
    embedding=model.get_image_embeddings(pixels)
    tight,indices=[],[]
    refined=original.copy()
    for j,packed in enumerate(original):
        y,x=np.where(np.unpackbits(packed,count=h*w).reshape(h,w))
        if len(y):
            tight.append([x.min()*W/w,y.min()*H/h,(x.max()+1)*W/w,(y.max()+1)*H/h])
            indices.append(j)
    if tight:
        boxes=torch.tensor([tight],device="cuda",dtype=torch.float32)
        out=model(image_embeddings=embedding,input_boxes=boxes,multimask_output=False)
        masks=interpolate(out.pred_masks[0].float(),size=(h,w),mode="bilinear",align_corners=False)
        if masks.shape!=(len(tight),1,h,w) or not torch.isfinite(masks).all():
            raise ValueError("box prompt shape or finiteness")
        refined[indices]=np.packbits((masks[:,0]>0).cpu().numpy().reshape(len(tight),-1),axis=1)
    grid=[[(x+.5)*W/16,(y+.5)*H/12] for y in range(12) for x in range(16)]
    prompts=torch.tensor(grid,dtype=torch.float32,device="cuda").reshape(1,-1,1,2)
    candidates=[]
    for pts in prompts.split(32,dim=1):
        out=model(image_embeddings=embedding,input_points=pts,multimask_output=True)
        scores=out.iou_scores[0]
        if scores.shape!=(pts.shape[1],3) or not torch.isfinite(scores).all():
            raise ValueError("point prompts")
        keep=scores>.8
        if not keep.any():
            continue
        logits=interpolate(out.pred_masks[0][keep].unsqueeze(1).float(),size=(h,w),
                           mode="bilinear",align_corners=False)[:,0]
        if not torch.isfinite(logits).all():
            raise ValueError("invalid mask logits")
        stable=(logits>1).sum((1,2))>=.95*(logits>-1).sum((1,2))
        binary=logits>0
        sizes=binary.sum((1,2))
        good=stable & (sizes>=35) & (sizes<=h*w/2)
        if good.any():
            candidates.extend(zip(scores[keep][good].tolist(),binary[good].cpu().numpy(),strict=True))
    used=np.zeros((h,w),bool)
    grid_out=[]
    for score,mask in sorted(candidates,key=lambda x:-x[0]):
        if 2*np.count_nonzero(used & mask)>np.count_nonzero(mask):
            continue
        used |= mask
        grid_out.append((score,np.packbits(mask)))
        if len(grid_out)==32:
            break
    return refined,grid_out


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for key in ("model","out"):
        ap.add_argument("--"+key,type=Path,required=True)
    ap.add_argument("--extra",type=Path)
    ap.add_argument("--r1",type=Path)
    ap.add_argument("--dev",type=Path)
    a=ap.parse_args()
    if (not torch.cuda.is_available() or "4090" not in torch.cuda.get_device_name() or
            torch.cuda.mem_get_info()[0]<12*1024**3):
        raise RuntimeError("authorized GPU unavailable")
    if any(sha(a.model/name)!=digest for name,digest in HASHES.items()):
        raise ValueError("model mismatch")
    if a.extra:
        paths = [a.extra/(key+".npz") for key in ("icbin_000001","icbin_000002","icbin_000003","lmo_000002")]
    else:
        if a.r1 is None or a.dev is None:
            raise ValueError("both --r1 and --dev are required without --extra")
        paths=[a.r1/f"hope_{i:06}.npz" for i in range(41,48)]
        paths+=[a.r1/f"ycbv_{i:06}.npz" for i in range(48,60)]
        paths+=[a.dev/f"hopeval_{i:06}.npz" for i in range(1,11)]
    a.out.mkdir(exist_ok=False,parents=True)
    torch.set_num_threads(4)
    torch.manual_seed(0)
    torch.cuda.reset_peak_memory_stats()
    start=time.monotonic()
    processor=Sam2Processor.from_pretrained(str(a.model),local_files_only=True,trust_remote_code=False)
    model=Sam2Model.from_pretrained(str(a.model),local_files_only=True,trust_remote_code=False,
                                    use_safetensors=True).to("cuda").eval()
    with (a.out/"prompt_manifest.csv").open("x",encoding="utf8",newline="") as f,torch.inference_mode():
        w=csv.writer(f,lineterminator="\n")
        w.writerow(["scene","views","detector_count","grid_count","rgb_sha256","mask_sha256",
                    "pred_sha256","elapsed_s"])
        for path in paths:
            tick=time.monotonic()
            with np.load(path,allow_pickle=False) as z:
                rgb,masks,views=z["rgb"],z["masks"],z["views"]
            height=336 if path.stem.startswith(("ycbv_","icbin_","lmo_")) else 252
            if rgb.shape!=(5 if path.parent==a.dev else 8,height,448,3) or rgb.dtype!=np.uint8:
                raise ValueError("unexpected batch")
            if len(masks)!=len(views) or (views<0).any() or (views>=len(rgb)).any():
                raise ValueError("detector shape")
            refined=masks.copy()
            grid,scores,ids=[],[],[]
            for i,img in enumerate(rgb):
                replacement,extra=infer_one(img,masks[views==i],model,processor)
                refined[views==i]=replacement
                for score,packed in extra:
                    grid.append(packed)
                    scores.append(score)
                    ids.append(i)
            dest=a.out/path.name
            np.savez_compressed(dest,refined=refined,grid=np.asarray(grid,dtype=np.uint8),
                                scores=scores,views=np.asarray(ids,dtype=int))
            w.writerow([path.stem,len(rgb),len(masks),len(grid),hashlib.sha256(rgb.tobytes()).hexdigest(),
                        mask_inputs(masks,views),sha(dest),round(time.monotonic()-tick,3)])
            f.flush()
            print(path.stem,len(grid),round(time.monotonic()-tick,3),flush=True)
    print("DONE",round(time.monotonic()-start,2),"peak_MiB",round(torch.cuda.max_memory_allocated()/2**20),
          round(torch.cuda.max_memory_reserved()/2**20),flush=True)


if __name__=="__main__":
    main()
