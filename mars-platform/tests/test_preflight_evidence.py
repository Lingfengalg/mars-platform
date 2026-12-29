"""D01–07、V02：输入分离、首件边界、点云回放及两个拟合器的真实回归。"""

import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
from pydantic import ValidationError

from mars_preflight.__main__ import read
from mars_preflight.evidence import (
    Calibration, FirstPiece, GroundTruth, Prediction, evaluate, freeze, inspect_marker, manual,
)
from mars_preflight.replay import ROLE_A, RUNS, fit_envelope, replay, verify_bundle

APP = Path(__file__).resolve().parents[1]
TEMPLATE = APP / "docs/scene_real_v1_gt_template.json"
TRUTH = APP / "mars_preflight/examples/synthetic_truth.json"


def marker():
    return FirstPiece(
        marker_id="tri", units="mm", cooled=True, flat=True, grooves_ok=True,
        readings_mm={"X": [120.2, 120.3, 120.4], "Y": [89.7] * 3, "Z": [60] * 3},
    )


def prediction(units="mm", dims=None, scale=500):
    return Prediction(
        capture_id="c01", run_id="r01", units=units, boxes={"cabinet": dims or [450, 310, 350]},
        calibration=Calibration(method="a4_2d", scale_mm_per_unit=scale, edge_ids=["a4.X", "a4.Y"]),
    )


def truth():
    return GroundTruth(capture_id="c01", units="mm", boxes={"cabinet": [450, 310, 350]})


def cli(tmp_path, *args):
    db = tmp_path / "must-not-exist.sqlite"
    run = subprocess.run(
        [sys.executable, "-B", "-m", "mars_preflight", *map(str, args)], cwd=APP,
        capture_output=True, encoding="utf-8", env={**os.environ, "MARS_DB_PATH": str(db), "PYTHONUTF8": "1"},
    )
    assert not db.exists() and "Traceback" not in run.stderr, run.stderr
    return run


def test_d01_d02_legacy_template_never_scores(tmp_path):
    data = read(TEMPLATE)
    for present in (True, False):
        if not present:
            del data["cabinet_pred_mm"]
        report = manual(data)
        assert report["ignored_prediction"] == present and report["n_checks"] == 0
        assert report["mre_pct"] is None and report["pass_rate_2pct"] is None
        with pytest.raises(ValidationError):
            Prediction.model_validate(data)
    assert cli(tmp_path, "freeze", "--input", TEMPLATE).returncode == 2
    assert cli(tmp_path, "manual", "--input", TEMPLATE, "--run-dir", tmp_path).returncode == 2


def test_d03_wrong_dir_or_mix_and_match_fails_before_writes(tmp_path):
    output = tmp_path / "absent.json"
    assert cli(tmp_path, "replay", "--run-dir", tmp_path / "missing", "--out", output).returncode == 2
    assert not output.exists()
    for name in ("run_meta.json", "preprocess_meta.json", "pointmaps.npz"):
        (tmp_path / name).write_bytes(b"other" if name.endswith(".npz") else
                                      (ROLE_A / "outputs" / RUNS[0] / name).read_bytes())
    with pytest.raises(ValueError, match="pointmaps.npz"):
        verify_bundle(tmp_path)


@pytest.mark.parametrize("scale", [500, 1000, 1573.49])
@pytest.mark.parametrize("units", ["mm", "relative"])
def test_d04_only_scale_raw_units_once(scale, units):
    gt = truth()
    dims = [v / scale for v in gt.boxes["cabinet"]] if units == "relative" else None
    report = evaluate(freeze(prediction(units, dims, scale)), gt)
    assert report["cabinet"]["mre_pct"] == pytest.approx(0)
    assert report["cabinet"]["measured"] == 3
    assert report["calibration_check"]["z_independently_calibrated"] is False
    assert report["items"]["mre_pct"] is None


def test_accept_at_tolerance_use_measured_means_not_nominal():
    sample = marker()
    report = inspect_marker(sample)
    assert report["status"] == "ACCEPTED" and report["measured_xyz_mm"] == [120.3, 89.7, 60]
    p = prediction()
    p.calibration = Calibration(
        method="tri_arm_3d", scale_mm_per_unit=500, first_piece=sample,
        edge_ids=["tri.X", "tri.Y", "tri.Z"], cloud_xyz_units=[0.2406, 0.1794, 0.12],
    )
    score = evaluate(freeze(p), truth())
    assert score["cabinet"]["mre_pct"] == 0
    assert score["calibration_check"] == {"z_independently_calibrated": True, "anisotropy_alert": False}
    p.calibration.scale_mm_per_unit = 1000
    with pytest.raises(ValueError, match="尺度"):
        freeze(p)


@pytest.mark.parametrize("problem", ["cooled", "flat", "grooves_ok", "Z", "X"])
def test_recheck_is_not_a_calibration(problem):
    sample = marker()
    if problem == "Z":
        sample.readings_mm["Z"] = [70] * 3
    elif problem == "X":
        sample.readings_mm["X"][2] = 120.401
    else:
        setattr(sample, problem, False)
    result = inspect_marker(sample)
    assert result["measured_xyz_mm"] is None and result["failed"] == [problem]


