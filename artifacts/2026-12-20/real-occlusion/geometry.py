"""Benchmark-only D/L2.5. The phone path still requires its physical reference."""
from pathlib import Path
import sys
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/"mars-platform"))
from mars_vision.capture import Camera, Capture, Frame
from mars_vision.phone_geometry import unit


def table(eyes, axes, points):
    # Fixed-seed plane proposals; support must be observed from above.
    rng = np.random.default_rng(2416)
    if len(points) < 500:
        raise ValueError("too few depth observations")
    pts = points[rng.choice(len(points), min(len(points), 12000), replace=False)]
    a, b, c = pts[rng.integers(0, len(pts), (3, 512))]
    normals = np.cross(a-b, a-c)
    norms = np.linalg.norm(normals, axis=1)
    normals /= np.maximum(norms[:, None], 1e-8)
    offsets = (normals*a).sum(1)
    side = np.where(normals @ eyes.mean(0)-offsets >= 0, 1, -1)
    normals *= side[:, None]
    offsets *= side
    # A vertical wall behind the scene is not a work plane.
    ok = ((norms > 1500) & ((normals@eyes.T-offsets[:, None]).min(1) > 45)
          & (normals@(-axes[:, 1].mean(0)) > -.1))
    best = 0
    plane = None
    for i in np.flatnonzero(ok):
        z = pts@normals[i]-offsets[i]
        score = (np.abs(z) < 9).sum() - .22*(z < -35).sum()
        if score > best:
            plane, best = (normals[i], offsets[i]), score
    if plane is None or best < .055*len(pts):
        raise ValueError("no stable reference plane")
    normal, offset = plane
    for _ in range(2):
        support = pts[np.abs(pts@normal-offset) < 10]
        center = support.mean(0)
        new = np.linalg.svd(support-center, full_matrices=False)[2][-1]
        normal = new if new@normal > 0 else -new
        offset = normal@center
    if (eyes@normal-offset).min() < 30:
        raise ValueError("invalid support orientation")
    return normal, offset, round(len(support)/len(pts), 4)


def from_da3(batch, first_mm, name):
    rgb, raw, conf = batch["rgb"], batch["depth"], batch["conf"]
    h, w = raw.shape[1:]
    conf = conf.astype(float)
    good = (raw > 0) & np.isfinite(raw) & (conf > 0) & np.isfinite(conf)
    ref = good[0] & (first_mm > 0)
    if ref.sum() < 500:
        raise ValueError("not enough metric reference pixels")
    scale = float(np.median(first_mm[ref]/raw[0, ref]))
    if not 0 < scale < 1e9:
        raise ValueError("invalid scale")
    depths = np.where(good, raw*scale, 0)
    weights, centers, poses, scene, focal, target = [], [], [], [], [], []
    v, u = np.indices((h, w))
    for i, (k, ext) in enumerate(zip(batch["K"], batch["ext"])):
        if good[i].sum() < 1000:
            raise ValueError("too few valid pixels")
        low, high = np.percentile(conf[i][good[i]], [12, 90])
        wt = np.where(good[i], np.clip(.45+.55*(conf[i]-low)/max(high-low, 1e-7), 0, 1), 0)
        weights.append(wt.astype("f4"))
        rotation = ext[:3, :3].astype(float)
        if not np.allclose(rotation@rotation.T, np.eye(3), atol=.005) or np.linalg.det(rotation) < .99:
            raise ValueError("non-orthogonal camera")
        a, _, b = np.linalg.svd(rotation)
        rot = a @ b
        cam = Camera(-rot.T@ext[:3, 3]*scale, rot, np.array([k[0, 0], k[1, 1], k[0, 2], k[1, 2]]))
        centers.append(cam.eye_mm)
        poses.append(rot)
        focal.append(cam.intrinsics)
        pts = cam.eye_mm+cam.rays(u, v)*depths[i, ..., None]
        center = (abs(u-w/2) < w*.14) & (abs(v-h/2) < h*.14) & (wt >= .45)
        if center.any():
            target.append(np.median(pts[center], 0))
        scene.append(pts[wt >= .45][::13])
    if not target:
        raise ValueError("no central observations")
    up, level, support = table(np.array(centers), np.array(poses), np.vstack(scene))
    right = unit(poses[0][0]-up*(up@poses[0][0]))
    basis = np.stack([right, np.cross(up, right), up])
    origin = basis @ np.median(target, 0) - [600, 480, 0]
    origin[2] = level
    frames = []
    for i in range(len(rgb)):
        cam = Camera(basis@centers[i]-origin, poses[i]@basis.T, focal[i])
        frames.append(Frame(f"V{i+1:02}", cam, rgb[i], depths[i].astype("f4"), weights[i]))
    # Diagnostic band, not a verified independent dimension.
    cap = Capture(name, (1200, 960, 720), 16, scale, tuple(frames), 10).validate()
    return cap, support


def predictions(batch):
    masks, scores, names = batch["masks"], batch["scores"], batch["names"]
    result = [[] for _ in batch["rgb"]]
    h, w = batch["depth"].shape[1:]
    for i, view in enumerate(batch["views"]):
        result[view].append((str(names[i]), float(scores[i]), np.unpackbits(masks[i])[:h*w].reshape(h, w)>0))
    return result
