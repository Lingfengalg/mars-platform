# 结合 MARS 立项申请书的 TidyBot 调研对齐与落地对接方案

> **文档背景**：在完成 `jimmyyhwu/tidybot` 基础调研（`01`–`04` 号文档）后，已收到《MARS 多模态感知与三维重建智能收纳系统》正式立项申请书（北京邮电大学大学生雏雁计划项目，填报日期 2026-11-09，周期 2026-11 至 2027-04）。本文结合申请书确定的 **A/B/C/D/E 五方向分工**、**真实技术栈**与 **2026 年 11 月【前期节点】考核指标**，给出可直接对接团队联调的深化方案。

---

## 一、立项书全景对齐：TidyBot 在 MARS 生态中的准确定位

### 1.1 与立项书已有竞品/文献矩阵的关系
立项申请书（第 4、8–9 页）已建立起清晰的研究坐标系：
* **空间与物品建档侧**：`VGGT [7]` + `SAM 3` + `Open3D` + `ConceptGraphs [1]`（跨视角对象关联）+ `MessyKitchens [2]`（密集接触/防穿透）。
* **布局规划与搬移步骤侧**：`Trimesh` + `OR-Tools CP-SAT` + `TAP-Net [4]` / `Gao et al. [5]`（稳定重排）/ `Running Buffers [6]`（桌面临时缓冲区）；并已对比商业工具 **Seekr**（RoomPlan）与开源项目 **Kept**（Commit `57d3b8e8`）。
* **偏好理解与人机对齐侧**：`HRI 2026 [3]`（空间实用性、习惯便利性、语义分组、常识适宜性四维评价）+ **`TidyBot [8]`** + `Qwen3-VL`。

**TidyBot 的准确坐标（结合源码核查）**：
* TidyBot 解决的是 **“少样本纠偏示例 → LLM 总结自然语言偏好 → 收缩视觉类别词表 → 类别到容器映射”**；
* 它**完全不涉及**立项书所聚焦的“真实三维几何、操作功能空间（开盖/抽拉/插线）、按频次加权的取物遮挡、双方案权衡及 Running Buffers 搬移步骤”；
* 因此，正如立项书创新点 4（第 7 页）所确立的策略，MARS 应**吸纳 TidyBot 的“偏好归纳与来源可追溯”思想，彻底舍弃其 2D/无尺寸查表与机械臂执行链**，以 **统一 `object_id`** 将 TidyBot 式语言归纳接入三维点选与 CP-SAT 求解器。

---

## 二、面向【前期节点（2026年11月）】的直接对接：统一场景数据契约草案

立项申请书第 7 页规定，**2026 年 11 月前期节点**的硬性考核指标之一是五人共同确定“坐标、对象 ID、尺寸、姿态与规则字段”，交付 **1 份场景数据契约** 与 5 个可复跑模块样例。结合 TidyBot 规则接口缺陷分析与立项书 A/B/C/D/E 职责，以下契约草案可直接用于首轮 3–5 件物品小场景联调（以桌面场景为例）：

