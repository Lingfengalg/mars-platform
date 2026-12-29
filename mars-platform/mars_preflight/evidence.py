"""只在冻结以后读验算数据。柜体与物品都按柜体系 X/Y/Z 占用包络比较。"""

from __future__ import annotations

import hashlib
import json
import math
from decimal import Decimal
from statistics import fmean
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from mars_core.stage_d_calibrate import calibrate_from_tri_arm

AXES = "XYZ"
NOMINAL_MM = (120, 90, 60)  # Z 从水平臂上表面起量，不含 10 mm 底座。
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
Length = Annotated[float, Field(gt=0)]
Triple = Annotated[list[Length], Field(min_length=3, max_length=3)]
Dimensions = Annotated[list[Length | None], Field(min_length=3, max_length=3)]
Boxes = Annotated[dict[Identifier, Dimensions], Field(min_length=1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class FirstPiece(Record):
    marker_id: Identifier
    units: Literal["mm"]
    cooled: bool
    flat: bool
    grooves_ok: bool
    readings_mm: dict[Literal["X", "Y", "Z"], Triple]


def inspect_marker(piece: FirstPiece) -> dict:
    """先验收打印件；每轴三次均值，判断前不舍入。超限不向 D 提供标定长度。"""
    if set(piece.readings_mm) != set(AXES):
        raise ValueError("X、Y、Z 必须各量三次")
    failed = [k for k in ("cooled", "flat", "grooves_ok") if not getattr(piece, k)]
    rows = {}
    for axis, nominal in zip(AXES, NOMINAL_MM):
        readings = piece.readings_mm[axis]
        mean = sum(Decimal(str(x)) for x in readings) / 3
        delta = mean - nominal
        if abs(delta) > Decimal("0.3"):
            failed.append(axis)
        rows[axis] = dict(mean_mm=float(mean), deviation_mm=float(delta), range_mm=max(readings) - min(readings))
    return {
        "marker_id": piece.marker_id,
        "status": "RECHECK" if failed else "ACCEPTED",
        "failed": failed,
        "axes": rows,
        "measured_xyz_mm": None if failed else [rows[a]["mean_mm"] for a in AXES],
        "z_reference": "水平臂上表面至柱顶，标称 60 mm",
    }


class Calibration(Record):
    method: Literal["a4_2d", "tri_arm_3d"]
    scale_mm_per_unit: Length
    edge_ids: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}\.[XYZ]$")]]
    first_piece: FirstPiece | None = None
    cloud_xyz_units: Triple | None = None

    def check(self) -> dict:
        expected = 2 if self.method == "a4_2d" else 3
        if len(self.edge_ids) != expected or len(set(self.edge_ids)) != expected:
            raise ValueError("标定边数量错误或重复")
        if self.method == "a4_2d":
            if self.first_piece is not None or self.cloud_xyz_units is not None:
                raise ValueError("A4 不接受三臂数据")
            return {"z_independently_calibrated": False, "anisotropy_alert": None}
        if self.first_piece is None or self.cloud_xyz_units is None:
            raise ValueError("三臂标定必须附合格首件记录及原始三轴点云长度")
        if self.edge_ids != [f"{self.first_piece.marker_id}.{a}" for a in AXES]:
            raise ValueError("三臂边与首件编号或轴序不符")
        measured = inspect_marker(self.first_piece)["measured_xyz_mm"]
        if measured is None or min(self.cloud_xyz_units) <= 1e-9:
            raise ValueError("首件未通过或三臂点云退化")
        d = calibrate_from_tri_arm(tuple(measured), tuple(self.cloud_xyz_units))
        # 兼容 D 的四位小数导出，不把已标成 mm 的边再次缩放。
        if d.scale_mm_per_unit <= 0 or not math.isclose(
            d.scale_mm_per_unit, self.scale_mm_per_unit, rel_tol=0, abs_tol=0.00005
        ):
            raise ValueError("显式尺度与三臂 D 标定结果不一致")
        return {"z_independently_calibrated": True, "anisotropy_alert": d.anisotropy_alert}


class Prediction(Record):
    capture_id: Identifier
    run_id: Identifier
    calibration: Calibration
    units: Literal["relative", "mm"]
    boxes: Boxes
    review_axes: dict[Identifier, list[Literal["X", "Y", "Z"]]] = Field(default_factory=dict)


class GroundTruth(Record):
    capture_id: Identifier
    units: Literal["mm"]
    boxes: Boxes


def digest(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def edge_ids(boxes: Boxes) -> set[str]:
    return {f"{key}.{axis}" for key in boxes for axis in AXES}


def freeze(pred: Prediction, *, replay: dict | None = None) -> dict:
    """不接收真值。保留原始预测与单位，复核、换算和比较均不回写原件。"""
    if set(pred.review_axes) - pred.boxes.keys():
        raise ValueError("待复核轴引用了不存在的物品")
    if edge_ids(pred.boxes).intersection(pred.calibration.edge_ids):
        raise ValueError("标定边不能作为预测目标")
    quality = pred.calibration.check()
    payload = {
        "schema": "mars.prediction.v1",
        "source": "external_declared" if replay is None else "synthetic_gt_masks_known_ids",
        "prediction": pred.model_dump(),
        "calibration_check": quality,
        "replay": replay,
    }
    return {"sha256": digest(payload), "payload": payload}


def _metrics(rows: list[dict]) -> dict:
    measured = [r for r in rows if r["error_mm"] is not None]
    errors = [r["error_mm"] for r in measured]
    relative = [r["relative_pct"] for r in measured]
    return {
        "expected": len(rows),
        "measured": len(measured),
        "missing": len(rows) - len(measured),
        "review": sum(r["review"] for r in rows),
        "mae_mm": fmean(map(abs, errors)) if errors else None,
        "mre_pct": fmean(relative) if relative else None,
        "max_underestimate_mm": max(0.0, -min(errors)) if errors else None,
        "pass_rate_2pct": 100 * sum(r["passed"] for r in measured) / len(measured) if measured else None,
    }


def evaluate(snapshot: dict, truth: GroundTruth) -> dict:
    """只比较明确匹配的边；遗漏不能隐身，未量和未预测不计为零误差。"""
    payload = snapshot.get("payload")
    if not isinstance(payload, dict) or snapshot.get("sha256") != digest(payload):
        raise ValueError("不是冻结快照或内容已变更")
    pred = Prediction.model_validate(payload.get("prediction"))
    if freeze(pred, replay=payload.get("replay")) != snapshot:
        raise ValueError("快照版本或标定记录不一致")
    if truth.capture_id != pred.capture_id:
        raise ValueError("预测与验算不属于同一采集批次")
    cal = pred.calibration
    if edge_ids(truth.boxes).intersection(cal.edge_ids):
        raise ValueError("验算边和标定边必须隔离")
    scale = cal.scale_mm_per_unit if pred.units == "relative" else 1.0
    rows = []
    for key, dims in sorted(truth.boxes.items()):
        for axis, gt, raw in zip(AXES, dims, pred.boxes.get(key, [None] * 3)):
            mm = raw * scale if raw is not None else None
            if mm is not None and (not math.isfinite(mm) or mm <= 0):
                raise ValueError("换算后的毫米长度无效")
            error = relative = passed = None
            reason = "missing_gt" if gt is None else "missing_prediction" if mm is None else None
            if reason is None:
                error = mm - gt
                relative = abs(error) / gt * 100
                if not math.isfinite(relative):
                    raise ValueError("相对误差超出范围")
                passed = relative <= 2.0 or math.isclose(relative, 2.0, abs_tol=1e-12, rel_tol=0)
            rows.append({
                "object": key, "axis": axis, "pred_mm": mm, "gt_mm": gt, "error_mm": error,
                "relative_pct": relative, "passed": passed, "reason": reason,
                "review": reason is not None or axis in pred.review_axes.get(key, []),
            })
    return {
        "capture_id": pred.capture_id, "run_id": pred.run_id,
        "source": payload["source"], "prediction_sha256": snapshot["sha256"],
        "truth_sha256": digest(truth.model_dump()), "units": "mm",
        "calibration_check": payload["calibration_check"],
        "cabinet": _metrics([r for r in rows if r["object"] == "cabinet"]),
        "items": _metrics([r for r in rows if r["object"] != "cabinet"]),
        "unmatched_predictions": sorted(pred.boxes.keys() - truth.boxes.keys()),
        "rows": rows,
    }


def manual(data: dict) -> dict:
    """只清点旧登记表，不读取预填预测、标定、相机或伪造 VLM 统计。"""
    cabinet = data.get("cabinet_gt_mm")
    items = data.get("items", [])
    if not isinstance(cabinet, dict) or not isinstance(items, list):
        raise ValueError("需要 cabinet_gt_mm 和物品数组")
    ids = set()
    dims = [[cabinet.get(k) for k in ("inner_width_x", "inner_depth_y", "inner_height_z")]]
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("物品格式错误")
        key = item.get("item_id")
        if not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError("物品 ID 缺失或重复")
        ids.add(key)
        dims.append(item.get("dims_mm"))
    for triple in dims:
        if not isinstance(triple, list) or len(triple) != 3 or any(
            type(x) not in (int, float) or not math.isfinite(x) or x <= 0 for x in triple
        ):
            raise ValueError("登记尺寸必须是三个正有限数")
    return {
        "source": "manual_or_template", "units": "mm", "cabinet_mm": dims[0], "item_count": len(items),
        "ignored_prediction": "cabinet_pred_mm" in data, "n_checks": 0, "mre_pct": None,
        "pass_rate_2pct": None, "reason": "手工登记或示例，不是独立预测；未执行推理或评分。",
    }
