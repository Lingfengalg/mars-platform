# MARS 项目 TidyBot 开源调研交接交付目录

* **交接承接日期**：2026 年 11 月 17 日
* **调研基准对象**：[jimmyyhwu/tidybot](https://github.com/jimmyyhwu/tidybot)（Commit `c060278de506699b46ff7361357109cf9dcd5654`，MIT 协议）、论文 [arXiv:2305.05658v2](https://arxiv.org/abs/2305.05658)、项目主页 [tidybot.cs.princeton.edu](https://tidybot.cs.princeton.edu/)

## 目录结构

### 1. 交付文档 (`deliverables/`)
* [`视觉攻坚任务具体要求（12月2日-12月9日）.docx`](deliverables/视觉攻坚任务具体要求（12月2日-12月9日）.docx) / [`.md`](deliverables/视觉攻坚任务具体要求（12月2日-12月9日）.md) — **【群发任务细则（据 11/18 两次录音整理）】**（列出全组 6 条共同要求，以及点云、分割标注、多模态属性、3D 打印标定物、统筹五个任务的整体要求和下周 `12/09` 检查点具体交付）
* [`MARS项目周报_20261130-20261206.docx`](deliverables/MARS项目周报_20261130-20261206.docx) / [`.md`](deliverables/MARS项目周报_20261130-20261206.md) — **【第 1 周周报（11/30–12/06，Word 可直接上传系统）】**（浓缩汇总五个开源项目调研结论与协议核查、视觉攻坚三周规划定稿，以及本周三 `12/02` 至下周三 `12/09` 检查点的下一周期计划）
* [`MARS项目全流程技术演进与模块深度重构全景汇总.md`](deliverables/MARS项目全流程技术演进与模块深度重构全景汇总.md) — **【全流程总集与模块深度重构终极方案】**（汇编从立项对接、TidyBot源码调研、原型审计、架构评估、代码落地、关键算法释疑、周报筹备，到最新“基于 AI 辅助编程开展视觉/求解器/双端UI模块深度重构”的全部对话与工程实施全景，含直接可用的 AI 开发 Prompt）
* [`下周任务详细安排（减负白话版）.md`](deliverables/下周任务详细安排（减负白话版）.md) — **【组会分工与下周执行版】**（按每人每周 6～8 小时实际课余时间合理减负，大白话写清周三汇报后下周五位同学各自的最小落地任务、交差标准、暂缓项及 12 月衔接节奏）
* [`MARS_TidyBot调研与原型落地汇报.docx`](deliverables/MARS_TidyBot调研与原型落地汇报.docx) — **【对外/组会汇报用单一综合 Word 文档】**（整合全部调研、离线复现、桌面原型、立项书与 `ai-storage-assistant` 对接蓝图及许可核查，可直接发送或打印汇报）
* [`TidyBot可直接迁移模块与算法精简清单.md`](deliverables/TidyBot可直接迁移模块与算法精简清单.md) — **【极简对照速查版】**（聚焦“哪些模块/代码可直接挪用、哪些算法可复用、哪些处理方式可参考、哪些不可用”）
* [`TidyBot可迁移模块与算法详细文字说明.md`](deliverables/TidyBot可迁移模块与算法详细文字说明.md) — **【详细文字讲解版】**（用通俗大段文字分模块讲清“干什么用、在 MARS 中起什么效果、好在哪里”及避坑边界）
* [`01_TidyBot调研报告.md`](deliverables/01_TidyBot调研报告.md) — 完整调研报告（项目概况、最小可复现尝试、核心机制拆解、优缺点、MARS 能力对照与接口落地建议、开源知识与许可证核查）
* [`02_证据清单.md`](deliverables/02_证据清单.md) — 仓库 Commit、文件路径/行号、论文页码、许可证链接及来源属性（文档/代码/实测/分析）逐条溯源表
* [`03_最小验证材料.md`](deliverables/03_最小验证材料.md) — 官方入口测试报错记录、官方缓存全量复现（91.2% 等）及明确区分标注的“自行构造、非官方复现”桌面规则冲突原型
* [`04_一页结论.md`](deliverables/04_一页结论.md) — 一页式决策结论（3 项借鉴、2 项限制、1 个优先验证场景、面向 B/C/E 协作建议）
* [`05_结合立项书的MARS对齐与落地对接方案.md`](deliverables/05_结合立项书的MARS对齐与落地对接方案.md) — **结合正式《MARS 立项申请书》的深化对接文档**（含 11 月前期节点“统一场景数据契约草案”、A/B/C/D/E 五方向协同实施规范及 VGGT/SAM 3/Qwen3-VL/OR-Tools 等组件许可证实地核验清单）
* [`06_现有原型仓库与TidyBot能力精准落地方案.md`](deliverables/06_现有原型仓库与TidyBot能力精准落地方案.md) — **基于 [`Lingfengalg/ai-storage-assistant`](https://github.com/Lingfengalg/ai-storage-assistant)（Commit `b7367163f2`）的逐文件代码级改造指南**（含 `models.py` / `store.py` / `main.py` / `geometry.py` / `planning.py` / `SceneViewer.tsx` 精确接入方案）

### 2. 验证脚本与实测日志 (`verification/`)
* [`verify_benchmark_cache.py`](verification/verify_benchmark_cache.py) — 官方缓存 `openai-cache.pkl` 离线全量复现脚本（输出见 [`official_cache_benchmark_log.txt`](verification/logs/official_cache_benchmark_log.txt)）
* [`mars_rule_grounding_demo.py`](verification/mars_rule_grounding_demo.py) — **自行构造、非官方复现**的 MARS 桌面场景结构化约束与冲突验证原型（输出见 [`mars_self_constructed_demo_log.txt`](verification/logs/mars_self_constructed_demo_log.txt)）
* [`official_attempts_log.txt`](verification/logs/official_attempts_log.txt) — 直接运行官方入口（`benchmark.py`、`openai_cache.py`、`occupancy_map.py`、`demo.py`）的原始命令行日志

### 3. 采集的原始参考资料 (`sources/`)
* `tidybot-main/` — TidyBot GitHub 仓库官方 `main` 分支源码归档（Commit `c060278de5`）
* `ai-storage-assistant-main/` — MARS 当前原型仓库源码归档（Commit `b7367163f2`）
* `tidybot_paper_2305.05658.pdf` / `paper_text.txt` — arXiv 2305.05658v2 论文原文与抽取文本
* `project_page.html` / `github_repo.html` — 项目主页与仓库首页 HTML 快照
