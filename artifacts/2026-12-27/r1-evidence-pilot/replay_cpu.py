"""Offline, opt-in replay. Run audit_tables.py if you have only the shared aggregate files."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
TABLES=HERE/"tables"


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("package","a-package","pr14","r1-sources","folder","pred","scale","prompt",
                 "inputs","results","out"):
        ap.add_argument("--"+name,type=Path,required=True)
    ap.add_argument("--suite",choices=("core","extended","all"),default="all")
    ap.add_argument("--private-viewer",action="store_true",
                    help="write an image-bearing review HTML under the new private output only")
    a=ap.parse_args()
    for name,value in vars(a).items():
        if isinstance(value,Path):
            setattr(a,name,value.resolve())
    if any(a.out.is_relative_to(p) for p in (HERE,a.package,a.a_package,a.pr14,a.r1_sources,
                                             a.pred,a.scale,a.prompt,a.inputs,a.results)):
        ap.error("write outside shared, source and frozen folders")
    env={**os.environ,"CUDA_VISIBLE_DEVICES":"-1","OPENBLAS_NUM_THREADS":"1",
         "OMP_NUM_THREADS":"1","MKL_NUM_THREADS":"1","OPENCV_OPENCL_RUNTIME":"disabled",
         "PYTHONUTF8":"1"}
    a.out.mkdir(parents=True,exist_ok=False)
    inventory={}
    def run(script,opts,names):
        dest=a.out/script
        params=[sys.executable,"-B","-u",str(HERE/(script+".py")),"--out",str(dest),*map(str,opts)]
        with (a.out/(script+".log")).open("x",encoding="utf-8") as f:
            subprocess.run(params,cwd=a.out,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
        produced={p.stem:p for p in dest.glob("*.csv")}
        if set(produced)!=set(names.split()):
            raise ValueError(script+": outputs changed")
        for name,p in produced.items():
            # Text mode normalizes a checkout using CRLF. Numerical or row-order drift still fails.
            if p.read_text("utf-8-sig")!=(TABLES/p.name).read_text("utf-8-sig"):
                raise ValueError("inspect difference in "+p.name)
        inventory.update(produced)
        print(script,"OK",len(produced),flush=True)
    def report(name):
        return inventory.get(name,TABLES/(name+".csv"))
    core=["--package",a.package,"--archive",a.folder/"hope_val_realsense.zip","--pred",a.pred]
    extra=["--folder",a.folder,"--inputs",a.inputs,"--results",a.results]
    scale=["--scale",a.scale]
    prompt=["--prompt",a.prompt]
    if a.suite!="extended":
        run("compare_b",core,"b_results")
        run("assess_masks",core+scale,"scale_control scale_heavy scale_results")
        run("assess_prompt",core+prompt,"prompt_heavy prompt_results")
        run("assess_extra",["--package",a.package]+extra,"extra_frontend_all extra_heavy extra_refusal extra_results")
        run("visibility",core+["--a-package",a.a_package],"a_visibility p_view_choice refused")
        run("contact",core+["--pr14",a.pr14],"d_contacts")
        run("sensor_check",core+["--sources",a.r1_sources,"--choices",report("p_view_choice")],
            "sensor_depth sensor_views")
    if a.suite!="core":
        single=core+scale+["--s-table",report("scale_results")]
        both=single+prompt+["--t-table",report("prompt_results")]
        run("coverage_bound",single,"coverage_bound coverage_exclusions")
        run("anchor",both,"anchor_results")
        run("spatial",single+["--pr14",a.pr14],"spatial spatial_diagnostics")
        run("review_cases",both+extra+["--x-table",report("extra_results")]+
            (["--local-viewer"] if a.private_viewer else []),"mapped_directions overlap_alerts s2_cases")
    print(len(inventory),"CPU-generated tables verified (normalized line endings); no publication.")


if __name__=="__main__":
    main()
