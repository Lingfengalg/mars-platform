# 手机采集 → 远端三维重建 → 混叠与遮挡复核

- 2026-12-20，MARS 工程，关联方向 #2 / #3 / #4（未代领）。基线 b2cbeb5，独立分支 codex/20261220-phone-scan。
- 用户授权继续做工程，独立于本周调研任务。项目当前仓库公开，未发布。原图、设备信息、环境、模型、台账不归档。
- 入口：[电脑配对服务](../../../mars-platform/backend/phone.py)、[传输](../../../mars-platform/backend/phone_link.py)、[手机页面](../../../mars-platform/frontend/phone.html)、[推理节点](../../../mars-platform/mars_vision/phone_node.py)、[模型](../../../mars-platform/mars_vision/phone_worker.py)、[尺度、工作面及分件](../../../mars-platform/mars_vision/phone_geometry.py)、[测试](../../../mars-platform/tests/test_phone.py)。
- 成果为诊断链路，不是实拍精度结论。正式入口强制 SSH；电脑不跑显卡，节点不可用时报错，不回退到本机、预填场景或示例包。CPU 仅用于显式离线自测。

## 在授权的 Ubuntu GPU 容器部署（尚未在校内实例执行）

要求：可从电脑以 SSH 别名登录、运行非交互命令、传文件；Linux x86_64、Python 3.12 + venv、curl、远端 GPU 和匹配驱动、模型下载权限。先核对分配给实例的实际显卡/显存和资源回收政策，选择可持久化目录。截图的 0.5 卡不是独享整卡的证明。仅网页终端且不能从电脑连接 SSH 的实例不适用于本版传输。

先用学校提供的主机和端口配置自己的 SSH 别名（下文 mars-4090），独立核对主机指纹、配置密钥登录。不要将 SSH 配置、口令写进仓库。下面的命令从团队仓库根目录运行；先确认远端 ~/mars-scan 是专供本项目的新目录。

```powershell
$py = '.\mars-platform\.venv\Scripts\python.exe'
& $py -B tools/build_phone_node.py
ssh mars-4090 "nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv; uname -m; python3.12 -V"
ssh mars-4090 "mkdir -m 700 ~/mars-scan"
scp local_only/mars-scan.tar.gz mars-4090:~/mars-scan/
ssh mars-4090 "cd ~/mars-scan && tar -xzf mars-scan.tar.gz && bash setup_node.sh"
& $py -B -X utf8 artifacts/2026-12-20/phone-scan/smoke.py --ssh mars-4090
```

[构建脚本](../../../tools/build_phone_node.py)仅打包 14 个指定代码/安装文件，不含数据库、照片、模型或 Web 服务。安装脚本默认 PyTorch 2.8.0 / TorchVision 0.23.0 cu128，需先确认节点匹配；使用 DA3-LARGE-1.1 与 TorchVision Mask R-CNN v2 官方权重，下载后核对 SHA-256。SSH 每批启动独立进程，模型不常驻。远端无需开放 Web 端口。若续期后地址或主机指纹改变，先重新核实。

## 电脑和手机

桌面使用应用原有 requirements-replay.txt 环境。在仓库根进入 mars-platform 子目录，运行（将示例地址换成电脑实际的私有 Wi-Fi IPv4）：

```powershell
cd mars-platform
$lan = Read-Host '本机可信 Wi-Fi 网卡的私有 IPv4 地址'
.\.venv\Scripts\python.exe -B -m backend.phone --ssh mars-4090 --lan $lan
```

电脑打开 http://127.0.0.1:8098/ ，或原工作台「感知证据 → 打开扫码采集」。手机连同一可信 Wi-Fi 扫码。仅在手机与电脑可相互访问的网络使用，局域网段为 HTTP，电脑至节点才是 SSH；不把端口暴露到公网。若无线终端彼此隔离，可改用自有热点。二维码是当次服务会话凭证，重启失效；请勿转发。只在电脑选择受信任的处理节点，手机不能指定外部地址。

