"""Maintainer-only offline conversion. The delivered kits do not run this file."""
import argparse
import json
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
PILOT = HERE.parent / "r1-evidence-pilot"
sys.path.insert(0, str(PILOT))
from pilot_data import Corpus, cv2, np, read, write, require, sha
from coverage_bound import masks as gate_masks
from sensor_check import geometry_check
from visibility import veto, vol


def sensor(z, folder, ids, hw):
    h, w = hw
    cal = json.loads(z.read(folder + "/scene_camera.json"))
    depths, intrinsics = [], []
    for i in ids:
        c = cal[str(i)]
        b = z.read(f"{folder}/depth/{i:06}.png")
        d = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_UNCHANGED)
        fy, fx = h / d.shape[0], w / d.shape[1]
        k = np.array(c["cam_K"], float).reshape(3, 3)
        intrinsics.append(np.array([k[0, 0]*fx, k[1, 1]*fy, (k[0, 2]+.5)*fx-.5, (k[1, 2]+.5)*fy-.5]))
        d = cv2.resize(d, (w, h), interpolation=cv2.INTER_NEAREST_EXACT)
        depths.append((d.astype(float) * float(c["depth_scale"])).astype("f4"))
    return depths, intrinsics


def points(mask, cap):
    ijk = np.array(np.unravel_index(np.flatnonzero(mask), cap.shape[::-1])).T[:, ::-1]
    return (ijk + .5) * cap.cell_mm


def initial(states):
    from mars_vision.volume import SURFACE, SHADOW, SINGLE
    first = np.asarray(states[:3])
    seen = (first == SURFACE).any(0)
    return seen, (first == SHADOW).any(0) & ~seen & ~(first == SINGLE).any(0)


def pose_features(cap, visible, hidden):
    """Only the first three predicted observations and the frozen camera rig."""
    h, w = cap.frames[0].depth_mm.shape
    result = []
    for j in range(3, len(cap.frames)):
        cam = cap.frames[j].cam

        def project(xyz):
            u, v, z = cam.project(xyz)
            ok = (z > 0) & (u >= 0) & (v >= 0) & (u <= w-1) & (v <= h-1)
            return np.rint(u[ok]).astype(int), np.rint(v[ok]).astype(int), z[ok]

        buf = np.full((h, w), np.inf, "f4")
        x, y, z = project(visible)
        np.minimum.at(buf, (y, x), z)
        typ = np.median(z) if len(z) else 1.
        r = int(np.clip(np.ceil(cam.intrinsics[0]*cap.cell_mm/(2*max(1., typ))), 1, 32))
        close = cv2.erode(buf, np.ones((2*r+1, 2*r+1), np.uint8))
        x, y, z = project(hidden)
        available = z <= close[y, x] + cap.noise_mm
        dist = [np.linalg.norm(cam.eye_mm - f.cam.eye_mm) for f in cap.frames[:3]]
        result.append(dict(view0=j, targets=len(hidden), in_frame=len(z),
                           potential=int(available.sum()),
                           footprint=len(np.unique(y[available] * w + x[available])),
                           unbounded=int(np.isinf(close[y, x]).sum()),
                           closest_mm=round(float(min(dist)), 3), last_mm=round(float(dist[-1]), 3)))
    return result


def write_p(root, cap, depths, intrinsics, split, refs, expected):
    from mars_vision.volume import SURFACE
    key = cap.capture_id
    seen, target = initial(vol(cap).per_view)
    visible, hidden = points(seen, cap), points(target, cap)
    features = pose_features(cap, visible, hidden)
    best = max(features, key=lambda r: r["potential"])
    require(best["view0"] == int(refs[key]["chosen_view0"]) and
            best["potential"] == int(refs[key]["potential"]), "prediction mismatch: " + key)
    np.savez_compressed(root / "P" / "inputs" / (key + ".npz"),
                        visible_mm=visible, hidden_mm=hidden,
                        eye_mm=np.stack([f.cam.eye_mm for f in cap.frames]),
                        axes=np.stack([f.cam.axes for f in cap.frames]),
                        intrinsics=np.stack([f.cam.intrinsics for f in cap.frames]),
                        early_depth_mm=np.stack([f.depth_mm for f in cap.frames[:3]]),
                        cell_mm=cap.cell_mm, noise_mm=cap.noise_mm)
    # Only now compute independent sensor-based evaluation. No later depth enters features.
    per_view = vol(geometry_check(cap, depths, intrinsics, True)).per_view
    both = target & initial(per_view)[1]
    rows = []
    for f in features:
        surface = per_view[f["view0"]] == SURFACE
        rows.append(dict(split=split, scene=key, **f,
                         agreement_hits=int((surface & both).sum()),
                         predicted_region_hits=int((surface & target).sum())))
    y = [r["agreement_hits"] for r in rows]
    for col, n in [("temporal", y[0]), ("chosen", y[best["view0"]-3]), ("oracle", max(y))]:
        require(int(expected[key][col]) == n, "sensor mismatch: " + key)
    return rows


