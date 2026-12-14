# MARS Colab GPU 无人值守大范围压测脚本包 (`colab_suite`)

本目录包含 4 个模块化、可直接上传至 Google Colab（T4 / L4 / A100）通过命令行无人值守批量运行的 Python 脚本。所有脚本均支持：
- `--out-dir` 统一输出 CSV / JSON 指标与可视化对比 PNG；
- **单场景 / 单模型异常隔离**（OOM、缺权重、外网限速均只记录失败并继续后续批处理，不中断整批任务）；
- **独立可移植**：若随完整 `integration_lab/` 上传，会自动复用 `mars_cad_c_delivery/` 中的 `l2_obb.py`、`prompt_P1_1_strict.txt` 与 `vlm_schema.json`；若仅单独上传 `colab_suite/` 文件夹，内置等价纯 NumPy `l2_obb` 回退与完整 P1.1 提示词/校验规则，同样开箱即用。

---

## 1. 脚本清单

| 脚本 | 职责 | 核心产物 |
|---|---|---|
| `00_fetch_public_benchmarks.py` | 一键准备测试集：**内置多规格程序化柜格（35/50/85 cm + 纯白弱纹理 + 暗角阴影 + 遮挡 + 4/6/8 视角 + 三臂 120×90×60 mm 标定物）**，并按需拉取 ETH3D（`office`/`delivery_area`）与 BOP（`hope`/`ycbv`）轻量多视角子集 | `benchmark_manifest.json`、`fetch_summary.csv`、`benchmark_overview.png`、各场景 `rgb/` + `gt_pointmaps.npz` + `gt_cloud.ply` + `gt_metadata.json` + `item_crops/` |
| `01_colab_recon_stress_test.py` | 批量对比 **VGGT-1B (`crop`)**、**DA3-LARGE-1.1**、**DA3-LARGE-1.1 (`use_ray_pose=True`)**、**DA3-GIANT-1.1**（`--include-giant` 或显存 ≥22 GB 自动启用）、**MapAnything (`facebook/map-anything-apache`)**，并自动对接 `l2_obb.py` 做端到端 OBB 拟合校验 | `recon_stress_summary.csv`、`recon_model_aggregate.csv`、`l2_obb_end2end.csv`、`clouds/<scene>/<model>/cloud.ply`、`vis/<scene>_3view_compare.png` |
| `02_colab_seg_multiview_id_test.py` | 批量评测 **GroundingDINO + SAM 2**：(a) 3 组精简词表 × 3 档 `box_threshold`（0.20/0.25/0.30）敏感度；(b) **SAM 2 视频追踪** vs **2D 掩码投射 3D 点云质心/IoU 匹配** 跨视角同号保持率与串号次数对比 | `seg_vocab_threshold_grid.csv`、`seg_vocab_threshold_summary.csv`、`multiview_id_comparison.csv`、`vis/<scene>_vocab_thresh_grid.png`、`vis/<scene>_id_track_compare.png` |
| `03_colab_vlm_local_benchmark.py` | 本地开源视觉大模型评测（默认 `Qwen/Qwen2.5-VL-7B-Instruct`，可切换 `Qwen/Qwen3-VL-8B-Instruct`），复用 C 方向 `prompt_P1_1_strict.txt` 与严格校验规则，**每品重复 3 次**统计解析率、格式违规清零率与字段翻转率 | `vlm_runs_detail.csv`、`vlm_stability_summary.csv`、`vlm_human_audit_sheet.csv`（供人工核查编造/不合理 unknown）、`raw/`、`parsed/`、`vis/vlm_benchmark_summary.png` |

---

## 2. Colab GPU 显存档位建议

| Colab GPU | 显存 | 脚本 01 (`DA3-GIANT-1.1`) | 脚本 03 (7B/8B 本地 VLM) |
|---|---|---|---|
| **T4** | 15–16 GB | 默认跳过（可加 `--include-giant` 强测），前 4 个重建模型可顺序跑通 | `--quantization auto` 自动切 4-bit NF4（峰值约 6–8 GB） |
| **L4** | 24 GB | 显存 ≥22 GB **自动启用 `DA3-GIANT-1.1`** | 自动使用原生 `bfloat16` |
| **A100** | 40 / 80 GB | 自动启用全部 5 路重建模型，速度最快 | 自动使用原生 `bfloat16`，可同时测 `Qwen3-VL-8B-Instruct` |

