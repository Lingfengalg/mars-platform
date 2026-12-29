"""Exploratory change: an explicit cannot-link on already separable co-view groups.
Run after scoring S0/S2/T3. Not an independent selection experiment. No external scenes.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
from pathlib import Path
from unittest.mock import patch
from pilot_data import Corpus, arguments, np, read, write, require, sha
from compare_b import predict, score, FIELDS
from assess_prompt import treatments


def cannot_link(a,b,parts):
    # At 80 annotated pixels and IoU >= .5 each valid match must itself
    # cover >=40 pixels. Guard *all* such co-existing fragments, not only
    # annotated ones. Re-evaluate after every union, including transitive ones.
    def extent(group):
        sizes=Counter()
        for idx in group:
            sizes[parts[idx].frame]+=parts[idx].pixels
        return {v for v,n in sizes.items() if n>=40}
    return bool(extent(a) & extent(b))


def guarded_predict(seg):
    import guarded
    original=guarded.compatible
    def protected(a,b,parts,connected,links):
        return not cannot_link(a,b,parts) and original(a,b,parts,connected,links)
    with patch.object(guarded,"compatible",protected):
        return predict(seg,"B2")


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    for name in ("scale","prompt","s-table","t-table"):
        ap.add_argument("--"+name,type=Path,required=True)
    a=ap.parse_args()
    data=Corpus(a)
    import geometry
    from mars_vision.phone_geometry import segment
    scale={r["scene"]:r for r in read(a.scale/"scale_manifest.csv") if r["variant"]=="S2"}
    prompt={r["scene"]:r for r in read(a.prompt/"prompt_manifest.csv")}
    refs={(r["scene"],r["variant"]):r for path in [a.s_table,a.t_table]
          for r in read(path) if r["scene"]!="ALL"}
    totals=defaultdict(Counter)
    rows=[]
    for key in data.keys:
        batch,first=data.inputs(key)
        split="r1" if key in data.old else "dev"
        try:
            cap,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            if str(ex)!="no stable reference plane":
                raise
            cap=None
        dest=a.scale/"S2"/(key+".npz")
        require(sha(dest)==scale[key]["pred_sha256"] and
                hashlib.sha256(batch["rgb"].tobytes()).hexdigest()==scale[key]["rgb_sha256"],"scale changed")
        with np.load(dest,allow_pickle=False) as f:
            s2=geometry.predictions({**batch,**{k:f[k] for k in f.files}})
        t=treatments(batch,a.prompt/(key+".npz"),prompt[key])
        variants={}
        for mode,views in (("frozen",t["frozen"]),("S2",s2),("T3",t["T3"])):
            seg=segment(cap,views)[0] if cap is not None else None
            variants[mode]=predict(seg,"B0"),guarded_predict(seg)
        labels=list(data.annotations(key))
        directions=data.directions(key)
        for mode,(base,modified) in variants.items():
            c0,state=score(base,labels,directions)
            for col in ("matched","heavy_hit","visible","predicted","edge_hit","possible_stacks","blocked"):
                require(c0[col]==int(refs[key,mode][col]),"control mismatch "+key+"/"+mode+"/"+col)
            c,new=score(modified,labels,directions,state)
            require(c["merge_flags"]==0,"co-visible anchor failed")
            require(c["blocked"]==c0["blocked"] and c["refused"]==c0["refused"],"guard drift")
            for v,frame in enumerate(new[0]):
                for old_id in state[1][v]:
                    # B3 can unite B0 components but must never drop or split an existing track.
                    now=np.unique(frame[state[0][v]==old_id])
                    require(len(now)==1 and now[0]!=0,"original track split or vanished")
            totals[split,mode].update(c)
            rows.append(dict(split=split,scene=key,detector=mode,**{k:c[k] for k in FIELDS}))
        print(key,[r["matched"] for r in rows[-3:]],flush=True)
    for (split,mode),counts in totals.items():
        rows.append(dict(split=split,scene="ALL",detector=mode,**{k:counts[k] for k in FIELDS}))
        print(split,mode,[counts[k] for k in ("matched","heavy_hit","visible","gained","lost","merge_flags",
                                              "edge_hit","predicted","possible_stacks")],flush=True)
    write(a.out/"anchor_results.csv",rows)


if __name__=="__main__":
    main()
