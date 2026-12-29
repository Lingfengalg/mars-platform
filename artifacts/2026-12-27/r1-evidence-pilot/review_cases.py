"""S2 gain/loss and track-collision audit, plus an optional local-only review viewer.
Never distribute the populated HTML: it contains derived images and target masks.
"""
import argparse
import base64
from collections import Counter, defaultdict
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
from pilot_data import Corpus, arguments, np, read, write, require, sha, cv2
from assess_masks import evaluate_views
from assess_prompt import treatments
from assess_extra import Extra
from compare_b import score, predict

BLIND={"hope_000042","hope_000043","hope_000044","hope_000045","ycbv_000051","ycbv_000052"}
MODES=("frozen","S2","T3")


def inputs(data,a,scale,prompt):
    import geometry
    for key in data.keys:
        batch,first=data.inputs(key)
        split="r1" if key in data.old else "dev"
        try:
            cap,_=geometry.from_da3(batch,first,key)
        except ValueError as ex:
            require(str(ex)=="no stable reference plane" and key in BLIND,"unplanned refusal")
            continue
        dest=a.scale/"S2"/(key+".npz")
        r=scale[key]
        require(sha(dest)==r["pred_sha256"] and
                hashlib.sha256(batch["rgb"].tobytes()).hexdigest()==r["rgb_sha256"],"S2 drift")
        with np.load(dest,allow_pickle=False) as f:
            s2=geometry.predictions({**batch,**{k:f[k] for k in f.files}})
        t=treatments(batch,a.prompt/(key+".npz"),prompt[key])
        ids=data.r.scores[key]["frame_ids"] if key in data.old else range(5)
        yield data,key,split,ids,cap,{"frozen":t["frozen"],"S2":s2,"T3":t["T3"]}
    with ExitStack() as stack:
        extra=Extra(a.folder,a.inputs,a.results,stack)
        for key,(cap,arms) in extra.batches.items():
            yield extra,key,key.split("_")[0],extra.frames[key],cap,{m:arms[m] for m in MODES}


def overlaps(plane,gt,chosen):
    if plane is None:
        return 0,0.,np.zeros_like(gt)
    whole=np.bincount(plane.ravel())
    both=np.bincount(plane[gt],minlength=len(whole))
    if not both[1:].any():
        return 0,0.,np.zeros_like(gt)
    iou=both/(int(gt.sum())+whole-both)
    best=chosen or int(iou[1:].argmax()+1)
    return best,round(float(iou[best]),5),plane==best


def flags(key,mode,old,new,ids,rows):
    if not len(old[0]) or not len(new[0]):
        return
    for v,pairs in enumerate(old[1]):
        impacted=defaultdict(list)
        for track,gt in pairs.items():
            footprint=new[0][v][old[0][v]==track]
            for new_id,n in zip(*np.unique(footprint,return_counts=True),strict=True):
                if new_id:
                    impacted[int(new_id)].append((gt,int(n),len(footprint)))
        for new_id,items in impacted.items():
            if len(items)<2:
                continue
            strong=sum(2*n>=total for _,n,total in items)
            rows.append(dict(scene=key,variant=mode,frame=ids[v],new_track=new_id,
                             old_gt0=";".join(str(j) for j,n,t in items),
                             overlap_pixels=";".join(str(n) for j,n,t in items),
                             old_pixels=";".join(str(t) for j,n,t in items),
                             two_majorities=int(strong>=2),manual_result="NA"))


def edges(key,mode,hits,proposals,truth):
    from task import mapping
    c=Counter()
    for v,labels in enumerate(truth):
        mp=mapping(hits,v)
        c.update(labelled=len(labels))
        for i,j in proposals[v]:
            a,b=mp.get(i),mp.get(j)
            c["predicted"]+=1
            if a is None or b is None:
                c["unmapped"]+=1
                c["back_missing"]+=int(b is None)
            elif (a,b) in labels:
                c["correct"]+=1
            elif (b,a) in labels:
                c["reverse"]+=1
            else:
                c["not_annotated"]+=1
    return dict(scene=key,variant=mode,**{k:c[k] for k in
                ("labelled","predicted","correct","unmapped","back_missing","reverse","not_annotated")})


def encode(m):
    return base64.b64encode(m).decode("ascii")


