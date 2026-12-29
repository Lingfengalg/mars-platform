# R1-P 补充复核：哪些数字可从哪里算出

2026-12-27 · R1-E · 对应 [#11 复核意见](https://github.com/Lingfengalg/mars-platform/issues/11#issuecomment-8120590561) 和 [PR #16 的固定版本](https://github.com/Lingfengalg/mars-platform/tree/b35aa10a890d31ace02e301ec4f9f55a6a9db5fc/artifacts/2026-12-27/r1-p)。**历史复核，不是 R2 开工条件。** 不代复核人签字，也未修改他人 PR。

## 三个不同的分母

- 705 条预测：正确 57、反向 1、无对应标注 2；其余 645 条中，两端都缺身份映射 340、只缺后件 282、只缺前件 23。后件缺身份共 622。精确率 57/705；双端可映射的 57/60 不是全量值。
- 272 条有向标注：正确 57；漏掉的 215 条中，202 条未召回，13 条来自工作面拒绝的 YCB-V 52。用场景、目标机位、帧号、有序前后实例作键核对差集，不用 272 − 57 直接代替逐条核对。
- 不能只统计成功场景。把 272 条的两端分别查到同一目标机位的 other7_map，双端有映射的标注共 174 条。条件召回 57/174，不代替全量 57/272。

## 文件与更正

1. [逐场景汇总](p_recheck.csv) 覆盖全部 12 组。受控 R1-P 包的 baseline/ 下有 labelled_edges.csv、missed.csv、other7_map.csv、edge_errors.csv、source_support.csv、summary.csv 和 review_cases.csv。[七表指纹](p_fingerprints.csv) 为逐字节 SHA-256；不要用表格软件改写后再校验。程序不导出逐物品标注。
2. 1,854 行来源支持记录对应 705 条边、300,778 个支持像素。以场景、目标机位、帧、前后轨迹关联。每条边核对来源唯一且非目标机位、支持像素之和、P10 ≤ P50 ≤ P90、提交的来源列表与数量。230 条为单来源。这里核的是冻结记录，不是重算每个像素的视差；角度和来源数不足以证明独立证据。
3. review_cases.csv 共 **31 行**，即 15 个完整视角基线和 16 个留一机位结果。leave_one_view.csv 的 **18 行是其中的子集**（HOPE 41 和 YCB-V 49 各 1+8）。其余 13 行的差值为空，不是零。90 个 needs_review 标记对应旧 manual_check 列的自动提示，不等于人工已核。
4. 统筹在受控副本核过 151 文件、19 份原始预测摘要、152 帧；执行保护脚本 4/4 通过。重新生成的七表与基包逐字节相同。15 组仍拦截，空位覆盖和误放行没有实测标签，须为 NA。不可把按同批数据挑选的过滤规则转成默认行为。

## 如何核对

在本目录仅需标准库执行：

~~~sh
python -B p_recheck.py
~~~

无参数只验公开数字的口径和总数。团队 B/P 资料包中附有独立的 R1 复核副本，可从包根目录运行下面一行，不需要另一个人的包：

~~~sh
python -B history/p_recheck.py --baseline history/baseline --pr16 history/pr16
~~~

若另行追溯原始预测，在原 R1-P 根目录用原环境运行以下三条，再把新输出作为 --baseline 指定。不要覆盖原包。缺原包不影响本轮探索或七表核对。

~~~sh
python -B -X utf8 run.py --verify
python -B -X utf8 guards.py
python -B -X utf8 run.py --out new-r1-p-replay
~~~

以上历史脚本不使用 GPU；完整回放依赖原包所列 NumPy 和 OpenCV。控制数据只限授权小组离线使用；公开提交只放脱敏汇总和方法。
