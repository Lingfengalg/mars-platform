"""Frozen geometry; evaluate detector changes without any training on either batch."""
import argparse
import hashlib
from collections import Counter, defaultdict
from pathlib import Path
from pilot_data import Corpus, arguments, np, write, read, require, sha
from compare_b import predict, score, FIELDS
from contact import SKIP

EXTRA = ("raw_count","raw_hit","raw_heavy","segment_count","segment_hit","segment_heavy",
         "raw_to_segment_loss","raw_to_segment_gain","segment_to_assoc_loss","segment_to_assoc_gain",
         "seg_heavy_lost","seg_heavy_gained","heavy_miss_all","heavy_refused","raw_denominator")
VARIANTS = ("frozen","S0","S1","S2","S3","S4")


def union(low,high):
    """Append only underrepresented S1 masks, no painting over baseline detections."""
    new = []
    for a,b in zip(low,high,strict=True):
        used = None
        take = list(a)
        for label,_,mask in a:
            if label not in SKIP:
                used = mask.copy() if used is None else (mask|used)
        for item in b:
            label,_,mask = item
            if label in SKIP or not mask.any():
                continue
            if used is None or 2*np.count_nonzero(mask & used)<=np.count_nonzero(mask):
                take.append(item)
                used = mask.copy() if used is None else (mask|used)
        new.append(take)
    return new


def per_stage(proposals,seg,labels):
    """Overlapping detector output must not be scored as a winner-takes-all map."""
    from evaluate import match
    raws, segments, hard, eligible = set(),set(),set(),set()
    counts = Counter()
    for v,(seen,full) in enumerate(labels):
        sizes = seen.sum(axis=(1,2))
        valid = np.flatnonzero(sizes>=80)
        eligible.update((v,j) for j in valid)
        hard.update((v,j) for j in valid if 2*sizes[j]<full[j])
        if seg is None:
            continue
        counts.update(raw_count=len(proposals[v]),raw_denominator=len(valid),
                      segment_count=np.count_nonzero(np.unique(seg[v])))
        segments.update((v,j) for j in match(seg[v],seen).values())
        candidates=[]
        for ident,(_,_,m) in enumerate(proposals[v],1):
            area=int(m.sum())
            if area<40:
                continue
            for j in valid:
                n=int(sizes[j])
                if n>2*area or area>2*n:
                    continue
                shared=int(np.count_nonzero(seen[j]&m))
                iou=shared/(n+area-shared)
                if iou>=.50:
                    candidates.append((iou,ident,j))
        assigned=set()
        for _,ident,j in sorted(candidates,reverse=True):
            if ident not in assigned and (v,j) not in raws:
                assigned.add(ident)
                raws.add((v,j))
    counts.update(raw_hit=len(raws),raw_heavy=len(raws&hard),segment_hit=len(segments),
                  segment_heavy=len(segments&hard),raw_to_segment_loss=len(raws-segments),
                  raw_to_segment_gain=len(segments-raws))
    return counts,raws,segments,hard,eligible


def evaluate_views(cap,detections):
    if cap is None:
        return predict(None,"B0"),None
    from mars_vision.phone_geometry import segment
    new,_=segment(cap,detections)
    return predict(new,"B0"),[f.labels for f in new.frames]


