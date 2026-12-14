# TidyBot 可直接迁移模块与算法参考精简清单（面向 MARS）

> **核心结论先行**：TidyBot 是机器人地面拾放系统，**没有三维几何、开盖净空、高频取用与搬移顺序算法**；它对 MARS（`ai-storage-assistant`）真正能直接挪用的不是“空间规划代码”，而是 **“偏好归纳 Prompt 模板 + 请求缓存机制 + 基准回归评测集 + 词表收敛分类算法”**。MARS 现有的整数毫米 `geometry.py` 与 SQLite 事务架构已经领先 TidyBot，应保留并在此基础上补齐。

---

## 一、可直接迁移 / 轻改挪用的部分（MIT 许可，可直接复制改写）

| TidyBot 原文件与位置 | 原功能 | 直接挪用到 MARS 的位置与改法 |
| :--- | :--- | :--- |
| **`benchmark/openai_cache.py`** (`#L10-L58`) | 输入-响应本地持久化缓存 + 限流退避重试 | **挪入 `backend/app/store.py`**：直接复用“请求归一化键查缓存 + 失败重试”逻辑；将存储由 `pickle` 改为 SQLite `llm_cache` 表，将 `openai.Completion`（`text-davinci-003` 已停服）替换为 `Qwen3-VL` / Chat 接口。 |
| **`benchmark/benchmark.py`** (`#L5-L64`) + **`scenarios.yml`** | 96 场景偏好泛化测试集与 `check_placements` 打分器 | **挪入 `backend/tests/`**：直接把这 96 场景（672 对样本）和打分脚本作为 MARS 规则抽取模块的**离线回归基线**，验证新版 Prompt 在纯语义归类上不低于 TidyBot 的 91.2%。 |
| **`server/summarization.ipynb`** (`#L35-L120`) | Few-Shot Pythonic `# Summary:` 偏好归纳与类别抽取 Prompt | **挪入后端规则草案接口**：直接沿用它的**“先给 1–3 个示例 → 诱导生成一句话规则总结 → 提取精简类别”**模板，把末尾输出由字符串改为严格 JSON Schema（对应 `PreferenceRule`）。 |

---

## 二、可直接挪用的具体算法 / 计算小函数

| 算法 / 计算方式 | 原实现位置与原理 | 在 MARS 中的直接用法 |
| :--- | :--- | :--- |
| **1. LLM 词表收敛驱动视觉分类** | `server/summarization.ipynb#L112-L120` + `server/object_detector_server.py#L24-L48`：先由 LLM 提取当前场景 2–5 个类别词，再用 `CLIP` 计算 `(100.0 * img @ txt.T).softmax()`，准确率从全词库 **52.3% → 95.5%**。 | **直接用于方向 B（杜晟铭）**：SAM 3 分割出物体或跨视角关联后，先用上下文/规则归纳收缩候选类别短表，再做零样本分类或匹配，显著降低同款/杂物误识。 |
| **2. 多模板文本特征平均（Prompt Ensembling）** | `server/vild.py#L134-L166`：`build_text_embedding()` 对每个类别套用多句描述模板编码，L2 归一化求均值并缓存 `text_features_cache`。 | **直接用于方向 B 找物/归类**：若使用图文向量做物品检索或类别初判，可直接复制该 L2 均值融合与内存缓存计算函数提升稳定性。 |
| **3. 已知静态背景框过滤** | `server/demo.py#L88-L191`：`filter_detection_output()` 把已知容器与本体投影区间构造为 `ignore_boxes`，跳过相交检测框。 | **可用于方向 A/B 前景过滤**：将已重建确认的固定层板、隔板或固定设备（如路由器）投影区域设为忽略掩码，避免后续帧重复把固定结构当成待收纳新物品。 |
| **4. 2D 掩码内切中心与二阶矩朝向（备用小算法）** | `server/demo.py#L28-L44`：`get_grasp(mask)` 用 `cv.distanceTransform` 求最内点作中心，用图像中心矩 `0.5 * atan2(2*mu11, mu20-mu02)` 求主轴方向。 | **仅供方向 B 粗估参考**：MARS 已有三维点云，优先用 `Open3D/Trimesh` 算三维 OBB 朝向更准；仅在单视角 2D SAM 掩码需要快速给出中心和平面旋转初值时可直接复用这 15 行代码。 |

---

## 三、值得直接借鉴的工程处理方式（思维模式迁移）

1. **离线规则固化 + 在线零 LLM 解耦**：TidyBot 仓库实际代码（`demo.py#L65,L235`）在主执行循环里**完全不调大模型**，只读取离线生成好的 YAML。MARS 应照搬这一模式：用户确认规则后固化进 SQLite，**拖动交互、CP-SAT 规划和校验全部纯本地确定性运行**。
2. **先出可读摘要让人确认，再落地结构化约束**：TidyBot 的 `# Summary:` 天然便于人眼检查。MARS 在把自然语言转成 `PreferenceRule` 时，先让前端展示人能看懂的总结句和来源标签（`LLM_DRAFT` vs `USER_CONFIRMED`），用户点确认后再进规划器。
3. **两阶段归纳优于直接让模型猜结果**：TidyBot 实测“先总结规则再预测”（91.2%）比“直接给示例让模型猜摆法”（78.5%）高 **12.7%**。MARS 绝不能让 `Qwen3-VL` 直接输出摆位坐标，而应先归纳约束与用途标签，再交给 `CP-SAT` 求解坐标。

---

## 四、明确不能挪用 / 必须舍弃的部分

| TidyBot 原模块 | 不可用原因 | MARS 的替代方案（现有或自研） |
| :--- | :--- | :--- |
| **`server/occupancy_map.py` & `shortest_paths.pyx`** | 是 2D 地板膨胀 + Cython SPFA 小车绕障路径，无高度/层板/堆叠/手部取放概念。 | **保留并升级 `ai-storage-assistant` 现有的 `geometry.py` + `planning.py`（接 OR-Tools CP-SAT）**。 |
| **`server/demo.py#L255-L262` 防叠放逻辑** | 仅对茶几/沙发做 1D 轴向硬编码偏移，且容器位置尺寸全部写死 YAML。 | 使用整数毫米 3D 包围盒检查、`clearance_above_mm` 留空与搬移步骤 `steps`。 |
| **`server/vild.py` 检测器本体** | 依赖 TensorFlow 2.9 旧静态图与 TPU 检查点，且对衣物等易碎裂漏检（论文 Table 7）。 | 沿用立项书已定型的 **VGGT + SAM 3 + Qwen3-VL**。 |
| **`robot/` 整目录 & 吊顶 ArUco 标定** | 面向 Kinova 机械臂和未开源移动底盘 `Mobile_Manipulation_Dev`，且依赖 `fpdf2`（LGPL-3.0）。 | 全部剔除；MARS 坚持手机多视角拍照 + A4 标定卡。 |
