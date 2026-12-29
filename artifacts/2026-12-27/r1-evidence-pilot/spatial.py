"""Separate exploratory work-plane and XY tests. Never export a free cell or change a reference."""
import argparse
from dataclasses import replace
from pathlib import Path
import sys
import hashlib
from unittest.mock import patch
from pilot_data import Corpus, arguments, np, read, write, require, sha
from contact import SKIP, capture, observed_objects
from visibility import vol
from assess_masks import evaluate_views
from compare_b import score, predict, FIELDS
from coverage_bound import masks


def xy_only(cap,views):
    sx,sy,sz=cap.extent_mm
    centers=[]
    for f,props in zip(cap.frames,views,strict=True):
        inside=np.zeros_like(f.valid)
        for name,_,mask in props:
            if name not in SKIP:
                inside |= mask
        xyz=f.world
        valid=inside & f.valid & (xyz[...,2]>14) & (xyz[...,2]<sz)
        if valid.sum()>=35:
            centers.append(np.percentile(xyz[valid,:2],[5,95],axis=0).mean(0))
    if len(centers)<2:
        return cap,[0,0]
    shifts=np.rint((np.median(centers,axis=0)-np.array([sx/2,sy/2]))/cap.cell_mm).astype(int)
    delta=np.array([shifts[0],shifts[1],0])*cap.cell_mm
    frames=tuple(replace(f,cam=replace(f.cam,eye_mm=f.cam.eye_mm-delta)) for f in cap.frames)
    return replace(cap,frames=frames).validate(),shifts.tolist()


def supported_plane(dg,batch,first,key):
    import geometry
    eyes,axes,full,accepted=capture(batch,first,key)
    require(accepted,"do not revisit base rejection")
    objs=observed_objects(batch,first,eyes,axes,full)
    pts,n,off,legal,candidates,_,_=dg.baseline(full,eyes,axes)
    best=[(s,i) for s,i,_,_ in candidates if s>=660]
    require(len(pts)==12000 and len(best)>0,"unexpected D gate")
    ids=np.array([i for _,i in best])
    hit=np.zeros((len(best),len(eyes)),np.int32)
    for view,obj in objs:
        idx=np.rint(np.linspace(0,len(obj)-1,min(128,len(obj)))).astype(int)
        heights=obj[idx]@n[ids].T-off[ids]
        lo,hi=np.percentile(heights,[5,95],axis=0)
        hit[:,view]+=((np.abs(lo)<=30) & (hi>=30))
    counts=(hit>0).sum(1)
    votes=hit.sum(1)
    win=max(range(len(best)),key=lambda i:(counts[i],votes[i],best[i][0]))
    index=best[win][1]
    details=dict(plane_changed=int(win!=0),passing=len(best),score0=round(best[0][0],2),
                 score1=round(best[win][0],2),views0=counts[0],views1=counts[win],
                 near0=votes[0],near1=votes[win])
    if win==0:
        # Avoid numerical changes in a tie; keep the original function.
        return geometry.from_da3(batch,first,key)[0],details
    def fit(eyes2,axes2,points2):
        require(np.array_equal(full,points2) and np.array_equal(eyes,eyes2) and
                np.array_equal(axes,axes2),"mismatched camera basis")
        normal,level=n[index],off[index]
        for _ in range(2):
            support=pts[np.abs(pts@normal-level)<10]
            center=support.mean(0)
            new=np.linalg.svd(support-center,full_matrices=False)[2][-1]
            normal=new if new@normal>0 else -new
            level=normal@center
        if (eyes@normal-level).min()<30:
            raise ValueError("invalid support orientation")
        return normal,level,round(len(support)/len(pts),4)
    with patch.object(geometry,"table",fit):
        try:
            test,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            if str(ex)!="invalid support orientation":
                raise
            test=None
    return test,details


def retention(cap,new,shift):
    from mars_vision.volume import SURFACE
    def cloud(c,dx,dy):
        z,y,x=np.where(vol(c).cells==SURFACE)
        return set(zip(z,y+dy,x+dx,strict=True))
    old=cloud(cap,0,0)
    after=cloud(new,*shift)
    return len(old),len(after),len(old&after)


def evaluate(cap,detectors):
    if cap is None:
        return predict(None,"B0"),"plane",[]
    try:
        res,_=evaluate_views(cap,detectors)
    except ValueError as ex:
        if str(ex)!="碎片过多，请缩小当前分析范围或补充分件掩码":
            raise
        return predict(None,"B0"),"fragment_limit_480",[]
    return res,"none",[masks(f,cap)[-1][1] for f in cap.frames]


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    for name in ("scale","s-table","pr14"):
        ap.add_argument("--"+name,type=Path,required=True)
    a=ap.parse_args()
    data=Corpus(a)
    import geometry
    require(sha(a.pr14/"diagnose_candidates.py")==
            "8a8fc0c6165d05fb5356086a8c0bacc8fa266bca2e1586f8a7260746d52ac647","PR14 changed")
    sys.path.insert(0,str(a.pr14.resolve()))
    import diagnose_candidates as dg
    refs={r["scene"]:r for r in read(a.s_table) if r["variant"]=="S2"}
    scale={r["scene"]:r for r in read(a.scale/"scale_manifest.csv") if r["variant"]=="S2"}
    rows,details=[],[]
    for key in data.keys:
        split="r1" if key in data.old else "dev"
        batch,first=data.inputs(key)
        p=a.scale/"S2"/(key+".npz")
        require(sha(p)==scale[key]["pred_sha256"] and
                hashlib.sha256(batch["rgb"].tobytes()).hexdigest()==scale[key]["rgb_sha256"],"changed S2")
        with np.load(p,allow_pickle=False) as z:
            det=geometry.predictions({**batch,**{k:z[k] for k in z.files}})
        try:
            cap,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            require(str(ex)=="no stable reference plane" and int(refs[key]["refused"]),"new error")
            cap=None
        xy=plane=None
        if cap is not None:
            xy,delta=xy_only(cap,geometry.predictions(batch))
            plane,meta=supported_plane(dg,batch,first,key)
            before,after,kept=retention(cap,xy,delta)
            details.append(dict(split=split,scene=key,dx_mm=delta[0]*16,dy_mm=delta[1]*16,
                                old_surface=before,new_surface=after,retained_world=kept,**meta))
        candidates={k:evaluate(c,det) for k,c in (("S2",cap),("XY",xy),("D1",plane))}
        labels=list(data.annotations(key))
        truth=data.directions(key)
        baseline=None
        for name,(result,reason,bounds) in candidates.items():
            c,state=score(result,labels,truth,baseline)
            if name=="S2":
                baseline=state
                for field in ("eligible","matched","visible","heavy_hit","blocked","refused","edge_hit"):
                    require(c[field]==int(refs[key][field]),"S2 changed")
            capped=hard=0
            for zone,(seen,full) in zip(bounds,labels):
                areas=seen.sum((1,2))
                impossible=(areas>=80) & (2*(seen & zone).sum((1,2))<areas)
                capped+=int(impossible.sum())
                hard+=int((impossible&(2*areas<full)).sum())
            rows.append(dict(split=split,scene=key,mode=name,reason=reason,
                             unavailable=capped if bounds else "NA",unavailable_heavy=hard if bounds else "NA",
                             placement_allowed="no",**{k:c[k] for k in FIELDS}))
        print(key,[(r["matched"],r["heavy_hit"],r["unavailable"]) for r in rows[-3:]],flush=True)
    write(a.out/"spatial.csv",rows)
    write(a.out/"spatial_diagnostics.csv",details)


if __name__=="__main__":
    main()
