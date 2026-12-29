# MARS · 开放空间智能收纳

北邮雏雁计划｜开放空间感知、整理与复核

**把散落和叠放的物品分类、放稳、取出来。** 桌子、层架、柜体可以同时出现在同一个空间。已有重型家具固定在原位；只安排可搬的散件。柜格是一个子场景，不是整个系统的边界。

**R2 · 12/28–1/3**　[本周分工与各人下载](team/2026-12-28.md) · [五个独立实验包](https://github.com/Lingfengalg/mars-platform/releases/tag/r2-2026-12-29) · [五题轻量合集](https://github.com/Lingfengalg/mars-platform/releases/download/r2-2026-12-29/MARS-R2-all-lite.zip) · [合并与复核记录](artifacts/2026-12-29/r2-distribution/RESULT.md)

[系统架构与数据契约](docs/system-architecture.md) · [R1 五人分工（历史）](team/2026-12-21-real-scenes.md) · [实拍实验](artifacts/2026-12-20/real-occlusion/RESULT.md) · [手机与远端部署](artifacts/2026-12-20/phone-scan/RESULT.md) · [Issues](https://github.com/Lingfengalg/mars-platform/issues)

> 本次为经负责人确认的公开代码与汇总结果。不要在仓库、PR 或 Issue 中粘贴设备地址、账号、口令、密钥、原图、账本或带预览的模型包。此处不提供公共推理服务。

## 现在能做什么

|入口|实现|边界|
|---|---|---|
|开放空间工作台|盘点表、固定家具、区域、台面与分层承托；对比原位、候选位置和搬移顺序|输入是人工记录或已核实的几何，不是从照片直接布置房间|
|物品建模|直接造型、低面多面体包络、着地姿态和接触面；导出模型|扳手平放，按压瓶取泵头完全回弹高度；尺寸和承重仍需核验|
|手机采集|手机扫描电脑二维码 → 4–12 张同一场景照片 → SSH 远端重建与实例分件 → 返回点云、身份线索和空间切片|需独立配置远端 GPU 和同平面白色 A4 参照；失败要求补拍，不写库存|
|遮挡复核|对照前后遮挡、单视角与多视角，区分看见的面、通视、未知和冲突|遮挡不表示承托；未知不是空位，通视也不等于可放置|

## 实拍检验：目前还不能自动判空

在远端 RTX 4090 D 上对 **19 个真实场景、152 张图**运行了 DA3-LARGE-1.1 和 Mask R-CNN。每场景按时序均匀抽 8 帧；输入模型的是 RGB，首帧传感器深度单独定标。真实场景没有指定 A4，因此这不是手机端到端精度。

|公开实拍集|分件命中 / 有效观测|其中重遮挡命中|未拟合工作面|融合冲突|
|---|---:|---:|---:|---:|
|HOPEv2 Vicon|261 / 1154|6 / 141|3 / 7|4 / 4|
|YCB-V|214 / 440|3 / 14|1 / 12|11 / 11|
|合计|475 / 1594（29.8%）|9 / 155（5.8%）|4 / 19|15 / 15|

每件物品在每个机位各计一次；可见掩码至少 80 像素，IoU ≥ 0.50 才匹配；重遮挡指可见面积不足画内完整投影的一半。拒绝融合的场景仍计入分母。YCB-V 遮挡方向关系命中 57 / 272，模型提出 705 条。以上不是类别准确率。详见[逐帧记录](artifacts/2026-12-20/real-occlusion/scores.json)与[计分实现](artifacts/2026-12-20/real-occlusion/evaluate.py)。

## 第一次运行

在本发布分支的仓库根目录启动。保留同级 `ai-storage-assistant`，其中的 `pixel_to_3d_map.py` 参与三维反查。Windows PowerShell 示例：

```powershell
cd mars-platform
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-replay.txt
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider
.\.venv\Scripts\python.exe -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8097
```

- [工作台](http://127.0.0.1:8097/) · [原位家具和层架](http://127.0.0.1:8097/?scene=scene_shared_stations&view=after&panel=support&station=1) · [扳手包络及接触面](http://127.0.0.1:8097/?scene=scene_shared_stations&profile=spanner&focus=1&envelope=1&contact=1)。
- [遮挡复核](http://127.0.0.1:8097/static/occlusion.html) 默认打开合成教学样本。选择“导入 RGB-D”可看已有配准包。**要看真实数据**，按[实拍说明](artifacts/2026-12-20/real-occlusion/RESULT.md)复跑，在本机打开 `local_only/bop-real/review/index.html`，不要把预览页提交。
- [电脑扫码入口](http://127.0.0.1:8098/) 须单独启动。见[应用运行说明](mars-platform/README.md)，不要把带台账的 8097 端口暴露给局域网。
- 实测在已有 CPU 环境通过 214 项测试。依赖文件是环境快照；不是新机器全平台保证，也不代表实物收纳通过。

## 工作与复盘

- **当前 R2**：[本周安排](team/2026-12-28.md) · [独立实验入口](artifacts/2026-12-27/r2-exploration/README.md) · [33 组实拍补充实验](artifacts/2026-12-27/r1-evidence-pilot/SUMMARY.md)。
- 周报：[第 4 周](artifacts/2026-12-27/r1-weekly/weekly.md) · [第 3 周](artifacts/2026-12-20/weekly-report/README.md)。
- 历史交接：[早期独立选题和群发 PDF](team/2026-12-21-independent.md) · [三臂参照件与首件检查](artifacts/2026-12-14/triscale-week-plan/RESULT.md) · [实拍任务](team/2026-12-21-real-scenes.md)。旧排期不再作为本轮的交付条件。

## 工程地图

|想了解|代码与证据|
|---|---|
|真实模型与外形|[建模](artifacts/2026-12-19/object-twins/RESULT.md) · [低面与姿态](artifacts/2026-12-19/open-space/RESULT.md) · [小容器多面体排布](artifacts/2026-12-19/support-packing/RESULT.md)|
|空间规划与取放|[固定家具](artifacts/2026-12-19/anchors/RESULT.md) · [层架](artifacts/2026-12-19/tiered-space/RESULT.md) · [贴邻操作区](artifacts/2026-12-19/fixed-stations/RESULT.md)|
|多视角证据|[采集和遮挡](mars-platform/mars_vision/) · [RGB-D 包格式与合成对照](artifacts/2026-12-19/occlusion/RESULT.md) · [实拍代码](artifacts/2026-12-20/real-occlusion/)|
|验证和变更|[预检](mars-platform/mars_preflight/README.md) · [应用测试](mars-platform/tests/) · [工程评审](reviews/MARS-review-20261214/MARS-review.md) · [成果模板](artifacts/TEMPLATE.md)|
|历史与协作|[团队规则](AGENTS.md) · [交接第二章](mars-platform/docs/MARS项目完整技术与工程交接文档（2026-12-14）.md) · [归档说明](docs/archive.md) · [检索](docs/word-index.md)|

旧的手工模板、合成柜回放和预填日志只作历史对照；不以模板成绩、求解器返回值或单测数代替实拍与真人执行验收。
