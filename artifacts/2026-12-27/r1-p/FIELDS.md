# 字段说明（R1-P 首轮产物）

回应复核意见 5：`needs_review` 不是布尔列，取值是字符串 `"yes"` 或空字符串 `""`。
按 `== "yes"` 统计得 90；按布尔/整数读取会得到 0。

## edge_attribution.csv（705 行）

| 列 | 含义 | 取值 |
|---|---|---|
| `scene` | 场景 | `ycbv_000048` … `ycbv_000059`（12 个） |
| `view0` | 目标机位（零基） | 0–7 |
| `frame_id` | 真实帧号 | 整数 |
| `front` / `back` | 预测的 front / back 轨迹编号 | 整数 |
| `front_gt0` / `back_gt0` | 由其余 7 个机位投票得到的零基 GT 序号 | 整数或空（空 = 无可靠身份映射） |
| `support_px` | 该边的方向支持像素 | 40–11134 |
| `delta_mm` | 深度差 | 31.2–930.2 |
| `category_raw` | 基线 `edge_errors.csv` 的 category | `correct` / `unmapped` / `reverse` / `no_matching_annotation` |
| **`attribution`** | 本报告的互斥归因（顺序：前未映射→后未映射→两端未映射→正确→反向→无对应标注） | `front_only_unmapped` / `back_only_unmapped` / `both_unmapped` / `correct` / `reverse` / `no_matching_annotation` |
| `n_sources` | 该边出现的来源机位数（`source_support.csv` 去重） | 1–7 |
| `max_source_parallax_deg` | 来源机位两两**光轴夹角**的最大值 | 0（单来源）–178.9 |
| `sources` | 来源机位列表 | `0\|2\|5` 这种竖线分隔 |
| **`needs_review`** | 证据偏薄：`support_px ≤ 49` 或（单来源且 `support_px ≤ 59`） | **`"yes"` 或 `""`**；共 90 个 yes，其中 correct 3 |

## edge_errors.csv（705 行）

基线 `edge_errors.csv` 的 12 列原样保留，追加 `attribution` / `n_sources` / `max_source_parallax_deg` / `sources` / `needs_review`；
`manual_check` 填 `needs_review`，`reason` 填 `attribution`。

## two_source_comparison.csv（15 行）

`theta_deg`（5/10/15/20/30）、`bucket`（`single_source` / `multi_no_parallax` / `multi_parallax`）、
`n`、`correct`、`precision`、`recall_of_272`。

## leave_one_view.csv（18 行）

HOPE 41 与 YCB-V 49 各 9 行（1 条 `removed_view0=-1` 完整 + 8 条留一视角）。
列为 `review_cases` 原列 + 4 个 Δ 列（相对同场景 `-1` 行）。

## review_cases.csv（31 行）

- **15 行** `removed_view0=-1`：2 个复核场景 + 13 个其它场景各自的完整 8 视角行；
- **16 行** 留一视角：HOPE 41 与 YCB-V 49 各 8 条；
- 18 行带 Δ 列（= 上述 2 + 16），其它 13 行 Δ 为空。

> 18 行的是 `leave_one_view.csv`，不是 `review_cases.csv`。

## missed.csv（215 行）

`scene, view0, frame_id, front_gt0, back_gt0, front_obj, back_obj, reason`
`reason`：`unrecalled` 202、`no stable reference plane` 13。

## labelled_edges.csv（272 行）

`scene, view0, frame_id, front_gt0, back_gt0, front_obj, back_obj`，为标注方向边的全集。

## other7_map.csv（324 行）

`scene, view0, frame_id, track, gt_index0, bop_obj_id` —— 逐机位的 track↔GT 映射，用于复算
"标注边两端 GT 都被映射"的 174 条。

## source_support.csv（1854 行）

一条 (scene, view0, front, back, source_view0) 一行：
`source_frame`、`support_px`、`delta_p10_mm`、`delta_p50_mm`、`delta_p90_mm`。

## 复核口径提醒

- 视差是**光轴夹角**代理（`ext` 的 R 取 `Rᵀ[0,0,1]`），不是逐像素射线夹角；
- 条件精确率 57/60 = 95.0% 只在双端可映射子集成立，**不替代**全量 57/705 = 8.09%；
- 8.72% 规则（剔除单来源且 support_px≤59 的 51 条）为探索性假设，**不是**已验收默认行为。
