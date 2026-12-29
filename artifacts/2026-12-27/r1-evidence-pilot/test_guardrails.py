"""Regression checks use only aggregated real results. Tampering tests modify in-memory copies."""
import contextlib
import csv
from copy import deepcopy
import io
from pathlib import Path
import unittest
from audit_tables import add, audit, one, subset


class TableChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw={}
        for p in Path(__file__).with_name("tables").glob("*.csv"):
            with p.open(encoding="utf-8-sig",newline="") as stream:
                cls.raw[p.stem]=list(csv.DictReader(stream))

    def test_frozen_tables(self):
        with contextlib.redirect_stdout(io.StringIO()):
            audit(self.raw)

    def test_silent_revisions_are_rejected(self):
        edits=[
            ("scale_results",dict(scene="ALL",split="r1",variant="S2"),"matched","603"),
            ("scale_control",dict(scene="hope_000041"),"same_scores","0"),
            ("extra_refusal",dict(scene="icbin_000003",variant="frozen"),"refusal","none"),
            ("mapped_directions",dict(scene="ycbv_000052",variant="S2"),"labelled","0"),
            ("a_visibility",dict(scene="ycbv_000057",group="raw"),"guarded_new_clear","14023"),
            ("a_visibility",dict(scene="ycbv_000057",group="raw"),"guarded_blocked","0"),
            ("spatial",dict(scene="hopeval_000004",mode="D1"),"placement_allowed","yes"),
            ("sensor_views",dict(scene="hopeval_000008",target="agreement",intrinsics="sensor_K"),
             "chosen0","3"),
        ]
        for table,filters,key,value in edits:
            with self.subTest(table=table,key=key):
                data=dict(self.raw)
                data[table]=deepcopy(data[table])
                entry=one(data[table],**filters)
                self.assertNotEqual(entry[key],value)
                entry[key]=value
                with self.assertRaises(ValueError),contextlib.redirect_stdout(io.StringIO()):
                    audit(data)

    def test_unmatched_objects_are_not_free_space(self):
        raw=subset(self.raw["a_visibility"],group="raw",split="r1")
        self.assertEqual(len(raw),15)
        self.assertEqual(add(raw,"blocked0"),15)
        self.assertEqual(add(raw,"guarded_blocked"),15)
        self.assertEqual(add(raw,"guarded_clear"),0)
        self.assertEqual(add(raw,"new_clear_voxels"),14023)
        for row in self.raw["p_view_choice"]:
            self.assertEqual(row["free_space_ground_truth"],"NA")

    def test_losses_and_overlaps(self):
        lost=subset(self.raw["s2_cases"],event="loss")
        self.assertEqual((len(lost),add(lost,"T3_hit")),(10,9))
        self.assertEqual({(r["frame"],r["gt0"]) for r in lost if r["split"]=="r1"},
                         {("8","13"),("24","11")})
        for row in self.raw["overlap_alerts"]:
            before=list(map(int,row["old_pixels"].split(";")))
            after=list(map(int,row["overlap_pixels"].split(";")))
            self.assertEqual(len(before),len(after))
            self.assertTrue(all(0<n<=m for m,n in zip(before,after)))
            self.assertEqual(int(row["two_majorities"]),int(sum(2*n>=m for m,n in zip(before,after))>=2))
            self.assertEqual(row["manual_result"],"NA")

    def test_cropped_targets(self):
        rows=subset(self.raw["coverage_exclusions"],scene="hopeval_000004")
        self.assertEqual((len(rows),add(rows,"heavy"),add(rows,"raw_hit")),(80,15,35))
        self.assertEqual(len(subset(rows,dominant="below")),57)
        self.assertEqual(len(subset(rows,dominant="floor_band")),23)
        for r in self.raw["coverage_bound"]:
            items=subset(self.raw["coverage_exclusions"],scene=r["scene"])
            self.assertEqual(len(items),int(r["capped"]))
            self.assertEqual(add(items,"heavy"),int(r["capped_heavy"]))
            self.assertEqual(add(items,"raw_hit"),int(r["raw_capped"]))

    def test_sensor_counterexample(self):
        sensor=subset(self.raw["sensor_views"],split="dev",intrinsics="sensor_K",target="agreement")
        self.assertEqual((add(sensor,"temporal"),add(sensor,"chosen")),(747,469))
        self.assertEqual((one(sensor,scene="hopeval_000008")["temporal"],
                          one(sensor,scene="hopeval_000008")["chosen"]),("296","25"))


if __name__=="__main__":
    unittest.main()
