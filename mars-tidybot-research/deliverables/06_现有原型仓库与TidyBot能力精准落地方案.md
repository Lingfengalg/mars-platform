# 现有原型仓库 (`ai-storage-assistant`) 与 TidyBot 能力精准落地方案

> **源码核验基线**：[`Lingfengalg/ai-storage-assistant`](https://github.com/Lingfengalg/ai-storage-assistant) `main` 分支，Commit SHA **`b7367163f242002d1cb703e9a102b13ec86bc50d`**（本地下载解压目录 [`ai-storage-assistant-main`](file:///mars-tidybot-research/sources/ai-storage-assistant-main)）。本方案将 TidyBot 调研结论直接映射到团队现有代码的精确文件、类与接口上。

---

## 一、现有原型仓库能力与缺口审计

### 1.1 已有高质量工程底座（可直接复用，切勿推倒重来）
1. **严格的领域数据契约与单位标准**（[`backend/app/models.py#L1-L63`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/backend/app/models.py#L1-L63)）：
   * 全域统一**正整数毫米**，坐标系明确约定 `x=右, y=后, z=上`，物品位置表示左前下角；`Model` 基类已开启 `ConfigDict(extra="forbid")`（严格拒绝未知字段），非常契合后续校验 LLM 输出。
   * 已具备 `Shelf.columns` / `divider` 多列隔板模型、`Item.movable`（锁定不可移动）、`Item.allow_rotation`（90° 正交旋转）与 `Item.measurement_source`（`"synthetic" | "manual" | "sensor"`）。
2. **规划器与几何检查器解耦**（[`backend/app/geometry.py#L29-L74`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/backend/app/geometry.py#L29-L74)、[`backend/app/planning.py#L36-L71`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/backend/app/planning.py#L36-L71)）：
   * `validate_layout()` 独立于 `plan_scene()` 校验全部在库物品、固定项锁定、边界及格间碰撞；`plan_scene()` 绝不直接改库存，仅返回带 `input_version` 的 `Plan`。
3. **成熟的 SQLite 乐观并发与幂等事务**（[`backend/app/store.py#L135-L171`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/backend/app/store.py#L135-L171)）：
   * 写操作全部通过 `BEGIN IMMEDIATE` + `expected_version` + `request_id` + `signature` 校验，已有 `scenes` 场景库单活动场景约束与 `events` 审计表。
4. **前端 Three.js 工作台与 OpenAPI 契约同步链**（[`frontend/src/components/SceneViewer.tsx`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/frontend/src/components/SceneViewer.tsx)、[`frontend/src/api/client.ts`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/frontend/src/api/client.ts)）：
   * `frontend/src/geometry.ts` 已实现后端 `(x, y, z)` 到 Three.js `(x, z, y)` 的唯一转换；应用布局强制要求 `execution_confirmed: true`。
5. **VGGT 独立重建实验原型**（[`demo/README.md`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/demo/README.md)、[`docs/validation.md`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/docs/validation.md)）：
   * 已于 2026-11-04 在 RTX 4090 D 上完成合成与真实书架多视角点云验证（4–6 张图约 24s 导出 30,000 点，明确了 `crop` 预处理上下裁边 12.5% 及需要 A4 尺度卡与俯/仰拍补充的拍摄协议）。

### 1.2 对照立项书与 TidyBot 调研发现的当前核心缺口
1. **物品录入/属性修正路由缺失**（[`docs/verification.md#L79`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/docs/verification.md#L79) 亦已指出）：目前只有 `/api/items/{id}/movable`，尚无新增物品、编辑尺寸/类别/常用频次/开盖留空的写入端点；`/api/perception/capabilities` 目前固定返回 `available: False`（[`backend/app/main.py#L232-L238`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/backend/app/main.py#L232-L238)）。
2. **语义规则与偏好层完全空白**：`Item` 仅有 `category: str` 与 `movable: bool`，没有“常用度/取用频率”、“上方开盖净空 `clearance_above_mm`”、“自然语言约束规则集（区分 `LLM_DRAFT` 与 `USER_CONFIRMED`）”及“规则冲突结构”。
3. **规划排序隐含逻辑与高频取用相反**：核读 [`backend/app/planning.py#L24-L43`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/backend/app/planning.py#L24-L43) 与 [`frontend/src/components/SceneViewer.tsx#L41`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/frontend/src/components/SceneViewer.tsx#L41) 可知，前端主视角相机位于 `z = -1500`（即 `y = 0` 为最靠近用户的**前缘**），而当前 `plan_scene()` 按“底面积从大到小”优先填满 `y = 0` 前排——这会导致**体积大的低频物品（如工具盒）自动霸占前排，高频小物品（如耳机）反而被挤到后排**，正与交接文档桌面案例的痛点一致。
4. **搬移执行顺序缺失**：`Plan` 目前只有目标 `placements` 字典与 `moved_count`，尚无解决位置互换/前置遮挡的 `steps`（搬移步骤序列）字段。

---

## 二、逐文件精确接入改造方案（将 TidyBot 优势融入现有架构）

### 2.1 `backend/app/models.py` —— 扩展严格契约（保留 `extra="forbid"`）
保持现有 `Scene`/`Item`/`Plan` 向后兼容（缺省值保证现有 45 项 `pytest` 不被破坏），建议增量扩展如下字段与模型：

```python
# 1. Item 增加语义与功能空间字段（带默认值以兼容现有 demo_scene 与全部单元测试）
class Item(Model):
    # ... 保留原有 id, name, category, size, placement, movable, allow_rotation, status ...
    measurement_source: Literal["synthetic", "manual", "sensor", "visual_est"] = "synthetic"
    usage_freq: Literal["high", "medium", "low"] = "medium"
    clearance_above_mm: int = Field(default=0, ge=0, le=2000, strict=True)  # 如工具盒开盖需预留 220mm
    category_source: Literal["synthetic", "llm_draft", "user_confirmed"] = "synthetic"

# 2. 新增偏好总结与结构化规则契约（直接承接 TidyBot 两阶段归纳 + 来源可追溯）
class PreferenceRule(Model):
    id: str
    target_scope: Literal["item", "category"]
    target_id: str  # 对应 Item.id 或规范化 category 名
    constraint_type: Literal[
        "IMMOBILE",           # 对应：路由器不要动
        "CLEARANCE_ABOVE",    # 对应：工具盒盖要能打开（上方留空）
        "ACCESS_PREFERENCE",  # 对应：耳机每天用（优先前缘 y 靠前）
        "SHELF_GROUPING",     # 对应：同类集中放置于某层/某格（TidyBot 核心归类规则）
        "FORBIDDEN_STACK",    # 对应：禁止上方堆叠
    ]
    hardness: Literal["HARD", "SOFT"]
    source: Literal["LLM_DRAFT", "USER_CONFIRMED", "GEOMETRY_DERIVED"]
    raw_text: str
    params: dict[str, int | float | bool | str] = Field(default_factory=dict)

class RuleConflict(Model):
    conflict_id: str
    rule_ids: list[str]
    reason: str
    suggested_resolutions: list[str]

class MoveStep(Model):
    step_index: int = Field(ge=1, strict=True)
    item_id: str
    action: Literal["move_to_buffer", "move_to_target"]
    description: str

# 3. Scene 与 Plan 的平滑扩展
# Scene 增加: rules: list[PreferenceRule] = Field(default_factory=list)
# Plan  增加: mode: Literal["access_first", "min_move"] = "access_first"
#             steps: list[MoveStep] = Field(default_factory=list)
```

> **设计红线（来自 TidyBot + 立项书）**：凡 `source == "LLM_DRAFT"` 的规则，在前端确认转正为 `USER_CONFIRMED` 前，**后端禁止将其编译为 `HARD` 约束**，只允许作为软提示预览。

### 2.2 `backend/app/store.py` —— 用 SQLite 替代 TidyBot `pickle` 缓存
1. **新增 `llm_cache` 表**（位于 `Store.initialize()` 建表脚本内）：
   ```sql
   CREATE TABLE IF NOT EXISTS llm_cache (
       cache_key TEXT PRIMARY KEY,   -- sha256(model + prompt_version + normalized_input)
       model TEXT NOT NULL,
       prompt_version TEXT NOT NULL,
       response_json TEXT NOT NULL,
       created_at TEXT DEFAULT CURRENT_TIMESTAMP
   );
   ```
   * **收益**：既继承了 `tidybot/benchmark/openai_cache.py` 节省调试经费、支持离线确定性回归的优点，又规避了多进程写 `pickle` 竞态风险，无缝融入团队的单库 SQLite 事务架构。
2. **规则变更新增审计**：将 `rules` 随 `Scene` 一起序列化在 `scenes.body` 内，任何规则的“采纳/驳回/编辑”均复用现有 `store.mutate(request_id, expected_version, signature, change)`，天然获得版本冲突拦截（409）与幂等保护。

### 2.3 `backend/app/main.py` —— 补齐物品录入并接入 Qwen3-VL 规则草案接口
在现有路由基础上，分两步安全接入（严禁 AI 幻觉直接写库）：
1. **先补齐人工/重建确认写接口（打通“真实物品进新柜体”）**：
   * `POST /api/items`（走 `mutate`）：录入新物品（含 `size`、`measurement_source`、`usage_freq`、`clearance_above_mm`、`placement`），提交时立即执行 `validate_layout` 校验。
   * `PATCH /api/items/{item_id}`（走 `mutate`）：修正已建档物品的尺寸（如由 `visual_est` 改为 `manual`）、类别与开盖留空高度。
2. **再接入 TidyBot 式“自然语言 → 规则草案”接口（读语义草稿 + 独立确认落库）**：
   * `POST /api/rules/infer-draft`（**不修改数据库场景版本**）：
     * 输入：`utterances`（如 `"路由器不要动、耳机每天用、工具盒盖要能打开"`）+ 可选的少量用户过往摆放/纠偏示例（Few-Shot，借鉴 TidyBot `construct_summarization_prompt`）。
     * 流程：先查 `llm_cache`；未命中则调用 `Qwen3-VL` / 文本模型生成 ① **人类可读总结文本 `summary`** + ② **收缩后的规范类别列表 `categories`**（控制识别词表范围，复刻 TidyBot CLIP 从 52.3% 到 95.5% 的关键机制） + ③ **严格符合 `PreferenceRule` JSON Schema 的 `LLM_DRAFT` 规则列表**。
     * **前置冲突预检**：后端比对这批草案与当前 `Scene` 内已有 `USER_CONFIRMED` 硬约束、层板净高（如 `item.size.height + clearance_above_mm > shelf.size.height`）和锁定项，直接随响应返回 `conflicts: list[RuleConflict]`。
   * `POST /api/rules/confirm`（走 `mutate`）：接收用户勾选保留/修改后的规则列表，将 `source` 升格为 `USER_CONFIRMED`，递增 `scene.version`，供规划器使用。
   * 同步更新 `GET /api/perception/capabilities`：当真正接入 `Qwen3-VL` / `VGGT` / `SAM 3` 时如实返回可用模块与模型版本，否则继续保持诚实降级标记。

### 2.4 `backend/app/geometry.py` & `backend/app/planning.py` —— 从贪心基线向 CP-SAT 演进
1. **`geometry.py` 扩展净空硬约束**：
   * 在 `fits(item, place, shelf)` 中（[`geometry.py#L39`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/backend/app/geometry.py#L39)）：将高度检查升级为 `item.size.height + item.clearance_above_mm <= shelf.size.height`（单层不可任意堆叠阶段，直接保障了“翻盖工具盒塞进柜格后依然能打开盒盖”）。
2. **`planning.py` 升级与双方案对比（适配方向 C 耿東轩）**：
   * **基线立即修补**：在排序与遍历顺序中纳入 `usage_freq` 权重（高频物品优先分配 `y` 更小的前排候选点，或提供 `mode="access_first"` vs `mode="min_move"` 参数切换，立项书第 5 页要求）。
   * **接入 OR-Tools CP-SAT**：保持 `plan_scene(scene, mode=...) -> Plan` 签名不变（`algorithm` 扩展 `"greedy-shelf-v1" | "cpsat-v1"`），用同一套 `validate_layout` 独立复核 CP-SAT 输出，并对比相同真实场景下的 `moved_count`、前排遮挡惩罚与可行率。
   * **生成 `steps`（搬移顺序）**：基于物品初始位置 `item.placement` 与目标位置 `plan.placements[item.id]` 的有向占空冲突图，自动识别死锁并插入暂存步骤 `move_to_buffer`，填充 `Plan.steps` 返回前端。

### 2.5 `frontend/` —— 在现有工作台内补齐规则核对与净空可视化（适配方向 D 郭瑞鑫）
1. **`SceneViewer.tsx` 增加“功能净空包络”渲染**：
   * 当物品 `clearance_above_mm > 0`（如常开工具盒），在 [`SceneViewer.tsx#L108-L120`](file:///mars-tidybot-research/sources/ai-storage-assistant-main/frontend/src/components/SceneViewer.tsx#L108-L120) 物品上方额外绘制虚线/半透明绿框（若净高越界或冲突则变红），让“为什么不能往工具盒上放耳机”一目了然。
2. **`App.tsx` 增加“规则与冲突抽屉/卡片”**：
   * 增加自然语言输入框调用 `POST /api/rules/infer-draft`，将返回的 `LLM_DRAFT` 规则与 `RuleConflict` 展示为待审校列表（区分“AI 建议”与“已确认硬约束”标签）；用户一键勾选/修改参数后调用 `POST /api/rules/confirm`；在预览建议布局时同时展示 `Plan.steps`（先搬哪件、再放哪件）并保留现有的 `execution_confirmed: true` 最终确认护栏。
3. **契约同步流程**：后端改完 `models.py` 后，运行已有脚本 `backend/scripts/export_openapi.py` 刷新 `shared/openapi.json`，再运行 `npm --prefix frontend run types:api` 自动更新 `frontend/src/api/schema.d.ts`。

---

## 三、结合仓库现状的立即可执行联调顺序（2026 年 11 月前期节点冲刺）

1. **第 1 步（方向 E 贺虹博 + C 耿東轩，1–2 天）**：在 `models.py`、`geometry.py` 落地 `usage_freq` 与 `clearance_above_mm`（保持原有 45 个 `pytest` 全部通过，新增对应单测与桌面 3 件套示例场景替换或并列于 `demo.py`）；用 `export_openapi.py` 更新契约快照。
2. **第 2 步（方向 B 杜晟铭 + E 贺虹博，2–3 天）**：基于本报告设计的 `PreferenceRule` JSON Schema，用桌面测试样例编写离线 Prompt 单元测试，打通 `POST /api/rules/infer-draft` 与 `llm_cache`（可先接入可用 `Qwen3-VL` / OpenAI 兼容 API 或先用离线测试桩验证协议解析与冲突检查）。
3. **第 3 步（方向 D 郭瑞鑫，2–3 天）**：同步生成 `schema.d.ts`，在 `SceneViewer.tsx` 渲染开盖留空框，在 `App.tsx` 跑通“输入自然语言 → 展示 AI 草稿与冲突 → 用户确认 → 生成先拿耳机再移工具盒的布局建议 → 确认执行写库”的端到端闭环。
4. **第 4 步（方向 A 杨士杰 + B 杜晟铭，随后衔接）**：按 `docs/validation.md` 修订后的带 A4 纸＋俯/仰拍协议实拍“书桌（路由器+工具盒+耳机）”3–6 张照片，跑通 `demo/` VGGT 点云对齐整数毫米坐标系后，通过 `POST /api/items` 写入 `backend/` 完成从真图到规则规划的全线贯通。
