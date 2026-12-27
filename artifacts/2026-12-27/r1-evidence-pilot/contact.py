"""Does a high-scoring plane also have nearby non-furniture observations?
Not a test of load capacity, not independent plane truth. Does not re-rank or accept.
"""
import argparse
import sys
from collections import Counter
from pathlib import Path
from pilot_data import Corpus, arguments, np, write, read, require, sha

SKIP = {"person", "dining table", "chair", "couch", "bed", "N/A"}


def capture(batch,first,key):
    import geometry
    orig = geometry.table
    observed = []
    def tap(eyes, axes, points):
        observed.append((eyes,axes,points))
        return orig(eyes,axes,points)
    geometry.table = tap
    accepted = True
    try:
        geometry.from_da3(batch,first,key)
    except ValueError as ex:
        if str(ex) not in ("no stable reference plane","invalid support orientation"):
            raise
        accepted = False
    finally:
        geometry.table = orig
    require(len(observed)==1,"missing table inputs")
    return (*observed[0], accepted)


def observed_objects(batch, first, eyes, axes, full):
    import geometry
    raw = batch["depth"]
    conf = batch["conf"].astype(float)
    ok = (raw>0) & np.isfinite(raw) & (conf>0) & np.isfinite(conf)
    ref = ok[0] & (first>0)
    scale = float(np.median(first[ref]/raw[0,ref]))
    v,u = np.indices(raw.shape[1:])
    controls, objects = [], []
    for i,detections in enumerate(geometry.predictions(batch)):
        k = batch["K"][i]
        cam = geometry.Camera(eyes[i],axes[i],np.array([k[0,0],k[1,1],k[0,2],k[1,2]]))
        xyz = eyes[i]+cam.rays(u,v)*np.where(ok[i],raw[i]*scale,0)[...,None]
        low,high = np.percentile(conf[i][ok[i]],[12,90])
        wt = np.where(ok[i],np.clip(.45+.55*(conf[i]-low)/max(high-low,1e-7),0,1),0)
        controls.append(xyz[wt>=.45][::13])
        for name,score,mask in detections:
            if name in SKIP:
                continue
            pts = xyz[mask & (wt>=.45)]
            if len(pts)>=35:
                objects.append((i,pts))
    require(np.allclose(np.vstack(controls),full,rtol=0,atol=1e-6),"unaligned geometry")
    return objects


def contact(objects,normal,offset):
    counts = Counter()
    views = set()
    for i,p in objects:
        bottom,top = np.percentile(p@normal-offset,[5,95])
        if bottom < -30:
            counts["below"] += 1
        elif bottom > 30:
            counts["above"] += 1
        elif top >= 30:
            counts["near"] += 1
            views.add(i)
        else:
            counts["thin"] += 1
    require(sum(counts.values())==len(objects),"missing observations")
    return dict(views_near=len(views),near=counts["near"],above=counts["above"],
                below=counts["below"],thin=counts["thin"])


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    ap.add_argument("--pr14",type=Path,required=True)
    a=ap.parse_args()
    d=Corpus(a)
    require(sha(a.pr14/"diagnose_candidates.py")==
            "8a8fc0c6165d05fb5356086a8c0bacc8fa266bca2e1586f8a7260746d52ac647","PR 14 script changed")
    sys.path.insert(0,str(a.pr14.resolve()))
    import diagnose_candidates as dg
    refs={r["scene"]:r for r in read(a.pr14/"candidate_diagnostics.csv")}
    rows=[]
    for key in d.keys:
        batch,first=d.inputs(key)
        eyes,axes,full,accepted=capture(batch,first,key)
        objs=observed_objects(batch,first,eyes,axes,full)
        pts,*base=dg.baseline(full,eyes,axes)
        local=dg.local_proposals(pts,eyes,axes)
        require(len(pts)==12000,key+" not comparable to 660")
        for method,(normals,offsets,legal,scores,_,_) in (("baseline",base),("local",local)):
            require(len(scores)>0,key+" no candidate")
            score,i,n,below=scores[0]
            if key in refs:
                require(abs(float(refs[key][method+"_score"])-score)<.0001,key+" PR score drift")
            metrics=contact(objs,normals[i],offsets[i])
            rows.append(dict(split="r1" if key in d.old else "dev",scene=key,
                             method=method,accepted_original=int(accepted),score=round(score,2),
                             above_gate=int(score>=660),inliers9=n,below35=below,
                             views=len(eyes),detections=len(objs),**metrics,manual_plane="NA",
                             changed_acceptance="no"))
            if key in refs:
                print(key,method,round(score,2),metrics,flush=True)
    write(a.out/"d_contacts.csv",rows)


if __name__=="__main__":
    main()
