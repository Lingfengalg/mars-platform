"""
MARS 端到端一键流水线编排器：
串联 A（点云重建/反查）→ B（GroundingDINO+SAM2 6类词表与3D同号）→ D（三轴/A4标定）
→ 几何（三阶段滤波 + L2.5柜体参数化 + L2物品OBB）→ C（8字段属性3次投票+P1.1硬规则后处理）
→ 3D 约束收纳排布规划器。
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Literal

from .schemas import (
    CabinetL25Param,
    CameraSpec,
    CompartmentL25,
    ItemL2Geometry,
    PreferenceRule,
    ReconMetadata,
    SceneItem,
    SceneState,
)
from .stage_c_vlm import FIELDS, demo_attributes
from .scan_surface import reconstruct
from .synthetic_bundle import registered_samples
from .stage_d_calibrate import calibrate_from_a4_baseline, calibrate_from_tri_arm
from .stage_planner import compute_storage_plan

ROLE_A_OUTPUTS = Path(__file__).resolve().parents[2] / "ai-storage-assistant" / "role_a_recon" / "outputs"
SYN_IMG_DIR = ROLE_A_OUTPUTS.parent / "data" / "dev_synthetic_cabinet"


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _surface_items(samples: dict) -> list[SceneItem]:
    """由逐件投射点直接提面；仅身份、层归属、品类和颜色取自合成场景。"""
    labels = {
        "item_01_blue": ("蓝盒", "comp_01", "#2D6A9F"),
        "item_02_orange": ("橙盒", "comp_01", "#C96F32"),
        "item_03_green": ("绿盒", "comp_02", "#2F7A5B"),
        "item_04_yellow": ("黄盒", "comp_02", "#B88A28"),
    }
    items = []
    for key, (name, comp, color) in labels.items():
        iid = key.rsplit("_", 1)[0]
        xyz, stats = samples[key]
        geom = reconstruct(xyz, iid, comp, synthetic=True, resolution=36)
        geom.color_hex = color
        geom.view_point_counts = [s["points_kept"] for s in stats]
        attrs = demo_attributes({"fields": {
            "name": {"value": name}, "category": {"value": "合成盒"}, "shape": {"value": "长方体"},
            "no_stack_above": {"value": True}, "orientation_constraint": {"value": "必须直立"},
            "movable_or_open_direction": {"value": "无需开合"}, "stable_poses": {"value": ["直立"]},
        }})
        items.append(SceneItem(item_id=iid, geometry=geom, attributes=attrs))
    return items


def build_real_4090d_scene(
    model_choice: Literal["vggt", "da3large"] = "da3large",
    strategy: Literal["balanced", "compact", "easy_access"] = "balanced",
) -> SceneState:
    """回放历史模型输出；物品身份和掩码来自合成场景，不是本轮分割或 VLM 推理。"""
    t0 = time.perf_counter()
    if model_choice not in ("vggt", "da3large"):
        raise ValueError("未知合成柜回放")
    run_dir = ROLE_A_OUTPUTS / ("A_run_02_vggt_syn8" if model_choice == "vggt" else "A_run_08_da3large_syn8")
    scene_id = f"scene_4090d_{model_choice}"
    meta, l25_res, samples, _, _ = registered_samples(run_dir)
    model_label = meta["weights"].split("/")[-1]
    title = f"合成柜 · {model_label} 点云提面"
    desc = "8 视角历史模型点图，渲染真值掩码与已知身份。网格来自可见点，背面未知；A4 未独立标定 Z。"
    logs = [f"[回放] {run_dir.name}；未启动 GPU 或调用 VLM"]
    cab: CabinetL25Param = l25_res["cabinet"]
    c0 = cab.compartments[0]
    inner_h_total = round(cab.compartments[-1].shelf_z_top, 1)
    logs.append(
        f"[Stage A/Filter] 三阶段滤波完成：原始 {l25_res['raw_count']:,} 点 → 保留 {l25_res['filtered_count']:,} 点，合成暗像素代理剔除 {l25_res['sky_removed_pct']:.1f}%"
    )
    logs.append(
        f"[Stage L2.5] 自动纠正倾斜 {cab.tilt_corrected_deg:.1f}°，提取柜格内径 {c0.inner_width_x} × {c0.inner_depth_y} × {inner_h_total} mm"
    )

    # Role D 独立验算边（A4 标定 vs 真实柜格内径 880 / 320 / 710 mm）
    cal = calibrate_from_a4_baseline(
        a4_long_cloud=l25_res["a4_long_cloud"],
        a4_short_cloud=l25_res["a4_short_cloud"],
        independent_pred_gt_mm=[
            ("柜格内宽 (cabinet_01)", "X", 880.0, c0.inner_width_x),
            ("柜格内深 (cabinet_01)", "Y", 320.0, c0.inner_depth_y),
            ("柜格净高 (cabinet_01)", "Z", 710.0, inner_h_total),
        ],
    )
    logs.append(
        f"[Stage D] A4 标定系数 s={cal.scale_mm_per_unit:.2f} mm/u，独立验算平均相对误差 MRE={cal.mre_pct:.2f}%，合格率(≤2%)={cal.pass_rate_2pct:.1f}%"
    )

    items = _surface_items(samples)
    for item in items:
        item.geometry.capture_id = run_dir.name
        item.geometry.input_scale_mm_per_unit = cal.scale_mm_per_unit
    logs.append(f"[物品] {len(items)} 件，2 px 内缩 / 置信度下 20% / 跳变 28 mm，柜体系提面。属性为样例。")

    plan = compute_storage_plan(cab, items, strategy=strategy)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    logs.append(
        f"[Planner] 策略={strategy} 规划完成（耗时 {dt_ms:.0f} ms）：碰撞={plan.collision_count}，装入 {len(plan.placements)}/{len(items)} 件，高频前排比例 {plan.front_access_before_pct}% → {plan.front_access_after_pct}%"
    )

    cams = [
        CameraSpec(
            view_id="img_001",
            image_path="/api/assets/syn_img_001.jpg",
            orig_wh=(640, 480),
            model_wh=(518, 392) if model_choice == "vggt" else (504, 378),
            crop_xyxy_in_orig=(0.0, 0.0, 640.0, 480.0),
            cam_pos_cab_mm=(c0.inner_width_x * 0.52, -1350.0, 560.0),
            cam_target_cab_mm=(c0.inner_width_x * 0.5, c0.inner_depth_y * 0.5, inner_h_total * 0.48),
        )
    ]

    return SceneState(
        scene_id=scene_id, input_kind="synthetic_replay",
        title=title,
        description=desc,
        created_at=_now_iso(),
        recon=ReconMetadata(
            model_name=model_label,
            units="mm",
            use_ray_pose=meta.get("use_ray_pose"),
            n_views=8,
            n_points_raw=l25_res["raw_count"],
            n_points_filtered=l25_res["filtered_count"],
            sky_filter_removed_pct=l25_res["sky_removed_pct"],
            runtime_s=meta["elapsed_sec"],
            vram_gb=meta["peak_vram_gb"],
            source_run_dir=run_dir.name,
        ),
        calibration=cal,
        cabinet=cab,
        cameras=cams,
        items=items,
        plan=plan,
        pointcloud_preview=l25_res["pointcloud_preview"],
        pipeline_logs=logs,
    )


def build_dorm_35cm_triarm_scene(
    strategy: Literal["balanced", "compact", "easy_access"] = "balanced",
) -> SceneState:
    """双层柜教学示例。尺寸为储存时姿态，按压瓶含泵头完全弹起的高度。"""
    cab = CabinetL25Param(
        cabinet_id="cabinet_dorm_01",
        outer_width_x=490.0,
        outer_depth_y=330.0,
        outer_height_z=680.0,
        board_thickness_mm=20.0,
        tilt_corrected_deg=0,
        compartments=[
            CompartmentL25(
                comp_id="comp_01",
                label="下层主力格（高 320 mm）",
                inner_width_x=450.0,
                inner_depth_y=310.0,
                clear_height_z=320.0,
                shelf_z_bottom=0.0,
                shelf_z_top=320.0,
            ),
            CompartmentL25(
                comp_id="comp_02",
                label="上层轻量格（高 300 mm）",
                inner_width_x=450.0,
                inner_depth_y=310.0,
                clear_height_z=300.0,
                shelf_z_bottom=340.0,
                shelf_z_top=640.0,
            ),
        ],
    )

    # 仅演示标定输入，不是打印首件读数，不对模拟校验边评分。
    cal = calibrate_from_tri_arm(
        measured_xyz_mm=(119.9, 90.1, 60.0),
        cloud_xyz_units=(0.1498, 0.1121, 0.0752),
    )

    # 样例姿态为落板姿态，尺寸按该姿态的外包络登记。源字段不伪装成相机证据。
    raw_items = [
        ("item_01", (180.0, 145.0, 130.0), (130.0, 210.0, 65.0), "comp_01", "#1D6F8A", "high", "medium", True,
         ("带盖药品收纳盒", "收纳盒", "长方体", "向上开盖", True, "必须直立", ["直立"], "偏下")),
        ("item_02", (112.0, 86.0, 115.0), (345.0, 145.0, 57.5), "comp_01", "#D97742", "high", "light", True,
         ("敞口陶瓷马克杯", "水杯", "圆柱", "无需开合", True, "必须直立", ["直立"], "偏下")),
        ("item_03", (76.0, 76.0, 215.0), (260.0, 235.0, 107.5), "comp_01", "#3D7A5C", "medium", "medium", True,
         ("按压式清洁喷雾瓶", "日化瓶", "圆柱", "取出后使用", True, "不可倒置", ["直立"], "偏下")),
        ("item_04", (220.0, 165.0, 95.0), (150.0, 195.0, 387.5), "comp_02", "#51617A", "low", "heavy", True,
         ("硬壳专业教材", "书籍", "扁平", "无需开合", False, "可任意朝向", ["平躺"], "居中")),
        ("item_05", (170.0, 178.0, 86.0), (353.0, 190.0, 383.0), "comp_02", "#9A5B7A", "medium", "light", True,
         ("折叠吹风机（带电源线）", "小家电", "不规则", "无需开合", True, "可任意朝向", ["侧放"], None)),
        ("item_06", (120.0, 70.0, 60.0), (380.0, 265.0, 30.0), "comp_01", "#475569", "low", "medium", False,
         ("桌面理线插排盒", "电源插排", "长方体", "无需开合", True, "不可倒置", ["平躺"], "居中")),
    ]

    items: list[SceneItem] = []
    profiles = ["lidded_bin", "mug", "sprayer", "book", "dryer", "strip"]
    for spec, profile in zip(raw_items, profiles, strict=True):
        iid, dims, ctr, comp_id, hex_c, freq, wcls, is_movable, values = spec
        attrs = demo_attributes({"fields": {k: {"value": v} for k, v in zip(FIELDS, values, strict=True)}})
        items.append(
            SceneItem(
                item_id=iid,
                geometry=ItemL2Geometry(
                    item_id=iid,
                    dims_mm=dims,
                    center_before_mm=ctr,
                    comp_id_before=comp_id,
                    unreliable_axes=["X", "Y", "Z"],
                    open_side_clear=["front", "top"],
                    color_hex=hex_c,
                    access_frequency=freq,  # type: ignore[arg-type]
                    weight_class=wcls,  # type: ignore[arg-type]
                    point_count=0, profile=profile,
                    rest_pose={"book": "flat", "dryer": "side", "strip": "flat"}.get(profile, "upright"),
                ),
                attributes=attrs,
                movable=is_movable,
                review_status="draft",
                inventory_status="stored",
            )
        )

    default_rules = [
        PreferenceRule(
            rule_id="rule_dorm_fixed_01",
            raw_text="桌面理线插排盒接了电线固定不要动",
            target_item_id="item_06",
            target_label="桌面理线插排盒",
            constraint_type="IMMOBILE",
            hardness="HARD",
            source="USER_CONFIRMED",
            created_at=_now_iso(),
        )
    ]

    plan = compute_storage_plan(cab, items, strategy=strategy, rules=default_rules)
    logs = [
        "[演示] 六件物品均为参数示意，不是照片或模型推断；未执行 GPU、分割或 VLM。",
        "[尺寸] 按压瓶按泵头完全弹起的 215 mm 储存，取出使用；不额外计算按压行程。",
        f"[Planner] {plan.solver_backend}，装入 {len(plan.placements)}/{len(items)} 件。",
    ]
    return SceneState(
        scene_id="scene_dorm_35cm_triarm", input_kind="demo",
        title="宿舍双层柜 · 6 件参数模型",
        description="六件预设物品，外形与开盖距离为示意。可切换规划包络，或导入已对齐的单件点集。",
        created_at=_now_iso(),
        recon=ReconMetadata(model_name="参数演示 · 无视觉推理", units="mm", n_views=0),
        calibration=cal,
        cabinet=cab,
        items=items,
        rules=default_rules,
        plan=plan,
        pointcloud_preview=[],
        pipeline_logs=logs,
    )
