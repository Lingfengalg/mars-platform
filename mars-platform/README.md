> 此为历史版本说明。首次启动、路径和已知问题请以[仓库入口](../README.md)和[最新评审](../reviews/MARS-review-20261214/MARS-review.md)为准。禁止把示例模板作为实拍成绩。

# MARS 智能收纳平台基础应用框架（v0.3）

基于 2026-12-13 全组视觉实测、Colab 大范围压测与立项申请书核心下游需求搭建：

- **方向 A（点云重建与反查）**：主选 `DA3-LARGE-1.1 (use_ray_pose=True)`，商用备选 `VGGT-1B`，配 `stage_a_recon.py` 原图像素/掩码 ↔ 点图精确反查。
- **方向 B（分割与跨视角同号）**：主选 `GroundingDINO + SAM 2.1`（6 类精简词表 `box. bottle. can. bag. package. cup.`，`box_threshold=0.25`）+ `stage_b_segment.py` 2D 掩码投射 3D 点云同号（带掩码腐蚀与 2D 深度跳变防飞桥）。
- **方向 D（尺度标定）**：`stage_d_calibrate.py` 支持三臂 120×90×60 3D 标定与 A4 2D 基线，严格隔离标定边与独立验算边，三轴各向异性 `>2.5%` 自动告警。
- **几何转换（L2 + L2.5）**：`stage_geom_l2_l25.py` 实现三阶段滤波 + L2.5 自动柜体坐标系纠正（修正 31° 初始倾斜）与内壁平面拟合 + L2 向量化 OBB 六面中位数精修 + 圆柱对称补全背面。
- **方向 C（多模态物理属性）**：`stage_c_vlm.py` 复用 `prompt_P1_1_strict`，内置 3 次重复投票与硬规则后处理（自动修正推断字段错标与漏写 `unknown_reason`）。
- **OR-Tools CP-SAT 三维规划与 Running Buffers**：`stage_planner.py` 采用 `OR-Tools CP-SAT` 精确求解（27–32 ms 求得最优解），严格满足零碰撞、层高、向上开盖净空、上方禁叠、固定不可动物品锁位避让与重物下沉/高频靠前策略，并自动生成带桌面临时缓冲区的分步搬移顺序。
- **自然语言偏好规则引擎（草稿 → 确认生效）**：`stage_rules.py` 将中文口语收纳要求解析为可追溯草稿规则（`LLM_DRAFT`）并自动检测冲突，经用户点击确认（`USER_CONFIRMED`）后驱动 CP-SAT 实时重算。
- **三维工作台与离线真柜导入**：`frontend/` 采用纯本地 Three.js 0.187.0 渲染参数化柜体、真实 4090 D 点云叠加、原机位照片叠图核对、草稿箱人工审核与 SQLite 可撤回台账；`mars_core/ingest_real_scene.py` 支持将真机离线跑出的宿舍点云与卷尺真值一键导入工作台并生成毫米误差报告。

## 一键启动工作台

```powershell
cd mars-platform
.\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8088
```

浏览器打开：`http://127.0.0.1:8088`

## 离线一键导入真实宿舍实拍数据（`scene_real_v1`）

```powershell
cd mars-platform
.\.venv\Scripts\python.exe -m mars_core.ingest_real_scene `
  --scene-id scene_real_v1 `
  --title "真实宿舍柜格实测（DA3-LARGE-1.1）" `
  --gt-json docs\scene_real_v1_gt_template.json `
  --run-dir "C:\path\to\A_run_real_da3large" `
  --report-out data\scene_real_v1_error_report.json `
  --save-db
```

## 运行全链路测试（10/10）

```powershell
cd mars-platform
.\.venv\Scripts\pytest.exe -v
```
