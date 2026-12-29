# R2 · 用真实场景独立找办法

**先选一个问题，用数据说明什么方法值得继续。** 不用等别人的输出，也不必申请服务器或拿到现场标签。方法由你定，可以推翻基线。公开路线足以提交完整结果；想改像素或三维算法时，个人资料包也已备好。

**下载**：[五个独立实验包](https://github.com/Lingfengalg/mars-platform/releases/tag/r2-2026-12-29) · [五题轻量合集](https://github.com/Lingfengalg/mars-platform/releases/download/r2-2026-12-29/MARS-R2-all-lite.zip)。解压后先读 START.md。单题包运行 `python -B run.py`；轻量合集按下文操作。每个包都含脱敏实验报告和参考输出。

## 只用 GitHub 的数据

从 [本周任务](../../../team/2026-12-28.md) 选择角色。完整下载本次提交，进入本目录；也可只保留 [public_trial.py](public_trial.py)、[strategy.py](strategy.py) 和 tables 下自己角色的两个 CSV（保留目录名）。使用 Python 3.11+，不需 pip、网络、GPU、旧项目或其他同学的材料。

~~~sh
python -B public_trial.py --role B --out baseline-B
~~~

把 B 换成 A、D、P 或 E。基线会输出分组计数和逐场景 CSV。修改 strategy.py 的 pick，把自己的方法和基线放在同一批上重跑，输出到另一个新目录。没有 Python 也可以在表格里先把方案选择列固定，再关联评分表。默认 custom 是一个对照副本，**复跑本身不算新方法**。如不适用，可另写脚本、换可公开复核的数据和基准，说明与原题的关系。

|题目|决策时可使用|选项|锁定后才用来评价|
|---|---|---|---|
|A 深度|[深度分布、置信、否决点数](tables/A_features.csv)|all 全留、veto 跨视角否决、confidence95 按置信度保留|[保留、大误差、正确点](tables/A_scores.csv)|
|B 分件|[深度、置信和候选数量](tables/B_features.csv)|S0、S2、S3、S0_grid|[轮廓、重遮挡、候选数和混合风险](tables/B_scores.csv)|
|D 前景|[深度、置信和选点预算](tables/D_features.csv)|window 原窗、near 近点、confidence 高置信|[前景可达和像素覆盖](tables/D_scores.csv)|
|P 补拍|[前三帧概况与候选位姿投影](tables/P_features.csv)|从零基 3 起选一个机位|[传感器复核的新见表面格](tables/P_scores.csv)|
|E 取舍|[原流程的候选、轨迹与拒绝](tables/E_features.csv)|frozen、S2、S3、T3|[四来源的关联结果、损失和拒绝](tables/E_scores.csv)|

pick(role, features, options) 返回一个选项字符串。features 为不含场景号和来源的字典元组；P 每个候选一行，顺序和 options 一一对应，其他角色每组一行。程序在所有选择完成后才读取对应评分表。这是方便复现的接口，不是防作弊系统。不得用行号、场景名、评分字段、未来深度或反查表确定答案。

## 自选：更换像素或几何算法

A、B、D、P 的独立资料包内有已生成输入，**不用运行 build_local.py、不需要原始数据包**。解压后先读包内说明。只有这条进阶路线使用 NumPy（实测 2.5.5），不调用模型。E 所需的全部材料就是公开表和策略脚本。

- A、B、D：在包根目录修改 methods.py 的 custom_a、custom_b 或 custom_d，再运行 python -B pixel_trial.py --out trial-01。输入 10 组 HOPE 实拍，每组 5 帧，252×448。公开版不附 RGB；depth_mm 由首帧定标，confidence 是相对量，不是概率；valid 是深度有效域。所有 NPZ 只用 allow_pickle=False 加载。评分标签在 scoring，与算法输入分离。
- A：输出布尔保留图，尺寸与深度相同。只评分第 2–5 帧有效区域里有传感器读数的像素；比较误差绝对值 >30 mm 和 ≤10 mm 的数量及覆盖。confidence95 按预测域选点，传感器有缺测，因此实际保留比例不保证正好 95%。
- B：每帧可输出任意数量的布尔掩码，允许重叠。unpack 解包 S0、S2、S3、grid。S0_grid 仅把 SAM 网格掩码追加到原检测，不是完整 T3。先排除可见不足 80 像素的标注；2 × 可见面积 < 完整投影面积才算重遮挡。按 IoU 从高到低贪心一对一，门槛 0.50。mixed 指单个提议覆盖至少两个合格实例各自过半的可见面积，是预警而非误合定论。
- D：输入含逐点 xyz_mm、extent_mm、noise_mm 和原窗口 available。每帧选点不超原预算，不能选无效点。剩余可见面积 ≥50% 才可能在窗口内达到阈值；它是必要条件，不是已经命中。未标注区域不作为空位。
- P：可改 pose_trial.py 的 propose，运行 python -B pose_trial.py --out new-poses.csv。输入为前三帧估计得到的 visible_mm、hidden_mm 体素中心和 early_depth_mm，所有候选只给出相机参数。相机坐标为 (xyz − eye_mm) @ axes.T，内参顺序 fx、fy、cx、cy。位姿来自整批估计，不代表实时预览。agreement_hits 是在预测和传感器都判为隐藏的区域中，新视角实测的表面格；predicted_region_hits 使用更宽的预测区域，二者不能相加。
- E：extra_pass 只统计非原方案的选择次数，并非 GPU 实耗。每批分别报告，不把被拒组排除，不按评价标签选择最佳模型。

## 如何交付

[填写一页结果](SUBMISSION.md)，提供代码、命令、逐组 CSV、适用条件和最差反例。选一个主要指标和至少一个代价指标，保留未改善的结果。只交脱敏方法和汇总，**不要提交个人压缩包、逐物品标签、图像、投影点或模型**。没有写权限时可直接把脱敏结果文件交给统筹。

本轮所有数据都是已经看过的开发或回归样本。先写假设再比较，不在它们上训练、搜索阈值或声称盲测通过。微调只作可选延伸，另找按场景隔离的训练数据。固定家具不动；未知、支撑与空位仍需独立证据。

参阅：[起点与限制](RESULT.md) · [本周复核](../r1-weekly/weekly.md) · [论文、公开数据与替代思路](../r1-evidence-pilot/LITERATURE.md)。
