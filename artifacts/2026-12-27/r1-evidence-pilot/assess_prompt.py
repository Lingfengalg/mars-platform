"""Evaluate three fixed SAM prompt treatments against the original pipeline."""
import argparse
import hashlib
from pathlib import Path
from pilot_data import Corpus, arguments, np, read, require, sha
from assess_masks import union, run_variants, save


def masks_hash(batch):
    acc=hashlib.sha256()
    acc.update(batch["masks"].astype("u1").tobytes())
    acc.update(batch["views"].astype("<i8").tobytes())
    return acc.hexdigest()


def treatments(batch,path,row):
    import geometry
    require(sha(path)==row["pred_sha256"] and masks_hash(batch)==row["mask_sha256"] and
            hashlib.sha256(batch["rgb"].tobytes()).hexdigest()==row["rgb_sha256"],"prediction mismatch")
    with np.load(path,allow_pickle=False) as z:
        refined,grid,scores,views=z["refined"],z["grid"],z["scores"],z["views"]
    require(len(views)==len(scores)==len(grid)==int(row["grid_count"]) and
            refined.shape==batch["masks"].shape and np.isfinite(scores).all(),"bad grid or refinement")
    base=geometry.predictions(batch)
    tight=geometry.predictions({**batch,"masks":refined})
    free=geometry.predictions({**batch,"masks":grid,"views":views,"names":["object"]*len(views),
                               "scores":scores})
    return {"frozen":base,"T1":tight,"T2":free,"T3":union(base,free)}


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    ap.add_argument("--prompt",type=Path,required=True)
    a=ap.parse_args()
    data=Corpus(a)
    import geometry
    rows,errors=[],[]
    manifest=read(a.prompt/"prompt_manifest.csv")
    index={r["scene"]:r for r in manifest}
    require(len(index)==len(manifest)==29,"incomplete prompt run")
    for key in data.keys:
        split="r1" if key in data.old else "dev"
        batch,first=data.inputs(key)
        try:
            cap,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            if str(ex) not in ("no stable reference plane","invalid support orientation"):
                raise
            cap=None
        all_views=treatments(batch,a.prompt/(key+".npz"),index[key])
        rec,err=run_variants(data,key,cap,all_views,split)
        rows.extend(rec)
        errors.extend(err)
        print(key,[r["matched"] for r in rec],flush=True)
    save(a.out,"prompt",rows,errors)


if __name__=="__main__":
    main()
