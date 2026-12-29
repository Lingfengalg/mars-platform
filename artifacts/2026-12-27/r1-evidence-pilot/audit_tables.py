"""No dependencies, downloads or images. Reconcile the R1-E pilot CSVs offline."""
import argparse
from collections import Counter, defaultdict
import csv
from pathlib import Path
from statistics import median

SIZES={"r1":(19,1594,155),"dev":(10,920,44),"icbin":(3,329,116),"lmo":(1,58,7)}


def check(value,what):
    if not value:
        raise ValueError(what)


def subset(rows,**filters):
    return [r for r in rows if all(r[k]==v for k,v in filters.items())]


def add(rows,key):
    return sum(int(r[key]) for r in rows)


def grouped(rows,*fields):
    groups=defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in fields)].append(row)
    return groups


def one(rows,**filters):
    found=subset(rows,**filters)
    check(len(found)==1,f"not unique: {filters}")
    return found[0]


def compare(tables,table,field,arms,splits):
    results={}
    rows=tables[table]
    check(len(rows)==sum((SIZES[s][0]+1)*len(arms) for s in splits),table+" length")
    for s in splits:
        n,eligible,heavy=SIZES[s]
        for arm in arms:
            selection=subset(rows,split=s,**{field:arm})
            total=one(selection,scene="ALL")
            part=[r for r in selection if r["scene"]!="ALL"]
            check(len(part)==len(set(r["scene"] for r in part))==n,table+" groups")
            for k in total:
                if k not in ("split","scene",field):
                    check(add(part,k)==int(total[k]),table+" "+k)
            check((add(part,"eligible"),add(part,"heavy"))==(eligible,heavy),table+" eligible")
            for r in part:
                check(int(r["matched"])<=min(int(r["visible"]),int(r["eligible"])),table+" matching")
                check(int(r["heavy_hit"])<=int(r["heavy"]),table+" heavy")
                if r["refused"]=="1":
                    check(r["matched"]==r["visible"]=="0",table+" refusal not zero")
                if table.endswith("_results") and "raw_count" in r:
                    check(int(r["raw_hit"])+int(r["raw_to_segment_gain"])-int(r["raw_to_segment_loss"])
                          ==int(r["segment_hit"]),table+" raw transition")
                    check(int(r["segment_hit"])+int(r["segment_to_assoc_gain"])-int(r["segment_to_assoc_loss"])
                          ==int(r["matched"]),table+" association transition")
            results[s,arm]=total
    return results


