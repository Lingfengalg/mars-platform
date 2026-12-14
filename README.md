# MARS · 多模态感知与三维重建智能收纳系统

北京邮电大学雏雁计划 · 2026 年 11 月至 2027 年 4 月 · 团队私有协作仓库

**当前目标：用一组真实柜格数据验证物品级尺寸、可执行规划与人工复核。** 当前基线能回放合成柜的模型点云、规划给定几何的布局；不能把预设物品和人工输入当作全自动实拍结果。

## 从这里接手

1. [Agent 协作规则与六条铁律](AGENTS.md) · [交接文档](mars-platform/docs/MARS项目完整技术与工程交接文档（2026-12-14）.md)
2. [本次独立技术评审](reviews/MARS-review-20261214/MARS-review.md) · [35 条验证记录](reviews/MARS-review-20261214/observations.json)
3. [12/21–27 五人任务与验收](team/2026-12-21.md) · [团队 Issues](https://github.com/Lingfengalg/mars-platform/issues) · [成果模板](artifacts/TEMPLATE.md)
4. [历史报告全文检索](docs/word-index.md) · [归档清单与来源边界](docs/archive.md) · [初始项目文件索引](docs/baseline.json)

**给新 Agent 的首条消息：** 请先读根目录 AGENTS.md、README、当前 team 任务、交接文档和实测评审。核对所在版本及输入来源，先报告你理解的任务与验收条件，再执行我本次指定的一项工作；完成后按协作规则提交可共享成果并返回远端链接。

## 仓库地图

| 目录 | 内容 |
|---|---|
| [mars-platform](mars-platform/) | 主应用：FastAPI、Three.js、统一契约、规划器、SQLite 及 tests。请从这个子目录运行应用。 |
| [ai-storage-assistant](ai-storage-assistant/) | 旧原型和同级依赖；含 [联调](ai-storage-assistant/integration_lab/)、[A 点云](ai-storage-assistant/role_a_recon/)、[D 标定](ai-storage-assistant/role_d_scale_calib/)、[CAD 与 C 交付](ai-storage-assistant/integration_lab/mars_cad_c_delivery/) |
| [mars-tidybot-research](mars-tidybot-research/) | 研究材料、会议、周报与历史验证脚本。外部源码、论文及缓存用来源索引代替。 |
| [reviews](reviews/) | 独立评审、可复跑探针及当次观察，保留历史口径 |
| [team](team/) / [artifacts](artifacts/) | 当前分工与持续归档；实验说明与机器可读数据一起提交 |

## 从零运行 CPU 回放

请先让负责人给你的 GitHub 账号授权。Windows PowerShell 示例，使用 Python 3.14，保留两个同级项目目录：

```powershell
gh repo clone Lingfengalg/mars-platform MARS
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
- 不要用正式库存试验重跑或撤回；测试使用临时库。勿用公开链接分享本仓库数据，勿提交个人凭据或未脱敏原图。
