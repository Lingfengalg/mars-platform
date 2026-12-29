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
  - `scripts/cand_no_level19.py`：全量候选对照与重算脚本；`scripts/cand_no_level.py`：四组对照；`scripts/inspect_split.py`：分片/投票诊断；`scripts/audit_gains.py`：新增/丢失命中审计；`scripts/inspect_lost.py`：丢失案例详情
  - `gains_audit.csv`：48 条新增命中逐条（候选/基线 IoU、合并的基线段、segment 编号、与其它 GT 的最大 IoU、跨视角数）
  - `gains_audit_lost.csv`：2 条候选丢回的基线命中
  - `gains_audit_low_overlap.csv`：2 条两版都命中但掩码重叠 <0.5 的记录
  - `gains_audit_redflags.csv`：1 条可疑跨 GT 合并的明细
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

  **失败 / 未通过**：逐场景命中无下降，但逐观测**有 2 条基线命中被候选丢回**（净 +46 = +48 − 2；详见下方审计）；重遮挡提升仅 +1（10/155），仍远低于实用水平。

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

- 候选的代价：新增 / 丢失 / 误合审计（`audit_gains.py`、`inspect_lost.py`；独立重算候选并与基线逐观测一对一匹配）

  | 审计项 | 结果 |
  |---|---:|
  | 基线命中 → 候选命中（gained） | **48** |
  | 基线命中 → 候选未中（lost） | **2** |
  | 净变化 | **+46** |
  | 两版都命中（common） | 473 |
  | gained 中重遮挡 | 1（YCBV 59 view0 GT3，IoU 0.5228；与另一 GT 最大 IoU 0.0238） |
  | gained 的候选 track 只落在一个 segment 编号 | **48 / 48** |
  | gained 合并的基线 track 数分布 | 2 条×42、3 条×1、4 条×1、5 条×1、6 条×3 |
  | gained 与另一 GT 的 IoU ≥ 0.5 | **0** |
  | gained 与另一 GT 的 IoU 在 0.3–0.5 | 1（HOPE42 view5 GT0 与 GT19，0.3327） |
  | common 中基线掩码 vs 候选掩码 IoU < 0.5 | 2（均为 HOPE41 GT15） |
  | 候选 track 同时包含基线命中到不同 GT 的轨迹（red flag） | **1** |

  **2 条丢失（均为真实的跨层过度合并；即本改动的代价 / 反例）**

  1. `hope_000041` view1 frame8 GT6（778 px）：基线 label68（927 px，IoU 0.5585，命中 GT6）与 label72（659 px，IoU 0.5823，命中 GT15）同属 **segment id11**；该 segment 同时覆盖 GT6（617 px）与 GT15（982 px）。候选把它们并成 track59（1586 px），一对一匹配给 GT15（IoU 0.5356，仍命中但 IoU 降低）；GT6 最佳仅 0.3485 → **GT6 丢回**。所以“同一 segment 编号”并不保证同一件物品。
  2. `hope_000042` view6 frame45 GT26（344 px）：基线 label71（462 px，IoU 0.5037，刚过线，命中 GT26）与 label72（126 px，基线未命中，主要落在同帧 GT19 上）同属 **segment id19**；候选并成 track61（588 px），与 GT26 的 IoU 降到 0.4079，候选未匹配到任何 GT → **GT26 丢回**；track61 与 GT19 的重叠 307/660 px（IoU 0.3262）。

  **common 的 2 条低重叠**：`hope_000041` view1 与 view6 的 GT15，基线 label72（659/899 px）→ 候选 label59（1586/2126 px），两版掩码 IoU 仅 0.4155 / 0.4229——同一条 track59 在 view1/6 都吞入了 GT6 的片段。

  **风险项**：`hope_000042` view5 GT0 的候选 track59（IoU 0.5012，本为新增命中）与同帧 GT19 的 IoU 0.3327，虽 <0.5 未抢走匹配，仍属潜在污染；另有 1 条 gained 的 IoU 刚过 0.5012（同上）等临界值需复核。

  结论：**48 条新增均来自同一局部 segment 的跨层片段合并（无一条另一 GT IoU≥0.5），但代价是 2 条真实丢回（净 +46）以及 2 条同 GT 命中但掩码变差、1 条 red flag**。本候选在改善总命中的同时存在可量化的误合代价；是否进入下一轮采用需复核人确认。

- 尚未解决、需他人复核、下一步

  - 重遮挡仅 10/155（刚过 >9 线），召回仍低；需在下一轮针对重遮挡欠覆盖（轮廓偏差）另做单变量方案，不能把本结果当作重遮挡已解决。
  - 候选的误合代价已量化：新增 48、丢回 2（净 +46），其中 1 条 red flag 与 2 条低重叠记录见上节；在 2 条丢回中，HOPE41 v1 GT6 是候选把同帧不同物品（GT6/GT15）并成一条、HOPE42 v6 GT26 是并入 126 px 非目标片段导致 IoU 跌破 0.5。**请复核人确认是否接受“净增 46 但丢 2 条”的取舍**；若不接受，下一步应考虑加约束（例如同 segment 内若两个片段的跨帧轨迹各自命中不同 GT 则禁止合并），而不是直接放宽 level。
  - `frozen_id_mapping.csv` 是基线（未改代码）的冻结 associate 编号映射，供 #11 复核遮挡方向时固定身份使用；不是跨采集批次的永久身份。
  - 下一步：① 复核人抽查新增 48 条与 2 条丢回，决定本候选是否进入下一轮；② 若进入，给 level 放宽加“同一物体”的二次约束以消除误合，再重跑四组/全量；③ 另做重遮挡欠覆盖（轮廓偏差）的单变量方案；④ 由 #12 安排独立手机样本验收；⑤ 12/27 联验。
  - 本候选未改任何原封存文件；候选只在独立复算脚本中生效，需经复核后才考虑合入。

- 保留在受控本地的数据类别、获取条件（不填密钥和私人路径）：R1B-19.zip / R1B-4.zip 冻结包（含处理的 RGB 预览、depth/conf、K/ext、mask、stages、scoring_only），由统筹 #12 私下提供；未放入仓库。原始 HOPE/YCB-V 数据按 BOP 来源许可从 HF 获取。仓库仅放脱敏派生表、脚本与本说明；不含原始照片、掩码、权重、凭据或台账。
