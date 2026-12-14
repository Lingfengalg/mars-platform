"""MARS 交接基线的行为探针。独立进程运行，操作均在临时目录。标准输出为 JSON。
用法：在 mars-platform 中执行 .\.venv\Scripts\python.exe -B <本文件路径> .
只记录观察值，不把当前异常固化为期望值。未调用远程 GPU 或写入业务数据库。
"""
from pathlib import Path
import sys
import json
import tempfile
import os
import hashlib

sys.dont_write_bytecode = True
sys.stdout.reconfigure(encoding="utf-8")
root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(root))
from importlib.metadata import version
import numpy as np
from mars_core.pipeline import build_dorm_35cm_triarm_scene, build_real_4090d_scene
from mars_core.ingest_real_scene import ingest_real_scene_from_files
from mars_core.stage_c_vlm import aggregate_vlm_runs
from mars_core.stage_rules import parse_preference_rules
from mars_core.stage_a_recon import infer_resize_crop_spec
from mars_core.stage_b_segment import Mask3DCluster, match_cross_view_3d_ids
from mars_core.stage_geom_l2_l25 import fit_item_l2_obb
from mars_core.stage_planner import compute_storage_plan
from mars_core.schemas import UpdateItemRequest

out = {"python":sys.version.split()[0], "deps":{p:version(p) for p in ["numpy","ortools","pydantic","fastapi"]},
       "sha256":{}, "observations":{}}