---

## 3. Colab 环境安装顺序（按顺序执行，避免依赖冲突）

推荐将 `colab_suite/` 上传到 `/content/colab_suite`（或挂载 Google Drive 持久化结果）：

```bash
# 可选：挂载 Google Drive 保存所有压测结果
# from google.colab import drive; drive.mount('/content/drive')

# 1. 系统工具（ETH3D .7z 解压需要 p7zip-full）
apt-get -qq update && apt-get -qq install -y p7zip-full

# 2. 基础科学计算与 HuggingFace 工具（保留 Colab 自带 PyTorch CUDA，勿随意降级 torch）
pip install -q -U huggingface_hub safetensors pillow numpy py7zr timm einops

# 3. 3D 重建三家模型库（脚本 01）
# 3a. VGGT
git clone --depth 1 https://github.com/facebookresearch/vggt.git /content/repos/vggt
pip install -q -e /content/repos/vggt --no-deps
# 3b. Depth Anything 3 (DA3-LARGE-1.1 / DA3-GIANT-1.1)
git clone --depth 1 https://github.com/ByteDance-Seed/Depth-Anything-3.git /content/repos/Depth-Anything-3
pip install -q -e /content/repos/Depth-Anything-3
# 3c. MapAnything (Apache 2.0)
git clone --depth 1 https://github.com/facebookresearch/map-anything.git /content/repos/map-anything
pip install -q -e /content/repos/map-anything --no-deps
pip install -q hydra-core omegaconf roma

# 4. GroundingDINO + SAM 2（脚本 02）
pip install -q -U "transformers>=4.49.0" accelerate
pip install -q git+https://github.com/facebookresearch/sam2.git

# 5. 本地开源 VLM（脚本 03；T4 16GB 务必装 bitsandbytes；测 Qwen3-VL 需最新版 transformers）
pip install -q qwen-vl-utils bitsandbytes
# 如需测试 Qwen/Qwen3-VL-8B-Instruct，建议确保 transformers >= 4.57（或从 git 主干安装）：
# pip install -q git+https://github.com/huggingface/transformers.git
```

> **提示**：若 HuggingFace 下载限速，可在运行前设置 `export HF_TOKEN="hf_xxx"`。如某些模型仓库自带依赖冲突（例如 VGGT 与 DA3 的辅助包），脚本 01 支持 `--models vggt_crop` 与 `--models da3_large,da3_large_raypose,da3_giant` 分批跑并输出到不同目录。

---

## 4. 一键无人值守运行命令

### Step 0：生成多规格合成压力集 + 下载公开轻量基准（ETH3D / BOP-HOPE）

```bash
# 全量压测集（8 组程序化柜格 + ETH3D office/delivery_area + BOP-HOPE 前 2 场景）
python /content/colab_suite/00_fetch_public_benchmarks.py \
  --out-dir /content/mars_bench \
  --sources synthetic,eth3d,bop_hope \
  --eth3d-scenes office,delivery_area \
  --bop-max-scenes 2 \
  --max-views 8

# 若外网受限或只想先跑柜格压力测试（纯本地 <15s 完成）：
python /content/colab_suite/00_fetch_public_benchmarks.py \
  --out-dir /content/mars_bench \
  --sources synthetic
```

### Step 1：3D 重建五路模型压测 + 三臂 120×90×60 标定 + `l2_obb.py` 端到端校验

```bash
export VGGT_REPO=/content/repos/vggt

# 自动检测显存：L4/A100 (>=22GB) 自动包含 DA3-GIANT-1.1；T4 可加 --no-auto-giant 跳过 Giant
python /content/colab_suite/01_colab_recon_stress_test.py \
  --bench-dir /content/mars_bench \
  --out-dir /content/mars_results/01_recon \
  --conf-quantile 0.35 \
  --max-views 8
```

