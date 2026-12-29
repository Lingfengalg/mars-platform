# MARS 应用｜两套入口，一个受控推理节点

从[仓库首页](../README.md)安装 CPU 环境。所有应用命令在本目录执行；构建节点包、运行公开集脚本则在仓库根执行。[整体架构](../docs/system-architecture.md)说明每一步的输入、产物和失败处理。

## 1. 电脑工作台（只监听本机）

```powershell
.\.venv\Scripts\python.exe -B -m uvicorn backend.main:app --host 127.0.0.1 --port 8097
```

首次运行生成本地 SQLite 库；可用 `MARS_DB_PATH` 指向独立测试库。不要用正式库存跑回放或撤回实验。打开工作台检查：

1. 在开放空间录入原位、区域和不可移动家具；可先试[普通清单](data/examples/open_inventory.csv)或[贴邻家具清单](data/examples/fixed_stations.csv)。预检整批，复核后再导入。
2. 选中物品，检查真实摆放姿态、低面包络、接触部位、上方是否允许叠放。承托面、承重上限、物品自重是不同字段。
3. 比较整理前后；遇到未放置、承托未知、操作面被挡、顺序不可执行等问题，先看审计原因。预览不会改写原位；实际搬完并核对后才记录。

## 2. 手机端（独立配对服务）

先按[节点部署与自测](../artifacts/2026-12-20/phone-scan/RESULT.md)准备专用 Linux GPU 节点与已核验主机密钥的 SSH 别名。默认走电脑的 OpenSSH 配置；也可在当前 PowerShell 会话指定操作者自己的配置文件，绝对路径且不入仓：

```powershell
# 仅在使用单独的 SSH 配置文件时设置此变量，替换为自己的文件
$env:MARS_SSH_CONFIG = (Resolve-Path ..\local_only\node-config).Path
# 下方替换为电脑的实际私有 Wi-Fi 地址和 SSH 别名
$lan = Read-Host '本机可信 Wi-Fi 网卡的私有 IPv4 地址'
.\.venv\Scripts\python.exe -B -m backend.phone --ssh mars-4090 --lan $lan
```

电脑打开 [127.0.0.1:8098](http://127.0.0.1:8098/)，手机连同一可信网络扫码。二维码是会话凭证，不公开转发。局域网段为 HTTP；到 GPU 节点为 SSH。一次处理一批，最后一张到齐才启动推理。不提供手机号、账号或私钥给页面。

- 一张白色 A4 与物堆放在同一平面，至少三张拍清四角。固定场景，后摄 1× 同方向，移动机位，侧面和斜上方合计 4–12 张。单张 ≤24 MiB、整组 ≤144 MiB。不要把挪开物品后的核对照混入。
- 结果可看轮廓、可见和被挡片段、融合点云及空间切片。下载的 NPZ 含照片与局部实例掩码，不含类别投票；本机复核不等于写入库存。核对后清除本批。
- 上传不启动？检查是否误用主工作台“仅存档”的旧接口。提示检查节点？依次核实 SSH 别名、主机指纹、节点租期、权重和远端环境，连接失败不会借用电脑显卡。
- 没有 A4、出现配准冲突或背面缺失时，按提示补拍或人工核验。不能拿未看见的空间放东西。

## 3. 研发与评测

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_phone.py tests/test_occlusion.py
```

[公开实拍评测](../artifacts/2026-12-20/real-occlusion/RESULT.md)使用首帧传感器深度定标；[旧柜格评审](../reviews/MARS-review-20261214/MARS-review.md)记录历史模板与几何回放的局限。旧版 `ingest_real_scene` 与 `stage_*` 路径不是手机入口，不把预置预测、示例日志或规则补全标为新实测。
