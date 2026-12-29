"""R1-P frozen audit. No inputs = public totals only; --baseline checks private joins."""
from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter, defaultdict
from math import isfinite
from pathlib import Path

HERE = Path(__file__).resolve().parent
TABLES = ("labelled_edges", "missed", "other7_map", "edge_errors",
          "source_support", "summary", "review_cases")
SCENES = tuple(f"ycbv_{i:06d}" for i in range(48, 60))
FOCUS = {"hope_000041", "ycbv_000049"}
FIELDS = ("predicted", "correct", "reverse", "no_matching_annotation",
          "both_missing", "back_only_missing", "front_only_missing",
          "labelled", "coverable", "unrecalled", "plane_rejected",
          "single_source", "source_rows", "support_px", "needs_review")
TOTAL = (705, 57, 1, 2, 340, 282, 23, 272, 174, 202, 13, 230, 1854, 300778, 90)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(folder, name):
    with (folder / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    check(rows and all(None not in r and None not in r.values() for r in rows), name)
    return rows


def view(r):
    return r["scene"], r["view0"], r["frame_id"]


def edge(r):
    return view(r) + (r["front"], r["back"])


def truth(r):
    return view(r) + (r["front_gt0"], r["back_gt0"])


def indexed(rows, key):
    data = {key(r): r for r in rows}
    check(len(data) == len(rows), "duplicate key")
    return data


def verify_totals(rows):
    by_scene = indexed(rows, lambda r: r["scene"])
    check(set(by_scene) == set(SCENES), "expected all 12 YCB-V scenes")
    sums = Counter()
    for name, row in by_scene.items():
        n = {k: int(row[k]) for k in FIELDS}
        check(min(n.values()) >= 0, name + " negative count")
        check(sum(n[k] for k in FIELDS[1:7]) == n["predicted"], name + " predicted")
        check(n["correct"] + n["unrecalled"] + n["plane_rejected"] == n["labelled"],
              name + " label partition")
        check(n["correct"] <= n["coverable"] <= n["labelled"], name + " coverage")
        check((n["plane_rejected"] == 13 and not n["predicted"] and not n["coverable"])
              if name == "ycbv_000052" else not n["plane_rejected"], name + " rejection")
        check(max(n["single_source"], n["needs_review"]) <= n["predicted"], name + " tags")
        extra = n["source_rows"] - n["single_source"]
        multi = n["predicted"] - n["single_source"]
        check(2 * multi <= extra <= 7 * multi and n["support_px"] >= 40 * n["predicted"],
              name + " source support")
        sums.update(n)
    check(tuple(sums[k] for k in FIELDS) == TOTAL, "changed R1 totals")


def review_rows(rows):
    for r in rows:
        check(r["blocked"] == "1" and r["false_free"] == r["confirmed_free_coverage"] == "NA",
              "unexpected physical evidence or unblocked scene")
    return indexed(rows, lambda r: (r["scene"], int(r["removed_view0"])))


def verify_reviews(rows, pr):
    all_rows = review_rows(rows)
    full = {k[0] for k in all_rows if k[1] == -1}
    expected = {(s, -1) for s in full} | {(s, v) for s in FOCUS for v in range(8)}
    check(len(full) == 15 and FOCUS <= full and set(all_rows) == expected, "15 full + 16 leave-one")
    if not pr:
        return
    for name in ("review_cases", "leave_one_view"):
        submitted = review_rows(read(pr, name))
        wanted = expected if name == "review_cases" else {k for k in expected if k[0] in FOCUS}
        check(set(submitted) == wanted, name + " controls")
        for k, row in submitted.items():
            check(all(row[f] == v for f, v in all_rows[k].items()), name + " frozen cells")
            for f in ("observed_surface", "conflict", "occluded_unseen", "unobserved"):
                change = int(row[f]) - int(all_rows[(k[0], -1)][f])
                expected_delta = str(change) if k[0] in FOCUS else ""
                check(row["d_" + f] == expected_delta, name + " change from full")


def recompute(base, pr=None):
    """Evaluate after prediction only. Return anonymized counters, never row-level labels."""
    data = {name: read(base, name) for name in TABLES}
    labels = indexed(data["labelled_edges"], truth)
    missed = indexed(data["missed"], truth)
    mapping = indexed(data["other7_map"], lambda r: view(r) + (r["track"],))
    visible = indexed(data["other7_map"], lambda r: view(r) + (r["gt_index0"],))
    edges = indexed(data["edge_errors"], edge)
    counts = {s: Counter() for s in SCENES}
    for k in labels:
        counts[k[0]]["labelled"] += 1
        counts[k[0]]["coverable"] += all(k[:3] + (obj,) in visible for obj in k[3:])
    for k, row in missed.items():
        check(k in labels and all(row[f] == v for f, v in labels[k].items()), "missed label")
        reason = {"unrecalled": "unrecalled", "no stable reference plane": "plane_rejected"}
        counts[k[0]][reason[row["reason"]]] += 1

    support = defaultdict(dict)
    for r in data["source_support"]:
        k, src = edge(r), r["source_view0"]
        check(k in edges and src != k[1] and src not in support[k] and 0 <= int(src) < 8,
              "source must be a different unique view of an existing prediction")
        q = [float(r[f"delta_p{i}_mm"]) for i in (10, 50, 90)]
        check(all(map(isfinite, q)) and q[0] <= q[1] <= q[2], "depth quantiles")
        pixels = int(r["support_px"])
        check(pixels > 0, "empty source")
        support[k][src] = pixels

    submitted = []
    if pr:
        for name in ("edge_errors", "edge_attribution"):
            sub = indexed(read(pr, name), edge)
            check(sub.keys() == edges.keys(), name + " predicted keys")
            submitted.append(sub)
    correct = set()
    for k, row in edges.items():
        n = counts[k[0]]
        n["predicted"] += 1
        fg, bg = truth(row)[3:]
        for obj, track in zip((fg, bg), k[3:]):
            check(mapping.get(k[:3] + (track,), {}).get("gt_index0", "") == obj, "other7_map")
        if not fg or not bg:
            raw = "unmapped"
            attr = "both_missing" if not fg and not bg else (
                "front_only_missing" if not fg else "back_only_missing")
        elif truth(row) in labels:
            raw = attr = "correct"
            correct.add(truth(row))
        elif k[:3] + (bg, fg) in labels:
            raw = attr = "reverse"
        else:
            raw = attr = "no_matching_annotation"
        check(row["category"] == raw, "edge direction")
        n[attr] += 1
        sources = support[k]
        px = sum(sources.values())
        check(px == int(row["support_px"]) and px >= 40, "per-edge support")
        n["support_px"] += px
        n["source_rows"] += len(sources)
        n["single_source"] += len(sources) == 1
        flag = px <= 49 or (len(sources) == 1 and px <= 59)
        n["needs_review"] += flag
        for sub in submitted:
            s = sub[k]
            check(truth(s) == truth(row) and s["support_px"] == row["support_px"]
                  and s["delta_mm"] == row["delta_mm"], "submitted evidence")
            check(s.get("category_raw", s.get("category")) == raw
                  and s["attribution"] == attr.replace("_missing", "_unmapped"), "attribution")
            check(int(s["n_sources"]) == len(sources)
                  and s["sources"].split("|") == sorted(sources), "source list")
            tag = "yes" if flag else ""
            check(s["needs_review"] == tag and s.get("manual_check", tag) == tag, "review tag")

    check(set(labels) - correct == set(missed), "missed must be the exact labelled complement")
    summary = indexed(data["summary"], lambda r: r["scene"])
    check(set(summary) == set(counts), "summary scene list")
    for scene, n in counts.items():
        unmapped = sum(n[k] for k in FIELDS[4:7])
        for f in ("predicted", "labelled", "correct", "reverse", "unmapped", "no_matching_annotation"):
            check(int(summary[scene][f]) == (unmapped if f == "unmapped" else n[f]), "summary")
    verify_reviews(data["review_cases"], pr)
    rows = [{"scene": s, **{f: str(counts[s][f]) for f in FIELDS}} for s in SCENES]
    verify_totals(rows)
    return rows


def fingerprints(folder):
    return [{"file": name + ".csv",
             "sha256": hashlib.sha256((folder / (name + ".csv")).read_bytes()).hexdigest()}
            for name in TABLES]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="R1-P baseline or a full 19-scene CPU replay")
    parser.add_argument("--pr16", type=Path, help="optional directory containing the PR #16 tables")
    args = parser.parse_args()
    if args.pr16 and not args.baseline:
        parser.error("--pr16 requires --baseline")
    public = read(HERE, "p_recheck")
    verify_totals(public)
    print("Public summary OK: 57/705, 57/272, 57/174 conditional; missed=202+13; sources=1854.")
    if args.baseline:
        check(fingerprints(args.baseline) == read(HERE, "p_fingerprints"), "frozen file SHA-256")
        check(recompute(args.baseline, args.pr16) == public, "controlled and public counts differ")
        print("Controlled joins OK: labels, mapping, source pixels, 15+16 protected checks.")
        if args.pr16:
            print("PR #16 OK: 705 edge rows, 90 pending flags, 31 review and 18 focus rows.")
    else:
        print("Aggregate-only mode: no private input, no edge-level or PR verification.")


if __name__ == "__main__":
    main()
