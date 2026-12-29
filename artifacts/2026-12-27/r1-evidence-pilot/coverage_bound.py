"""How much real visible area can any downstream track cover after the existing gate?
All labels here are scoring-only, never a segmentation input. No plane is changed.
"""
import argparse
from collections import Counter
from pathlib import Path
import hashlib
from pilot_data import Corpus, arguments, np, read, write, require, sha
from assess_masks import per_stage, evaluate_views
from compare_b import score


def masks(f,cap):
    xyz=f.world
    x,y,z=np.moveaxis(xyz,2,0)
    sx,sy,sz=cap.extent_mm
    xy=f.valid & (x>=0) & (x<sx) & (y>=0) & (y<sy)
    inside=cap.in_region(xyz)
    segment=inside & (z>1.4*cap.noise_mm)
    vertical=np.abs((z-f.cam.eye_mm[2])/np.maximum(1.,f.depth_mm))
    band=np.maximum(1.,cap.noise_mm*np.maximum(.35,vertical))
    return [("invalid",~f.valid),("outside_xy",f.valid&~xy),("below",xy&(z<0)),
            ("ceiling",xy&(z>=sz)),("floor_band",inside&~segment),
            ("fragment_band",segment&(z<=band)),("available",segment&(z>band))]


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    ap.add_argument("--scale",type=Path,required=True)
    ap.add_argument("--s-table",type=Path,required=True)
    a=ap.parse_args()
    data=Corpus(a)
    import geometry
    refs={r["scene"]:r for r in read(a.s_table) if r["variant"]=="S2"}
    scale={r["scene"]:r for r in read(a.scale/"scale_manifest.csv") if r["variant"]=="S2"}
    rows,cases=[],[]
    for key in data.keys:
        split="r1" if key in data.old else "dev"
        batch,first=data.inputs(key)
        try:
            cap,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            require(str(ex)=="no stable reference plane" and int(refs[key]["refused"]),"unexpected refusal")
            continue
        p=a.scale/"S2"/(key+".npz")
        require(sha(p)==scale[key]["pred_sha256"] and
                hashlib.sha256(batch["rgb"].tobytes()).hexdigest()==scale[key]["rgb_sha256"],"scale drift")
        with np.load(p,allow_pickle=False) as f:
            proposal=geometry.predictions({**batch,**{k:f[k] for k in f.files}})
        res,seg=evaluate_views(cap,proposal)
        gates=[masks(f,cap) for f in cap.frames]
        for v,g in enumerate(gates):
            require(np.all(np.sum([m for k,m in g],axis=0)==1),"not exhaustive")
            require(not ((res[0][v]>0)&~g[-1][1]).any(),"track outside bound")
        labels=list(data.annotations(key))
        c,raw,seg_hits,hard,eligible=per_stage(proposal,seg,labels)
        cnt,state=score(res,labels,None)
        associated=state[2]
        for field in ("raw_hit","segment_hit","eligible","matched","heavy","heavy_hit"):
            require(c[field]+cnt[field]==int(refs[key][field]),"score drift")
        counts=Counter()
        for v,j in sorted(eligible):
            gt=labels[v][0][j]
            n=int(gt.sum())
            coverage={k:int((m & gt).sum()) for k,m in gates[v]}
            available=coverage["available"]
            capped=2*available<n
            hard_case=(v,j) in hard
            if capped:
                require((v,j) not in associated,"impossible hit")
            reason=max((k for k in coverage if k!="available"),key=coverage.get) if capped else "none"
            counts.update(eligible=1,heavy=int(hard_case),capped=int(capped),
                          capped_heavy=int(capped and hard_case),raw=int((v,j) in raw),
                          raw_capped=int(capped and (v,j) in raw),
                          raw_capped_heavy=int(capped and hard_case and (v,j) in raw),
                          segment=int((v,j) in seg_hits),associated=int((v,j) in associated))
            if capped:
                counts["largest_"+reason]+=1
                frame=data.r.scores[key]["frame_ids"][v] if key in data.old else v
                cases.append(dict(split=split,scene=key,frame=frame,view0=v,gt0=j,visible=n,
                                  heavy=int(hard_case),raw_hit=int((v,j) in raw),dominant=reason,**coverage))
        fields=("eligible heavy capped capped_heavy raw raw_capped raw_capped_heavy segment associated "
                "largest_invalid largest_outside_xy largest_below largest_ceiling largest_floor_band "
                "largest_fragment_band").split()
        rows.append(dict(split=split,scene=key,**{k:counts[k] for k in fields}))
        print(key,counts["raw"],counts["raw_capped"],counts["capped"],counts["capped_heavy"],flush=True)
    write(a.out/"coverage_bound.csv",rows)
    if cases:
        write(a.out/"coverage_exclusions.csv",cases)


if __name__=="__main__":
    main()
