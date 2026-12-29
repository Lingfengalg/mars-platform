"""R1-B: compare immutable same-level, unconditional and guarded association."""
import argparse
from collections import Counter
from pilot_data import Corpus, arguments, np, require, write

MODES=("B0","B1","B2")
FIELDS=("eligible matched heavy heavy_hit visible gained lost heavy_gained heavy_lost "
        "merge_flags refused blocked tracks mixed possible_stacks ycb_matched reidentified "
        "predicted labelled edge_hit unmapped back_missing edge_gained edge_lost").split()


def predict(cap,mode):
    from guarded import associate
    from mars_vision.volume import volume, CLEAR
    from mars_vision.occlusion import occlusions, possible_stacks
    if cap is None:
        return [], [], Counter(refused=1)
    group=associate(cap,mode)
    grid=volume(cap,group)
    if grid.blocked:
        require(not np.any(grid.cells==CLEAR),"exposed free voxel with conflict")
    mix=sum(len({n.level for n in t.nodes})>1 for t in group.tracks)
    if mode=="B2":
        require(mix==sum("mixed_level_unverified" in t.flags for t in group.tracks),"unsafe proposal")
    edges=[[(e["front"],e["back"]) for e in record.edges if e["support_px"]>=40]
           for record in occlusions(cap,group)] if cap.capture_id.startswith("ycbv_") else []
    return group.maps,edges,Counter(tracks=len(group.tracks),blocked=int(grid.blocked),mixed=mix,
                                    possible_stacks=len(possible_stacks(cap,group)))


def score(result,labels,directions,base=None):
    from evaluate import match
    from task import mapping
    maps,edges,c=result
    hits=[]
    objects,hard,correct=set(),set(),set()
    for v,(seen,full) in enumerate(labels):
        area=seen.sum(axis=(1,2))
        eligible=area>=80
        heavy=eligible & (2*area<full)
        found=match(maps[v],seen) if maps else {}
        hits.append(found)
        objects.update((v,j) for j in found.values())
        hard.update((v,j) for j in found.values() if heavy[j])
        c.update(eligible=int(eligible.sum()),heavy=int(heavy.sum()),
                 visible=int(np.count_nonzero(np.unique(maps[v]))) if maps else 0)
        if base is not None and maps and len(base[0]):
            base_maps,base_hits=base[:2]
            # Match the PR #15 definition: did two originally correct distinct
            # instance labels contribute pixels to the same new track?
            labels_met=Counter()
            for old_id in base_hits[v]:
                for t in np.unique(maps[v][base_maps[v]==old_id]):
                    if t:
                        labels_met[int(t)]+=1
            c["merge_flags"]+=sum(n>=2 for n in labels_met.values())
    c.update(matched=len(objects),heavy_hit=len(hard))
    if directions is not None:
        for v,truth in enumerate(directions):
            mp=mapping(hits,v)
            c.update(reidentified=sum(mp.get(t)==g for t,g in hits[v].items()),ycb_matched=len(hits[v]),
                     labelled=len(truth))
            for front,back in (edges[v] if edges else []):
                x,y=mp.get(front),mp.get(back)
                c["predicted"]+=1
                if None in (x,y):
                    c.update(unmapped=1,back_missing=int(y is None))
                elif (x,y) in truth:
                    correct.add((v,x,y))
        c["edge_hit"]=len(correct)
    if base is not None:
        _,_,old,h,e=base
        c.update(gained=len(objects-old),lost=len(old-objects),
                 heavy_gained=len(hard-h),heavy_lost=len(h-hard),
                 edge_gained=len(correct-e),edge_lost=len(e-correct))
    return c,(maps,hits,objects,hard,correct)


def main():
    a=arguments(argparse.ArgumentParser(description=__doc__)).parse_args()
    data=Corpus(a)
    import geometry
    from mars_vision.phone_geometry import segment
    rows=[]
    totals={(s,m):Counter() for s in ("r1","dev") for m in MODES}
    for key in data.keys:
        split="r1" if key in data.old else "dev"
        batch,first=data.inputs(key)
        try:
            cap,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            if str(ex) not in ("no stable reference plane","invalid support orientation"):
                raise
            cap=None
        if cap is not None:
            cap,_=segment(cap,geometry.predictions(batch))
        variants=[predict(cap,mode) for mode in MODES]
        if split=="r1" and cap is not None:
            require(np.array_equal(variants[0][0], data.r.npz("stages",key)["associate"]),key+" frozen IDs")
        # No annotations are consulted in forming candidates.
        labels=list(data.annotations(key))
        directions=data.directions(key)
        base=None
        for mode,res in zip(MODES,variants):
            counts,state=score(res,labels,directions,base)
            if mode=="B0":
                base=state
                if split=="r1":
                    ref=data.r.scores[key]
                    for field,original in (("eligible","eligible"),("matched","matched"),("heavy","heavy"),
                                           ("heavy_hit","heavy_hit"),("edge_hit","edge_hit"),
                                           ("predicted","edge_pred"),("visible","pred_visible")):
                        require(counts[field]==ref.get(original,0),key+" "+field)
            totals[split,mode].update(counts)
            rows.append(dict(split=split,scene=key,mode=mode,**{k:counts[k] for k in FIELDS}))
        print(key,*[tuple(row[k] for k in ("matched","heavy_hit","edge_hit")) for row in rows[-3:]],flush=True)
    for (split,mode),counts in totals.items():
        if not counts:
            continue
        if (split,mode)==("r1","B1"):
            require([counts[k] for k in ("matched","heavy_hit","predicted","edge_hit","lost","merge_flags")]
                    ==[521,10,616,63,2,1],"B1 PR/independent mismatch")
        rows.append(dict(split=split,scene="ALL",mode=mode,**{k:counts[k] for k in FIELDS}))
        print(split,mode,dict(counts),flush=True)
    write(a.out/"b_results.csv",rows)


if __name__=="__main__":
    main()