```json
{
  "schema_version": "0.1.0",
  "scene_id": "desk_demo_01",
  "revision": 3,
  "idempotency_key": "evt_20261117_003",
  "unit": "meter",
  "coordinate_frame": {
    "origin": "front_left_corner_of_support_surface",
    "axes": "+X_right, +Y_depth_into_desk, +Z_up"
  },
  "calibration": {
    "method": "marker_card_or_known_edge",
    "calibration_edge_m": 0.0856,
    "validation_edge_m": null
  },
  "receptacle": {
    "receptacle_id": "rec_desk_01",
    "type": "desk",
    "bounds_xyz": [1.20, 0.60, 0.75],
    "support_planes": [
      { "plane_id": "top_surface", "z": 0.0, "usable_xy": [[0.0, 0.0], [1.20, 0.60]] }
    ],
    "buffer_zones": [
      { "zone_id": "tmp_buffer_01", "center_xy": [0.85, 0.18], "size_xy": [0.30, 0.25] }
    ]
  },
  "objects": [
    {
      "object_id": "obj_router_01",
      "label": "无线路由器",
      "geometry": {
        "rep_type": "box",
        "size_xyz": [0.22, 0.16, 0.18],
        "pose_xyz_yaw": [0.98, 0.46, 0.0, 0.0],
        "source": "USER_MEASURED",
        "allowed_rotations_deg": [0],
        "support_surface_top": false,
        "functional_zones": [
          { "zone_type": "CABLE_PORT_BACK", "offset_xyz": [0.0, 0.10, 0.05] }
        ]
      },
      "attributes": {
        "movable": false,
        "usage_freq": "background",
        "stackable_on_top": false,
        "attr_source": "USER_CONFIRMED"
      }
    },
    {
      "object_id": "obj_toolbox_01",
      "label": "翻盖工具盒",
      "geometry": {
        "rep_type": "box",
        "size_xyz": [0.30, 0.22, 0.12],
        "pose_xyz_yaw": [0.35, 0.18, 0.0, 0.0],
        "source": "VISUAL_EST",
        "allowed_rotations_deg": [0, 90, 180, 270],
        "support_surface_top": false,
        "functional_zones": [
          { "zone_type": "LID_OPEN_CLEARANCE", "clearance_above_z": 0.22 }
        ]
      },
      "attributes": {
        "movable": true,
        "usage_freq": "medium",
        "stackable_on_top": false,
        "attr_source": "LLM_DRAFT"
      }
    },
    {
      "object_id": "obj_headphones_01",
      "label": "头戴式耳机",
      "geometry": {
        "rep_type": "box",
        "size_xyz": [0.20, 0.18, 0.08],
        "pose_xyz_yaw": [0.38, 0.42, 0.0, 0.0],
        "source": "VISUAL_EST",
        "allowed_rotations_deg": [0, 90, 180, 270],
        "support_surface_top": false,
        "functional_zones": []
      },
      "attributes": {
        "movable": true,
        "usage_freq": "high",
        "stackable_on_top": false,
        "attr_source": "USER_CONFIRMED"
      }
    }
  ],
  "rules": [
    {
      "rule_id": "R1",
      "target_id": "obj_router_01",
      "constraint_type": "IMMOBILE",
      "hardness": "HARD",
      "source": "USER_CONFIRMED",
      "raw_text": "路由器不要动",
      "params": {}
    },
    {
      "rule_id": "R2",
      "target_id": "obj_toolbox_01",
      "constraint_type": "CLEARANCE_ABOVE",
      "hardness": "HARD",
      "source": "USER_CONFIRMED",
      "raw_text": "工具盒盖要能随时打开",
      "params": { "min_clearance_z": 0.22 }
    },
    {
      "rule_id": "R3",
      "target_id": "obj_headphones_01",
      "constraint_type": "ACCESS_PREFERENCE",
      "hardness": "SOFT",
      "source": "USER_CONFIRMED",
      "raw_text": "耳机每天要使用",
      "params": { "weight": 0.9, "prefer_front_y": true }
    },
    {
      "rule_id": "R4",
      "target_id": "obj_headphones_01",
      "constraint_type": "PLACE_ON",
      "hardness": "SOFT",
      "source": "LLM_DRAFT",
      "raw_text": "建议放在工具盒顶部节省桌面面积",
      "params": { "support_object_id": "obj_toolbox_01" }
    }
  ]
}
```

**契约中的关键工程护栏（直接针对立项书与 TidyBot 教训）**：
1. **双源隔离字段**：`geometry.source` 严格区分 `VISUAL_EST` 与 `USER_MEASURED`（对应立项书第 5、6 页）；`rules[].source` 严格区分 `LLM_DRAFT`、`USER_CONFIRMED` 与 `GEOMETRY_DERIVED`（对应立项书第 7 页）。
2. **版本与幂等字段**：`revision` + `idempotency_key` 对应立项书第 7 页“版本号与幂等事件机制使重复提交、网络重试和中途改位置得到一致处理”。
3. **验证边与标定边分离**：`calibration_edge_m` 与 `validation_edge_m` 对应立项书第 5 页“严格分开，确保误差评估客观”。

---

## 三、针对立项书 A/B/C/D/E 五个方向的精准对接建议

### 3.1 方向 A（杨士杰：VGGT + SAM 3 协同输入与尺度分离）
* **TidyBot 启发**：TidyBot 用 ChArUco 标定 + 地板瓷砖人工角点标注来换取二维物理精度（`server/camera_alignment.py`），过程繁琐且只适用平面。MARS 用手机环绕拍摄 + VGGT 配合已知长度标定卡对齐尺度，体验上远优于 TidyBot。
* **联调注意**：A 输出的点云与层板平面必须带**明确的局部坐标系原点与法向定义**，否则 B 提取的 `functional_zones`（如“盒盖上方留空”）和 C 的 `swept_volume`（向正前方水平抽出）无法统一方向。

