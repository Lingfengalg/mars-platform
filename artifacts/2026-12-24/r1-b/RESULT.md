# R1-B 重遮挡分件与跨机位身份保持：首轮单变量对照（去掉 `_edges` 的 level 限制）

- 日期 / 人员 / 关联 Issue：2026-12-24 / 杜晟铭（@Pod-du，复核：杨士杰）/ #9
- 输入类型：公开实拍预测冻结包（R1B-19，BOP HOPEv2 + YCB-V）；CPU 离线回放；非合成、非手机 A4 实测
- 基线版本 / 数据批次 / 模型参数 / 代码变更：
  - 基线版本 `d015e24427321a7aa7c8d4bb7d15a3fb8cc23fa6`；冻结包 R1B-19（2026-12-22，由统筹 #12 提供）
  - 原系统：DA3-LARGE-1.1（`use_ray_pose=True`，448）+ Mask R-CNN v2；首帧传感器深度定标；HOPEv2 7 组 + YCB-V 12 组，每组 8 视角，共 152 帧、1594 次合格观测；其中 4 个工作面拒绝组（HOPE 43/44/45、YCB-V 52；402 次观测、28 次重遮挡）按 0 命中计入全量分母
  - 本次实验未调用 GPU、未重跑任何模型；只读冻结包内 `pred/ reference/ stages/ scoring_only/` 与 `scores.json`、`frames19.csv`
  - **代码变更（唯一）**：`mars-platform/mars_vision/identity.py` 的 `_edges()` 原 `if a.frame == b.frame or a.level != b.level: continue` 改为 `if a.frame == b.frame: continue`；其余 fragments / `_overlaps` / `_resolve` / 阈值 / 掩码 / 后处理均未改动

- 可共享的交付路径与说明：`artifacts/2026-12-24/r1-b/`
  - `instance_errors.csv`：10 个失败观测的复核表（含 `diagnosis`、`evidence`）
  - `lost39_breakdown.csv`：39 条 segment→associate 丢失的逐条拆解
  - `cand_no_level19_summary.csv`：19 组逐场景 基线 vs 候选（命中 / 重遮挡 / 候选数）
  - `frozen_id_mapping.csv`：基线 associate 的冻结编号映射（给 #11）：scene × view × track_id → pixels、来源 segment 编号
  - `baseline_stage_counts.csv`：包内基线逐视角阶段计数（原样复制）
  - `scripts/cand_no_level19.py`：全量候选对照与重算脚本；`scripts/cand_no_level.py`：四组对照；`scripts/inspect_split.py`：分片/投票诊断
  - `10-cases-review.csv`：原始 10 例复核表（含 question 列）

- 复现命令、环境、输入来源：
  - 输入：R1B-19.zip（173 MB，2026-12-22 由统筹 #12 提供），解压至 `~/r1b/R1B-19`；R1B-4.zip 解压至 `~/r1b/R1B-4`
  - 环境：Python 3.11.7（`~/mars/venv`），NumPy 2.4.6，OpenCV 5.1.0
  - 基线校验：
    ```
    cd ~/r1b/R1B-4 && python -B -X utf8 replay.py --verify
    cd ~/r1b/R1B-4 && python -B -X utf8 replay.py --focus --out check-4
    ```
    输出 `SHA-256 OK: 4 frozen NPZ, 43 files / d015e24`、四组 `pixel + score OK`；raw 189/502（重遮挡 2/64）、segment 252/502（5/64）、associate 223/502（4/64）
  - 诊断复算：
    ```
    cd ~/r1b/R1B-4 && python -B -X utf8 ~/r1b/work/inspect_split.py --all
    ```
    两个场景均 `reproduce associate == stages/associate: True`
  - 全量候选对照（本次结论）：
    ```
    cd ~/r1b/R1B-19 && python -B -X utf8 ~/r1b/work/cand_no_level19.py
    ```
    脚本以 monkeypatch 方式仅替换 `identity._edges`，重算后按 `replay.matches` 口径（可见 ≥80 px、IoU ≥0.50、降序一对一、平手按 ident/GT 序号）逐视角评分；基线直接从 `stages/associate` 读并复现官方 475/1594、9/155、2633

- 验证结果与分母（通过 / 失败 / 未执行，分别写）

  **通过（全量 19 组，1594 次合格观测；重遮挡 155 次）**

  | 指标 | 基线 associate | 候选（仅去 level 限制） | 候选目标 | 判定 |
  |---|---:|---:|---|---|
  | 全体命中 | 475 / 1594（29.80%） | **521 / 1594（32.69%，+46）** | ≥ 475 / 1594 | 通过 |
  | 重遮挡命中 | 9 / 155（5.81%） | **10 / 155（6.45%，+1）** | > 9 / 155 | 通过（刚过线） |
  | 可见候选数 | 2,633 | **2,340（−293）** | — | — |
  | 匹配精确率（命中/候选） | 18.04% | **22.27%** | ≥ 475 / 2,633（18.04%） | 通过 |

  **四组子集（R1B-4：HOPE 41/42、YCB-V 49/58，502 次合格观测、重遮挡 64 次）**

  | 指标 | 基线 | 候选 |
  |---|---:|---:|
  | 命中 | 223 / 502 | 242 / 502（+19） |
  | 重遮挡命中 | 4 / 64 | 4 / 64（不变） |
  | 候选数 | 890 | 783 |

  逐场景命中变化（全量）：HOPE41 +5、HOPE42 +14、HOPE46 +10、YCB-V 51 +5、YCB-V 53 +6、YCB-V 55 +5、YCB-V 59 +1；其余 11 组为 0；**无场景下降**。其中 YCB-V 59 重遮挡 0/1 → 1/1，其余重遮挡命中不变。

  **失败 / 未通过**：无候选相对基线的场景退化；重遮挡提升仅 +1（10/155），仍远低于实用水平。

  **未执行**：未重跑 DA3 / Mask R-CNN / 新分割模型（无 GPU 推理）；未在未参与调参的独立手机采集上验证；未做微调；未重打分方向（属 #11）；未把候选写入原封存目录（候选只在独立脚本/独立输出中重算）。