def casebook(cap,ids,states,labels,key,split,changes,events,images):
    want_preview=key not in BLIND
    selected=set()
    for v,(seen,full) in enumerate(labels):
        detected=[{j:i for i,j in s[1][v].items()} for s in states]
        for j,gt in enumerate(seen):
            n=int(gt.sum())
            if n<80:
                continue
            heavy=int(2*n<full[j])
            prev,now,other=(m.get(j,0) for m in detected)
            event=("loss" if prev and not now else "hard_gain" if not prev and now and heavy else
                   "gain" if not prev and now else "hard_miss" if heavy and not now else "")
            if not event or (event=="hard_miss" and event in selected):
                continue
            row=dict(split=split,scene=key,frame=int(ids[v]),view0=v,gt0=j,event=event,heavy=heavy,
                     visible_px=n,full_px=int(full[j]))
            packed=[]
            for name,hit,state in zip(("S0","S2","T3"),(prev,now,other),states,strict=True):
                output=state[0][v] if len(state[0]) else None
                ident,iou,mask=overlaps(output,gt,hit)
                row.update({name+"_hit":int(bool(hit)),name+"_track":ident,name+"_iou":iou,
                            name+"_refused":int(output is None)})
                packed.append(mask)
            changes.append(row)
            display=event in ("loss","hard_gain") or event not in selected
            selected.add(event)
            if not want_preview or not display or images is None:
                continue
            ref=f"{key}-{v}"
            if ref not in images:
                ok,png=cv2.imencode(".png",cap.frames[v].rgb[:,:,::-1])
                require(ok,"PNG encoding")
                images[ref]=encode(png)
            masks=[encode(np.packbits(m)) for m in [gt]+packed]
            events.append(dict(**row,image=ref,masks=masks))


def main():
    ap=arguments(argparse.ArgumentParser(description=__doc__))
    for opt in ("scale","prompt","folder","inputs","results","s-table","t-table","x-table"):
        ap.add_argument("--"+opt,type=Path,required=True)
    ap.add_argument("--local-viewer",action="store_true")
    a=ap.parse_args()
    require(a.split=="all","audit requires all scenes")
    data=Corpus(a)
    scale={r["scene"]:r for r in read(a.scale/"scale_manifest.csv") if r["variant"]=="S2"}
    prompt={r["scene"]:r for r in read(a.prompt/"prompt_manifest.csv")}
    ref={(r["scene"],r["variant"]):r for table in [a.s_table,a.t_table,a.x_table]
         for r in read(table) if r["scene"]!="ALL"}
    changes,alerts,checks,events=[],[],[],[]
    images={} if a.local_viewer else None
    for collection,key,split,ids,cap,variants in inputs(data,a,scale,prompt):
        results=[]
        for mode in MODES:
            try:
                res,_=evaluate_views(cap,variants[mode])
            except ValueError as ex:
                if str(ex)!="碎片过多，请缩小当前分析范围或补充分件掩码":
                    raise
                res=predict(None,"B0")
            results.append(res)
        labels=list(collection.annotations(key))
        truth=collection.directions(key)
        states=[]
        for name,res in zip(MODES,results,strict=True):
            c,state=score(res,labels,truth,states[0] if states else None)
            for field in ("matched","visible","heavy_hit","edge_hit","predicted","gained","lost",
                          "merge_flags","refused","blocked"):
                require(int(ref[key,name][field])==c[field],key+"/"+name+" "+field)
            if states:
                count=len(alerts)
                flags(key,name,states[0],state,ids,alerts)
                require(len(alerts)-count==c["merge_flags"],"recount flags")
            if truth is not None:
                check=edges(key,name,state[1],res[1],truth)
                require(check["correct"]==c["edge_hit"] and check["unmapped"]==c["unmapped"],"edge audit")
                checks.append(check)
            states.append(state)
        casebook(cap,ids,states,labels,key,split,changes,events,images)
        print(key,len(events),len(alerts),flush=True)
    require(sum(r["event"]=="loss" for r in changes)==sum(int(r["lost"]) for (k,m),r in ref.items()
                                                         if m=="S2"),"loss count")
    write(a.out/"s2_cases.csv",changes)
    write(a.out/"overlap_alerts.csv",alerts)
    rejected=data.directions("ycbv_000052")
    for mode in MODES:
        checks.append(edges("ycbv_000052",mode,[{} for _ in rejected],[[] for _ in rejected],rejected))
    require(len(checks)==36,"not all YCB-V groups")
    write(a.out/"mapped_directions.csv",checks)
    if images is not None:
        require(all(r["scene"] not in BLIND for r in events),"work plane blinding")
        events.sort(key=lambda r:(["loss","hard_gain","hard_miss","gain"].index(r["event"]),
                                  -r["heavy"],r["scene"],r["frame"]))
        body=Path(__file__).with_name("viewer.html.in").read_text("utf8")
        content=json.dumps(dict(events=events,images=images),ensure_ascii=True,separators=(",",":"))
        with (a.out/"local_review.html").open("x",encoding="utf8") as f:
            f.write(body.replace("__DATA__",content.replace("<","\\u003c")))


if __name__=="__main__":
    main()