### Step 2：GroundingDINO + SAM 2 词表/阈值敏感度 & 跨视角同号路线对比

```bash
# 自动对接 Step 1 的重建点云（例如 da3_large），对比 SAM 2 视频追踪 vs 2D掩码->3D空间匹配
python /content/colab_suite/02_colab_seg_multiview_id_test.py \
  --bench-dir /content/mars_bench \
  --recon-dir /content/mars_results/01_recon/clouds \
  --recon-model da3_large \
  --box-thresholds 0.20,0.25,0.30 \
  --out-dir /content/mars_results/02_seg_id
```

### Step 3：本地开源 VLM 严格结构化输出与 3 次重复稳定性压测

```bash
# 3a. 默认 Qwen2.5-VL-7B-Instruct（可指向自定义日用品图库、C方向 public_images 或 Step 0 的 item_crops）
python /content/colab_suite/03_colab_vlm_local_benchmark.py \
  --images-dir /content/mars_bench \
  --model-id Qwen/Qwen2.5-VL-7B-Instruct \
  --quantization auto \
  --runs 3 \
  --temperature 0.15 \
  --out-dir /content/mars_results/03_vlm_qwen25

# 3b. 一键切换 Qwen3-VL-8B-Instruct 横向对比
python /content/colab_suite/03_colab_vlm_local_benchmark.py \
  --images-dir /content/mars_bench \
  --model-id Qwen/Qwen3-VL-8B-Instruct \
  --quantization auto \
  --runs 3 \
  --temperature 0.15 \
  --out-dir /content/mars_results/03_vlm_qwen3
```

---

## 5. 本地无 GPU 快速自检（Smoke Test）

在上传 Colab 前，可在本地 CPU 上秒级跑通全链路逻辑（生成合成数据 → 指标与 `l2_obb` 校验 → 3D 跨视角匹配 → VLM 校验与翻转率统计）：

```bash
python 00_fetch_public_benchmarks.py --out-dir ./_smoke/bench --sources synthetic --smoke-test
python 01_colab_recon_stress_test.py --bench-dir ./_smoke/bench --out-dir ./_smoke/recon --dry-run-gt
python 02_colab_seg_multiview_id_test.py --bench-dir ./_smoke/bench --out-dir ./_smoke/seg --dry-run-gt
python 03_colab_vlm_local_benchmark.py --images-dir ./_smoke/bench --out-dir ./_smoke/vlm --dry-run-mock --max-items 6
```

---

## 6. 核心输出与人工核查指引

- **重建压测 (`01_recon/`)**：
  - `recon_model_aggregate.csv`：各模型汇总均值（耗时、显存、滤波前后帘幕/飞点比例、Sim(3) Chamfer/RMSE、平面残差、三臂 `s_X/s_Y/s_Z` 各向异性、独立柜体验算边误差、`l2_obb` 平均相对误差）。
  - `vis/<scene>_3view_compare.png`：重点看中栏 `Side (Z-Y) [Curtain Check]` 是否有侧视拉伸帘幕伪面。
- **分割与跨视角同号 (`02_seg_id/`)**：
  - `seg_vocab_threshold_summary.csv`：3 组词表 × 3 档阈值汇总 P / R / F1 / BoxIoU / MaskIoU。
  - `multiview_id_comparison.csv`：重点比较 `id_retention_rate_pct`（ID 保持率）、`temporal_id_switches`（同物体变号）和 `cross_obj_swaps`（跨物体串号）。
- **本地 VLM (`03_vlm/`)**：
  - `vlm_benchmark_summary.json`：一键查看 JSON 解析率、格式违规清零率、规则违规分类统计与逐字段翻转率。
  - `vlm_human_audit_sheet.csv`：已并排展示每件物品 8 个字段的 `run1/run2/run3` 结果及 `evidence` / `unknown_reason`，直接在末三列填写 `人工核查_是否编造(Y/N)` 与 `人工核查_是否不合理unknown(Y/N)` 即可完成评审。
