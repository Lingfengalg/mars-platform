"""Optional CPU pixel track: A, B or D. No network, training, GPU or project installation."""
import argparse
import csv
import os
from collections import Counter, defaultdict
from pathlib import Path

os.environ.update(CUDA_VISIBLE_DEVICES="-1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
import numpy as np
from methods import candidates

HERE = Path(__file__).resolve().parent


def require(value, message):
    if not value:
        raise ValueError(message)


def arrays(path):
    with np.load(path, allow_pickle=False) as f:
        x = {k: f[k] for k in f.files}
    for a in x.values():
        a.flags.writeable = False
    return x


def input_metrics(x, role):
    valid = x["valid"]
    d = x["depth_mm"]
    q = np.percentile(d[valid], [10, 50, 90])
    conf = x["confidence"][valid]
    r = dict(valid_px=int(valid.sum()), depth50_mm=round(float(q[1]), 2),
             spread_mm=round(float(q[2]-q[0]), 2), conf50=round(float(np.median(conf)), 4))
    if role == "A":
        r.update(veto_px=int(x["veto"].sum()), region_px=int((valid & x["region"]).sum()))
    elif role == "B":
        r.update({name+"_count": len(x[name+"_views"]) for name in ("S0", "S2", "S3", "grid")})
    else:
        r["budget_px"] = int(x["available"].sum())
    return r


def score_a(x, answer, gt):
    z = gt["sensor_mm"]
    # No evaluation on view zero: it supplied scale.
    ok = (x["valid"] & x["region"])[1:] & (z > 0)
    err = np.abs(x["depth_mm"][1:] - z)
    kept = ok & answer[1:]
    return dict(comparable=int(ok.sum()), retained=int(kept.sum()),
                bad30=int((kept & (err > 30)).sum()), good10=int((kept & (err <= 10)).sum()))


def views(gt):
    h, w = map(int, gt["hw"])
    masks = np.unpackbits(gt["visible"], axis=1, count=h*w).reshape(-1, h, w).astype(bool)
    for lo, hi in zip(gt["offsets"][:-1], gt["offsets"][1:], strict=True):
        seen = masks[lo:hi]
        area = seen.sum(axis=(1, 2))
        valid = np.flatnonzero(area >= 80)
        hard = set(j for j in valid if 2*area[j] < gt["full_area"][lo+j])
        yield seen, area, valid, hard


def score_b(answer, labels):
    n = Counter(eligible=0, heavy=0, matched=0, heavy_hit=0, proposals=0, mixed=0)
    found = set()
    for i, (preds, (seen, area, valid, hard)) in enumerate(zip(answer, labels, strict=True)):
        n.update(eligible=len(valid), heavy=len(hard), proposals=len(preds))
        pairs = []
        for index, mask in enumerate(preds):
            size = int(mask.sum())
            if size < 40:
                continue
            majority = 0
            for j in valid:
                if area[j] > 2 * size:
                    continue
                shared = int(np.count_nonzero(seen[j] & mask))
                majority += int(2*shared > area[j])
                iou = shared / (area[j] + size - shared)
                if iou >= .50:
                    pairs.append((iou, index, j))
            n["mixed"] += int(majority >= 2)
        assigned = set()
        for _, index, j in sorted(pairs, reverse=True):
            if index not in assigned and (i, j) not in found:
                assigned.add(index)
                found.add((i, j))
                n.update(matched=1, heavy_hit=int(j in hard))
    return dict(n), found


def score_d(x, answer, labels):
    n = Counter(eligible=0, heavy=0, reachable=0, heavy_reachable=0,
                known_target_px=0, selected_px=int(answer.sum()), budget_px=int(x["available"].sum()))
    for mask, (seen, area, valid, hard) in zip(answer, labels, strict=True):
        n.update(eligible=len(valid), heavy=len(hard))
        n["known_target_px"] += int(np.count_nonzero(mask & seen[valid].any(axis=0)))
        for j in valid:
            if 2*np.count_nonzero(mask & seen[j]) >= area[j]:
                n.update(reachable=1, heavy_reachable=int(j in hard))
    return dict(n)


def validate(role, x, answer):
    if role == "B":
        require(len(answer) == len(x["valid"]), "missing view")
        for m in answer:
            require(isinstance(m, np.ndarray) and m.dtype == bool and m.ndim == 3
                    and m.shape[1:] == x["valid"].shape[1:], "expected Boolean N x H x W masks")
        return
    require(isinstance(answer, np.ndarray) and answer.dtype == bool and answer.shape == x["valid"].shape,
            "expected Boolean V x H x W mask")
    if role == "D":
        require(not (answer & ~x["valid"]).any(), "invalid depth in gate")
        require((answer.sum(axis=(1, 2)) <= x["available"].sum(axis=(1, 2))).all(), "over budget")


def evaluate(root, role):
    files = sorted((root / "inputs").glob("*.npz"))
    require([p.stem for p in files] == [f"hopeval_{i:06d}" for i in range(1, 11)],
            "expected the ten supplied development scenes")
    features, scores = [], []
    for path in files:
        x = arrays(path)
        scene = path.stem
        features.append(dict(scene=scene, **input_metrics(x, role)))
        # No scoring file or scene name is passed into the candidate method.
        choices = candidates(role, x)
        for answer in choices.values():
            validate(role, x, answer)
        gt = arrays(root / "scoring" / path.name)
        labels = list(views(gt)) if role != "A" else None
        if role == "B":
            _, original = score_b(choices["S0"], labels)
        for method, answer in choices.items():
            if role == "A":
                row = score_a(x, answer, gt)
            elif role == "B":
                row, hits = score_b(answer, labels)
                row.update(gained=len(hits-original), lost=len(original-hits))
            else:
                row = score_d(x, answer, labels)
            scores.append(dict(scene=scene, option=method, **row))
    return features, scores


def export(path, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=HERE)
    ap.add_argument("--role", choices=list("ABD"))
    ap.add_argument("--out", type=Path, help="new folder for result CSVs")
    args = ap.parse_args()
    role = args.role or (args.root/"ROLE.txt").read_text(encoding="utf-8").strip()
    features, scores = evaluate(args.root, role)
    totals = defaultdict(Counter)
    for row in scores:
        totals[row["option"]].update({k: v for k, v in row.items() if k not in ("scene", "option")})
    for method, values in totals.items():
        print(role, method, dict(values))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
        export(args.out/"features.csv", features)
        export(args.out/"scores.csv", scores)


if __name__ == "__main__":
    main()