- 根因诊断（为什么 39 条 segment→associate 丢失）

  1. **10 例失败复核**（`instance_errors.csv`）：同物误拆 5（case 3/4/5/9/10，segment 命中而 associate 拆成 2–3 条轨迹，单条 IoU <0.5）；轮廓偏差 4（case 1/2/6/8；case 2 为 raw id8 0.903 命中后分件整块归 0；其余为欠覆盖或关联后收缩）；异物误合 1（case 7：segment id2 同时覆盖本 GT 与同帧另一 GT）；未发现纯检测漏失或身份交换。
  2. **39 条 segment 命中→associate 未命中的逐条拆解**（`lost39_breakdown.csv`）：全部出现 ≥2 条不同 associate 轨迹编号；分布 HOPE42 28、HOPE41 9、YCB-V 58 2。
  3. **两个最干净样本的 fragments 复算**（`inspect_split.py`）：
     - HOPE41 view5 frame41 gt25：segment id7 共 1665 px = frag262（level 0，840 px，n_core 514）+ frag263（level 1，809 px，n_core 570），两者同帧同 `mask_no=7`；262 只连 level0 片段（89/183/204/355/350），263 只连 level1 片段（98/319/75/151/203），忽略 `_resolve` 的边图仍为 `DIFFERENT`；最终 track42（262，nodes 2）与 track43（263，nodes 5），均带 `mask_conflict`。
     - HOPE42 view7 frame53 gt27：segment id4 共 579 px = frag392（level 0，305 px，n_core 179）+ frag394（level 1，268 px，n_core 166），同帧同 `mask_no=4`；最终 track40（392，7 nodes）与 track38（394，7 nodes），均带 `mask_conflict`。
     - 位置：`fragments.py::_components` 要求相邻像素 level 相同；`identity.py::_edges` 又跨视角只连 level 相同的 fragment，因此同一物体跨水平面的上下两段永久成两条轨迹。

- 反例 / 负面对照（保留）

  - **朴素全合并**：把同一帧同一 segment 掩码内的所有 associate 轨迹并成一条（离线重标号，不需改 fragments）：四组命中 223→104（重遮挡 4→2，候选 890→175），全量 19 组 475→171（重遮挡 9→3，候选 2633→409）。说明分片本身是必要的（segment 会把相邻物品合在一起，fragments 拆开有时正确），**不采用**该方案。
  - **逐场景零改善**：HOPE41 重遮挡 2/43 不变、YCBV49 16/32 与重遮挡 2/5 不变、YCBV58 11/32 不变——level 限制不是这些场景的唯一原因。

- 尚未解决、需他人复核、下一步

  - 重遮挡仅 10/155（刚过 >9 线），召回仍低；需在下一轮针对重遮挡欠覆盖（轮廓偏差）另做单变量方案，不能把本结果当作重遮挡已解决。
  - 候选对“同物跨层合并”的同时，是否引入新的异物误合/身份交换，尚未逐对列出：本次仅报告命中、重遮挡、候选数与逐场景变化，**误合/误拆/身份变化的逐项计数待复核**；请复核人重点抽查新增命中的 46 条（应来自同一物体跨 level 的第二条轨迹合并，不应把同帧不同 `mask_no` 或相邻物体并掉）。
  - `frozen_id_mapping.csv` 是基线（未改代码）的冻结 associate 编号映射，供 #11 复核遮挡方向时固定身份使用；不是跨采集批次的永久身份。
  - 下一步：① 对新增命中 46 条做 1 对 1 身份核对并统计误合/误拆/身份变化；② 只在候选成立的前提下再试下一个单变量（重遮挡欠覆盖）；③ 由 #12 安排独立手机样本验收；④ 12/27 联验。
  - 本候选未改任何原封存文件；候选只在独立复算脚本中生效，需经复核后才考虑合入。

- 保留在受控本地的数据类别、获取条件（不填密钥和私人路径）：R1B-19.zip / R1B-4.zip 冻结包（含处理的 RGB 预览、depth/conf、K/ext、mask、stages、scoring_only），由统筹 #12 私下提供；未放入仓库。原始 HOPE/YCB-V 数据按 BOP 来源许可从 HF 获取。仓库仅放脱敏派生表、脚本与本说明；不含原始照片、掩码、权重、凭据或台账。