def audit(tables):
    check(len(tables)==31,"unexpected table count")
    for table,n in [("dev_manifest",10),("scale_manifest",116),("prompt_manifest",29),
                    ("extra_inputs",4),("extra_predictions",4),("extra_scale",8),("extra_prompt",4)]:
        check(len(tables[table])==n,table+" incomplete")
        for row in tables[table]:
            for k,v in row.items():
                if k.endswith("sha256"):
                    check(len(v)==64 and int(v,16)>0,table+" digest")
    check(add(tables["dev_manifest"],"exact_duplicate")==0,"duplicate dev images")
    check(len(tables["scale_control"])==29 and
          add(tables["scale_control"],"same_binary")==add(tables["scale_control"],"same_scores")==29,"control")
    b=compare(tables,"b_results","mode",["B0","B1","B2"],["r1","dev"])
    a=compare(tables,"anchor_results","detector",["frozen","S2","T3"],["r1","dev"])
    for value in a.values():
        check(value["merge_flags"]=="0","anchor collision")
    treatment={}
    for category,arms,splits in (("scale",["frozen","S0","S1","S2","S3","S4"],["r1","dev"]),
                                 ("prompt",["frozen","T1","T2","T3"],["r1","dev"]),
                                 ("extra",["frozen","S2","S3","T3"],["icbin","lmo"])):
        totals=compare(tables,category+"_results","variant",arms,splits)
        for (s,arm),total in totals.items():
            if (s,arm) in treatment:
                check(total==treatment[s,arm],"shared baseline drift")
            treatment[s,arm]=total
            heavy=subset(tables[category+"_heavy"],split=s,variant=arm)
            check(len(heavy)==int(total["heavy"]) and add(heavy,"associate")==int(total["heavy_hit"]),
                  category+" object-by-view heavy")
            check(len({(r["scene"],r["view0"],r["gt0"]) for r in heavy})==len(heavy),"duplicate heavy")
            base=totals[s,"frozen"]
            for name,g,l in [("matched","gained","lost"),("heavy_hit","heavy_gained","heavy_lost"),
                             ("edge_hit","edge_gained","edge_lost")]:
                check(int(base[name])+int(total[g])-int(total[l])==int(total[name]),category+" balance")
    for s in ("r1","dev"):
        for k in ("matched","heavy_hit","visible","predicted","edge_hit","refused","blocked"):
            check(b[s,"B0"][k]==treatment[s,"frozen"][k]==treatment[s,"S0"][k],"baseline drift: "+k)
    for s in SIZES:
        for arm in ("frozen","S2","S3","T3"):
            r=treatment[s,arm]
            print(s,arm,"hit",r["matched"],"/",r["eligible"],"heavy",r["heavy_hit"],"/",r["heavy"],
                  "precision%",round(100*int(r["matched"])/int(r["visible"]),2) if int(r["visible"]) else "NA",
                  "gain/loss",r["gained"],r["lost"],"blocked",r["blocked"])
        changes=subset(tables["s2_cases"],split=s)
        check(len(subset(changes,event="loss"))==int(treatment[s,"S2"]["lost"]),"lost targets")
        check(sum(r["event"] in ("gain","hard_gain") for r in changes)==int(treatment[s,"S2"]["gained"]),
              "added targets")
    alerts=tables["overlap_alerts"]
    for arm in ("S2","T3"):
        check(len(subset(alerts,variant=arm))==sum(int(treatment[s,arm]["merge_flags"]) for s in SIZES),
              "flags not recounted")
    check(len(tables["extra_refusal"])==16 and len(tables["extra_frontend_all"])==16,"extra inputs")
    for r in tables["extra_refusal"]:
        s=one(tables["extra_results"],scene=r["scene"],variant=r["variant"])
        check((r["refusal"]=="none")==(s["refused"]=="0"),"refusal mismatch")
    for (arm,),rows in grouped(tables["mapped_directions"],"variant").items():
        r=treatment["r1",arm]
        check(add(rows,"labelled")==272 and add(rows,"predicted")==int(r["predicted"]),"direction total")
        check(add(rows,"predicted")==sum(add(rows,k) for k in ["unmapped","correct","reverse","not_annotated"]),
              "attribution not exclusive")
        check(add(rows,"correct")==int(r["edge_hit"]),"direction hits")
    v=tables["a_visibility"]
    check(len(v)==29 and len(tables["refused"])==4 and not add(v,"guarded_new_clear"),"A guard")
    for r in v:
        check(r["placement_allowed"]=="no" and int(r["guarded_blocked"])>=int(r["blocked0"]),"placement")
        check(r["guarded_blocked"]=="0" or int(r["guarded_clear"])==0,"blocked with empty cells")
    for key,rows in grouped(v,"split","group").items():
        changes=[float(r["reduction"]) for r in rows if r["reduction"]!="NA"]
        original=[float(r["original_fraction"]) for r in rows]
        print("A",key,"n",len(rows),"joint",add(rows,"joint_target"),"relative_n",len(changes),
              "median reduction/retention %",round(median(changes)*100,2),round(median(original)*100,2))
    check(len(tables["d_contacts"])==58 and len(tables["coverage_bound"])==25,"D inputs")
    check(len(tables["coverage_exclusions"])==add(tables["coverage_bound"],"capped"),"gate losses")
    for r in tables["coverage_exclusions"]:
        check(2*int(r["available"])<int(r["visible"]),"invalid area bound")
        check(sum(int(r[k]) for k in ("invalid","outside_xy","below","ceiling","floor_band",
                                        "fragment_band","available"))==int(r["visible"]),"pixel accounting")
    check(len(tables["sensor_depth"])==50 and len(tables["sensor_views"])==100,"sensor controls")
    for r in tables["sensor_views"]:
        prior=one(tables["p_view_choice"],scene=r["scene"])
        check(prior["chosen_view0"]==r["chosen0"] and int(r["chosen"])-int(r["temporal"])==int(r["delta"]),
              "post hoc view choice")
    for key,rows in grouped(tables["sensor_views"],"split","intrinsics","target").items():
        if key[1:]==("sensor_K","agreement"):
            print("P",key,add(rows,"temporal"),add(rows,"chosen"),"wins",sum(int(r["delta"])>0 for r in rows))
    check(len(tables["spatial"])==87 and len(tables["spatial_diagnostics"])==25,"spatial inputs")
    for (s,m),rr in grouped(tables["spatial"],"split","mode").items():
        check(add(rr,"eligible")==SIZES[s][1] and add(rr,"heavy")==SIZES[s][2],"spatial denominators")
        check(all(r["placement_allowed"]=="no" for r in rr),"unexpected authorization")
        check(add(rr,"matched")==int(treatment[s,"S2"]["matched"])+add(rr,"gained")-add(rr,"lost"),"spatial net")
        print("space",s,m,*[add(rr,k) for k in ("matched","heavy_hit","visible","gained","lost","refused",
                                                "blocked","edge_hit","predicted")])
    for r in tables["spatial_diagnostics"]:
        check(float(r["score1"])>=660 and int(r["retained_world"])<=int(r["old_surface"]),"spatial bound")
    print("PASS: 31 tables; arithmetic, denominators, detector controls and vetoes only.")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tables",nargs="?",type=Path,default=Path(__file__).with_name("tables"))
    data={}
    for path in ap.parse_args().tables.glob("*.csv"):
        with path.open(encoding="utf-8-sig",newline="") as f:
            data[path.stem]=list(csv.DictReader(f))
    audit(data)