@pytest.mark.parametrize("bad", [True, "120", 0, -1, float("inf"), float("nan")])
def test_strict_scale_and_length(bad):
    with pytest.raises(ValidationError):
        prediction(scale=bad)
    with pytest.raises(ValidationError):
        prediction(dims=[bad, 2, 3])


def test_batch_mismatch_reused_edges_and_unmatched_objects():
    p = prediction()
    snapshot, gt = freeze(p), truth()
    gt.capture_id = "other"
    with pytest.raises(ValueError, match="批次"):
        evaluate(snapshot, gt)
    gt = truth()
    gt.boxes["a4"] = [210, 297, None]
    with pytest.raises(ValueError, match="隔离"):
        evaluate(snapshot, gt)
    p.calibration.edge_ids[0] = "cabinet.Y"
    with pytest.raises(ValueError, match="标定边"):
        freeze(p)
    gt = truth()
    gt.boxes = {"box01": [100, 200, 300]}
    result = evaluate(snapshot, gt)
    assert result["unmatched_predictions"] == ["cabinet"]
    assert result["items"]["missing"] == 3 and result["items"]["pass_rate_2pct"] is None


def test_only_score_available_axes_and_record_risk():
    p = prediction(dims=[441, None, 350])
    gt = truth()
    gt.boxes["cabinet"][2] = None
    result = evaluate(freeze(p), gt)
    assert result["cabinet"]["pass_rate_2pct"] == 100 and result["cabinet"]["measured"] == 1
    assert result["cabinet"]["max_underestimate_mm"] == 9
    assert [row["reason"] for row in result["rows"]] == [None, "missing_prediction", "missing_gt"]


def test_cli_prediction_is_frozen_and_truth_cannot_change_it(tmp_path):
    src, snap, gt = [tmp_path / name for name in ("pred.json", "frozen.json", "truth.json")]
    src.write_text(prediction().model_dump_json(), encoding="utf-8")
    assert cli(tmp_path, "freeze", "--input", src, "--out", snap).returncode == 0
    before = snap.read_bytes()
    assert cli(tmp_path, "freeze", "--input", src, "--out", snap).returncode == 2
    for width in (450, 470):
        value = truth()
        value.boxes["cabinet"][0] = width
        gt.write_text(value.model_dump_json(), encoding="utf-8")
        run = cli(tmp_path, "evaluate", "--snapshot", snap, "--truth", gt)
        assert run.returncode == 0
        assert json.loads(run.stdout)["rows"][0]["error_mm"] == 450 - width
        assert snap.read_bytes() == before
    changed = read(snap)
    changed["payload"]["prediction"]["boxes"]["cabinet"][0] += 1
    with pytest.raises(ValueError, match="变更"):
        evaluate(changed, truth())


def test_duplicate_keys_and_blank_templates_rejected(tmp_path):
    inp = tmp_path / "dup.json"
    inp.write_text('{"units":"mm","units":"relative"}', encoding="utf-8")
    with pytest.raises(ValueError, match="重复"):
        read(inp)
    assert cli(tmp_path, "marker", "--input", TRUTH.with_name("marker_blank.json")).returncode == 2
    assert cli(tmp_path, "freeze", "--input", TRUTH.with_name("prediction_blank.json")).returncode == 2


def test_v02_one_face_is_unmeasurable_including_rotated_plane():
    x, z = np.meshgrid(np.arange(0, 181, 2), np.arange(0, 121, 2))
    for y in (0 * x, 0.35 * x):
        dims, axes, info = fit_envelope(np.column_stack([x.ravel(), y.ravel(), z.ravel()]), "app", None)
        assert dims == [None] * 3 and "Y" in axes and info["reason"] == "degenerate_or_thin"


@pytest.mark.parametrize("run_id,fit,mre,mae", [
    (RUNS[0], "lab", 0.28, 14.11),
    (RUNS[0], "app", 0.28, 27.76),
    (RUNS[1], "app", 0.44, 32.92),
    (RUNS[1], "lab", 0.44, 9.98),
])
def test_d05_to_d07_regression_real_pointmaps_synthetic_masks(run_id, fit, mre, mae):
    snapshot = replay(ROLE_A / "outputs" / run_id, fit=fit)
    gt = GroundTruth.model_validate(read(TRUTH))
    actual = evaluate(snapshot, gt)
    assert actual["source"] == "synthetic_gt_masks_known_ids"
    assert actual["cabinet"]["mre_pct"] == pytest.approx(mre, abs=0.01)
    assert actual["items"]["mae_mm"] == pytest.approx(mae, abs=0.1)
    assert actual["items"]["measured"] == 12
    evidence = snapshot["payload"]["replay"]["items"]
    assert len(evidence) == 4 and all(x["points"] > 0 and len(x["views"]) == 8 for x in evidence.values())
    gt.boxes["item_01_blue"][0] += 37
    changed = evaluate(snapshot, gt)
    assert [r["pred_mm"] for r in changed["rows"]] == [r["pred_mm"] for r in actual["rows"]]
    assert changed["items"]["mae_mm"] != actual["items"]["mae_mm"]
