# 第 3 周周报归档与复核

- 周期：2026-12-14 至 2026-12-20。归档：MARS 工程统筹。关联 [交接 PR #7](https://github.com/Lingfengalg/mars-platform/pull/7)、#8、#9、#10、#11、#12。
- 交付：[脱敏周报正文](README.md)。本分支只归档汇总说明，不改软件、权重、原始预测或测试集。正文中的下周实验不是已实现的改进。
- 来源：固定交接版本 [d015e24](https://github.com/Lingfengalg/mars-platform/commit/d015e24427321a7aa7c8d4bb7d15a3fb8cc23fa6)；[评测口径](https://github.com/Lingfengalg/mars-platform/blob/d015e24427321a7aa7c8d4bb7d15a3fb8cc23fa6/artifacts/2026-12-20/real-occlusion/RESULT.md)、[逐场景及逐帧数据](https://github.com/Lingfengalg/mars-platform/blob/d015e24427321a7aa7c8d4bb7d15a3fb8cc23fa6/artifacts/2026-12-20/real-occlusion/scores.json)。合成几何与规划回放、外部尺度的公开实拍、手机缺少 A4 的拒绝样本分开报告。
- 核验方法：在独立的 **交接版本工作树**（不是本周报分支）使用既有应用 CPU 环境，从根目录运行 `python -B artifacts/2026-12-20/system-handoff/check_release.py`，进入 `mars-platform` 后运行 `python -B -m pytest -q -p no:cacheprovider`。本周报不重复 GPU 推理。
- 复核结果：214 项通过、0 失败、1 条依赖弃用提示。公开实拍 19 组共 152 帧，轮廓匹配 475/1594、重遮挡 9/155。方向关系 57/272，预测 705 条。按 scores.json 中 failure 字段分组，拒绝组覆盖 402 次观测（其中重遮挡 28 次），其余 1192 次观测中未匹配 717 次（其中重遮挡 118 次）。拒绝组合并计零不等于物品全部漏检。
- 未验：实体手机带 A4 的现场正例、独立高度、遮挡后方已知空区与占用区、真实搬运。下周先做受控对照，再决定是否微调；不以降低保护条件作为改进。
- 可共享范围：仅这两份 Markdown。原始影像、受限数据、带图报告、个人信息、运行环境、访问配置与密钥不入库。数据复核者按来源许可自行获取。
