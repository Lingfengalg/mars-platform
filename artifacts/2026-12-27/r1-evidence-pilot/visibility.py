"""Visibility veto on measurements plus a retrospective view-choice diagnostic.
A sensor-common mask is applied AFTER choosing deletions. Does not grant permission to place.
"""
import argparse
from dataclasses import replace
from types import SimpleNamespace
import statistics
from pathlib import Path
from pilot_data import Corpus, arguments, np, cv2, read, write, require


def veto(cap):
    """An occluded (behind-surface) sample is not evidence of a mistake."""
    kernel=np.ones((3,3),np.uint8)
    floors=[cv2.erode(np.where(f.valid,f.depth_mm,0).astype("f4"),kernel,
                      borderType=cv2.BORDER_CONSTANT,borderValue=0) for f in cap.frames]
    drops=[]
    noise=cap.noise_mm
    for i,f in enumerate(cap.frames):
        mask=cap.in_region(f.world) & f.valid
        points=f.world[mask]
        opposed=np.zeros(len(points),np.int16)
        supported=np.zeros(len(points),bool)
        for j,g in enumerate(cap.frames):
            if i==j or not len(points):
                continue
            h,w=g.depth_mm.shape
            u,v,z=g.cam.project(points)
            ix=np.flatnonzero((z>0)&(u>=0)&(u<=w-1)&(v>=0)&(v<=h-1))
            x=np.rint(u[ix]).astype(int)
            y=np.rint(v[ix]).astype(int)
            supported[ix] |= g.valid[y,x] & (np.abs(g.depth_mm[y,x]-z[ix])<=noise)
            opposed[ix] += floors[j][y,x]>z[ix]+3*noise
        drop=np.zeros_like(mask)
        drop[mask]=(opposed>=2) & ~supported
        drops.append(drop)
    return drops


def masked(cap,masks):
    return replace(cap,frames=tuple(replace(f,depth_mm=np.where(m,f.depth_mm,0).astype("f4"))
                                    for m,f in zip(masks,cap.frames,strict=True))).validate()


def vol(cap):
    from mars_vision.volume import volume
    stub=SimpleNamespace(maps=[np.zeros_like(f.depth_mm,dtype=np.int16) for f in cap.frames],tracks=[])
    return volume(cap,stub)


def compare(base,drops,split,group,base_vol):
    from mars_vision.volume import SURFACE, CONFLICT, CLEAR
    other=masked(base,[f.valid & ~d for f,d in zip(base.frames,drops,strict=True)])
    test=vol(other)
    old,new=base_vol.cells,test.cells
    s0,c0,s1,c1=map(int,((old==SURFACE).sum(),(old==CONFLICT).sum(),
                         (new==SURFACE).sum(),(new==CONFLICT).sum()))
    r0=c0/(s0+c0)
    r1=c1/(s1+c1)
    retained=int(((old==SURFACE)&(new==SURFACE)).sum())
    delta=1-r1/r0 if r0 else None
    pixels=sum(int(f.valid.sum()) for f in base.frames)
    dropped=pixels-sum(int(f.valid.sum()) for f in other.frames)
    # Evaluation-only ceiling: deleting a measurement is never affirmative
    # evidence of empty space. The original veto survives any filter.
    retained_clear=(old==CLEAR) & (new==CLEAR)
    if base_vol.blocked or test.blocked:
        retained_clear[:]=False
    added=int((retained_clear & (old!=CLEAR)).sum())
    require(added==0 and (not base_vol.blocked or not retained_clear.any()),"veto violation")
    return dict(split=split,scene=base.capture_id,group=group,pixels=pixels,dropped=dropped,
                surface0=s0,conflict0=c0,surface1=s1,conflict1=c1,rate0=r0,rate1=r1,
                reduction=delta if delta is not None else "NA",count_ratio=s1/s0,
                retained_original=retained,original_fraction=retained/s0,
                joint_target=int(delta is not None and delta>=.20 and retained/s0>=.95),
                blocked0=int(base_vol.blocked),blocked1=int(test.blocked),
                new_clear_voxels=int(((new==CLEAR)&(old!=CLEAR)).sum()),
                guarded_new_clear=added,guarded_clear=int(retained_clear.sum()),
                guarded_blocked=int(base_vol.blocked or test.blocked),placement_allowed="no")