1. 在物堆旁同一平面平放一张有背景反差的白色 A4。画面中央对准物堆，主摄 1×，保持方向不变，人走动物不动，至少三张看清纸张四角。4–12 张同组原始照片，推荐 8–12 张；单张 ≤24 MiB，合计 ≤144 MiB。可用后置相机逐张拍或从相册多选。
2. 选小/大范围，点上传。最后一张到齐后自动运行：检查照片 → DA3 多视图 → A4 交叉标定与平面纠偏 → 分件、跨视角同号 → 体素遮挡。失败时提示补拍；没有手工改后缀或手工 NPZ 转换步骤。
3. 手机或电脑查看进度、旋转点云、比较遮挡与空间切片。可下载带照片的 RGB-D 包（不含类别投票，保留掩码），用后清除。只支持单批；未完成的上传需点清除。处理结束正常清理临时原图，结果预览留到清除或退出；异常强制退出后仅在受控目录检查残留。重启不要复用旧结果。无写入库存、偏好或自动搬动家具。

## 验证与边界

- Windows 电脑，应用 Python 3.14，CPU 自测用仓库 local_only/scan_env 独立 Python 3.12、torch 2.8.0+cpu、torchvision 0.23.0+cpu、depth-anything-3 0.1.1、numpy 1.26.4、OpenCV 4.11、pillow-heif 1.9；其余推理依赖和模型位置见 [安装脚本](setup_node.sh)，仅参考其依赖列表和权重步骤，**不要在电脑执行 GPU 安装脚本**。应用服务环境不需安装 torch。
- 从应用目录运行 `.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`：213/213 通过，1 条 TestClient 弃用提示。覆盖配对隔离、顺序与限额、断包拒绝、重复及 EXIF、最后一张自动处理、失败无替代、结果清除、同号和无参照拒绝。两个修改的 JS 文件均经 node --check。
- 从根目录运行 `mars-platform\.venv\Scripts\python.exe -B -X utf8 artifacts/2026-12-20/phone-scan/smoke.py`（**不加** --ssh）：TestClient 逐张发送仓库 dev_synthetic_cabinet 的 8 张合成 JPEG，真实 CPU 模型和二进制子进程协议，不读已有点云、掩码、A4 端点或真值。见 [当次输出](results.json)：55.8 s，8 个机位标定，A4 中心最大离散 22.2 mm，8 个候选，未输出语义类别。体素有 9906 格冲突，触发保护，**多向通视为零**。这不是 8 件正确识别，也不是空位精度；柜体本身可能被分出片段。参照离散并非独立验算。
- 从根目录运行 `local_only\scan_env\Scripts\python.exe -B artifacts/2026-12-20/phone-scan/category_check.py`。独立 COCO 检查只用仓库 public_images/img_pub_02.jpg（CC0，来源见同目录 manifest.csv）。产生 8 个掩码，包括两条 cup 候选，非完整物堆、未评分。普通类别由 Mask R-CNN 产生，未知物件保留几何片段；没有 VLM 属性或自动可叠放结论。
- DA3-LARGE-1.1 / use_ray_pose=True / process_res=448；从模型返回的 RGB 网格使用内外参、光轴深度和相对置信。以至少两个具有视差、相互支持的白色 A4 候选计算显式毫米比例，按纸面和第一机位建立局部工作坐标，之后用 pixel_to_3d_map 去边、去跳变、跨视角投影关联。近似白色矩形可能误标定，工作窗口不是房间边界，坐标原点是分析窗口左前底角，不是已核实的柜体原点。深度误差带仅作诊断；高度和背面未独立实测。细薄件、透明件与同色紧贴物可能漏检或误粘。
- 未执行：实际手机跨 Wi-Fi、校内 SSH 与 4090 运行、真实杂物堆端到端与独立高度验算。下一步先在远端跑合成自测，之后分开采集原状及拆开核对照，只用前者重建。不要因本机 CPU 通过而把实例或真机宣称为已验证。
