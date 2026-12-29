"""Regression checks against R1 aggregates plus failure-path tests, standard library only."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from public_trial import TABLES, decisions, run, read, totals, score

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "r1-evidence-pilot" / "tables"
sys.path.insert(0, str(ROOT/"r1-weekly"))
import p_recheck


class StarterTests(unittest.TestCase):
    def test_a_sensor_split(self):
        refs = {(r["scene"], r["group"]): r for r in read(REF/"sensor_depth.csv")}
        for r in run("A"):
            if r["method"] != "veto":
                continue
            k = refs[r["scene"], "kept"]
            removed = refs[r["scene"], "removed"]
            self.assertEqual(r["comparable"], int(k["comparable"])+int(removed["comparable"]))
            self.assertEqual((r["retained"], r["bad30"], r["good10"]),
                             tuple(int(k[c]) for c in ("comparable", "over_30", "within_10")))
        a = totals(run("A"))["dev", "all"]
        self.assertEqual((a["comparable"], a["bad30"]), (2348715, 925301))

    def test_b_raw_not_associated(self):
        refs = {(r["scene"], r["variant"]): r for r in read(REF/"scale_results.csv")}
        for r in run("B"):
            if r["method"] not in ("S0", "S2", "S3"):
                continue
            b = refs[r["scene"], "frozen" if r["method"] == "S0" else r["method"]]
            self.assertEqual((r["eligible"], r["heavy"], r["matched"], r["heavy_hit"], r["proposals"]),
                             tuple(int(b[c]) for c in ("eligible", "heavy", "raw_hit", "raw_heavy", "raw_count")))

    def test_d_upper_bound(self):
        refs = {r["scene"]: r for r in read(REF/"coverage_bound.csv")}
        for r in run("D"):
            self.assertLessEqual(r["selected_px"], r["budget_px"])
            if r["method"] == "window":
                d = refs[r["scene"]]
                self.assertEqual(r["eligible"]-r["reachable"], int(d["capped"]))
                self.assertEqual(r["heavy"]-r["heavy_reachable"], int(d["capped_heavy"]))

    def test_p_frozen_reference(self):
        refs = {r["scene"]: r for r in read(REF/"sensor_views.csv")
                if r["target"] == "agreement" and r["intrinsics"] == "sensor_K"}
        rows = run("P")
        for r in rows:
            ref = refs[r["scene"]]
            if r["method"] == "geometry":
                self.assertEqual(int(ref["chosen0"]), int(r["option"]))
                self.assertEqual(int(ref["chosen"]), r["agreement_hits"])
            elif r["method"] == "next":
                self.assertEqual(int(ref["temporal"]), r["agreement_hits"])
        self.assertEqual(totals(rows)["dev", "geometry"]["agreement_hits"], 469)

    def test_e_sources_not_pooled(self):
        sums = totals(run("E"))
        for group, n, base, s2, s3, t3 in (("r1", 1594, 475, 602, 603, 598),
                                           ("dev", 920, 328, 419, 448, 445),
                                           ("icbin", 329, 64, 120, 104, 65),
                                           ("lmo", 58, 18, 19, 0, 17)):
            for k, m in zip(("frozen", "S2", "S3", "T3"), (base, s2, s3, t3), strict=True):
                self.assertEqual(sums[group, k]["eligible"], n)
                self.assertEqual(sums[group, k]["matched"], m)
        self.assertEqual(sums["r1", "frozen"]["refused"], 4)

    def test_prohibit_lookahead(self):
        f = read(TABLES/"P_features.csv")
        f[0]["agreement_hits"] = "0"
        with self.assertRaisesRegex(ValueError, "unexpected feature"):
            decisions("P", f)
        with patch("strategy.pick", return_value="invalid"), self.assertRaisesRegex(ValueError, "strategy"):
            run("B")

    def test_refuse_missing_scene_or_option(self):
        with self.assertRaisesRegex(ValueError, "scene set"):
            decisions("B", read(TABLES/"B_features.csv")[:-1])
        with self.assertRaisesRegex(ValueError, "score set"):
            score("P", decisions("P", read(TABLES/"P_features.csv")), read(TABLES/"P_scores.csv")[:-1])

    def test_previous_denominators(self):
        rows = p_recheck.read(p_recheck.HERE, "p_recheck")
        p_recheck.verify_totals(rows)
        removed = [r for r in rows if r["scene"] != "ycbv_000052"]
        with self.assertRaises(ValueError):
            p_recheck.verify_totals(removed)
        rows[0]["source_rows"] = str(int(rows[0]["source_rows"]) + 1)
        with self.assertRaises(ValueError):
            p_recheck.verify_totals(rows)


if __name__ == "__main__":
    unittest.main()
