# MARS · C 方向（多模态识别与属性）工具箱

这个文件夹里没有"研究代码"，只有四件能立刻用的东西。目标不是写出漂亮的程序，
而是在两周内**留下可判对错的证据**。

| 文件 | 干什么用 | 什么时候用 |
|---|---|---|
| `prompt_P1_free.txt` | 让模型自由回答的提示词（P1 版） | 第 3 天起 |
| `prompt_P2_candidates.txt` | 给候选类别、允许答"其他/不确定"的提示词（P2 版） | 第 11 天做对照 |
| `vlm_schema.json` | 属性 JSON 的标准结构，8 个字段 + 三件套 | 写脚本、判对错时对照 |
| `run_vlm.py` | 调模型、存原始输出、自动写实验记录 | 第 3 天起 |
| `make_score_sheet.py` | 生成两张表：人工真值表 + 判对错表 | 第 1 天就先生成 |
| `check_output.py` | 检查一次输出是否算"跑通结构化输出"（5 条通过标准） | 每次跑完就查一次 |
| `offline_rehearsal.py` | 无 key 预演，验证整条链路 | 第一次开工、或怀疑脚本坏了 |
| `public_images/` | 3 张 CC 授权公开图 + 许可证清单 | 没有 scene_v1 时先跑通（**不能替代正式数据**） |

---

## 三步跑起来

**第 1 步：装依赖（一次就够）**

```powershell
pip install openai openpyxl
```

如果提示 `pip 不是内部或外部命令`，先装 Python：<https://www.python.org/downloads/>
安装时**务必勾选 "Add Python to PATH"**。

**第 2 步：填 API key**

去阿里云百炼控制台 → API-KEY 管理 → 创建，然后复制 key。

```powershell
$env:MARS_API_KEY="LOCAL_ONLY"
```

注意：这个只对**当前这个 PowerShell 窗口**有效。关掉窗口就要重设一次。
（持久设置的方法：`setx MARS_API_KEY "sk-xxx"`，但设完要重开窗口才生效。）

**第 3 步：跑一张图**

```powershell
python run_vlm.py --image .\images\img_001.jpg --item item_01
```

跑完你会看到：

```
模型      : qwen3-vl-plus
图片      : img_001.jpg
Prompt    : prompt_P1_free.txt (P1)
重复次数  : 3
------------------------------------------------------------
  run1: 成功 | 4.2s | 字段 8 个 | unknown 2 个
  run2: 成功 | 3.9s | 字段 8 个 | unknown 2 个
  run3: 成功 | 4.1s | 字段 8 个 | unknown 2 个
------------------------------------------------------------
结果目录：...\outputs\qwen3-vl-plus\img_001
实验记录：...\records.csv
```

`outputs/` 里每个实验有 `_raw.txt`（模型原话）和 `.json`（解析后）。
**原始输出一定要留着**——判对错时你会发现模型的原话比 JSON 更能说明它错在哪。

**第四步：自查有没有"跑通"**

```powershell
python check_output.py
```

它会自动挑最新那个 json，按 5 条标准逐字段打勾，不通过会列出缺哪个字段、哪个没写
evidence、哪个 null 没写理由。全部 OK 才算这一格交付完成。

---

## 换模型

不用改代码，命令行加 `--model` 就行；但换厂商要同时换 `BASE_URL`：

```powershell
# 智谱
$env:MARS_BASE_URL="https://open.bigmodel.cn/api/paas/v4"
python run_vlm.py --image .\images\img_001.jpg --model glm-4.5v

# 硅基流动（免费额度比较友好）
$env:MARS_BASE_URL="https://api.siliconflow.cn/v1"
python run_vlm.py --image .\images\img_001.jpg --model Qwen/Qwen3-VL-30B-A3B-Instruct
```

模型名写错会报 `404 model not found`，以控制台"模型广场"里显示的字符串为准。

---

## 多角度对照怎么跑

同一次请求送两张图，加一个 `--tag` 区分：

```powershell
python run_vlm.py --image .\images\img_001.jpg --image .\images\img_002.jpg --item item_01 --tag multiangle
```

然后比较两次结果的同一字段：信息是**新增**、**纠正**，还是**矛盾**。

---

## 报错对照表

| 报错 | 真实原因 | 怎么办 |
|---|---|---|
| `403 AccessDenied.Unpurchased` | 这个模型没开通，或免费额度没领 | 控制台 → 模型广场 → 找到该模型 → 开通 / 领取免费额度 |
| `429 Too Many Requests` | 限流，或账号额度未生效 | 等 60 秒重试；连续出现说明额度有问题，不是网络问题 |
| `404 model not found` | 模型名写错 | 照抄控制台里的模型 ID |
| `401 Invalid API key` | key 没设上 / 设错窗口 | 重新 `$env:MARS_API_KEY="..."`，确认没带引号空格 |
| `回复里找不到 JSON 对象` | 模型加了废话或用了代码块 | 脚本已尽量容错；若频繁出现，在 prompt 末尾再加一句"只输出 JSON" |
| `ModuleNotFoundError: openai` | 没装包 | `pip install openai` |
| 中文变乱码 | 终端编码 | `chcp 65001` 后再运行 |

**前两条是最浪费时间的坑。** 团队在 OpenBin 调研里已经踩过一次：模型没开通时，
前端只显示 `Request failed`，看不到真实状态码，白等两天。所以第一件事就是
拿 1 张图跑 1 次，确认能出 JSON，再谈别的。

---

## 三条纪律（违反任何一条，这两周就白做）

1. **人工真值先填，模型后跑。** 先看模型输出再填"人工答案"，等于给自己放水，数据作废。
2. **看不见的就写不确定。** 填 `不确定` 不是偷懒，是正确答案的一部分。
3. **原始输出全部保留。** 只留解析后的 JSON，事后无法判断是"模型没看出来"还是"脚本解析错了"。
