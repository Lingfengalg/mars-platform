"""New-source 8-view challenge. Freeze inputs and outputs before annotation scoring."""
import argparse
import hashlib
import json
import sys
from contextlib import ExitStack
from pathlib import Path
from pilot_data import np, cv2, require, read, write, sha
from prepare_extra import source, ARCHIVES
from assess_masks import run_variants, per_stage, save
from assess_prompt import treatments


def decoded(z,p):
    raw=cv2.imdecode(np.frombuffer(z.read(p),dtype="u1"),cv2.IMREAD_UNCHANGED)
    require(raw.shape==(480,640),"unexpected mask/depth resolution")
    return cv2.resize(raw,(448,336),interpolation=cv2.INTER_NEAREST_EXACT)


class Extra:
    def __init__(self,folder,inputs,results,stack):
        self.files={k:stack.enter_context(source(folder,k)) for k in ARCHIVES}
        self.frames={}
        self.failures=[]
        self.batches={}
        pred=read(results/"pred/pred_manifest.csv")
        manifest=read(inputs/"rgb_manifest.csv")
        require(len(manifest)==len(pred)==4,"unexpected extra split")
        prompt={r["scene"]:r for r in read(results/"prompt/prompt_manifest.csv")}
        scale={(r["scene"],r["variant"]):r for r in read(results/"scale/scale_manifest.csv")}
        require(len(prompt)==4 and len(scale)==8,"incomplete inference")
        for r,ref in zip(manifest,pred,strict=True):
            key=r["scene"]
            fname=key+".npz"
            require(all(ref[k]==v for k,v in r.items()) and sha(inputs/fname)==r["rgb_sha256"] and
                    sha(results/"pred"/fname)==ref["pred_sha256"],"changed input")
            z=self.files[key.split("_")[0]]
            d="test/"+key.split("_")[1]
            cameras=json.loads(z.read(d+"/scene_camera.json"))
            ids=sorted(map(int,cameras))
            frames=list(map(int,r["frames"].split(";")))
            require(frames==np.asarray(ids)[np.rint(np.linspace(0,len(ids)-1,8)).astype(int)].tolist(),
                    "sampling inconsistency")
            self.frames[key]=frames
            with np.load(results/"pred"/fname,allow_pickle=False) as f:
                batch={k:f[k] for k in f.files}
            first=decoded(z,f"{d}/depth/{frames[0]:06}.png").astype(float)
            scale_mm=float(cameras[str(frames[0])]["depth_scale"])
            require(scale_mm>0,"reference scale")
            first*=scale_mm
            import geometry
            try:
                cap,_=geometry.from_da3(batch,first,key)
            except ValueError as ex:
                if str(ex) not in ("no stable reference plane","invalid support orientation"):
                    raise
                cap=None
            detectors={"frozen":geometry.predictions(batch)}
            for tag in ("S2","S3"):
                item=scale[key,tag]
                p=results/"scale"/tag/fname
                require(item["pred_sha256"]==sha(p) and
                        item["rgb_sha256"]==hashlib.sha256(batch["rgb"].tobytes()).hexdigest(),"edited result")
                with np.load(p,allow_pickle=False) as f:
                    require(set(f.files)=={"masks","scores","views","names"},"unexpected data")
                    detectors[tag]=geometry.predictions({**batch,**{k:f[k] for k in f.files}})
            detectors["T3"]=treatments(batch,results/"prompt"/fname,prompt[key])["T3"]
            self.batches[key]=(cap,detectors)

    def annotations(self,key):
        z=self.files[key.split("_")[0]]
        d="test/"+key.split("_")[1]
        meta=json.loads(z.read(d+"/scene_gt.json"))
        for i in self.frames[key]:
            n=len(meta[str(i)])
            require(n>0,"missing BOP annotations")
            visible=np.stack([decoded(z,f"{d}/mask_visib/{i:06}_{j:06}.png")>0 for j in range(n)])
            full=np.asarray([np.count_nonzero(decoded(z,f"{d}/mask/{i:06}_{j:06}.png"))
                             for j in range(n)],dtype=np.int64)
            yield visible,full

    def directions(self,key):
        return None


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ("package","folder","inputs","results","out"):
        ap.add_argument("--"+k,type=Path,required=True)
    a=ap.parse_args()
    sys.path.insert(0,str(a.package.resolve()))
    import run
    require(run.ROOT==a.package.resolve() and run.ROLE=="P","wrong package")
    run.verify()
    cv2.setNumThreads(1)
    a.out.mkdir(exist_ok=False,parents=True)
    rows,errors,detector=[],[],[]
    with ExitStack() as stack:
        data=Extra(a.folder,a.inputs,a.results,stack)
        for key,(cap,arms) in data.batches.items():
            split=key.split("_")[0]
            rec,err=run_variants(data,key,cap,arms,split)
            rows.extend(rec)
            errors.extend(err)
            labels=list(data.annotations(key))
            for name,proposals in arms.items():
                # Separate detector score even for a refused plane. Blank segment
                # maps are placeholders, never considered outputs or placements.
                dummy=[np.zeros((336,448),dtype="u2") for _ in labels]
                c,raw,_,hard,eligible=per_stage(proposals,dummy,labels)
                detector.append(dict(split=split,scene=key,variant=name,plane_refused=int(cap is None),
                                     eligible=len(eligible),heavy=len(hard),count=c["raw_count"],
                                     hit=len(raw),heavy_hit=len(raw&hard)))
            print(key,"plane_refused",cap is None,flush=True)
    write(a.out/"extra_refusal.csv",data.failures)
    write(a.out/"extra_frontend_all.csv",detector)
    save(a.out,"extra",rows,errors)


if __name__=="__main__":
    main()
