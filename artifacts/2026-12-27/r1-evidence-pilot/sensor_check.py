"""Independent sensor-reading check for A and P; no new view selection.
Sensor depth is used only after fixing veto and chosen view. Camera poses and
the first-view scale are still shared, so this is not a physical placement test.
"""
import argparse
from contextlib import ExitStack
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile
from pilot_data import Corpus, arguments, np, cv2, write, read, require, sha
from visibility import veto, vol, choose_view


def geometry_check(cap,depths,calibration,use_sensor_k):
    result=[]
    for f,z,k in zip(cap.frames,depths,calibration,strict=True):
        cam=replace(f.cam,intrinsics=k) if use_sensor_k else f.cam
        result.append(replace(f,cam=cam,depth_mm=z,confidence=np.where(z>0,1.,0.).astype("f4")))
    return replace(cap,frames=tuple(result)).validate()


def metrics(cap,observations,chosen,split,mode):
    from mars_vision.volume import SURFACE, SINGLE, SHADOW
    def hidden(obs):
        early=np.asarray(obs.per_view[:3])
        return (early==SHADOW).any(0) & ~(early==SURFACE).any(0) & ~(early==SINGLE).any(0)
    target=hidden(observations)
    sens=vol(cap)
    both=target & hidden(sens)
    rows=[]
    for kind,zone in (("predicted",target),("agreement",both)):
        counts=[int(((v==SURFACE)&zone).sum()) for v in sens.per_view[3:]]
        rows.append(dict(split=split,scene=cap.capture_id,intrinsics=mode,target=kind,
                         voxels=int(zone.sum()),chosen0=chosen,temporal=counts[0],
                         chosen=counts[chosen-3],delta=counts[chosen-3]-counts[0],
                         oracle=max(counts),placement_truth="NA"))
    return rows


def errors(cap,depths,drops,split):
    removed,kept=[],[]
    for f,z,d in list(zip(cap.frames,depths,drops,strict=True))[1:]:
        # Omit the frame that supplied scale; no holes or outside-ROI comparisons.
        good=f.valid & cap.in_region(f.world) & (z>0)
        error=np.abs(f.depth_mm-z)
        removed.append(error[good&d])
        kept.append(error[good&~d])
    rows=[]
    for name,group in (("removed",removed),("kept",kept)):
        err=np.concatenate(group)
        rows.append(dict(split=split,scene=cap.capture_id,group=name,comparable=len(err),
                         within_10=int((err<=10).sum()),over_30=int((err>30).sum()),
                         abs_mm_sum=round(float(err.sum(dtype=np.float64)),2),
                         median_mm=round(float(np.median(err)),3) if len(err) else "NA"))
    return rows


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    ap.add_argument("--sources",type=Path,required=True)
    ap.add_argument("--choices",type=Path,required=True)
    a=ap.parse_args()
    data=Corpus(a)
    import geometry
    from prepare import DATASETS
    choices={r["scene"]:r for r in read(a.choices)}
    results,depth_errors=[],[]
    with ExitStack() as stack:
        archives={}
        for dataset,(name,digest) in DATASETS.items():
            p=a.sources/name
            require(sha(p)==digest,"archive changed: "+dataset)
            archives[dataset]=stack.enter_context(ZipFile(p))
        for key in data.keys:
            if key not in choices:
                require(key in ("hope_000043","hope_000044","hope_000045","ycbv_000052"),"missing choice")
                continue
            reference=choices[key]
            split=reference["split"]
            batch,first=data.inputs(key)
            cap,_=geometry.from_da3(batch,first,key)
            original=vol(cap)
            frozen=choose_view(cap,original)
            require(all(str(v)==reference[k] for k,v in frozen.items()),"changed view rule")
            chosen=frozen["chosen_view0"]
            # Poison all future observations; eligibility must depend only on pose & first three maps.
            mock=SimpleNamespace(per_view=original.per_view[:3]+[np.zeros_like(q) for q in original.per_view[3:]])
            blind=replace(cap,frames=cap.frames[:3]+tuple(replace(f,depth_mm=np.zeros_like(f.depth_mm))
                                                         for f in cap.frames[3:]))
            control=choose_view(blind,mock)
            require(control["chosen_view0"]==chosen and control["potential"]==frozen["potential"],
                    "look-ahead into unused depth")
            drops=veto(cap)
            dataset,ident=key.split("_")
            z=data.z if split=="dev" else archives[dataset]
            folder=("val/" if split=="dev" else "test/")+ident
            ids=range(5) if split=="dev" else data.r.scores[key]["frame_ids"]
            cameras=json.loads(z.read(folder+"/scene_camera.json"))
            depths,calibration=[],[]
            for i in ids:
                c=cameras[str(i)]
                raw=z.read(f"{folder}/depth/{i:06}.png")
                im=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_UNCHANGED)
                h,w=batch["depth"].shape[1:]
                fy,fx=h/im.shape[0],w/im.shape[1]
                k=np.array(c["cam_K"],dtype=float).reshape(3,3)
                calibration.append(np.array([k[0,0]*fx,k[1,1]*fy,(k[0,2]+.5)*fx-.5,(k[1,2]+.5)*fy-.5]))
                depth=cv2.resize(im,(w,h),interpolation=cv2.INTER_NEAREST_EXACT).astype(float)*float(c["depth_scale"])
                depths.append(depth.astype("f4"))
            require(np.allclose(first,depths[0]),"reference mismatch")
            depth_errors.extend(errors(cap,depths,drops,split))
            for use_sensor_k in (False,True):
                sensor=geometry_check(cap,depths,calibration,use_sensor_k)
                results.extend(metrics(sensor,original,chosen,split,"sensor_K" if use_sensor_k else "DA3_K"))
            print(key,chosen,results[-1]["temporal"],results[-1]["chosen"],flush=True)
    write(a.out/"sensor_views.csv",results)
    write(a.out/"sensor_depth.csv",depth_errors)


if __name__=="__main__":
    main()
