# R2 公开实验包与合并复核

2026-12-29 · E / 集成复核 · 关联任务 #8、#9、#10、#11、#12

**工作安排以[本周五题](../../../team/2026-12-28.md)为准。** [正式下载](https://github.com/Lingfengalg/mars-platform/releases/tag/r2-2026-12-29) · [六个 ZIP 的 SHA-256](SHA256SUMS.txt) · [数据来源、变换与许可](DATA_SOURCES.md)。历史任务里的待采材料不构成本轮前置条件。

## 一人一包即可交付

|包|能独立回答的问题|可选的进阶复跑|
|---|---|---|
|A depth|何种深度筛选能去掉大误差、少删真表面？|40 帧可比像素，改 custom_a|
|B overlap|怎样保住重叠的多个实例，且不引入更多混合候选？|50 帧候选与评分，改 custom_b|
|D foreground|相同预算怎样少截断目标？|50 帧三维输入，改 custom_d，另附 #18 对照|
|P next-view|再拍一张，哪一机位能补看到更多表面？|25 组、95 个候选位姿，改 propose|
|E selection|哪些场景值得再跑一次，哪些应保持原结果？|四种方案、33 组、132 条候选记录，只需标准库|

用 Python 3.11+，单题包在解压目录执行下列前两行；轻量合集只执行第三行。输出目录应为新目录。

~~~sh
python -B run.py --strict
python -B run.py --out trial
python -B public_trial.py --out all-trials
~~~

核对 expected.csv 或 expected/ 后再改 strategy.py，先冻结方案再评分。报告在 reports/。如需进阶复跑，安装 NumPy，在相应单题目录执行：

~~~sh
# A、B 或 D
python -B pixel_trial.py --out pixel
# 仅 D：复跑组员提交，核对 example/scores.csv
python -B example/pixel_trial.py --root . --role D --out submitted
# 仅 P
python -B pose_trial.py --out poses.csv
~~~

## 复核结论

- #6 的两份历史 PDF 和 TriScale 模型留作[上期独立探索记录](../../../team/2026-12-21-independent.md)，不覆盖 #7 的程序交接或 #17 的新排期。#13 的[周报](../../2026-12-27/r1-weekly/weekly.md)作为历史依据。
- [#14 工作面](../../2026-12-22/r1-d/RESULT.md)：核对 4 个拒绝组、2 个对照组。HOPE 43、45 新候选虽能过阈值，但不是有效工作面，恢复仍为 0/4。不放宽阈值，也不把拒绝当空位。
- [#15 分件](../../2026-12-24/r1-b/RESULT.md)：在 19 组、152 帧实拍预测上复跑。默认关联的 ID 和核心掩码与冻结版相同；4 组仍拒绝。显式启用 `associate(cap, allow_cross_level=True)` 后，命中从 475/1594 到 521/1594（新增 48、丢失 2），重遮挡从 9/155 到 10/155。98 条跨层轨迹标记为 `mixed_level_unverified`，不作为堆叠支撑证据。跨层不等于误合，但有误合风险，**不设为默认**。[逐组对照](../../2026-12-24/r1-b/cand_no_level19_summary.csv)
- [#16 遮挡关系](../../2026-12-27/r1-weekly/P_RECHECK.md)：705 条预测中 57 条正确；272 条标注中漏掉 215 条。已核对逐项差集，不以能映射身份的子集代替总体。
- [#18 前景](../r2-d/RESULT.md)：10 组、50 帧，逐帧预算不变，40 条评分和逐组计数一致。保住至少一半可见面积的观测从 750/920 到 823/920，重遮挡从 29/44 到 44/44；最差组少 8 次。这是已见开发集上的前景保留，不是物品识别率，也不是盲测。[逐组记录](../r2-d/per_scene.csv)

## 集成与发布验证

基线为主分支 c7eb840（含 #7、#13、#14、#16、#17、#18），合入 #6、#15 后用 CPU 校验，未训练模型或改动推理权重。主程序 219 项测试通过；公开表审计 31 张，边界测试 6 项、R2 测试 8 项通过。六份归档逐一解压，校验内外哈希与文件类型，运行五题独立基线和合集，逐表比较结果；A、B、D、P 的进阶入口和 D 的 #18 对照均与对应参考输出相符。没有新增手机实拍、实物承重或盲测验收。

~~~sh
# 仓库根目录，主程序测试使用项目已安装依赖
(cd mars-platform && python -B -m pytest -q -p no:cacheprovider)
python -B artifacts/2026-12-27/r1-evidence-pilot/audit_tables.py
python -B artifacts/2026-12-27/r1-evidence-pilot/test_guardrails.py
python -B artifacts/2026-12-27/r2-exploration/test_public.py
~~~

下列仅供有原始材料权限的维护者复验，不是组员任务。R1_P 是冻结的 R1-P 包目录，R2_DATA 是[原转换脚本](../../2026-12-27/r2-exploration/build_local.py)得到的 A/B/D/P 数值目录，OUT 是仓库外的新目录。实测 Python 3.14、NumPy 2.5.5。发布器按字段筛选，重编码数值，单独打包评分，不转发原始归档。原始影像、身份映射源文件、受控预测包、Office 及个人材料不随本次发布。

~~~sh
python -B artifacts/2026-12-29/r2-distribution/verify_association.py "$R1_P"
python -B artifacts/2026-12-29/r2-distribution/build_public.py --data "$R2_DATA" --out "$OUT"
~~~
