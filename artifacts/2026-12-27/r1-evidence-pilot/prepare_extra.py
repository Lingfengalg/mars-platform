"""Deterministic RGB sampling for the two extra domains. No mask or GT access."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile
from pilot_data import write, require, np, cv2, sha
from prepare_dev import fingerprint

ARCHIVES = {
    "icbin":("icbin_test_all.zip","5ca92ce27b37ce0f994229f63b536537db466ed1937744d96ef5fb5bae09fee7"),
    "lmo":("lmo_test_bop19.zip","42d7a15f317476ca3980ee7ec0344b691cbadc796835f0b14f72c89a1dcec421")
}


def source(folder,key):
    filename,expected=ARCHIVES[key]
    path=folder/filename
    require(sha(path)==expected,"unexpected source")
    return ZipFile(path)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("folder","r1-input","dev-input","out"):
        ap.add_argument("--"+name,type=Path,required=True)
    a=ap.parse_args()
    previous=[]
    for sub in (a.r1_input,a.dev_input):
        for p in sorted(sub.glob("*.npz")):
            with np.load(p,allow_pickle=False) as z:
                previous.extend(fingerprint(img) for img in z["rgb"])
    require(len(previous)==202,"need frozen input batches")
    a.out.mkdir(parents=True,exist_ok=False)
    rows=[]
    exact={x for x,y in previous}
    for name in ARCHIVES:
        with source(a.folder,name) as z:
            for p in sorted(x for x in z.namelist() if x.endswith("/scene_camera.json")):
                folder=p.rsplit("/",1)[0]
                key=name+"_"+folder.split("/")[-1]
                ids=sorted(map(int,json.loads(z.read(p))))
                take=np.asarray(ids)[np.rint(np.linspace(0,len(ids)-1,8)).astype(int)]
                require(len(set(take))==8,"insufficient views")
                imgs=[]
                dist=[]
                for i in take:
                    raw=z.read(f"{folder}/rgb/{i:06}.png")
                    im=cv2.imdecode(np.frombuffer(raw,dtype=np.uint8),cv2.IMREAD_COLOR)
                    require(im.shape==(480,640,3),"non-4:3 input")
                    img=cv2.resize(im,(448,336),interpolation=cv2.INTER_AREA)[:,:,::-1].copy()
                    x,y=fingerprint(img)
                    require(x not in exact,"repeated input")
                    exact.add(x)
                    dist.append(min((y^t).bit_count() for _,t in previous))
                    imgs.append(img)
                dest=a.out/(key+".npz")
                np.savez_compressed(dest,rgb=np.stack(imgs))
                rows.append(dict(scene=key,views_available=len(ids),frames=";".join(map(str,take)),
                                 rgb_sha256=sha(dest),min_dhash_to_previous_256=min(dist)))
    require(len(rows)==4,"not 4 scenes")
    write(a.out/"rgb_manifest.csv",rows)


if __name__=="__main__":
    main()
