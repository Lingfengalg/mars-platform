# MARS 系统架构与验收边界

2026-12-20 · [运行入口](../README.md) · [实拍基线](../artifacts/2026-12-20/real-occlusion/RESULT.md) · [本轮任务](../team/2026-12-21-real-scenes.md)

**目标是整理散件，而不是重新布置家具。** 物品既可能在地上，也可能位于桌面、层板、容器或另一件物体上。给定房间内的原位锚点与可用承托，系统应说明“哪一件、在哪、看到了什么、可不可以放、怎样拿出来”。当前最重要的界面是感知证据与正式库存之间的人工核对。

## 1. 系统边界

```mermaid
flowchart LR
  subgraph Capture["现场采集"]
    Phone["手机 · 多角度原图"] -->|扫码上传| Pair["电脑 8098 · 单批会话"]
  end
  subgraph GPU["受控 Linux GPU 节点"]
    Node["SSH 子进程"] --> DA["DA3-LARGE-1.1"]
    DA --> Plane["A4 定标与工作面纠偏"]
    Plane --> Seg["Mask R-CNN 与几何片段"]
    Seg --> ID["三维同号与观测反投"]
    ID --> Vox["遮挡图与体素证据"]
  end
  Pair -->|SSH 标准输入| Node
  Vox -->|报告与 RGB-D 包| Pair
  Pair --> Review["独立复核 · 轮廓 / 点云 / 切片"]
  subgraph Desktop["本机工作台 8097"]
    Inventory["手工盘点 / 清单预检"] --> Geometry["原位锚点、低面物品与承托"]
    Geometry --> Open["开放空间候选搜索"]
    Geometry --> Box["小容器约束规划"]
    Open --> Check["几何和搬移复核"]
    Box --> Check
    Check -->|现场确认| Ledger["场景状态与可撤回台账"]
  end
  Review -.->|人工核验和录入，没有自动入库接口| Inventory
  Bench["实拍基准 · 首视角传感器尺度"] -.->|独立评测，非现场入口| ID
```

- **电脑端**：配对服务不挂载完整工作台、数据库或原图目录。台账工作台只在本机启动；旧接口 `/api/scenes/upload-photos` 仅存档，不能触发模型。
- **推理端**：非交互 SSH 单次作业，不开公网 HTTP 推理端口。服务端选择受信别名和专用 SSH 配置，手机不能传主机、命令或文件路径。连接失败不自动转本机显卡。
- **人工界面**：诊断结果带 `execution_authorized=false`。不同照片里的同号是本批次的身份假设，不是跨批次资产编号。手机中的物品类别线索不代表可承重、可倒置或可堆叠。
- **评测端**：公开集 RGB 由远端前向，点云尺度与后续几何在独立评测脚本中处理；GT 掩码只用于评分。公开集不是在手机采集页导入的 A4 现场样本。

## 2. 从一张照片到一条遮挡关系

```mermaid
sequenceDiagram
  participant P as 手机
  participant C as 配对电脑
  participant R as 远端节点
  P->>C: 建批并按序上传 4–12 张原图
  C->>C: 检查配对状态、批次号、大小和顺序
  C->>R: 最后一张到齐，发送范围和图片字节
  R->>R: EXIF、重图检查、相机和深度估计
  alt 标定或相机检查失败
    R-->>C: 失败原因和补拍建议
    C-->>P: 不提供替代结果
  else 几何通过
    R->>R: 生成片段并三维关联
    R->>R: 多视角投影、遮挡和体素判定
    R-->>C: gzip JSON 与配准 NPZ
    C-->>P: 按机位查看原图、编号、点云、切片
  end
  P->>C: 手动清除本批结果
```

|阶段|实现与输入|产物 / 拒绝条件|
|---|---|---|
|采集|[phone.py](../mars-platform/backend/phone.py)、[phone.js](../mars-platform/frontend/phone.js)|同一静态场景；单张 ≤24 MiB，整批 ≤144 MiB；扫码凭证不入 URL 查询串。局域网是 HTTP，限可信网络。|
|传输|[phone_link.py](../mars-platform/backend/phone_link.py)、[phone_node.py](../mars-platform/mars_vision/phone_node.py)|长度前缀、定长图片和分阶段消息；拒绝错序和断包。批次失败、过期或清除后不得继续取结果。|
|A 重建|[phone_worker.py](../mars-platform/mars_vision/phone_worker.py)|DA3-LARGE-1.1，`use_ray_pose=True`，长边 448。保留模型网格上的 RGB、光轴深度、相对置信、K、世界到相机外参。缺输出不猜。|
|D 定标 / L2.5|[phone_geometry.py](../mars-platform/mars_vision/phone_geometry.py)|检测白纸四边形，利用内缩区域深度拟合平面、检查长短边和跨视角一致性。建议 3 个以上清晰机位，至少 2 个具视差的有效候选。输出显式 `scale_mm_per_unit`，高度另验。|
|B 分件|[fragments.py](../mars-platform/mars_vision/fragments.py)、[identity.py](../mars-platform/mars_vision/identity.py)|COCO 掩码之外保留几何片段；共用 [pixel_to_3d_map.py](../ai-storage-assistant/integration_lab/pixel_to_3d_map.py) 内缩 1–2 px，置信/跳变过滤，跨视角深度一致才支持同号。不是二维邻帧框跟踪。|
|遮挡与复核|[occlusion.py](../mars-platform/mars_vision/occlusion.py)、[volume.py](../mars-platform/mars_vision/volume.py)、[report.py](../mars-platform/mars_vision/report.py)|每个机位分别报告前物→后物、投影像素与可见片段。颜色相同不等于同一件；前后遮挡不等于上下承重。|