for f in sorted([*root.glob("mars_core/*.py"), *root.glob("backend/*.py"),
                 root/"frontend/app.js", root/"docs/scene_real_v1_gt_template.json",
                 root/"../ai-storage-assistant/integration_lab/l25_cabinet_fit.py",
                 root/"../ai-storage-assistant/integration_lab/pixel_to_3d_map.py",
                 root/"../ai-storage-assistant/integration_lab/test_e2e_local_bridge.py",
                 root/"../ai-storage-assistant/integration_lab/mars_cad_c_delivery/01_点云转CAD/l2_obb.py",
                 root/"../ai-storage-assistant/demo/tools/render_synthetic_cabinet.py"]):
    if f.is_file():
        out["sha256"][f.relative_to(root).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
def record(key, fn):
    try:
        out["observations"][key] = fn()
    except Exception as exc:
        out["observations"][key] = {"exception":type(exc).__name__, "message":str(exc)[:170]}

def plan_summary(p):
    return dict(solver=p.solver_backend, placed=len(p.placements), unplaced=p.unplaced_ids,
                collision=p.collision_count,checks={c.name:c.passed for c in p.constraint_checks},
                lid_after=p.lid_clear_after_pct, util=[p.utilization_before_pct,p.utilization_after_pct],
                moves=[s.action+":"+s.item_id for s in p.move_steps], peak=p.buffer_peak_count)

def main(t):
    os.environ["MARS_DB_PATH"] = str(t/"scratch.sqlite")
    template = json.loads((root/"docs/scene_real_v1_gt_template.json").read_text(encoding="utf-8"))
    def ingest(doc,run=None):
        f=t/"input.json"
        f.write_text(json.dumps(doc,ensure_ascii=False),encoding="utf-8")
        return ingest_real_scene_from_files(scene_id="test_only",title="review",gt_json_path=f,run_dir=run)
    def summary(result):
        s,r=result
        return dict(raw_points=s.recon.n_points_raw,n_views=s.recon.n_views,
                    scale=s.calibration.scale_mm_per_unit,method=s.calibration.method,
                    gt_pred=[[c.gt_mm,c.pred_mm] for c in s.calibration.independent_checks],
                    mre_pct=r["mre_pct"],passed_pct=r["pass_rate_2pct"],n_checks=len(r["checks"]),
                    n_items=len(s.items))
    only={k:v for k,v in template.items() if k!="cabinet_pred_mm"}
    record("D01_template",lambda:summary(ingest(template)))
    record("D02_manual_only",lambda:summary(ingest(only)))
    record("D03_bad_run_dir",lambda:summary(ingest(only,t/"does_not_exist")))
    record("D04_nonstandard_scale",lambda:summary(ingest(dict(only,
        cabinet_pred_mm=only["cabinet_gt_mm"],calibration_tri_arm={
            "measured_xyz_mm":[120,90,60],"cloud_xyz_units":[0.24,0.18,0.12]}))))
    state,_=ingest(template)
    dorm=build_dorm_35cm_triarm_scene()
    def replay(m):
        sc=build_real_4090d_scene(m)
        return dict(cabinet=[sc.cabinet.compartments[0].inner_width_x,sc.cabinet.compartments[0].inner_depth_y,
                             sc.cabinet.compartments[-1].shelf_z_top],
                    mre_pct=sc.calibration.mre_pct,n_cloud=len(sc.pointcloud_preview),plan=plan_summary(sc.plan))
    for m in ["da3large","vggt"]:
        record("D05_replay_"+m,lambda m=m:replay(m))
    def isolate_items():
        run=root/"../ai-storage-assistant/role_a_recon/outputs/A_run_08_da3large_syn8"
        pred=template["items"][0]["dims_mm"]
        data={"cabinet_gt_mm":dict(inner_width_x=880,inner_depth_y=320,inner_height_z=710)}
        r1=ingest(dict(data,items=template["items"][:1]),run)
        r2=ingest(dict(data,items=[dict(template["items"][0],dims_mm=[pred[0]+37,*pred[1:]])]),run)
        return [dict(item_width=s.items[0].geometry.dims_mm[0],item_points=s.items[0].geometry.point_count,
                     mre=r["mre_pct"],checks=[g["name"] for g in r["checks"]]) for s,r in [r1,r2]]
    record("D06_same_cloud_input_width_plus37",isolate_items)
    def geometry_probe(run_id):
        # 仅用同一合成柜的渲染掩码和跨帧真值 ID 隔离几何链路，不模拟真实检测器精度。
        from mars_core.stage_geom_l2_l25 import run_l25_on_role_a_run
        lab=root/"../ai-storage-assistant/integration_lab"
        sys.path.insert(0,str(lab))
        import test_e2e_local_bridge as bridge
        run=lab.parent/"role_a_recon/outputs"/run_id
        meta=json.loads((run/"run_meta.json").read_text(encoding="utf-8"))
        if meta["units"]!="relative":
            raise ValueError("Only the two relative-unit synthetic runs are expected")
        pack=bridge.p2m.RunPointmapBundle.load(run)
        result=run_l25_on_role_a_run(run)
        s=result["scale_mm_per_unit"]
        fit=result["cab_fit_raw"]
        dim=fit["dimensions_mm"]
        shift=np.array([dim["inner_width_X"]/2,0.,-dim["bottom_inner_Z"]])
        rows={}
        for key,masks in bridge.render_exact_item_masks_640x480().items():
            pts,_,stats=pack.masks_orig_to_3d(masks,erode_px=2,conf_quantile=.20,jump_max=28./s)
            if len(stats)!=8:
                raise ValueError("expected exactly 8 views")
            cab_mm=bridge.l25.transform_points_to_cabinet_mm(pts,s,fit["R_to_cab"],fit["t_to_cab"])+shift
            obj=fit_item_l2_obb(cab_mm,shape_hint="长方体")
            if not obj["ok"]:
                rows[key]=obj
                continue
            w,d,h=obj["dims_mm"]
            ang=np.radians(obj["yaw_deg"])
            sn,cs=abs(np.sin(ang)),abs(np.cos(ang))
            envelope=np.array([w*cs+d*sn,w*sn+d*cs,h])
            gt=np.array(bridge.GT_ITEMS_MM[key]["dims"])
            ref=bridge.robust_fit_obb_fixed(cab_mm.copy(),voxel_mm=4.,sor_voxel_mm=16.,sor_min_nb=8)
            comparison=None
            if ref.get("ok"):
                ref_env=np.ptp(np.array(ref["corners"]),axis=0)
                comparison={"lab_yaw":ref.get("yaw_deg"),"lab_snapped":bool(ref.get("snapped")),
                            "lab_envelope":ref_env.round(1).tolist(),
                            "lab_error":(ref_env-gt).round(1).tolist()}
            rows[key]=dict(gt=gt.tolist(),raw_dims=obj["dims_mm"],yaw=obj["yaw_deg"],
                           envelope=envelope.round(1).tolist(),envelope_error=(envelope-gt).round(1).tolist(),
                           unreliable=obj["unreliable_axes"],n=obj["point_count"],same_points=comparison)
        def stats(errors):
            ae=np.abs(np.asarray(errors))
            return dict(n=int(ae.size),mae_xyz=ae.mean(axis=0).round(2).tolist(),
                        mae=round(float(ae.mean()),2),max_abs=round(float(ae.max()),2))
        return dict(input=run_id,scale=s,units="mm",mask="raycast GT, matched IDs, erode=2 q=.2 jump=28mm",rows=rows,
                    app=stats([x["envelope_error"] for x in rows.values() if "envelope_error" in x]),
                    lab=stats([x["same_points"]["lab_error"] for x in rows.values() if x.get("same_points")]))
    for run_id in ["A_run_08_da3large_syn8","A_run_02_vggt_syn8"]:
        record("D07_"+run_id,lambda name=run_id:geometry_probe(name))
    record("V01_pixel_outside",lambda:infer_resize_crop_spec(640,480,504,378).orig_to_model(-100,5000))
    def front_only():
        x,z=np.meshgrid(np.arange(0.,181.,2),np.arange(0.,121.,2))
        return fit_item_l2_obb(np.column_stack((x.ravel(),np.zeros(x.size),z.ravel())),shape_hint="长方体")
    record("V02_one_face_only",front_only)
    def cluster(v,x):
        c=np.array([x,0.,0.])
        return Mask3DCluster(v,x,np.array([c]),c,c-10,c+10)
    def track(xs):
        ts=match_cross_view_3d_ids([[cluster(0,0),cluster(0,100)], [cluster(1,x) for x in xs]])
        return [[v.local_idx for v in tr] for tr in ts.values()]
    record("V03_same_clusters_reverse_order",lambda:[track([40,5]),track([5,40])])
    def vote(shapes):
        a=aggregate_vlm_runs([{"fields":{"shape":{"value":v,"source_type":"photo_visible"}}} for v in shapes])
        return {"votes":a.vote_runs,"result":a.shape.value}
    record("V04_one_vote",lambda:vote(["圆柱"]))
    record("V05_tie",lambda:[vote(["圆柱","长方体","其他"]),vote(["其他","长方体","圆柱"])])
    def parse(text):
        return [(r.target_item_id,r.constraint_type,r.value_mm,r.conflict_note) for r in parse_preference_rules(text,dorm.items,dorm.rules)]
    for q in ("马克杯每天用放最前排","马克杯不要放前排","马克杯不需要固定","药品盒上方留空12",
              "药品盒上方留空12厘米","药品盒上方留空500毫米","路由器不要动","马克杯放上层，同时放下层","吉他不要动"):
        record("R01_"+q,lambda q=q:parse(q))
    def fixed(cx,cy,cz,w):
        f=state.items[-1].model_copy(deep=True)
        f.geometry.center_before_mm=(cx,cy,cz)
        f.geometry.dims_mm=(w,65,55)
        p=compute_storage_plan(state.cabinet,[f])
        return dict(before=f.geometry.center_before_mm,after=[b.center_mm for b in p.placements],
                    width=w,cabinet_width=state.cabinet.compartments[0].inner_width_x,plan=plan_summary(p))
    record("P01_fixed_z",lambda:fixed(380,265,120,120))
    record("P02_oversize_fixed",lambda:fixed(226,150,27.5,470))
    def two_boxes():
        cab=state.cabinet.model_copy(deep=True)
        c=cab.compartments[0]
        c.inner_width_x,c.inner_depth_y,c.clear_height_z,c.shelf_z_top=180,100,100,100
        cab.outer_width_x,cab.outer_depth_y,cab.outer_height_z=220,120,140
        items=[]
        for idx in (0,1):
            it=state.items[0].model_copy(deep=True)
            it.item_id=it.geometry.item_id=f"b{idx}"
            it.attributes.movable_or_open_direction.value="无需开合"
            it.geometry.dims_mm=(75,75,50)
            it.geometry.center_before_mm=(47.5+85*idx,47.5,25)
            items.append(it)
        p=compute_storage_plan(cab,items,"easy_access",gap_mm=12)
        xs=sorted([pp.center_mm[0] for pp in p.placements])
        return dict(requested=12,actual=xs[1]-xs[0]-75 if len(xs)==2 else None,plan=plan_summary(p))
    record("P03_gap",two_boxes)
    def too_high():
        it=state.items[0].model_copy(deep=True)
        it.geometry.dims_mm=(180,140,310)
        it.geometry.center_before_mm=(120,200,155)
        p=compute_storage_plan(state.cabinet,[it])
        return dict(clear_height=state.cabinet.compartments[0].clear_height_z,required=375,
                    plan=plan_summary(p),text=p.steps)
    record("P04_unplaced_lid",too_high)
    def stack():
        a,b=[state.items[0].model_copy(deep=True) for _ in range(2)]
        for it,h in ((a,100),(b,60)):
            it.attributes.movable_or_open_direction.value="无需开合"
            it.attributes.no_stack_above.value=False
            it.geometry.dims_mm=(80,80,h)
        b.item_id=b.geometry.item_id="top"
        b.geometry.weight_class="light"
        b.geometry.center_before_mm=(220,150,30)
        a.geometry.center_before_mm=(200,50,50)
        r=parse_preference_rules("real_01上方留空70mm",[a,b])
        r[0].source="USER_CONFIRMED"
        p=compute_storage_plan(state.cabinet,[a,b],"compact",rules=r)
        return dict(plan=plan_summary(p),placement=[pp.model_dump() for pp in p.placements])
    record("P05_non_lid_with_explicit_clearance",stack)
    def step_near():
        # A moves 15 mm in the solver's target. B's target would intersect A's unmodified pose.
        from mars_core.stage_planner import _PlacedBox, _build_running_buffers_steps
        a,b=[state.items[0].model_copy(deep=True) for _ in range(2)]
        a.item_id=a.geometry.item_id="a"
        b.item_id=b.geometry.item_id="b"
        for it,x in ((a,50),(b,250)):
            it.geometry.dims_mm=(50,50,50)
            it.geometry.center_before_mm=(x,35,25)
        final=[_PlacedBox(it.item_id,"comp_01",x,x+50,10,60,0,50,True,0,False) for it,x in [(a,10),(b,70)]]
        c=state.cabinet.compartments[0]
        moves,_,peak=_build_running_buffers_steps(final,{"a":a,"b":b},{"comp_01":c},c)
        return {"before_x":[[25,75],[225,275]],"goal_x":[[10,60],[70,120]],
                "actions":[[m.action,m.item_id] for m in moves],"peak":peak}
    record("P06_step_generator_direct",step_near)
    record("P07_draft_only",lambda:{"confirmed":sum(i.review_status=="confirmed" for i in dorm.items),
           "planned":len(dorm.plan.placements),"strats":{s:plan_summary(compute_storage_plan(dorm.cabinet,dorm.items,s,rules=dorm.rules)) for s in ("balanced","compact","easy_access")}})
    record("P08_dim_validation",lambda:UpdateItemRequest(dims_mm=(-10,0,10)).dims_mm)
    from backend import main as bm
    from fastapi.testclient import TestClient
    assert bm.store.db_path.resolve()==(t/"scratch.sqlite").resolve()
    bm.store.save_scene(dorm)
    cli=TestClient(bm.app)
    base="/api/scenes/"+dorm.scene_id
    def op(method,path,body=None):
        response=cli.request(method,base+path,json=body)
        response.raise_for_status()
        return response.json()
    def cup(s):
        return next(i for i in s["items"] if i["item_id"]=="item_02")
    def lifecycle():
        flag=[cup(op("GET",""))["movable"]]
        r=op("POST","/rules/parse",{"text":"马克杯不要动"})
        flag.append(cup(r["scene"])["movable"])
        rp="/rules/"+r["new_rules"][0]["rule_id"]
        flag.append(cup(op("POST",rp+"/confirm"))["movable"])
        deleted=op("DELETE",rp)
        flag.append(cup(deleted)["movable"])
        return dict(movable_before_draft_confirm_delete=flag,
                    final_lock=next(p["fixed_in_place"] for p in deleted["plan"]["placements"] if p["item_id"]=="item_02"))
    record("S01_delete_lock",lifecycle)
    def custom_clearance():
        bm.store.save_scene(dorm)
        before=op("POST","/plan",{"strategy":"balanced","lid_clearance_mm":135,"gap_mm":15})
        after=op("PATCH","/items/item_02",{"name":"复核后的杯子"})
        return [next(p["lid_clearance_mm"] for p in s["plan"]["placements"] if p["item_id"]=="item_01") for s in (before,after)]
    record("S02_rename_drops_plan_params",custom_clearance)
    def undo():
        op("POST","/rules/parse",{"text":"马克杯放前排"})
        last=op("GET","/ledger")["events"][0]["action"]
        u=op("POST","/ledger/undo")
        return {"latest":last,"undone":u["message"],"draft_still_present":any(r["source"]=="LLM_DRAFT" for r in u["scene"]["rules"])}
    record("S03_undo",undo)
    def reset():
        before=op("POST","/items/item_02/inventory",{"action":"lend","borrower":"测试"})
        after=op("POST","/rerun-pipeline")
        return {"before_after":[(cup(s)["inventory_status"],len(s["rules"])) for s in (before,after)],
                "last_ledger_action":op("GET","/ledger")["events"][0]["action"]}
    record("S04_rerun",reset)
    cli.close()

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="mars_review_") as td:
        main(Path(td))
    print(json.dumps(out,ensure_ascii=False,indent=2))
