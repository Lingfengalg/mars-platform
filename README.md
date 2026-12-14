# MARS · 多模态感知与三维重建智能收纳系统

北京邮电大学雏雁计划 · 2026 年 11 月至 2027 年 4 月 · [公开项目仓库](https://github.com/Lingfengalg/mars-platform)

**当前目标：用一组真实柜格数据验证物品级尺寸、可执行规划与人工复核。** 当前基线能回放合成柜的模型点云、规划给定几何的布局；不能把预设物品和人工输入当作全自动实拍结果。

## 从这里接手

1. [Agent 协作规则与六条铁律](AGENTS.md) · [交接文档](mars-platform/docs/MARS项目完整技术与工程交接文档（2026-12-14）.md)
2. [本次独立技术评审](reviews/MARS-review-20261214/MARS-review.md) · [35 条验证记录](reviews/MARS-review-20261214/observations.json)
3. [12/21–27 项目交接与独立选题](team/2026-12-21.md) · [转发给组员的 PDF](team/MARS_项目交接与独立探索任务_20261221-1227.pdf) · [成果模板](artifacts/TEMPLATE.md)
4. [历史报告全文检索](docs/word-index.md) · [归档清单与来源边界](docs/archive.md) · [初始项目文件索引](docs/baseline.json)

**本周给 Agent 的用法：** 打开[本周分工和只读提示词](team/2026-12-21.md)，或直接看群发版 PDF 第 4 页。优先读取分支 `codex/20261214-triscale-week-plan`，不要把旧 Issue 当成本周要求。各自交一页给负责人，无需仓库写权限。旧协作约定中的私有仓自动提交流程不适用于公开库；本次公开同步仅限负责人明确同意的交接资料。

## 仓库地图

| 目录 | 内容 |
|---|---|
| [mars-platform](mars-platform/) | 主应用：FastAPI、Three.js、统一契约、规划器、SQLite 及 tests。请从这个子目录运行应用。 |
| [ai-storage-assistant](ai-storage-assistant/) | 旧原型和同级依赖；含 [联调](ai-storage-assistant/integration_lab/)、[A 点云](ai-storage-assistant/role_a_recon/)、[D 标定](ai-storage-assistant/role_d_scale_calib/)、[CAD 与 C 交付](ai-storage-assistant/integration_lab/mars_cad_c_delivery/) |
| [mars-tidybot-research](mars-tidybot-research/) | 研究材料、会议、周报与历史验证脚本。外部源码、论文及缓存用来源索引代替。 |
| [reviews](reviews/) | 独立评审、可复跑探针及当次观察，保留历史口径 |
| [team](team/) / [artifacts](artifacts/) | 当前分工与持续归档；实验说明与机器可读数据一起提交 |

## 从零运行 CPU 回放

以下是可选的工程操作。可匿名克隆公开仓库；本周独立探索无需安装环境。Windows PowerShell 示例，使用 Python 3.14，保留两个同级项目目录：

```powershell
git clone https://github.com/Lingfengalg/mars-platform.git MARS
cd MARS/mars-platform
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-replay.txt
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider
.\.venv\Scripts\python.exe -B ..\reviews\MARS-review-20261214\review_probes.py .
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8088
```

浏览 [本地工作台](http://127.0.0.1:8088)。首次运行生成自己的本地库。POSIX 系统将虚拟环境解释器换为 .venv/bin/python。上述依赖为本机测试版本快照，不是全平台锁文件；本次使用已有专属环境在仓库副本跑通，未在新机器上安装。GPU 推理与历史 Word 生成是独立环境。

## 目前不能忽视的限制

- `scene_real_v1_gt_template.json` 有预填预测例值。仅凭模板得到的 0.51% 不是实拍成绩。点云路径错误可能静默回退，缺预测时可能得到 0% 误差。
- 当前几何入口仍用合成 A4 端点和双层柜假设。物品识别、真实标定、遮挡复核没有自动端到端验收。
- 规划存在固定件、上方留空、未放置、搬移未完成等反例。阶段性最优或零碰撞不等于真人可执行。先读评审第 2、3、8、15 章。
- 不要用正式库存试验重跑或撤回；测试使用临时库。不得向公开仓库提交个人凭据、未脱敏原图、正式库存数据或未获授权的材料。