### 接口与坐标

- 电脑回环端 `POST /api/pair` 获取配对信息；`POST /api/batches/{area}/{count}` → `PUT /api/batches/{job}/{number}`（从 0 开始）→ `GET /api/status` → `GET /api/result/{job}/{report或capture}`。每批完成后可 `DELETE /api/batches/{job}`。正常结束清理临时原图，预览与 NPZ 仍含图像，清除前不得分享。
- [配准契约](../mars-platform/mars_vision/io.py)：`mars.rgbd.v1`，`units=mm`，`depth=camera_z`，`coordinates=floor_xyz`。逐帧光心、三轴、内参、RGB、深度、置信图，局部标签可选。NPZ 不是原始 DA3 点图，不能靠改扩展名导入。
- 工作范围左前底角为原点，X 向右、Y 向内、Z 向上；桌面采集的 Z=0 是桌面，不是房间地面。现场需明确坐标变换后才能复用到另一个工作区。柜内原点独立。当前窗口为 1200 × 960 × 720 或 2400 × 1920 × 1440 mm，不代表自动测得房间尺寸。
- `upload → decode → reconstruct → calibrate → segment → occlusion → done`，任何失败进入 `failed`；处理未完成不得查看旧包。服务器端要求有有效 SSH 连接；不在客户端提供远程地址编辑。

### 怎样看物体后面

一个机位只提供首个表面之前的通视证据。被挡的部分只能借助其他机位；均未看到时保持未知。切片分未覆盖、表面、单向通视、多向通视、疑似物内、观测矛盾、遮挡未知七类。整格通视还要考虑格子投影范围、误差带及机位夹角，至少约 12° 的方向差才可形成多向证据。冲突格达到 `max(8, 表面命中格数 × 1%)` 时停用融合空位提示。改变阈值不是复核误差来源的替代方案。

## 3. 从已确认清单到整理方案

|环节|责任模块|必须保持|
|---|---|---|
|输入与追溯|[main.py](../mars-platform/backend/main.py)、[space_sheet.py](../mars-platform/mars_core/space_sheet.py)、[storage.py](../mars-platform/backend/storage.py)|新建空间与柜格分开。先预检后提交，变更检查版本；借出、归还、撤回须可追溯。|
|物体模型|[object_models.py](../mars-platform/mars_core/object_models.py)、[low_poly.py](../mars-platform/mars_core/low_poly.py)、[resting.py](../mars-platform/mars_core/resting.py)|展示网格、碰撞包络、接触面分别处理。用分件多面体缩小空包络，不牺牲突出部位；扳手平放，按压瓶按最高状态计，不额外预留柜内按压动作。|
|固定结构与承托|[furnishings.py](../mars-platform/mars_core/furnishings.py)、[support.py](../mars-platform/mars_core/support.py)、[space_geometry.py](../mars-platform/mars_core/space_geometry.py)|不移动重家具。层板高度和净空、可承托区域、重量与累计载荷、重心投影、取出通道分别验证。未知承重不得按无限处理。|
|开放空间|[space_planner.py](../mars-platform/mars_core/space_planner.py)、[space_replay.py](../mars-platform/mars_core/space_replay.py)|原位优先、按用途归类、确定性候选搜索，保护操作区和通道。复核移动依赖、缓冲与终态，不宣称全局最优。|
|容器分支|[stage_planner.py](../mars-platform/mars_core/stage_planner.py)、[packing.py](../mars-platform/mars_core/packing.py)|在给定边界和有限姿态内搜索。小容器验证不等于整屋路径和实物搬运验收。|
|人工决策|[stage_rules.py](../mars-platform/mars_core/stage_rules.py)、[stage_c_vlm.py](../mars-platform/mars_core/stage_c_vlm.py)|偏好从 LLM_DRAFT 到 USER_CONFIRMED 才能生效。若运行 VLM，须三次真实调用、逐次清洗、无多数待审。当前手机分支没有自动输出 VLM 物理属性。|

开放空间预览通过不代表搬完。`POST /api/scenes/{scene_id}/record-layout` 由现场核对后触发，检查待复核项和搬移步骤，独立复验通过才更新可移动件原位。不可把候选直接覆盖原位。

## 4. 验收从哪一步开始

|数据来源|能回答|不能回答|
|---|---|---|
|[合成受控对照](../artifacts/2026-12-19/occlusion/RESULT.md)|有相机参数和确定真值时，几何保护逻辑是否按预期执行|真实手机精度或错误率|
|[19 组公开实拍](../artifacts/2026-12-20/real-occlusion/RESULT.md)|跨视角分件、重遮挡、配准矛盾，以及带首帧尺度的误差|手机自动 A4 通过率、物品承重、房间可用体积|
|[手机入口](../artifacts/2026-12-20/phone-scan/RESULT.md)|传输、远端调用、缺 A4 的真实负例与错误处理|实体手机现场成功批次、独立高度精度、真实搬移效果，仍需实验|

新结果须保留预测、版本、失败样本与验收分母；只交模型权重、截图或一次“看起来正确”的演示都不足以验收。