def write_dev(root, data, lab, cap, batch, depths, manifests):
    key = cap.capture_id
    frames = cap.frames
    depth = np.stack([f.depth_mm for f in frames])
    valid = np.stack([f.valid for f in frames])
    common = dict(rgb=batch["rgb"], depth_mm=depth, confidence=batch["conf"], valid=valid)
    region = np.stack([cap.in_region(f.world) for f in frames])
    np.savez_compressed(root / "A" / "inputs" / (key+".npz"), **common,
                        region=region, veto=np.stack(veto(cap)),
                        intrinsics=np.stack([f.cam.intrinsics for f in frames]),
                        axes=np.stack([f.cam.axes for f in frames]),
                        eye_mm=np.stack([f.cam.eye_mm for f in frames]))
    np.savez_compressed(root / "A" / "scoring" / (key+".npz"), sensor_mm=np.stack(depths)[1:])
    np.savez_compressed(root / "D" / "inputs" / (key+".npz"), **common,
                        xyz_mm=np.stack([f.world for f in frames]),
                        available=np.stack([gate_masks(f, cap)[-1][1] for f in frames]),
                        extent_mm=cap.extent_mm, noise_mm=cap.noise_mm)
    proposals = {}
    for label, filename in [("S0", None), ("S2", lab/"scale_v2"/"S2"), ("S3", lab/"scale_v2"/"S3"),
                            ("grid", lab/"prompt_v1")]:
        if filename:
            path = filename / (key + ".npz")
            require(sha(path) == manifests[label, key], "proposal hash: " + key)
            with np.load(path, allow_pickle=False) as z:
                payload = {k: z[k] for k in z.files}
        else:
            payload = batch
        for field in ("views", "scores", "masks"):
            source = "grid" if label == "grid" and field == "masks" else field
            proposals[label+"_"+field] = payload[source]
    np.savez_compressed(root / "B" / "inputs" / (key+".npz"), **common, **proposals)
    labels = list(data.annotations(key))
    counts = [len(x) for x, _ in labels]
    visible = np.concatenate([x for x, _ in labels])
    annotation = dict(offsets=np.cumsum([0]+counts), hw=depth.shape[1:],
                      visible=np.packbits(visible.reshape(len(visible), -1), axis=1),
                      full_area=np.concatenate([x for _, x in labels]))
    for role in ("B", "D"):
        np.savez_compressed(root / role / "scoring" / (key+".npz"), **annotation)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "lab", "sources", "out"):
        ap.add_argument("--" + name, type=Path, required=True)
    a = ap.parse_args()
    root, lab = a.out.resolve(), a.lab.resolve()
    require(not root.is_relative_to(HERE.parents[2]), "no controlled data in the repository")
    root.mkdir(exist_ok=False, parents=True)
    for role in "ABDPE":
        for group in ("inputs", "scoring"):
            (root / role / group).mkdir(parents=True)
    data = Corpus(SimpleNamespace(package=a.package, pred=lab/"pred", split="all",
                                  archive=lab/"hope_val_realsense.zip", out=root/"checks"))
    import geometry
    from prepare import DATASETS
    table = PILOT / "tables"
    refs = {r["scene"]: r for r in read(table/"p_view_choice.csv")}
    expected = {r["scene"]: r for r in read(table/"sensor_views.csv")
                if r["target"] == "agreement" and r["intrinsics"] == "sensor_K"}
    manifests = {(r["variant"], r["scene"]): r["pred_sha256"] for r in read(table/"scale_manifest.csv")}
    manifests.update({("grid", r["scene"]): r["pred_sha256"] for r in read(table/"prompt_manifest.csv")})
    rows = []
    with ExitStack() as stack:
        archives = {}
        for name, (file, digest) in DATASETS.items():
            require(sha(a.sources/file) == digest, "archive " + name)
            archives[name] = stack.enter_context(ZipFile(a.sources/file))
        for key in data.keys:
            if key not in refs:
                require(key in ("hope_000043", "hope_000044", "hope_000045", "ycbv_000052"), "unexplained skip")
                continue
            batch, first = data.inputs(key)
            cap, _ = geometry.from_da3(batch, first, key)
            dev = key in data.new
            ds, ident = key.split("_")
            z = data.z if dev else archives[ds]
            ids = range(5) if dev else data.r.scores[key]["frame_ids"]
            depths, intrinsics = sensor(z, ("val/" if dev else "test/")+ident, ids, first.shape)
            require(np.allclose(depths[0], first), "scale reference")
            rows.extend(write_p(root, cap, depths, intrinsics, "dev" if dev else "r1", refs, expected))
            if dev:
                write_dev(root, data, lab, cap, batch, depths, manifests)
            print("converted", key, flush=True)
    require(len(rows) == 95, "expected 15*5 + 10*2 choices")
    write(root / "checks" / "views.csv", rows)


if __name__ == "__main__":
    main()
