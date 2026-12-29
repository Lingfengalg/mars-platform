# MARS｜第 4 周复核与补充实验

2026-12-21 至 12-27 · R1-E 统筹 · #8–#12。请保留各子目录相对位置。所有文件均为角色代号版；不包含原始照片、用户账号、模型、现场台账、工作环境或已填写的标注。

**下一轮请从这里开始：[R2 五道独立探索题](../../team/2026-12-28.md) · [直接运行实验](r2-exploration/README.md) · [对照结果](r2-exploration/RESULT.md)。** 不必等待补拍、私有数据、其他同学或服务器。下列 R1 报告保留当周问题与未完成事项，不是 R2 前置清单。[R1-P 额外复核及勘误](r1-weekly/P_RECHECK.md)。

1. **先看队员本周提交**：[周报正文](r1-weekly/weekly.md) · [逐项复核](r1-weekly/acceptance.md) · [复算方法](r1-weekly/RESULT.md)。原始回归数据为 19 组 152 帧。三份草稿 PR 已复算，相机报告仅表内复核和原始对照回放。
2. **再看统筹新增实验**：[四页增补](r1-evidence-pilot/SUMMARY.md) · [完整结果与限制](r1-evidence-pilot/RESULT.md) · [知网和作者论文](r1-evidence-pilot/LITERATURE.md)。新增 14 组后共 33 组 234 帧，分来源报告，不能回填成各队员原交付成绩。
3. **拿到这个目录就能做的核查**：在本文件所在目录运行以下两条命令，需要 Python 3.11+，无需网络、第三方库或显卡。

~~~sh
python -B r1-evidence-pilot/audit_tables.py
python -B r1-evidence-pilot/test_guardrails.py -v
~~~

核查内容为 31 表的分母、损益、拒绝和保护逻辑，包含对内存副本故意改错的反向校验，不改实际表格。需要重算三维评分时，按 [受控回放说明](r1-evidence-pilot/REPRODUCE.md) 申请对应冻结资料。空白网页模板不是已填充页面。

|角色|先看哪张表|本轮最需要回答的一个问题|
|---|---|---|
|A · #8|[A0 对齐](r1-weekly/a_edge_check.csv)、[可见性](r1-evidence-pilot/tables/a_visibility.csv)|删掉冲突点时，原位置表面损失多少、是否错误解除判空保护？|
|B · #9|[旧命中损益](r1-evidence-pilot/tables/s2_cases.csv)、[重叠风险](r1-evidence-pilot/tables/overlap_alerts.csv)|低分提议切走旧目标时，另一机位能否提供保留原分件的证据？|
|D · #10|[前景上界](r1-evidence-pilot/tables/coverage_bound.csv)、[观察窗与工作面](r1-evidence-pilot/tables/spatial.csv)|目标是被错误平面切掉，还是落在固定窗口之外？|
|P · #11|[方向归因](r1-evidence-pilot/tables/mapped_directions.csv)、[传感器复核](r1-evidence-pilot/tables/sensor_views.csv)|推荐角度真的能看到被遮挡目标，还是模型自评乐观？|
|E · #12|[复核对照](r1-weekly/compare.csv)、[额外来源拒绝](r1-evidence-pilot/tables/extra_refusal.csv)|是否完成独立标注、手机实体正负例和拆堆验证？目前没有。|

**结论未转为线上策略。** S2 指多留低分检测候选；T3 指冻结原方案并追加 SAM 点提示候选。原始保护不放宽。两份含实拍内容的离线页面仅在受控本地生成；工作面盲标者先封存标点，再看带候选得分的资料。