def run_variants(data,key,cap,all_views,split,check=None):
    # Freeze every output for this scene before reading its evaluation labels.
    variants={}
    for name,det in all_views.items():
        reason="plane" if cap is None else ""
        try:
            variants[name]=evaluate_views(cap,det)
        except ValueError as ex:
            if not hasattr(data,"failures") or str(ex)!="碎片过多，请缩小当前分析范围或补充分件掩码":
                raise
            # Never increase the fragment limit or suppress a missing output.
            # A completed segment stage is still reportable; association is refused.
            from mars_vision.phone_geometry import segment
            segmented,_=segment(cap,det)
            variants[name]=(predict(None,"B0"),[f.labels for f in segmented.frames])
            reason="fragment_limit_480"
        if hasattr(data,"failures"):
            data.failures.append(dict(scene=key,variant=name,refusal=reason or "none"))
    if split=="r1" and cap is not None:
        ref=data.r.npz("stages",key)
        require(np.array_equal(variants["frozen"][0][0],ref["associate"]),"associate drift")
        require(np.array_equal(variants["frozen"][1],ref["segment"]),"segment drift")
    labels=list(data.annotations(key))
    directions=data.directions(key)
    rows,errors=[],[]
    base=None
    for name,(res,seg) in variants.items():
        c,state=score(res,labels,directions,base)
        if name=="frozen":
            base=state
        if name=="S0" and check["same_binary"] and cap is not None:
            require(np.array_equal(state[0],base[0]),"S0 track drift")
        _,_,objects,hard_hit,_=state
        cnt,raw,segments,hard,eligible=per_stage(all_views[name],seg,labels)
        require(len(hard)==c["heavy"] and len(eligible)==c["eligible"],"denominator mismatch")
        c.update(cnt)
        c.update(segment_to_assoc_loss=len(segments-objects),segment_to_assoc_gain=len(objects-segments),
                 seg_heavy_lost=len((segments-objects)&hard),seg_heavy_gained=len(hard_hit-segments),
                 heavy_miss_all=len(hard-raw-segments-objects) if not c["refused"] else 0,
                 heavy_refused=len(hard) if c["refused"] else 0)
        rows.append(dict(split=split,scene=key,variant=name,**{k:c[k] for k in tuple(FIELDS)+EXTRA}))
        for v,j in sorted(hard):
            frame=data.r.scores[key]["frame_ids"][v] if split=="r1" else (v if split=="dev" else data.frames[key][v])
            errors.append(dict(split=split,scene=key,variant=name,view0=v,frame=frame,gt0=j,
                               refused=int(c["refused"]),raw=int((v,j) in raw) if cap else "NA",
                               segment=int((v,j) in segments) if cap else "NA",
                               associate=int((v,j) in objects),baseline=int((v,j) in base[2])))
    return rows,errors


def save(out,prefix,rows,errors):
    totals=defaultdict(Counter)
    for row in rows:
        totals[(row["split"],row["variant"])].update({k:int(row[k]) for k in tuple(FIELDS)+EXTRA})
    for (split,name),c in totals.items():
        rows.append(dict(split=split,scene="ALL",variant=name,**dict(c)))
        print(split,name,"raw/seg/assoc",c["raw_hit"],c["segment_hit"],c["matched"],
              "heavy",c["raw_heavy"],c["segment_heavy"],c["heavy_hit"],"den",c["visible"],
              "edges",c["edge_hit"],c["predicted"],flush=True)
    write(out/(prefix+"_results.csv"),rows)
    write(out/(prefix+"_heavy.csv"),errors)


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    ap.add_argument("--scale",type=Path,required=True)
    a=ap.parse_args()
    data=Corpus(a)
    import geometry
    rows,checks,errors=[],[],[]
    manifest=read(a.scale/"scale_manifest.csv")
    index={(r["scene"],r["variant"]):r for r in manifest}
    require(len(index)==len(manifest)==116,"not 29x4")
    for key in data.keys:
        split="r1" if key in data.old else "dev"
        batch,first=data.inputs(key)
        try:
            cap,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            if str(ex) not in ("no stable reference plane","invalid support orientation"):
                raise
            cap=None
        all_views={"frozen":geometry.predictions(batch)}
        for name in VARIANTS[1:-1]:
            ref=index[key,name]
            p=a.scale/name/(key+".npz")
            require(ref["pred_sha256"]==sha(p) and
                    ref["rgb_sha256"]==hashlib.sha256(batch["rgb"].tobytes()).hexdigest(),"mismatched file")
            with np.load(p,allow_pickle=False) as f:
                update={k:f[k] for k in f.files}
            require(set(update)=={"names","scores","masks","views"} and
                    len(update["names"])==int(ref["masks"]),"invalid predictions")
            all_views[name]=geometry.predictions({**batch,**update})
            if name=="S0":
                same=all(np.array_equal(update[k],batch[k]) for k in ("names","views","masks"))
                check=dict(split=split,scene=key,same_binary=int(same),
                           same_scores=int(np.array_equal(batch["scores"],update["scores"])),
                           n_frozen=len(batch["names"]),n_control=len(update["names"]))
                checks.append(check)
        all_views["S4"]=union(all_views["frozen"],all_views["S1"])
        rec,err=run_variants(data,key,cap,all_views,split,check)
        rows.extend(rec)
        errors.extend(err)
        print(key,"control",check["same_binary"],[r["matched"] for r in rec],flush=True)
    save(a.out,"scale",rows,errors)
    write(a.out/"scale_control.csv",checks)


if __name__=="__main__":
    main()