### 3.2 方向 B（杜晟铭：SAM 3 + ConceptGraphs + Trimesh + Qwen3-VL）
* **直接迁移 TidyBot 的两项核心技巧到 Qwen3-VL**：
  1. **动态收敛语义词表**：在跨视角关联得到独立对象裁剪图后，先由用户输入/历史场景词表收敛 Qwen3-VL 的关注维度（物品名称、是否常见固定物、是否有翻盖/抽拉结构、易碎度、日常频次先验），避免模型自由发散。
  2. **少样本纠偏归纳（Few-Shot Summarization）**：当用户在多个储物区域反复修正过类似物品（例如“所有带把手的玻璃杯都不叠放”“充电头都放前排插座区”）时，后端把少量纠偏记录打包进 Qwen3-VL Prompt，先生成一句人类可读的 `# Summary:` 规则说明，再转为结构化 JSON 约束草稿。
* **务必规避 TidyBot 的 3 类错误**：
  * **严禁让 Qwen3-VL 猜三维尺寸做硬约束**（TidyBot Scenario #11 盲猜 `toaster oven` 尺寸出错）：尺寸统一由 A/B 的点云和 Trimesh 包围盒提供，Qwen3-VL 只输出语义常识和软偏好；
  * **严禁自动合并同类容器**：若场景存在“上层格/下层格”或“左工具盒/右零件盒”，在 Prompt 中显式锁定完整 `receptacle_id` 与方位前缀，禁止归纳时笼统合并。

### 3.3 方向 C（耿東轩：OR-Tools CP-SAT + 独立几何检查器 + Running Buffers）
* **TidyBot 零复用，但为 C 提供清晰前置输入规范**：
  * TidyBot 的 `occupancy_map.py`（2D 地板图 + Cython SPFA）完全不适用，C 应坚持用立项书设计的 **Extreme Points 候选生成 + OR-Tools CP-SAT + 独立几何检查器（碰撞/支撑/Swept Volume）**。
  * **落实“日常取用优先” vs “整理少搬动”双方案对比（立项书第 5、6 页）**：建议在 CP-SAT 目标函数中只切换两组透明权重向量（例如：方案一放大 `usage_freq * occlusion_penalty`；方案二放大 `displacement_cost + swap_count`），让 D 在前端清晰展示两套方案的**最大腾出连续空区、取物遮挡改善度与额外搬动件数**。
  * **冲突消解与禁选回传**：当独立检查器或规则预检发现 `R4` 与 `R2` 冲突时，优先返回结构化冲突原因给 D，而不是硬塞进无解的 CP-SAT 模型报 `INFEASIBLE`。

### 3.4 方向 D（郭瑞鑫：React + TypeScript + Three.js 交互闭环）
* **补齐 TidyBot 缺失的关键交互环节**：TidyBot 的 `demo.py` 只有“按回车同意下一步动作”的安全门控，毫无规则修改与冲突处理能力。D 在 11 月首轮小场景及后续迭代中应重点打通：
  1. **图文-三维联动点选**：点击 Three.js 物体模型时，侧边栏同步展开该 `object_id` 的尺寸（标注来源：视觉估算 vs 人工实测）、允许姿态、频次标签与关联自然语言规则。
  2. **AI 草稿 vs 用户硬约束可视化区分**：`LLM_DRAFT` 规则默认带“待确认 / AI 建议”徽章，只有用户点击确认后才转为实心锁定标识；在三维视口中用半透明色块直接渲染 `LID_OPEN_CLEARANCE`（开盖净空）与 `ACCESS_ZONE`（手部抓取预留）。
  3. **冲突卡片交互**：如遇“耳机放工具盒上（AI 建议）”与“工具盒需开盖（用户确认）”冲突，前端直接定位高亮该工具盒及两条冲突规则，提供一键采纳/拒绝/改属性按钮。

### 3.5 方向 E（贺虹博：FastAPI + SQLite + 模型调用与端到端管控）
* **直接落地的 TidyBot 工程资产**：
  1. **SQLite 替代 `openai_cache.pkl`**：在 FastAPI 中实现类似 `openai_cache.py` 的请求缓存表（以 `model_name + prompt_template_version + input_hash` 为键），并在调用 `Qwen3-VL` 时使用 JSON Schema 强制结构化输出 + Pydantic 校验，彻底淘汰 TidyBot 脆弱的字符串 `split('\n')` 解析。
  2. **构造 MARS 专用小规模“偏好规则回归评测集”**：参照 TidyBot `benchmark/scenarios.yml` 与 `benchmark.py` 的思路，配合立项书要求的“5 个场景、30 件独立物品、20 组约束任务”（中期节点二，第 7 页），建立离线自动化测试脚本：每当调整 Qwen3-VL Prompt 或解析逻辑时，一键跑完回归打分，保证不破坏已有场景的规则抽取准确率。

