# 角色 A（照片 → 点云）标准化工作区

本目录对应《MARS 视觉攻坚三周任务准则（v2）》中的 **角色 A**，所有脚本已在本机通过语法检查和 8 视角合成柜格基准验证，可直接上传到学校 GPU 容器（`GPU_HOST`）开跑。

## 目录结构

* `docs/A_候选方案评估表与第1周调研报告.md` — 6 候选（VGGT、Depth Anything 3、MapAnything、COLMAP 4.0、Pi3X、MASt3R）筛选与许可证核查表、3+1 实测路线理由
* `data/dev_synthetic_cabinet/` — 本机已生成的 8 视角合成柜格测试图（`00_raw_images/img_001.jpg..img_008.jpg`）、精确真值投影（`gt_landmarks.json`）及 A4 端点测试配置
* `scripts/`
  * `check_4090d_env.sh` — GPU 容器体检脚本（查显存、CUDA、磁盘持久化目录、镜像站连通性）
  * `setup_4090d_envs.sh` — 独立虚拟环境一键安装脚本（`mars_vggt` / `mars_da3` / `mars_mapanything`）
  * `run_vggt_full.py` — 升级版 VGGT 推理脚本（保留完整 `pointmaps.npz`、`preprocess_meta.json`、`cloud.ply`、`cloud.json`）
  * `run_da3_full.py` — Depth Anything 3（ICLR 2026 Oral，Apache 2.0）统一推理与反投影点图脚本
  * `run_mapanything_full.py` — MapAnything（Apache 2.0 度量尺度）统一推理脚本
  * `pixel_to_3d_check.py` — 双图柜角像素↔三维距离核对（输出红十字核对图 + `corner_3d_check.csv`）与角色 D 标定物端点导出工具
  * `gen_synthetic_dev_pack.py` — 本地零 GPU 8 视角合成柜格图与真值生成脚本
* `logs/`
  * `recon_run_log.csv` — 每次实验的自动运行日志（已写入 `A_run_00_synthetic_gt` 基线）
  * `recon_comparison.csv` — 4/6/8 张数与多模型横向对比总表模板
  * `corner_3d_check.csv` — 柜角三维距离核对日志（已写入首条合成图自检记录：距离 0.26% < 1%）

## 在学校 GPU 容器（`GPU_HOST`）上的 4 步实测命令

### 第 1 步：把 `role_a_recon/` 传到服务器并做环境体检
在自己电脑 PowerShell 中（把 `<你的用户名>` 换成平台给的账号，通常是 `root`）：
```powershell
scp -P 21014 -r "ai-storage-assistant\role_a_recon" <你的用户名>@GPU_HOST:~/mars_role_a_pkg
ssh -p 21014 <你的用户名>@GPU_HOST "bash ~/mars_role_a_pkg/scripts/check_4090d_env.sh"
```
> 首次连 SSH 前，请先对照算力平台控制台核实服务器公钥指纹。

### 第 2 步：建独立环境（先装一个稳妥跑通，再装下一个；超过 2 小时卡点立刻停）
```bash
cd ~/mars_role_a_pkg
bash scripts/setup_4090d_envs.sh vggt         # 稳妥基线（若服务器已有本地权重目录，直接用 --model 指定即可）
bash scripts/setup_4090d_envs.sh da3          # Depth Anything 3 (Apache 2.0 新 SOTA)
bash scripts/setup_4090d_envs.sh mapanything  # MapAnything (Apache 2.0 度量尺度)
```

### 第 3 步：先用合成图（4 张）跑通，再换自己的真实柜格原图（4 / 6 / 8 张对比）
```bash
export HF_ENDPOINT=https://hf-mirror.com

# 1) VGGT
~/mars_role_a/envs/mars_vggt/bin/python scripts/run_vggt_full.py \
  --images data/dev_synthetic_cabinet/00_raw_images \
  --out outputs/A_run_01_vggt_syn4 --exp-id A_run_01_vggt_syn4 \
  --vggt-repo ~/mars_role_a/repos/vggt --mode crop --max-views 4

# 2) Depth Anything 3 (DA3-Large, Apache 2.0)
~/mars_role_a/envs/mars_da3/bin/python scripts/run_da3_full.py \
  --images data/dev_synthetic_cabinet/00_raw_images \
  --out outputs/A_run_02_da3_syn4 --exp-id A_run_02_da3_syn4 \
  --model depth-anything/DA3-LARGE --max-views 4

# 3) MapAnything (Apache 2.0 度量尺度)
~/mars_role_a/envs/mars_mapanything/bin/python scripts/run_mapanything_full.py \
  --images data/dev_synthetic_cabinet/00_raw_images \
  --out outputs/A_run_03_ma_syn4 --exp-id A_run_03_ma_syn4 \
  --model facebook/map-anything-apache --max-views 4
```

### 第 4 步：一键跑柜角像素↔三维核对与 A4 端点导出
```bash
python3 scripts/pixel_to_3d_check.py check-pair \
  --run-dir outputs/A_run_01_vggt_syn4 \
  --landmark cabinet_front_top_left \
  --img1 img_001.jpg --u1 165.48 --v1 110.44 \
  --img2 img_002.jpg --u2 170.78 --v2 113.08
```
