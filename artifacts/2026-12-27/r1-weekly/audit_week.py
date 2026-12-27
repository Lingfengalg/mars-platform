"""Compare offline replays, PR tables and the two detail tables in A's Word report.
No application changes. Run only with local review copies, see RESULT.md.
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import median
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def check(ok, name):
    if not ok:
        raise ValueError(name)


def write(out, name, rows):
    with (out / name).open("x", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def tables(doc):
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with ZipFile(doc) as z:
        xml = ET.fromstring(z.read("word/document.xml"))
    return [[["".join(t.text or "" for t in c.iter(ns+"t")) for c in r.findall(ns+"tc")]
             for r in tb.findall(ns+"tr")] for tb in xml.iter(ns+"tbl")]


def audit_a(src, doc, out):
    a0 = {r["scene"]: r for r in read(src / "baseA/pose_depth.csv") if r["condition"] == "A0"}
    t = tables(doc)
    check(len(t) == 5 and len(t[1]) == 9 and len(t[3]) == 17, "A report version")
    records = []
    for r in t[1][1:]:
        name, band = r[:2]
        surface, conflict = (int(r[k].replace(",", "")) for k in (4, 6))
        kept, rate, delta = (float(r[k].rstrip("%")) for k in (5, 7, 8))
        check(abs(rate - 100*conflict/(surface+conflict)) <= 0.0051, name + " rate")
        passed = kept >= 95 and delta <= -20
        check((r[11] == "达标") == passed, name + " joint criteria")
        records.append(dict(scene=name, band_px=band, surface=surface, conflict=conflict,
                            rate_pct=rate, reported_change_pct=delta, reported_retained_pct=kept,
                            reported_both=int(passed), implied_reference_approx=round(100*surface/kept),
                            frozen_A0_surface=a0[name]["surface"], new_filter_replayed="no"))
    check(len({(r["scene"], r["band_px"]) for r in records}) == 8, "A duplicates")
    check(sum(r["reported_both"] for r in records) == 1, "A both")
    for band in ("1", "2"):
        sel = [r["reported_retained_pct"] for r in records if r["band_px"] == band]
        print("A", band, "median of reported rates (%)", median(sel))
    write(out, "a_edge_check.csv", records)
    rows = []
    for r in t[3][1:]:
        rows.append(dict(scene=r[0], condition=r[1], surface=int(r[4].replace(",", "")),
                         conflict_pct=float(r[5].rstrip("%")), alignment_warning=int(r[8] == "是")))
    check(len({(r["scene"], r["condition"]) for r in rows}) == 16, "K duplicates")
    check(sum(r["alignment_warning"] for r in rows) == 11, "K warnings")
    write(out, "a_intrinsics_check.csv", rows)


def key(r):
    return tuple(r[k] for k in ("scene", "view0", "gt_index0"))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--a-docx", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    root, out = args.workspace, args.out
    out.mkdir(parents=True, exist_ok=False)
    audit_a(root, args.a_docx, out)
    results = []

    def compare(reference, actual, subset=False):
        left, right = read(root / reference), read(root / actual)
        if subset:
            records = Counter(tuple(sorted(x.items())) for x in left)
            available = Counter(tuple(sorted(x.items())) for x in right)
            check(records <= available, reference)
        else:
            check(left == right, reference)
        results.append(dict(reference=reference, replay=actual, verified_rows=len(left),
                            match="subset" if subset else "exact_fields"))

    compare("15/baseline_stage_counts.csv", "baseB/stage_counts.csv")
    for f in ("cand_no_level19_summary", "gains_audit", "gains_audit_lost",
              "gains_audit_low_overlap", "gains_audit_redflags"):
        compare(f"15/{f}.csv", f"testB/{f}.csv")
    for f in ("calibration_cases", "per_view", "a4_control"):
        compare(f"14/{f}.csv", f"baseD/{f}.csv", True)
    compare("14/candidate_diagnostics.csv", "testD/candidate_diagnostics.csv")
    compare("14/candidate_diagnostics.csv", "testD19/candidate_diagnostics.csv", True)
    for f in ("edge_attribution", "leave_one_view", "two_source_comparison"):
        compare(f"16/{f}.csv", f"testP/{f}.csv")
    check(json.loads((root/"16/summary_stats.json").read_text("utf8")) ==
          json.loads((root/"testP/summary_stats.json").read_text("utf8")), "P summary")
    write(out, "table_checks.csv", results)
    observations = read(root / "baseB/observations.csv")
    index = {key(r): r for r in observations}
    check(len(index) == len(observations) == 1192, "B denominator")
    cases = read(root / "15/instance_errors.csv")
    check(len(cases) == 10 and all(index[key(r)][k] == v for r in cases
          for k, v in r.items() if k in index[key(r)]), "B ten cases")
    losses = [r for r in observations if int(r["segment_match_id"]) and not int(r["associate_match_id"])]
    gains = [r for r in observations if not int(r["segment_match_id"]) and int(r["associate_match_id"])]
    focus = {"hope_000041", "hope_000042", "ycbv_000049", "ycbv_000058"}
    small = {key(r) for r in losses if r["scene"] in focus}
    check(len(small) == 39 and small == {key(r) for r in read(root / "15/lost39_breakdown.csv")}, "39")
    check((len(losses), len(gains)) == (80, 21), "full B transitions")
    print("B: segment -> associate, lost", len(losses), "gained", len(gains))
    by_scene = []
    for name in sorted({r["scene"] for r in observations}):
        rows = [r for r in observations if r["scene"] == name]
        hits = {s: sum(int(x[s+"_match_id"]) > 0 for x in rows) for s in ("raw","segment","associate")}
        by_scene.append(dict(scene=name, eligible=len(rows), **hits, focus=int(name in focus),
                             gained=sum(x["scene"] == name for x in gains),
                             lost=sum(x["scene"] == name for x in losses)))
    write(out, "b_stage_transitions.csv", by_scene)
    plane = read(root / "testD19/candidate_diagnostics.csv")
    check(len(plane) == 19 and sum(int(r["baseline_pass"]) for r in plane) == 15, "D")
    changes = {r["scene"] for r in plane if r["baseline_pass"] != r["local_pass"]}
    check(changes == {"hope_000043", "hope_000045"}, "D score changes")
    write(out, "d_scores.csv", [{k:r[k] for k in ("scene","threshold","baseline_score","local_score",
                                                   "baseline_legal","baseline_inlier_fraction",
                                                   "baseline_pass","local_pass")} for r in plane])
    review = read(root / "baseP/review_cases.csv")
    check(len(review) == 31 and all(r["blocked"] == "1" and r["false_free"] == "NA" and
          r["confirmed_free_coverage"] == "NA" for r in review), "P guards")
    for a, b in [("baseP/review_cases.csv","16/review_cases.csv"), ("testP/edge_attribution.csv","16/edge_errors.csv")]:
        rows, copies = read(root/a), read(root/b)
        check(len(copies) == len(rows) and all(all(x.get("category" if k == "category_raw" else k) == v
                                                for k, v in r.items())
              for r,x in zip(rows, copies)), a + " submission")
    edges = read(root / "16/edge_errors.csv")
    check(all(r["manual_check"] == r["needs_review"] and r["reason"] == r["attribution"]
              for r in edges), "review flags (not human labels)")
    deltas = {(r["scene"], r["removed_view0"]):r for r in read(root / "16/review_cases.csv")}
    for row in read(root / "testP/leave_one_view.csv"):
        copy = deltas[row["scene"], row["removed_view0"]]
        check(all(copy.get(k) == v for k, v in row.items()), "leave-one deltas")
    summary = read(root / "cross2/joint_by_scene.csv")
    check(len(summary) == 40, "cross rows")
    pipeline = {(r["scene"],r["association"]):r for r in summary}
    for b in read(root / "testB/cand_no_level19_summary.csv"):
        for mode,prefix in (("base","base"),("cross_level","cand")):
            row = pipeline[b["scene"],mode]
            for k, src in [("matched","hits"),("heavy_hit","heavy_hit"),("heavy","heavy_total"),("visible","candidates")]:
                check(row[k] == b[prefix+"_"+src], b["scene"]+" "+mode+" "+k)
    write(out, "joint_by_scene.csv", summary)
    manifest = read(root / "baseE/split_manifest.csv")
    check(len(manifest) == 19 and all(r["train_allowed"] == "no" and r["blind_test"] == "no"
          and len(set(r["frame_ids"].split(";"))) == 8 for r in manifest), "split")
    write(out, "split_manifest.csv", manifest)
    print("OK", len(results), "table checks; 19 regression scenes; no independent acceptance")


if __name__ == "__main__":
    main()
