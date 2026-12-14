# MARS 项目背景下的 TidyBot 开源项目调研与迁移分析报告

> **调研交接承接说明**：本报告依据《MARS 项目背景与 TidyBot 调研交接》要求完成。所有关于 TidyBot 的功能陈述、模块拆解与性能指标均严格区分 **①论文方案（arXiv:2305.05658v2）**、**②仓库当前实现（`jimmyyhwu/tidybot` commit `c060278de5`）**、**③项目主页演示效果** 与 **④本调研的离线验证及工程推断**。报告中不默认存在未提供的 MARS 私有原型仓库、测试数据、GPU 节点或 OpenAI API 密钥。

---

## 一、项目概况

### 1.1 基本信息与官方资源
* **项目名称**：TidyBot: Personalized Robot Assistance with Large Language Models
* **核心作者**：Jimmy Wu (Princeton), Rika Antonova (Stanford), Adam Kan, Marion Lepert, Andy Zeng (Google), Shuran Song (Columbia), Jeannette Bohg, Szymon Rusinkiewicz, Thomas Funkhouser
* **发表信息**：IEEE/RSJ IROS 2023；扩展版发表于 *Autonomous Robots (AuRo)* 特刊（2023 年 10 月 11 日更新为 [arXiv:2305.05658v2](https://arxiv.org/abs/2305.05658)，共 21 页）。
* **项目主页**：[https://tidybot.cs.princeton.edu/](https://tidybot.cs.princeton.edu/)（含论文 PDF、海报、4 个真机测试 4x 加速视频、1 个带标注主视频及技术介绍视频）
* **开源仓库**：[https://github.com/jimmyyhwu/tidybot](https://github.com/jimmyyhwu/tidybot)
  * **核验 Commit SHA**：`c060278de506699b46ff7361357109cf9dcd5654`（`main` 分支，最近提交日期 `2023-09-12`，共 13 个 commits；无 Tag/Release，0 Open Issues / 6 Closed Issues，0 PRs）。
  * **仓库开源协议**：MIT License（[`LICENSE`](file:///mars-tidybot-research/sources/tidybot-main/LICENSE#L1-L21)）。
  * **关联后续项目（背景补充）**：同一作者后续发布了硬件平台升级版 `jimmyyhwu/tidybot2`（TidyBot++，CoRL，专注全向移动底盘硬件组装与遥操作/学习策略，与本次重点调研的 LLM 偏好归纳主题不同）。

### 1.2 仓库目录结构与运行环境要求
| 目录 | 定位与核心内容 | 环境/硬件依赖 |
| :--- | :--- | :--- |
| [`benchmark/`](file:///mars-tidybot-research/sources/tidybot-main/benchmark/README.md) | 文本基准数据集（96 场景）与 4 种方法评测 Notebook，随库附带 `data/openai-cache.pkl`（821 条缓存响应） | Python + PyYAML + NumPy + OpenAI API（原用 `text-davinci-003`） |
| [`server/`](file:///mars-tidybot-research/sources/tidybot-main/server/README.md) | 工作站端感知、规划与交互控制主程序（`demo.py`、`summarization.ipynb`、`vild.py`、`occupancy_map.py` 等） | Ubuntu 20.04、双 Conda 环境（`tidybot` + `vild`）、GPU、双吊顶 Logitech C930e 相机、Cython 编译、OpenAI API |
| [`robot/`](file:///mars-tidybot-research/sources/tidybot-main/robot/README.md) | 移动机械臂车载控制端（`controller.py`、`kinova.py`、`camera.py`），负责底层运动与近距采图 | 全向移动底盘（Stanford IPRL 未开源驱动 `Mobile_Manipulation_Dev`）、Kinova Gen3 7-DoF 机械臂（`kortex_api`）、Robotiq 2F-85 夹爪、Redis、Logitech 前视相机 |
| `stl/` | 吊顶相机支架、线夹与车载相机支架的 3D 打印文件（`.stl`） | 硬件加工件 |

---

## 二、使用与最小可复现验证过程

### 2.1 当前本地环境与官方入口尝试记录
本次调研所处本地环境为 **Windows + Python 3.14.7**，无 `git`、无 Conda、无 Ubuntu V4L2 相机/Redis/CUDA 环境，亦无 OpenAI API 密钥与机械臂实体。围绕“不依赖机器人硬件”的官方模块开展的直接测试结果如下（完整命令行输出见 [`official_attempts_log.txt`](file:///mars-tidybot-research/verification/logs/official_attempts_log.txt)）：

1. **`benchmark/benchmark.py`（直接运行成功）**：执行 `python benchmark.py`，内置的 4 组 `check_placements` 单元测试全部通过（退出码 `0`）。
2. **`benchmark/openai_cache.py`（直接运行报错）**：执行 `python openai_cache.py` 抛出 `ModuleNotFoundError: No module named 'openai'`（退出码 `1`）。进一步核查外部接口现状可知，代码默认调用的模型 `text-davinci-003` 已于 **2024 年 1 月 4 日被 OpenAI 正式下线停服**，`openai==0.26.1` 的旧版 `openai.Completion.create` 接口亦已无法在无改写与无密钥的情况下直接请求线上服务。
3. **`server/occupancy_map.py` 与 `server/demo.py`（直接运行报错）**：分别报 `ModuleNotFoundError: No module named 'scipy'` 与 `ModuleNotFoundError: No module named 'matplotlib'`；此外 `server/shortest_paths/shortest_paths.pyx` 为 Cython 源码需编译 C 扩展，`server/vild.py` 依赖 TensorFlow 2.9 + PyTorch + CLIP + `gsutil` 拉取 TPU 权重 `image_path_v2` 并连接吊顶相机，无法在当前纯 Windows 轻量环境中原样启动。

### 2.2 利用官方缓存 `openai-cache.pkl` 完成离线基准全量复现
在核查 [`benchmark/openai_cache.py`](file:///mars-tidybot-research/sources/tidybot-main/benchmark/openai_cache.py#L10-L58) 后发现，仓库自带了 `benchmark/data/openai-cache.pkl`（约 1.21 MB），内含 **821 条 `text-davinci-003` 的真实历史输入-输出缓存**，且结构为 `openai.openai_object.OpenAIObject`（`dict` 子类）。

为此，我们编写了只读缓存验证脚本 [`verify_benchmark_cache.py`](file:///mars-tidybot-research/verification/verify_benchmark_cache.py)：仅注入用于反序列化的 `OpenAIObject` 存根，并强制任何缓存未命中直接报错，随后原样执行 4 个官方基准 Notebook 与 `server/summarization.ipynb` 的全部 Prompt 构造、解析与打分逻辑。**实测结果实现 100% 缓存命中，与论文表 2–5 及仓库预存 YAML 完全一致**（详细日志见 [`official_cache_benchmark_log.txt`](file:///mars-tidybot-research/verification/logs/official_cache_benchmark_log.txt)）：

| 评测方法（对应官方 Notebook） | 复现实测准确率（Unseen） | 复现实测准确率（Seen） | 论文报告值（Table 2 / 4 / 5） | 测试条件说明 |
| :--- | :---: | :---: | :---: | :--- |
| **Summarization (Ours)** (`method_summarization.ipynb`) | **91.2%** (`0.912066`) | **91.8%** (`0.918142`) | 91.2% / 91.8% | 96 场景共 672 unseen / 672 seen 纯文本样本，`text-davinci-003`，`temperature=0` |
| **Examples only** (`method_examples_only.ipynb`) | **78.5%** (`0.785417`) | — | 78.5% | 直接用 seen 示例预测 unseen，不做中间总结 |
| **Commonsense only** (`method_commonsense.ipynb`) | **45.6%** (`0.455990`) | **45.0%** (`0.450087`) | 45.6% / 45.0% | 不给任何用户示例，仅凭通用常识判断 |
| **Human summary (Oracle)** (`method_placement_only.ipynb`) | **97.5%** (`0.975174`) | **97.1%** (`0.970920`) | 97.5% / 97.1% | 直接输入人工编写的 `annotator_notes` |

同时，`server/summarization.ipynb` 针对真实实验的 9 个场景（`test` 与 `scenario-01` ~ `scenario-08`）全部 100% 缓存命中，且生成结果与仓库 [`server/preferences/*.yml`](file:///mars-tidybot-research/sources/tidybot-main/server/preferences/test.yml) **逐字段完全一致**（`match_repo_yaml=True`）。

> **新场景在线验证说明**：若负责人希望使用新提示词（如 MARS 的中文/自定义桌面场景）实时调用模型，需提供有效的大模型 API Key（如 OpenAI 兼容接口或国产多模态/文本大模型 API）并小额预算（单场景 2–5 次调用，每次约 300–700 tokens，若使用 `gpt-4o-mini` 等现代高性价比模型，百次试验费用通常在 1 元人民币量级），同时需将原 `openai.Completion.create`（`/v1/completions`）迁移为现代 `/v1/chat/completions` 接口。

### 2.3 自行构造、非官方复现的 MARS 桌面验证原型
为检验 TidyBot 机制在 MARS 实际桌面场景（耳机 + 常开工具盒 + 固定路由器）上的迁移能力与不足，我们另行编写了**明确标注为“自行构造、非官方复现”**的最小原型 [`mars_rule_grounding_demo.py`](file:///mars-tidybot-research/verification/mars_rule_grounding_demo.py)（日志见 [`mars_self_constructed_demo_log.txt`](file:///mars-tidybot-research/verification/logs/mars_self_constructed_demo_log.txt)），完整对比了 TidyBot 原生 YAML Schema 的信息丢失与 MARS 结构化约束+冲突消解流程（详见第 5 节与《最小验证材料》）。

---

## 三、核心模块、信息流与实现机制剖析

### 3.1 总体信息流架构（明确区分离线总结与在线执行）

调研中最关键的发现之一是：**论文正文中的伪代码（Algorithm 1）与 GitHub 仓库实际工程实现存在关键差异**。论文伪代码把 `LLM.GetReceptacle` 和 `LLM.GetPrimitive` 画在机器人的 `while True` 在线循环内；而在仓库真实代码中，**全部 LLM 调用均在离线阶段完成**，在线运行期完全不调用大模型。

```mermaid
flowchart LR
    subgraph Offline["阶段一：离线偏好归纳（server/summarization.ipynb，需 LLM）"]
        U["少量用户示例<br/>seen_objects + seen_placements + seen_primitives"] --> P1["Prompt 1/4: 总结放置规则与动作偏好<br/>(Pythonic Code + # Summary:)"]
        P1 --> S["自然语言规则总结<br/>S_receptacle, S_primitive"]
        S --> P2["Prompt 2: 提取抽象类别词表<br/>categories = [...]"]
        S --> P3["Prompt 3/5: 类别 -> 容器 & 动作映射"]
        P2 --> YAML["静态偏好文件<br/>server/preferences/<scenario>.yml<br/>{categories, placements, primitives}"]
        P3 --> YAML
    end

    subgraph Online["阶段二：在线感知-规划-执行闭环（server/demo.py + robot/controller.py，无 LLM）"]
        CAM_TOP["双吊顶相机 720p<br/>(camera_server + image_client)"] --> VILD["ViLD 开放词汇检测<br/>categories=['object']<br/>过滤机器人与容器区域"]
        CAM_TOP --> ARUCO["ArUco 4 码定位<br/>(marker_detector_server)"]
        VILD --> GRASP["距离变换找抓取点 +<br/>SPFA 2D 栅格最短路径"]
        ARUCO --> GRASP
        GRASP --> MOVE1["底盘 Pure Pursuit 导航<br/>接近最近地面物品"]
        MOVE1 --> CAM_BOT["底盘前视近景相机<br/>(robot/camera.py)"]
        YAML -->|"传入精简类别词表 C"| CLIP["CLIP 图像分类<br/>(ViT-B/32, use_clip=True)"]
        CAM_BOT --> CLIP
        CLIP -->|"detected_object (类别 c)"| LOOKUP["YAML 字典查表<br/>placements[c], primitives[c]"]
        YAML --> LOOKUP
        LOOKUP --> EXEC["执行 Pick -> Place/Toss/Shelf/Drawer"]
    end
```

### 3.2 核心模块分步拆解

1. **偏好归纳与规则生成（LLM 主导，无用户交互校验界面）**
   * **Prompt 构造设计**（[`server/summarization.ipynb#L35-L174`](file:///mars-tidybot-research/sources/tidybot-main/server/summarization.ipynb#L35-L174)）：采用 **Pythonic 代码风格** 构造 1–3 个 In-Context Few-Shot 示例，将用户放置样例写为 `pick_and_place("object", "receptacle")`，并在末尾留下 `# Summary:` 引导 `text-davinci-003`（`temperature=0`）完成代码注释式归纳；动作偏好同理使用 `pick_and_place("obj")` / `pick_and_toss("obj")`。
   * **抽象类别词表收敛（核心亮点）**：系统并不直接用长尾的具体物品名去跑检测，而是通过 `construct_category_prompt(summary)`（[`server/summarization.ipynb#L112-L121`](file:///mars-tidybot-research/sources/tidybot-main/server/summarization.ipynb#L112-L121)）从总结文本中抽取出 2–5 个抽象类别短语（例如 `['light-colored clothing', 'dark-colored clothing']` 或 `['plastic utensils', 'plastic bags', 'paper napkins and paper towels', 'cans']`），再由 LLM 将这 2–5 个类别分别映射到目标容器与操作原语，导出为 `server/preferences/<scenario>.yml`。
2. **双视角接力感知（VLM 完成）**
   * **远景泛化定位（ViLD）**：工作站通过 [`server/demo.py#L398-L401`](file:///mars-tidybot-research/sources/tidybot-main/server/demo.py#L398-L401) 将拼接去畸变后的俯视图发送给 ViLD，仅传入泛化词 `categories=['object']` 与像素面积过滤区间 `[36, 40000]`。随后 [`filter_detection_output`](file:///mars-tidybot-research/sources/tidybot-main/server/demo.py#L88-L191) 根据机器人位姿、机械臂连杆几何投影以及 YAML 中硬编码的容器边界框构造 `ignore_boxes`，剔除与容器或机器人本体重叠的检测框——**这意味着 TidyBot 天生只关注“散落在空地上的可拾取物”，刻意屏蔽容器内部与桌面上的其他物体**。
   * **近景精分类（CLIP）**：当底盘行驶到距离目标 0.55 m 处后，[`robot/controller.py#L760-L772`](file:///mars-tidybot-research/sources/tidybot-main/robot/controller.py#L760-L772) 调用前视相机拍摄近景居中图，请求 `ClipClassifier`（[`server/object_detector_server.py#L24-L48`](file:///mars-tidybot-research/sources/tidybot-main/server/object_detector_server.py#L24-L48)）在精简类别词表 `C` 中做余弦相似度分类。
   * **实测定量依据**：论文表 7（Page 12）在 222 张真机实采近景图上的对比表明：使用 LLM 总结出的精简类别词表时，CLIP 准确率达 **95.5%**；若改用单场景人工物品全名（10 类左右）降至 **70.7%**，改用跨场景全部物品名（65 类）则暴跌至 **52.3%**（而 ViLD 与 OWL-ViT 在精简词表下分别仅 76.1% 与 45.9%，且常对衣物等可变形物漏检或碎裂检测）。
3. **决策、路径规划与“人确认”机制（规则/硬编码为主）**
   * **抓取顺序**：贪心选择 2D 障碍地图上到当前底盘位置路径最短的最近物品（[`server/demo.py#L197-L208`](file:///mars-tidybot-research/sources/tidybot-main/server/demo.py#L197-L208)）。
   * **路径规划**：[`server/occupancy_map.py#L15-L113`](file:///mars-tidybot-research/sources/tidybot-main/server/occupancy_map.py#L15-L113) 把容器在平面图上的矩形占据区膨胀机器人对角径缓冲（`ROBOT_DIAG + 0.20 = 0.75 m`），利用 Cython 实现的 8 邻域 SPFA 算法求二维最短路。
   * **人工确认边界**：`demo.py` 的 `supervised` 模式（默认，[`server/demo.py#L300-L370`](file:///mars-tidybot-research/sources/tidybot-main/server/demo.py#L300-L370)）要求操作者在 OpenCV 窗口按下 `<Enter>` 才下发一条底盘/机械臂指令，按 `<Esc>` 急停。**然而该确认机制仅针对单步机器人动作执行安全，并不提供对 LLM 归纳规则文本、类别划分或容器映射的界面审阅、修改或冲突消解功能。**

### 3.3 论文方案、仓库实现、演示效果与测试条件差异对照
| 维度 | 论文描述（arXiv:2305.05658v2） | 仓库当前实现（`c060278de5`） | 主页演示视频 | 性能指标的测试条件边界（不可直接套用于 MARS） |
| :--- | :--- | :--- | :--- | :--- |
| **LLM 角色** | Alg.1 将类别→容器/原语映射画在在线主循环内 | `summarization.ipynb` 离线生成 `preferences/*.yml`；`demo.py` 纯查表 | 视频展示了 4 个真实场景的最终执行效果（4x 加速） | 基准 `91.2%` 为纯英文文本预设分类，不含视觉误差、无三维空间/遮挡/容量限制 |
| **容器建模** | 注明容器位置为“hard-coded” | `scenarios/*.yml` 人工录入容器中心 `[x,y]`、平面尺寸 `[dx,dy]` 与单一 `place_height` | 地上分散放置少量开口筐、箱、沙发、矮桌、单层柜 | 真机 `85.0%`（8 场景×3 次×10 物=240 件）是在**无杂物遮挡的平坦地板**上，对标准散落物拾取测得 |
| **放置点避碰** | 未在正文中展开多物堆叠计算 | 仅 `demo.py#L255-L262` 对 `coffee table` / `sofa` 按已放数量做一维平移偏移 | 沙发/茶几上物品横向错开摆放 | 抽屉/层架仅依赖固定示教逆解偏移（`controller.py#L494-L555`），无法泛化至任意多格柜体与桌面 |

---

## 四、优点与局限性（基于实测与代码证据）

### 4.1 核心优点
1. **“少样本示例 → 自然语言总结 → 抽象类别词表”范式极高性价比**：相比直接在基准上用示例做 Few-Shot（78.5%）或仅凭常识（45.6%），先总结规则再推理使准确率跃升至 **91.2%**，且总结出的自然语言天然人类可读、可解释、可审计。
2. **用语言归纳反哺视觉感知词表（LLM-to-VLM Vocabulary Bottleneck）**：把开放世界无穷多的细粒度物体名词（1,076 个独特词）压缩为当前用户关心的 2–5 个语义/属性类别，使免微调的 CLIP 分类精度从 52.3% 提升到 **95.5%**。
3. **工程结构清晰与缓存机制实用**：`openai_cache.py` 的本地持久化缓存设计不仅降低了实验成本，也让离线基准可复现；多进程相机共享内存（`camera_server.py`）与双机解耦架构简洁可靠。

### 4.2 不方便之处与主要失败模式
1. **对已停服云端闭源模型强耦合**：依赖旧版 `openai==0.26.1` 的 `Completion` 接口与已于 2024-01-04 停服的 `text-davinci-003`，未适配当前结构化 JSON / Tool Calling 输出格式，正则式解析器（`parse_placements`、`parse_categories`）脆弱。
2. **偏好总结本身存在明显失败模式**（我们在基准 `openai-cache.pkl` 中实际统计到 **37/96 个场景在 unseen 上未达 100%**，常见错误如下）：
   * **过度泛化（Over-generalization）**：如基准 Scenario #1 将“水果”总结为“food”；Scenario #15 将“dinnerware”拆漏，`serving bowl` 误分入架子而非橱柜。
   * **忽略修饰属性或合并同类容器（Conflating receptacles）**：如 Scenario #20 人类要求“塑料玩具放左箱、木头玩具放右箱”，LLM 总结为“toys in the storage boxes”导致左右混放全错；Scenario #35 忽略“冬/夏”“上/中/下抽屉”的精细映射（论文 4.6 节亦承认该问题）。
   * **物理尺寸靠语言猜测而非几何测量**：基准 96 场景中有 **10 个场景**涉及 `large/small/heavy/light` 等大小重量属性（如 Scenario #11 要求“大件放大型收纳箱、小件放橱柜”），LLM 因缺少物理尺寸数据，将 `toaster oven` 错判放进 `cabinet`、将 `jar` 错判放在 `coffee table`。
3. **无三维场景理解与物理约束验证**：基准 `annotator_notes` 审计显示，涉及“取用频率/日常常用”的场景为 **0/96**，涉及“固定不可移动约束”为 **0/96**，涉及“盒盖/柜门开合留空净空”为 **0/96**，涉及“易碎/严禁堆叠”为 **0/96**。代码层更是完全没有物体三维包围盒、支撑面稳定性与路径可达性校验。
4. **硬件与开源依赖断层**：车载底盘驱动 `stanford-iprl-lab/Mobile_Manipulation_Dev` 为闭源私有仓库（Issue #4 作者明确确认），且无仿真环境（Issue #5），完整系统无法脱离特定实验室硬件复现。

---

## 五、与 MARS 项目的具体对照与迁移落地建议

### 5.1 能力边界逐项对照

| 能力维度 | MARS 核心需求 | TidyBot 是否覆盖及实际做法 | 源码 / 论文 / 统计证据（未出现能力明确标为未确认/未实现） |
| :--- | :--- | :--- | :--- |
| **物品语义与个人归类偏好** | 理解类别、材质、用途及个人摆放习惯 | **已较好解决**（核心强项） | [`method_summarization.ipynb`](file:///mars-tidybot-research/sources/tidybot-main/benchmark/method_summarization.ipynb)、论文 Sec.4.1–4.3（91.2% 准确率） |
| **物体实际三维尺寸与容积匹配** | 提取点云/简化几何尺寸，避免越界/塞不进 | **未实现**（文本阶段仅靠常识猜测，执行阶段无尺寸估算） | `vild.py` 仅输出 2D 像素框；`scenarios.yml` 只有容器 2D 尺寸；基准 Scenario #11 出现尺寸误判 |
| **支撑关系与安全堆叠** | 判断层板/物体顶面作为支撑面及承重/稳态 | **基本未实现**（仅双容器按数量做一维平铺偏移） | [`server/demo.py#L255-L262`](file:///mars-tidybot-research/sources/tidybot-main/server/demo.py#L255-L262) 仅对 `coffee table`/`sofa` 做 1D `center_offset` 错开；无支撑面几何检测 |
| **开盖/开门上方及前方净空** | “盒盖要能打开”等空间包络预留 | **未实现** | 基准 `0/96` 场景建模开盖留空；`controller.py#L510-L555` 抽屉动作采用写死实验室坐标的开环轨迹 |
| **取物遮挡与使用频率** | “耳机每天使用”优先放前排易取且无遮挡处 | **未实现** | 基准 `0/96` 场景涉及频率；`demo.py#L197-L208` 只按底盘路径距离最近逐件抓取，无遮挡评估 |
| **固定物 / 不可移动约束** | “路由器不要动”等锁定特定实例位姿 | **未实现**（仅能通过人工在 YAML 中预设容器将其从待拾取列表中排除） | `demo.py#L156-L161` 将 YAML 中的容器加入 `ignore_boxes` 视为地面静态障碍，无对可移动物品实例加锁机制 |
| **搬移顺序与暂存（Swap/Buffer）** | 计算腾挪依赖，说明“先搬动什么” | **未实现** | 每次循环拾取一个地面散落物直接放到目标容器（`demo.py#L214-L274`），不涉及桌面/柜内占位互换与先移开前置物品 |
| **多视角三维重建与手机采集** | 手机重叠拍照 + 尺度标定（如 VGGT + Open3D） | **未确认/未采用** | TidyBot 仅用固定吊顶 2D 单应透视矫正（`camera_alignment.py`）+ 前视 2D 图像，未见多视角三维重建代码 |

### 5.2 规则接口设计：从 TidyBot 到 MARS 的结构化升级

TidyBot 的规则接口 [`server/preferences/*.yml`](file:///mars-tidybot-research/sources/tidybot-main/server/preferences/scenario-05.yml#L1-L15) 极其简单，仅包含三个扁平字段：`categories`、`placements: {category: receptacle}`、`primitives: {category: place|toss}`。正如我们在 [`mars_rule_grounding_demo.py`](file:///mars-tidybot-research/verification/mars_rule_grounding_demo.py) 中验证的，这一接口完全无法承接 MARS 的“对象实例锁定、三维净空、取用频率、来源可信度”需求。

建议 MARS 将 TidyBot 的“自由文本总结 + 类别词表”升级为**分层、可追溯、可编辑的 JSON 约束接口**，将自然语言（如“路由器不要动”“耳机每天使用”“盒盖要能打开”）解析为如下字段：

| 核心字段 | 字段含义与取值设计 | 桌面样例对应实例 |
| :--- | :--- | :--- |
| `object_id` / `target_scope` | 绑定三维重建/跨视角关联后的**唯一实例 ID**（如 `obj_router_01`），或类别标签（如 `cat:stationery`） | `"路由器不要动"` → `object_id: "obj_router_01"`（实例级优先于类别级） |
| `attributes` | 物品语义与物理属性（供前端展示与规划打分）：`usage_freq`（`high`/`medium`/`low`）、`movable`（`bool`）、`fragile`、`has_hinged_lid` 等 | `"耳机每天使用"` → `usage_freq: "high"`；`"工具盒"` → `has_hinged_lid: true` |
| `constraint_type` | 结构化约束类型枚举：`IMMOBILE`（禁止移动）、`ACCESS_ZONE`（优先前排/可达区）、`CLEARANCE_ABOVE`（上方留空包络）、`FORBIDDEN_STACK`（禁叠放）、`SUPPORT_PREFERENCE`（归属容器/分区）、`ORIENTATION_LOCK`（禁止侧放倒置） | `"盒盖要能打开"` → `constraint_type: "CLEARANCE_ABOVE"`，参数 `{"min_clearance_z": 0.22, "allow_stack_on_top": false}` |
| `hardness` | **硬约束（`HARD`）vs 软偏好（`SOFT` + 权重）**：`HARD` 直接编译为 OR-Tools CP-SAT 不可违背约束与碰撞/净空检查门槛；`SOFT` 进入目标函数加权优化（如取用距离、搬动代价） | `IMMOBILE`、`CLEARANCE_ABOVE` 设为 `HARD`；`ACCESS_ZONE`（常用靠前）与常识归类设为 `SOFT` |
| `source` & `status` | 溯源与确认状态：`USER_CONFIRMED`（用户显式输入或勾选确认）、`LLM_DRAFT`（大模型初步生成草稿，待核对）、`GEOMETRY_DERIVED`（由三维结构自动推导） | 原则：**只有 `USER_CONFIRMED`（或经用户核对的几何硬约束）才允许作为 `HARD` 阻塞求解；`LLM_DRAFT` 默认降级为 `SOFT` 建议**，避免 LLM 幻觉锁死求解器 |

### 5.3 冲突检测与人机交互示例

当**用户偏好、空间几何限制与模型常识**三者发生冲突时，TidyBot 会静默覆盖或盲目执行；MARS 则必须在求解前/求解中把冲突显式呈现给用户。

**具体冲突示例（已在 [`mars_rule_grounding_demo.py`](file:///mars-tidybot-research/verification/mars_rule_grounding_demo.py) 中原型跑通）**：
* **场景**：1.2 m × 0.6 m 书桌，当前工具盒占用了前排中央位置 `(0.35, 0.18)`，耳机在后排 `(0.38, 0.42)`，路由器固定在右后角 `(0.98, 0.46)`。
* **多源规则冲突**：
  * 规则 `R1`（`USER_CONFIRMED`, `HARD`）：“路由器不要动” (`IMMOBILE`)。
  * 规则 `R2`（`USER_CONFIRMED`, `SOFT`, 权重 `0.9`）：“耳机每天使用” (`ACCESS_ZONE`: 优先前排易取区)。
  * 规则 `R3`（`USER_CONFIRMED`, `HARD`）：“工具盒盖要能打开” (`CLEARANCE_ABOVE`: 顶部预留 0.22 m 净空，禁止上方堆叠)。
  * 规则 `R4`（`LLM_DRAFT`, `SOFT`）：模型依据“桌面空间紧凑/省桌面面积”常识建议“把耳机放到工具盒盒盖上方”。
* **冲突判定与界面应展示的内容**：
  1. **冲突高亮卡片**：在 3D 桌面视图中高亮工具盒顶部的红色“开盖净空包络体”，并弹出冲突说明：*“建议 R4（将耳机放在工具盒上，来源：AI 建议）与硬约束 R3（工具盒上方需留空 22 cm 以开盖，来源：您已确认）冲突”*。
  2. **用户可操作的修改控件**：提供 3 个明确选项——①**一键拒绝/删除 AI 建议 R4**，保留 R3 并允许工具盒后移、耳机前移；②**修改约束属性**（如把 R3 改为“工具盒不常开，允许临时轻物暂放”，将 R3 降级为 `SOFT`）；③**微调净空参数**（直接拖动 3D 视角中盒盖净空高度滑块，或手动在 3D 视图拖放锁定某物目标区）。
  3. **冲突消解后的可执行步骤输出**：若保留 R3 并拒绝 R4，规划器检测到当前耳机与工具盒后移目标区存在交叠，自动输出搬移顺序：**“步骤 1：先将后排耳机拿起腾空 → 步骤 2：将工具盒从前排移至后排留空区 `(0.35, 0.42)` → 步骤 3：将耳机放置到前排易取区 `(0.35, 0.14)`；路由器全程不动。”**

### 5.4 对 MARS 各方向的迁移建议（区分借鉴思路、可参考代码与不适用部分）

| 归类 | 具体内容与定位 |
| :--- | :--- |
| **一、直接可借鉴的核心思路** | ① **Few-Shot 偏好归纳 + 可读总结中间层**：让用户以少量历史调整或示范交互代替全量规则编写，由模型总结为自然语言供人审阅；② **LLM 收缩开放词汇词表**：将无限开放物体名先收敛至当前局部储物区关注的语义/功能小词表，再驱动视觉分割/分类标签收敛，显著减少误检；③ **先规则确认、后物理执行的两段式解耦**：不在高频循环中重复请求昂贵大模型，而是“偏好交互确认生成规则集 → 确定性求解器排布”。 |
| **二、可参考改写的代码片段（MIT 许可）** | ① [`benchmark/openai_cache.py`](file:///mars-tidybot-research/sources/tidybot-main/benchmark/openai_cache.py)：请求-响应持久化缓存包装思路（建议 MARS 改用 SQLite/JSON 替换 `pickle`）；② [`benchmark/benchmark.py`](file:///mars-tidybot-research/sources/tidybot-main/benchmark/benchmark.py) 与 [`scenarios.yml`](file:///mars-tidybot-research/sources/tidybot-main/benchmark/scenarios.yml)：构建“偏好归纳正确率”自动化离线回归测试集的框架思路；③ [`server/summarization.ipynb`](file:///mars-tidybot-research/sources/tidybot-main/server/summarization.ipynb) 的多示例归纳 Prompt 结构（需改写为结构化 JSON Schema Output，而非正则解析字符串）。 |
| **三、不适用于 MARS 的机器人部分（应剔除）** | ① `robot/` 全部代码（Kinova 7-DoF 机械臂逆解、投掷轨迹 `toss`、Robotiq 夹爪、全向底盘及未开源 `Mobile_Manipulation_Dev`）；② `server/marker_detector_server.py` 与双吊顶摄像头 ArUco 定位（MARS 用手机多视角采集+三维重建）；③ `server/occupancy_map.py` 的 2D 底盘导航碰撞膨胀与 Cython SPFA；④ `demo.py` 的 OpenCV 键盘 `<Enter>` 阻塞式单步审批 UI。 |

**面向 MARS 团队各方向的落地接入方案**：
* **接入 B（物品规则 / 杜晟铭方向：物品建模与属性）**：
  * 采纳“物品类别由任务与偏好词表动态定义”的思路：在多视角实例分割与跨视角关联后，把提取出的物品局部多视角截图与简洁候选词表（或直接用 VLM 描述）映射为带 `object_id` 的物品属性卡片（类别、3D OBB 尺寸、可移动性默认先验、常用度、可开盖面标注）。
  * 为“门/盖开合”与“脆弱表面”建立几何包络模板（如向上开盖的盒体默认生成顶部 `clearance_box` 附着几何体），由用户在交互界面（可同步对接 **郭瑞鑫/三维交互方向**）一键修正或锁定。
* **接入 C（布局规划 / 耿東轩方向：OR-Tools CP-SAT 求解与几何校验）**：
  * 绝不能沿用 TidyBot 的“类别 → 容器名称”无尺寸查表。必须将 B 输出的约束列表按 `hardness` 分流：`HARD` 约束（`IMMOBILE` 锁定原位、`CLEARANCE_ABOVE` 禁被占空、不越出层板/桌面边界、非堆叠面不可承重）直接转化为 OR-Tools CP-SAT 的硬可行域与三维 AABB/OBB 不重叠约束；`SOFT` 偏好（`ACCESS_ZONE` 高频物品靠外侧/近手侧、同类聚拢、低搬动位移）写入加权代价函数。
  * 在 TidyBot 所缺乏的“动作顺序”上，利用起始位姿与目标位姿的占空冲突图（Directed Conflict Graph），先识别互占/阻挡关系，输出带临时暂存点（Buffer）的“先搬动什么”有序步骤列表，供独立碰撞与支撑检查器复核。
* **接入 E（后端集成与模型调用 / 贺虹博方向：FastAPI + SQLite 服务）**：
  * 参考 `openai_cache.py` 在 FastAPI 后端建立**LLM 调用缓存与版本审计表**（SQLite 存储 `input_hash -> prompt_version -> raw_llm_output -> parsed_rules`），大幅降低反复调试成本并保证可追溯。
  * 将 TidyBot 的 `summarization.ipynb` 离线笔记本重构为 FastAPI 异步接口：用户输入自然语言（如“路由器不要动、耳机每天用、工具盒盖要能打开”）+ 少量历史纠偏示例 → 调用支持 Strict JSON Schema 的现代多模态/文本大模型生成 **带 `source="LLM_DRAFT"` 的候选规则草案** → 推送至 React/Three.js 前端等待用户勾选确认升级为 `USER_CONFIRMED` → 再触发 CP-SAT 规划接口，彻底杜绝 LLM 输出格式崩溃或未确认规则直接篡改硬约束。

---

## 六、开源知识与项目许可合规核查

### 6.1 开源项目基础要素及在 TidyBot 仓库中的体现
1. **README（项目说明书）**：位于仓库根目录与子目录，交代项目定位、环境搭建、运行命令与故障排查（TidyBot 在根目录、[`server/`](file:///mars-tidybot-research/sources/tidybot-main/server/README.md)、[`robot/`](file:///mars-tidybot-research/sources/tidybot-main/robot/README.md)、[`benchmark/`](file:///mars-tidybot-research/sources/tidybot-main/benchmark/README.md) 分别维护）。
2. **LICENSE（法律授权文件）**：声明他人使用、修改、分发代码的法律边界；**无 LICENSE 的仓库默认保留全部版权，不可随意商用或二次分发**。TidyBot 根目录于 `2023-09-12` 补交了 MIT `LICENSE`（commit `c060278de5`）。
3. **Issue（问题追踪与需求讨论）**：用于报告 Bug、询问细节或请求数据集。TidyBot 共有 6 个已关闭 Issue（如 #1 询问硬件 BOM、#4 指出底盘驱动未开源、#5 确认无仿真器、#6 探讨发布数据集），**反映维护状态为论文配套静态归档，社区疑问已基本回复但无持续功能演进**。
4. **Pull Request（PR，代码合并请求）**：外部协作者或分支向主仓库提交改动并审查合并的流程。TidyBot 的 PR 数为 `0 Open / 0 Closed`，表明完全由原作者单向发布代码。
5. **Release（正式发行版）**：对特定节点打包版本编号与二进制/资源快照。TidyBot 无 Release 与 Tag，复现必须锁定默认分支与具体 Commit。
6. **branch（分支）与 commit（提交记录）**：`branch` 隔离不同开发线（TidyBot 仅单主分支 `main`）；`commit` 以哈希唯一标识每次快照变化，科研与工程引用**必须记录完整 Commit SHA**（如 `c060278de506699b46ff7361357109cf9dcd5654`），防止上游静默变更导致复现失败。

### 6.2 四大主流开源许可证核心思路对比（附官方原文链接）

| 许可证 | 核心阵营 | 商业使用 | 修改与闭源发布 | 传染性（Copyleft）范围 | 专利授权条款 | 网络服务（SaaS）触发源码公开 | 官方原文链接 |
| :--- | :--- | :---: | :---: | :--- | :---: | :---: | :--- |
| **MIT** | 宽松型（Permissive） | 允许 | 允许闭源修改发布 | 无（仅要求保留版权声明和许可全文） | 无明示专利条款 | 否 | [opensource.org/license/mit](https://opensource.org/license/mit) |
| **Apache-2.0** | 宽松型（Permissive） | 允许 | 允许闭源修改发布 | 无（要求保留版权/NOTICE，且对修改文件作变更说明） | **有明确专利许可与专利报复终止条款** | 否 | [opensource.org/license/apache-2-0](https://opensource.org/license/apache-2-0) |
| **GPL-3.0** | 强传染型（Copyleft） | 允许 | **必须以 GPL-3.0 开源整个衍生作品** | 强传染：在二进制分发/修改发布时覆盖整个组合软件 | 有明确专利许可与防硬件锁定（Tivoization）条款 | 否（仅在向用户分发软件副本时触发） | [opensource.org/license/gpl-3-0](https://opensource.org/license/gpl-3-0) |
| **AGPL-3.0** | 最强网络传染型（Network Copyleft） | 允许 | 必须以 AGPL-3.0 开源整个衍生作品 | **即使不分发软件包，仅通过网络提供交互式服务（如部署为 Web/API 后端），也必须向网络用户提供完整源码** | 同 GPL-3.0 | **是（核心区别）** | [opensource.org/license/agpl-3-0](https://opensource.org/license/agpl-3-0) |

### 6.3 TidyBot 本体、第三方依赖、模型权重与外部服务的分场景合规核查

不能仅凭根目录的 `MIT` 就断定整个系统“完全无限制”。以下是按软件本体、核心依赖库、预训练模型权重与云端 API 服务拆解后的核查结果（均基于各仓库 `LICENSE` 与 PyPI 元数据实地抓取核验）：

| 资产类别 | 具体组件 | 核验到的许可 / 条款 | 阅读借鉴 | 复制/改写部分代码入 MARS | 修改后随软件分发 | 作为网络后端提供服务（SaaS/Web） |
| :--- | :--- | :--- | :---: | :--- | :--- | :--- |
| **TidyBot 本体** | `jimmyyhwu/tidybot` 代码与 `benchmark/scenarios.yml` | **MIT License** | 允许 | 允许（保留原版权与 MIT 全文） | 允许（需附带原版权及许可声明） | 允许（无源码公开义务） |
| **核心感知上游** | `openai/CLIP` 代码与模型脚本 | **MIT License** | 允许 | 允许（保留 OpenAI MIT 声明） | 允许（需保留声明） | 允许 |
| **核心检测上游** | `tensorflow/tpu` (ViLD 代码被 `vild.py` 改写引用) | **Apache-2.0** | 允许 | 允许（需保留 Google Apache-2.0 声明并标注修改） | 允许（需保留 `NOTICE` 与版权声明） | 允许 |
| **常用工具依赖** | `openai` Python SDK (`Apache-2.0`)、`PyYAML`/`redis` (`MIT`)、`scikit-image`/`pandas` (`BSD-3-Clause`)、`opencv-contrib-python` (`Apache-2.0`)、`tqdm` (`MPL-2.0 AND MIT`)、`kortex_api` (`BSD-3-Clause`) | 宽松型为主（注：`opencv_contrib` 含非自由算法编译开关需避开；`MPL-2.0` 修改原文件本身需保留 MPL） | 允许 | 若仅作第三方库导入无传染；若复制代码需满足各自声明要求 | 随包分发需履行各自版权声明附带义务 | 允许（需注意避免启用非商业/专利受限模块） |
| **特殊传染风险依赖** | **`fpdf2`**（位于 `server/requirements.txt#L10`，实际代码中未直接见其主业务逻辑硬依赖，多用于生成打印 PDF 备选） | **LGPL-3.0（弱 Copyleft）** | 允许 | 不建议直接复制源码嵌入闭源工程 | 若静态捆绑或修改 `fpdf2` 本身再分发，需提供修改后源码及允许用户替换重链接的方式 | 纯后端运行生成文件不触发 AGPL 式网络公开 |
| **未开源组件** | `stanford-iprl-lab/Mobile_Manipulation_Dev` | **未开源（私有仓库，Issue #4 证实）** | 无源码 | 无法复制 | 无法分发 | 不可用 |
| **云端 API 服务** | OpenAI API (`text-davinci-003` 已停服；现代替代模型) | **OpenAI Terms of Use / Services Terms**（专有商业服务条款，非开源协议） | 可分析其 Prompt | **输出归调用方商业可用，但严禁利用 API 输出训练与 OpenAI 竞争的模型**；输入数据需遵循隐私合规 | API 密钥不可打包分发 | 允许基于合规 API 构建在线服务，但受账号配额、内容审核与停服风险制约 |
| **预训练权重与数据集** | CLIP 权重、ViLD `image_path_v2` 权重（依赖 LVIS/COCO 标注）、或 MARS 拟用的 VGGT / 多模态权重 | **权重与数据集常独立于代码许可证**（如 LVIS 标注通常为 CC BY 4.0；不少新模型权重附带非商用或衍生限制） | 可用于学术研究阅读 | 代码许可（MIT/Apache）**不自动覆盖权重商用权**；选型任何视觉/三维权重（如 VGGT）前必须单独核对其仓库 Model Card 与权重协议 | 若向外部部署包含权重的文件，必须遵循权重自身的商用/署名/禁止再分发条款 | 在服务器端托管权重推理对外服务时，需确认权重协议是否允许“商业化 Hosted Service” |

---

## 七、参考资料与核验链接

1. **TidyBot 官方 GitHub 仓库**：[https://github.com/jimmyyhwu/tidybot](https://github.com/jimmyyhwu/tidybot)（Commit: `c060278de506699b46ff7361357109cf9dcd5654`）
2. **TidyBot 论文（arXiv v2 扩展版）**：[https://arxiv.org/abs/2305.05658](https://arxiv.org/abs/2305.05658)
3. **TidyBot 项目主页**：[https://tidybot.cs.princeton.edu/](https://tidybot.cs.princeton.edu/)
4. **OSI / GNU 官方许可证原文**：
   * MIT License：[https://opensource.org/license/mit](https://opensource.org/license/mit)
   * Apache License 2.0：[https://opensource.org/license/apache-2-0](https://opensource.org/license/apache-2-0)
   * GNU GPL v3.0：[https://opensource.org/license/gpl-3-0](https://opensource.org/license/gpl-3-0)
   * GNU AGPL v3.0：[https://opensource.org/license/agpl-3-0](https://opensource.org/license/agpl-3-0)
5. **上游依赖原始 LICENSE 文件（已网络核验）**：
   * OpenAI CLIP: [https://raw.githubusercontent.com/openai/CLIP/main/LICENSE](https://raw.githubusercontent.com/openai/CLIP/main/LICENSE)
   * TensorFlow TPU (ViLD): [https://raw.githubusercontent.com/tensorflow/tpu/master/LICENSE](https://raw.githubusercontent.com/tensorflow/tpu/master/LICENSE)
   * OpenAI Python SDK: [https://raw.githubusercontent.com/openai/openai-python/main/LICENSE](https://raw.githubusercontent.com/openai/openai-python/main/LICENSE)
   * Kinova Kortex: [https://raw.githubusercontent.com/Kinovarobotics/kortex/master/LICENSE](https://raw.githubusercontent.com/Kinovarobotics/kortex/master/LICENSE)
   * fpdf2 (LGPL-3.0): [https://raw.githubusercontent.com/py-pdf/fpdf2/master/LICENSE](https://raw.githubusercontent.com/py-pdf/fpdf2/master/LICENSE)
6. **后续工作补充说明（需负责人另行提供才可开展下一步对标）**：最新 MARS 立项申请书全文、当前 MARS 原型后端/前端仓库及启动说明、实测多视角测试图片与标注数据、团队已有其他竞品调研文档。
