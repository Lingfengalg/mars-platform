"""Read-only data interfaces shared by the regression and HOPE development runs."""
import csv
import json
import os
import sys
from pathlib import Path
from zipfile import ZipFile

os.environ.update(CUDA_VISIBLE_DEVICES="-1", OPENBLAS_NUM_THREADS="1",
                  OMP_NUM_THREADS="1", OPENCV_OPENCL_RUNTIME="disabled")
import numpy as np
import cv2
from prepare_dev import sha, DEV


def arguments(ap):
    for name in ("package","archive","pred","out"):
        ap.add_argument("--"+name,type=Path,required=True)
    ap.add_argument("--split",choices=["r1","dev","all"],default="all")
    return ap


def write(path, rows):
    with path.open("x",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def read(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def require(ok,msg):
    if not ok:
        raise ValueError(msg)


def decode(z,path):
    m=cv2.imdecode(np.frombuffer(z.read(path),np.uint8),cv2.IMREAD_UNCHANGED)
    require(m is not None and m.ndim==2,"bad image")
    return cv2.resize(m,(448,252),interpolation=cv2.INTER_NEAREST_EXACT)


class Corpus:
    def __init__(self,a):
        pkg=a.package.resolve()
        sys.path.insert(0,str(pkg))
        import run
        require(run.ROOT==pkg and run.ROLE=="P","expected frozen R1-P")
        run.verify()
        self.r=run
        self.args=a
        self.old=list(run.scores)
        self.new=[f"hopeval_{i:06d}" for i in range(1,11)]
        require(sha(a.archive)==DEV,"bad validation archive")
        m=read(a.pred/"pred_manifest.csv")
        require([r["scene"] for r in m]==self.new,"dev split")
        for r in m:
            require(r["pred_sha256"]==sha(a.pred/(r["scene"]+".npz")),"pred hash")
        require(not any(a.out.resolve().is_relative_to(x) for x in (pkg,a.pred.resolve())),"external output only")
        a.out.mkdir(exist_ok=False,parents=True)
        self.keys=self.old+self.new if a.split=="all" else (self.old if a.split=="r1" else self.new)
        self.z=ZipFile(a.archive)
        cv2.setNumThreads(1)

    def inputs(self, key):
        if key in self.old:
            return self.r.npz("pred",key),self.r.npz("reference",key)["first_mm"]
        with np.load(self.args.pred/(key+".npz"),allow_pickle=False) as f:
            batch={k:f[k] for k in f.files}
        folder="val/"+key.split("_")[1]
        cams=json.loads(self.z.read(folder+"/scene_camera.json"))
        factor=float(cams["0"]["depth_scale"])
        require(factor>0,"missing metric scale")
        first=decode(self.z,folder+"/depth/000000.png").astype(float)*factor
        return batch,first

    def annotations(self,key):
        """Scoring only; called after per-scene inference of all association variants."""
        if key in self.old:
            ann=self.r.npz("scoring_only",key)
            h,w=map(int,ann["hw"])
            for v in range(8):
                lo,hi=ann["offsets"][v:v+2]
                seen=np.unpackbits(ann["visible"][lo:hi],axis=1,count=h*w).reshape(-1,h,w).astype(bool)
                yield seen,ann["full_area"][lo:hi]
        else:
            folder="val/"+key.split("_")[1]
            meta=json.loads(self.z.read(folder+"/scene_gt.json"))
            for i in range(5):
                count=len(meta[str(i)])
                require(count>0,"no annotations")
                visible=np.stack([decode(self.z,f"{folder}/mask_visib/{i:06d}_{j:06d}.png")>0
                                  for j in range(count)])
                area=np.asarray([np.count_nonzero(decode(self.z,f"{folder}/mask/{i:06d}_{j:06d}.png"))
                                 for j in range(count)],dtype=np.int64)
                yield visible,area

    def directions(self,key):
        if not key.startswith("ycbv_"):
            return None
        data=json.loads((self.r.ROOT/"scoring_only"/(key+".json")).read_text("utf8"))
        require(data["frame_ids"]==self.r.scores[key]["frame_ids"],"direction mismatch")
        return [{tuple(e) for e in view} for view in data["edges"]]
