# 第 4 周复核与回归联测

- 时间 / 主责 / 任务：2026-12-21 至 12-27，R1-E 统筹，#8–#12。
- 输入类型：受控实拍冻结预测 CPU 回放；A 的新增候选来自 12 月 26 日实验报告明细，仅做表内复算。未训练、未合入、未代替独立复核人签字。后续新增的外部开发集另记，不回填本表。
- 版本：原始 [R1](https://github.com/Lingfengalg/mars-platform/pull/7) d015e24427321a7aa7c8d4bb7d15a3fb8cc23fa6；[D](https://github.com/Lingfengalg/mars-platform/pull/14) e257759a37953e2776699d7e7e47da7427762342、[B](https://github.com/Lingfengalg/mars-platform/pull/15) 0f5d66909bab8eb075488cee18feb4cf4ffce6cc、[P](https://github.com/Lingfengalg/mars-platform/pull/16) b35aa10a890d31ace02e301ec4f9f55a6a9db5fc。
- 模型与判据：DA3-LARGE-1.1，use_ray_pose=True，448；Mask R-CNN v2。首帧外部传感器深度定标。原图可见目标在评分网格上至少 80 像素，IoU ≥0.50，方向支持 ≥40 像素。分母包含拒绝。每个场景 8 帧，同一物多个视角不算独立样本。
- 结果：weekly.md 是可编辑 Word 周报的角色代号版。acceptance.md 为复核结论，compare.csv 逐项取舍。split_manifest.csv 仅原 19 组哈希与分组。joint_by_scene.csv 为 19 组 × 2 方案及合计。table_checks.csv 为 14 项逐字段校验；A 和 D 对照、B 阶段损益另见同目录 CSV。P 条件精确率 57/60 不替代总体 57/705。B 轮廓命中 475→521，方向 57→63，2 处误合，手机和真实可用空间仍待验。

## P 的补充核对

[七表、条件分母与 31/18 行勘误](P_RECHECK.md) · [公开核对脚本](p_recheck.py) · [逐场景结果](p_recheck.csv)。此项由统筹回放，未代替团队独立签字。

## 复现

只在获授权的本地副本执行。脚本不访问网络。Python 3.14.7，NumPy 2.5.5，OpenCV 5.1.0。假设当前目录为新建工作目录；设置 AUDIT 指向此成果目录，A、D、P、E 为各自 R1 包的绝对路径，B 为完整 R1B-19，DOCX 为受控相机实验报告。按上述 SHA 将各 PR 的 r1-d、r1-b、r1-p 子目录内容分别置于 14、15、16 下。下例采用 Bash 风格环境变量。不要在原预测目录内生成新文件。

~~~sh
python -B "$E/run.py" --out baseE
python -B "$A/run.py" --focus --out baseA
python -B "$D/run.py" --out baseD
python -B "$P/run.py" --out baseP
python -B "$P/guards.py"
python -B "$B/replay.py" --out baseB
mkdir testB
python -B 15/scripts/cand_no_level19.py --base "$B" --out testB/cand_no_level19_summary.csv
python -B 15/scripts/audit_gains.py --base "$B" --out testB/gains_audit.csv
python -B 14/diagnose_candidates.py --package "$D" --out testD
python -B 14/diagnose_candidates.py --package "$D" --out testD19 --keys $(python -c "import csv;print(' '.join(r['scene'] for r in csv.DictReader(open('baseD/calibration_cases.csv',encoding='utf-8-sig'))))")
python -B 16/attribution_and_support.py "$P" testP
python -B "$AUDIT/joint_replay.py" --package "$P" --out cross2
python -B "$AUDIT/audit_week.py" --workspace . --a-docx "$DOCX" --out verified
~~~

joint_replay.py 仅需 P 包，可独立复算。audit_week.py 依据 DOCX 内表格顺序校验，未将表中“达标”当作独立实测。PR CSV 以字段比较，忽略不同系统的换行和 BOM。D 的 6 行与 48 行为 19 组和 152 帧中的对应子集。其余 15 组过线仅说明候选分数，并未收到 15 组独立标签。

## 受控标注材料

在 Git 之外、只供已获授权的人员使用。生成器只打包 6 组 × 8 帧模型输入 RGB、网格与帧号，不附深度、模型候选、分数或预填标签。仅模板与生成器可进入版本控制。实际 HTML、进度、点位表、A4 照片、物品清单、模型权重、机器配置和所有原始包均保留受控本地。

~~~sh
python -B "$AUDIT/make_blind_sheet.py" --package "$D" --out "$LOCAL_ONLY/plane_review.html"
~~~

双击离线页，选择工作面或非工作面；看不清时记无法判断。CSV 字段与 plane_checks.csv 一致，按原网格左上角零起点；table / other / NA。未操作的帧不输出。保存进度 JSON 可恢复。先独立导出再查看候选。测试覆盖 48 帧无损呈现、桌面与窄屏坐标、重复点、撤销、NA、进度恢复和坏文件、12 列 CSV、零外部请求。测试点不进入交付物。