"""将已核对的合成点图和渲染掩码提升至 L2.5 柜体系。与实拍输入严格隔离。"""

import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

from .stage_geom_l2_l25 import run_l25_on_role_a_run


def _json_hash(data: dict) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


ASSISTANT = Path(__file__).resolve().parents[2] / "ai-storage-assistant"
ROLE_A = ASSISTANT / "role_a_recon"
CAPTURE = "dev_synthetic_cabinet"
RUNS = ("A_run_08_da3large_syn8", "A_run_02_vggt_syn8")
# c1f43e2：JSON 按规范化后的内容校验，避免换行差异；NPZ 校验原始字节。
A4_HASH = "c5b67aa2a84e24cd81f335cfe5462d3eeff87e6e6864cbd80eb02997cda3b034"
BUNDLES = {
    RUNS[0]: {
        "run_meta.json": "9b0f57bd5635a83d08fd1162e9b8bbc61e168363fa7bf5c13b925e7dab95802e",
        "preprocess_meta.json": "797ea3b996b2c54f13dbb451bccca777c3f36a56b3c10ea4f5a52561aa2b6570",
        "pointmaps.npz": "b6926e633859cc7ebb3c73d1f3192bc7497ea35c00d2698bb72af78202160eb7",
    },
    RUNS[1]: {
        "run_meta.json": "ec24058690fc446e2b3ebb765f9bdb13eae935519e7ee073d623e8a37f5690d9",
        "preprocess_meta.json": "bfacd7cb09bdf128a2de600065d5a5c416ec9ca4d1310a738fafe0fc010e5a01",
        "pointmaps.npz": "10ce7f076e7ecc7e89effd49f8e83b5a5301f9460d5f6f5d7a015a49c430179a",
    },
}


def _input_hash(path: Path) -> str:
    if path.suffix == ".json":
        return _json_hash(json.loads(path.read_text(encoding="utf-8")))
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_bundle(run_dir: Path) -> dict:
    if not run_dir.is_dir() or not all((run_dir / f).is_file() for f in BUNDLES[RUNS[0]]):
        raise ValueError("点云目录缺少 run_meta.json、preprocess_meta.json 或 pointmaps.npz，不回退手量")
    meta = json.loads((run_dir / "run_meta.json").read_text(encoding="utf-8"))
    if not isinstance(meta, dict) or meta.get("exp_id") not in RUNS:
        raise ValueError("仅支持仓内 DA3-LARGE 或 VGGT 合成八视角包")
    for name, expected in BUNDLES[meta["exp_id"]].items():
        if _input_hash(run_dir / name) != expected:
            raise ValueError(f"{name} 与采集批次不匹配")
    if _input_hash(ROLE_A / "data" / CAPTURE / "a4_endpoints_spec.json") != A4_HASH:
        raise ValueError("A4 标定端点与采集批次不匹配")
    return meta


def registered_samples(run_dir: Path, erode_px: int = 2):
    if erode_px not in (1, 2):
        raise ValueError("掩码必须内缩 1 或 2 px")
    meta = verify_bundle(run_dir)
    # 联调模块使用同级绝对导入，仅在这条可选路径上加载。
    old_path = sys.path.copy()
    try:
        sys.path.insert(0, str(ASSISTANT / "integration_lab"))
        import test_e2e_local_bridge as bridge

        result = run_l25_on_role_a_run(run_dir)
        bundle = bridge.p2m.RunPointmapBundle.load(run_dir)
    finally:
        sys.path[:] = old_path
    scale = result["scale_mm_per_unit"]
    if not math.isfinite(scale) or scale <= 0 or bundle.units != "relative":
        raise ValueError("标定或点图单位无效")
    cabinet = result["cab_fit_raw"]
    dim = cabinet["dimensions_mm"]
    rotation = cabinet["R_to_cab"]
    if not np.allclose(rotation @ rotation.T, np.eye(3), atol=1e-6) or np.linalg.det(rotation) <= 0:
        raise ValueError("柜体系变换不是右手正交旋转")
    shift = np.array([dim["inner_width_X"] / 2, 0, -dim["bottom_inner_Z"]])
    samples = {}
    # 渲染真值掩码和给定身份仅用于隔离几何，不读取物品登记表中的尺寸。
    for key, masks in bridge.render_exact_item_masks_640x480().items():
        if list(masks) != bundle.image_names or len(masks) != 8:
            raise ValueError("掩码视角和点图顺序不符")
        points, _, stats = bundle.masks_orig_to_3d(
            masks, erode_px=erode_px, conf_quantile=0.20, jump_max=28.0 / scale
        )
        if len(stats) != 8:
            raise ValueError("投射时丢失视角")
        xyz = bridge.l25.transform_points_to_cabinet_mm(
            points, scale, rotation, cabinet["t_to_cab"]
        ) + shift
        samples[key] = (xyz, stats)
    return meta, result, samples, shift, bridge