def choose_view(cap,volume):
    """Offline simulation: score only camera pose and early observations, not later depths.
    All-view geometry is a dependency; this is NOT prospective active perception.
    """
    from mars_vision.volume import SURFACE, SHADOW, SINGLE
    def projection(points, camera):
        # The normal association helper samples depth validity: unsuitable for
        # prospective view selection. Here use only intrinsics and rigid pose.
        u, v, z = camera.project(points)
        ok = np.flatnonzero((z>0) & (u>=0) & (v>=0) & (u<=w-1) & (v<=h-1))
        return ok, np.rint(u[ok]).astype(int), np.rint(v[ok]).astype(int), z[ok]
    states=np.asarray(volume.per_view)
    current=states[:3]
    front=(current==SURFACE).any(0)
    target=(current==SHADOW).any(0) & ~front & ~(current==SINGLE).any(0)
    def xyz(mask):
        flat=np.flatnonzero(mask)
        return (np.array(np.unravel_index(flat,cap.shape[::-1])).T[:,::-1]+.5)*cap.cell_mm
    seen,behind=xyz(front),xyz(target)
    predictions=[]
    for j in range(3,len(cap.frames)):
        f=cap.frames[j]
        h,w=cap.frames[0].depth_mm.shape
        zbuffer=np.full((h,w),np.inf,dtype="f4")
        _,x,y,z=projection(seen,f.cam)
        np.minimum.at(zbuffer,(y,x),z)
        typical=np.median(z) if len(z) else 1.
        radius=int(np.clip(np.ceil(f.cam.intrinsics[0]*cap.cell_mm/(2*max(1.,typical))),1,32))
        close=cv2.erode(zbuffer,np.ones((2*radius+1,2*radius+1),np.uint8))
        _,x,y,z=projection(behind,f.cam)
        predictions.append(int((z<=close[y,x]+cap.noise_mm).sum()))
    selected=int(np.argmax(predictions))+3
    # Access later frame states only after the choice.
    actual=[int(((states[v]==SURFACE)&target).sum()) for v in range(3,len(states))]
    return dict(scene=cap.capture_id,views=len(states),target_voxels=int(target.sum()),
                temporal_next_view0=3,chosen_view0=selected,potential=max(predictions),
                temporal_hits=actual[0],chosen_hits=actual[selected-3],
                mean_all_candidates=round(float(np.mean(actual)),3),oracle_hits=max(actual),
                delta=actual[selected-3]-actual[0],free_space_ground_truth="NA")


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    ap.add_argument("--a-package",type=Path,required=True)
    a=ap.parse_args()
    data=Corpus(a)
    import geometry
    control={r["scene"]:r for r in read(a.a_package/"baseline/pose_depth.csv") if r["condition"]=="A0"}
    rows,view_rows,skips=[],[],[]
    for key in data.keys:
        batch,first=data.inputs(key)
        split="r1" if key in data.old else "dev"
        try:
            cap,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            if str(ex) not in ("no stable reference plane","invalid support orientation"):
                raise
            skips.append(dict(split=split,scene=key,reason=str(ex)))
            continue
        require(cap.noise_mm==10 and cap.cell_mm==16,"not R1")
        removed=veto(cap)
        baseline=vol(cap)
        result=compare(cap,removed,split,"raw",baseline)
        if key in data.old:
            ref=data.r.scores[key]["cells"]
            require((result["surface0"],result["conflict0"])==(ref[1],ref[5]),key+" raw table")
        rows.append(result)
        view_rows.append(dict(split=split,**choose_view(cap,baseline)))
        if key in control:
            with np.load(a.a_package/"sensor_only"/(key+".npz"),allow_pickle=False) as ann:
                require(list(ann["frame_ids"])==data.r.scores[key]["frame_ids"],"sensor order")
                valid=np.isfinite(ann["depth_mm"]) & (ann["depth_mm"]>0)
            common=masked(cap,[f.valid & m for f,m in zip(cap.frames,valid,strict=True)])
            r=compare(common,removed,split,"common_A0",vol(common))
            ref=control[key]
            require((r["pixels"],r["surface0"],r["conflict0"]) ==
                    tuple(int(ref[c]) for c in ["valid_px","surface","conflict"]),key+" A0 denominator")
            rows.append(r)
        print(key,result["reduction"],result["original_fraction"],flush=True)
    write(a.out/"a_visibility.csv",rows)
    write(a.out/"p_view_choice.csv",view_rows)
    if skips:
        write(a.out/"refused.csv",skips)
    for split in ("r1","dev"):
        for group in ("raw","common_A0"):
            sample=[r for r in rows if r["split"]==split and r["group"]==group]
            if not sample:
                continue
            print(split,group,len(sample),sum(r["joint_target"] for r in sample),
                  statistics.median([r["reduction"] for r in sample if r["reduction"]!="NA"]),
                  statistics.median(r["original_fraction"] for r in sample),flush=True)


if __name__=="__main__":
    main()
