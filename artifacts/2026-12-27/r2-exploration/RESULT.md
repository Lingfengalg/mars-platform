# R2 独立探索基线与复现记录

2026-12-27 · 统筹 E · [#8](https://github.com/Lingfengalg/mars-platform/issues/8) 至 [#12](https://github.com/Lingfengalg/mars-platform/issues/12)。从本周实拍实验提取新的独立小题。下表是统筹准备的**起点**，不是五位成员已经完成 R2，也不是产品验收。

|任务|实际复算|不能据此得出的结论|
|---|---|---|
|A|10 组，排除首帧后 2,348,715 个可比像素。全留有 925,301 个 >30 mm；跨视角否决保留 2,299,276 个，仍有 876,430 个超差，误删 157 个 ≤10 mm 的好点。按置信度选点剩 845,855 个超差，但损失 11,150 个好点。|删点不能解除判空保护。像素保留并非原位置三维表面保留。|
|B|50 帧，920 次观测、44 次重遮挡。原始提议 S0、S2、S3、S0_grid 依次命中 326、507、542、542；重遮挡 4、18、25、9；候选 382、732、929、1,078。|这些是检测提议，不是关联后身份数。总分相同也可能对重遮挡表现完全不同。|
|D|每帧固定选点预算，原窗、近点、高置信分别可达 750、699、727 / 920，重遮挡 29、36、39 / 44。第 4 组原窗仅 25/105，高置信 95/105；全体却损失 23 次可达。|不等于新工作面正确、物品已识别或允许摆放。|
|P|R1 的 15 组、开发 10 组共 95 个候选。按序/原几何/只数落进画幅的隐藏点，R1 新见 1,289/1,880/1,729 格，开发 747/469/726 格。后者是额外的三维演示对照。|不是未来未见手机位姿的在线验证，更不代表新增可用空位。|
|E|33 组四个策略共 132 行。原方案→S2：R1 475→602，HOPE 开发 328→419，IC-BIN 64→120，LM-O 18→19。S3 在 LM-O 整组被拒。|不把小批压力测试当家庭场景准确率，不自动替换默认方案。|

## 数据来源与口径

- 前序 [复核与版本](../r1-weekly/RESULT.md)、[33 组补充实验](../r1-evidence-pilot/RESULT.md)。新小题复用已冻结预测和 BOP 实物场景，[HOPE](https://huggingface.co/datasets/bop-benchmark/hope)、[YCB-V](https://huggingface.co/datasets/bop-benchmark/ycbv)、[IC-BIN](https://huggingface.co/datasets/bop-benchmark/icbin)、[LM-O](https://huggingface.co/datasets/bop-benchmark/lmo)。不重复计算为额外拍摄场景。
- A/B/D 用 HOPE val_realsense 10 组，每组 5 帧。P 保留 15 组 R1 有效几何和 10 组开发；原工作面拒绝的 4 组没有候选体素，仍在 [原始记录](../r1-evidence-pilot/tables/refused.csv) 和 E 全分母中。E 保留 R1 19 组、开发 10 组、IC-BIN 3 组和 LM-O 1 组。
- R2 只做 CPU 复算，未训练。预测与标注分离；汇总 CSV 不含逐物品标签、掩码、图像、私人路径或传感器文件。公开实验可完整完成；像素实验另用已备数据，不要求从头生成。

## 公开复现

从本目录执行，Python 3.11+ 标准库即可。第一条依次跑五题；第二条执行 8 项回归和异常输入检查，包括逐组对照 R1、遗漏候选、未来信息混入、缺失场景及旧分母被改动。第三条核对 R1-P 历史汇总。

~~~sh
python -B public_trial.py
python -B test_public.py -v
python -B ../r1-weekly/p_recheck.py
~~~

## 生成过程（只供归档维护，不是队员任务）

获授权的维护者可按 [原实验依赖说明](../r1-evidence-pilot/REPRODUCE.md) 准备 R1-P、原数据目录与冻结预测。LAB 下有 hope_val_realsense.zip、pred、scale_v2/S2、scale_v2/S3、prompt_v1 及其清单。P 和 R1 指受控包和原 BOP 目录，OUTPUT、TABLES 为仓库外新目录。下例为 Bash，NumPy 2.5.5、OpenCV 5.1.0；不下载数据，不写回原始实验。

~~~sh
python -B build_local.py --package "$P" --sources "$R1" --lab "$LAB" --out "$OUTPUT"
for role in A B D; do
  python -B pixel_trial.py --role "$role" --root "$OUTPUT/$role" --out "$OUTPUT/checks/$role"
done
python -B pose_trial.py --root "$OUTPUT/P" --out "$OUTPUT/checks/pose.csv"
python -B make_tables.py --checks "$OUTPUT/checks" --out "$TABLES"
~~~

生成表仅核对后逐文件发布，不能上传 OUTPUT。有关冻结方法的选择、阴性结果、风险与后续工作见 [独立任务说明](../../../team/2026-12-28.md)。R1 历史遗留的人工工作面标注、手机 A4 正负例、拆堆实测仍未取得，不列作任何 R2 题的前提。