---

## 四、面向立项书“第三方开源组件对照清单”的衔接核查

立项申请书第 8、9 页明确要求交付 **“第三方开源组件与团队自主贡献对照清单（记录版本、权重、许可与修改范围）”**。结合本次已联网实地读取各上游仓库原始 `LICENSE` 文件的核验结果，提前为团队整理以下核心组件合规注意要点（具体版本号与实际选用的本地权重文件需由 E/A/B 在团队代码库核实补齐）：

| 组件名称 | 在 MARS 中的用途（立项书第 8、10 页） | 实地核验的原始许可证（非猜测） | 团队发布/论文/扩展需注意的硬性条款 |
| :--- | :--- | :--- | :--- |
| **VGGT** (`facebookresearch/vggt`) | 方向 A：多视角位姿与稠密三维重建 | **自定义 VGGT License**（v1, `2025-07-29`，含 Acceptable Use Policy） | 非标准 MIT/Apache！① 分发/衍生品须附带原协议全文；② **发表论文/成果时必须书面致谢声明使用了 VGGT**；③ 若涉及商业用途需特别核对所下载权重是研究版（通常受限）还是官方另行授权的商业权重（如 `VGGT-1B-Commercial`）。 |
| **SAM 3** (`facebookresearch/sam3`) | 方向 B：多视角实例分割 | **自定义 SAM License**（`2025-11-19`） | 非 SAM 2 的 Apache-2.0！① **发表论文/成果必须署名致谢**；② 禁止逆向工程提取底层受保护要素；③ 包含严格的出口管制与军事/核/武器用途排除条款，分发时须附带协议副本。 |
| **Qwen3-VL** (`QwenLM/Qwen3-VL`) | 方向 B / E：物品语义理解与常识规则草案 | **Apache License 2.0** | 对商业使用、修改与网络服务高度友好；需保留原版权声明、Apache 2.0 副本，并在修改文件中标注更改说明；含明确专利授权与专利报复条款。 |
| **Open3D** (`isl-org/Open3D`) | 方向 A / B：点云滤波与几何处理 | **MIT License** | 极其宽松，保留版权与 MIT 声明即可（如额外启用第三方可选扩展包需另行核对各包自身许可）。 |
| **Trimesh** (`mikedh/trimesh`) | 方向 B：支撑面与简化网格分析 | **MIT License** | 极其宽松，保留版权与 MIT 声明即可。 |
| **OR-Tools** (`google/or-tools`) | 方向 C：CP-SAT 约束求解器 | **Apache License 2.0** | 商业与闭源友好，保留版权声明与 NOTICE 即可。 |
| **TidyBot** (`jimmyyhwu/tidybot`) | 偏好归纳思想与测试脚本设计参考 | **MIT License** | 借鉴思路或参考其 `benchmark/`、`openai_cache` 结构均可；**切勿把原 `server/requirements.txt` 中的 `fpdf2`（LGPL-3.0）或已停服的 `openai==0.26.1` 带入 MARS 依赖树**。 |

---

## 五、立即可执行的下一步行动建议（针对 2026 年 11 月前期节点）

1. **本周五前联合冻结场景契约**：由 **E（贺虹博）** 牵头，五人基于本文第 2 节的 JSON Schema 草案在一次 30 分钟组会中对齐 3–5 件物品样例（推荐直接用“路由器 + 工具盒 + 耳机 + 水杯”），定稿首版契约字段。
2. **建立双对照基线（立项书第 4 页要求）**：
   * 在前期 3–5 件物品桌面上，同步记录 **Kept（`57d3b8e8`）**、**TidyBot（仅偏好映射逻辑）** 与 **MARS 联合原型** 在同一场景下的输出差异，直接为后续结题报告与“相同真实场景对比定量验证”积累第一手对照素材。
3. **补充剩余私有资料（如后续需继续辅助编码联调）**：目前仍仅缺 **现有 MARS 原型仓库源码（FastAPI + React/Three.js）** 与 **实拍 3–5 件物品测试图集**；一旦提供，即可直接将上述契约与 Qwen3-VL 结构化规则解析模块接入现有仓库。
