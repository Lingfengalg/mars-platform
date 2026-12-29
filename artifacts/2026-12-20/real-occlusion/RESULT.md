# 真实杂物堆遮挡实验 · BOP HOPEv2 与 YCB-Video

- 日期 / 负责人：2026-12-20，MARS 工程。关联方向 #2 / #3 / #4，基线 9dfcd7e，分支 codex/20261220-remote-scan。属于授权的工程联调，不是成员周任务认领。
- 类型：公开实拍图的模型预测 + 事后掩码对照，未用合成场景替代。结论：能出部分物品轮廓，重遮挡分件、跨角度遮挡边和后方空位均不能按可靠功能交付。不能凭候选数量推算实际物品数。
- 原始记录：[逐场景和逐帧分母](scores.json) · [19 个原始预测包的 SHA-256](pred.sha256)。不上传数据原件、掩码、可逆图片预览、采集包、权重、主机配置、台账或凭证。

## 公开输入

按 [BOP 官方许可与场景说明](https://bop.felk.cvut.cz/datasets/)、[数据格式](https://github.com/thodan/bop_toolkit/blob/master/docs/bop_datasets_format.md) 取实拍测试包，非 PBR 训练图。

- [YCB-V / ycbv_test_bop19.zip](https://huggingface.co/datasets/bop-benchmark/ycbv/tree/5c2c4aa229800355648cd268040aa814f8dc94f0)：Xiang et al.，MIT。测试子集 12 段视频（48–59），每段 75 帧。
- [HOPEv2 / hope_test_vicon.zip](https://huggingface.co/datasets/bop-benchmark/hope/tree/ddd0a26ca3460085e93b648748160fb25e4b5566)：Tyree et al.，Vicon 新场景 Anas Gouda，CC BY-SA 4.0。7 组（41–47），269 帧；是实体玩具食品包装的实拍，不是虚拟渲染。派生图同许可，限本地复核。
- [prepare.py](prepare.py) 固定两个原包 SHA-256。每个场景对排序后的图像 ID 等间距取 8 个（含首尾、四舍六入五取偶），共 152 帧。不是全数据集成绩。不使用遮挡指标选帧。

## 实测结果

|数据集|组数|对齐工作面成功|可见轮廓匹配|重遮挡匹配|触发空间冲突保护|
|---|---:|---:|---:|---:|---:|
|HOPEv2 Vicon|7|4|261/1154|6/141|4/4|
|YCB-V|12|11|214/440|3/14|11/11|
|合计|19|15|475/1594 (29.8%)|9/155 (5.8%)|15/15|

1. 统计单位是物品 × 机位，独立物品在不同照片中会重复出现。掩码在模型网格可见面积 ≥80 px 才进入分母，逐帧预测和标注按可见掩码 IoU ≥0.50 降序做一对一匹配。重遮挡定义为画内可见像素小于该物体单独投影像素的一半，不等同于物体体积被挡一半。4 个工作面无法稳定拟合的场景（43、44、45、52）保留分母并计零命中。非类别准确率，亦非官方 BOP 排名指标。
2. 预测可见片段共 2633 次，仅 475 次匹配。YCB-V 经逐帧检查同场景物体 ID 唯一且顺序稳定，用其他七帧的匹配多数回查当前机位模型号，214 次匹配中 203 次可对应，不能外推至漏检物品。HOPE 包没有 scene_gt.json，未假设其跨角度真值身份。
3. YCB-V 遮挡方向诊断：前物可见 ≥80 px 且与后物被遮部分重叠 ≥40 px；模型边核心支撑 ≥40 px。按其他机位估计的编号映射，272 个标注方向关系仅找回 57 个，705 个预测方向关系仅 57 个吻合（含未能映射的候选）。不是支撑或可堆叠结论。
4. 只交给远端模型缩放后的真实 RGB，不发标签、物体名称、尺度或相机真值。19/19 完成前向。每组仅用首帧传感器光轴深度按 BOP depth_scale 转毫米，以有效像素的尺度比中位数定标；相机位姿由 DA3 估算。独立的其余 105 个可验证视图（15 × 7）按有效像素深度相对误差中位数，再按帧、场景取中位数约 1.33%。这是有条件的深度一致性，不是物品尺寸、相机轨迹或空位误差。部分场景传感器深度缺失，未用标签修复。
5. [geometry.py](geometry.py) 先找主工作面并转为左前下角局部毫米坐标，不把相机坐标直接用于收纳；1.2 × 0.96 × 0.72 m 窗口、16 mm 格、10 mm 诊断误差带。不是房间测量。用现有 pixel_to_3d_map、置信和深度跳变过滤、三维同号、遮挡复投与体素保护；每组实际出包的多向通视格均为 0。没有启用规划、没有凭空补全背面。没有生成 VLM 属性、确认承重或改变台账。
6. 以上采用外部尺度，不能当作普通手机 RGB 自动定标通过。另用 HOPE 41 的 8 张原 PNG 走手机 TestClient → SSH → 远端真实 DA3，未提供指定 A4，按预期索要补拍，拒绝输出示例或无尺度空间。手机实体扫码与带 A4 现场数据仍待验证。

## 复现

环境：桌面应用 Python 3.14，服务只传输，未使用本地显卡。远端 RTX 4090 D，Ubuntu 容器 Python 3.12.3、PyTorch 2.8.0+cu128、DA3-LARGE-1.1 (use_ray_pose=True, process_res=448)、TorchVision Mask R-CNN v2 COCO。详见 [部署说明](../phone-scan/RESULT.md)。安装脚本现可在没有 ensurepip 的最小镜像里校验独立 pip wheel，不修改系统 Python。模型下载超时时，从受控本地将已核验的官方模型复制到远端安装脚本指定目录，双端比对 SHA-256。

手动下载上述两个原包至仓库 local_only/bop-real/。电脑的 SSH 别名需由操作者核实主机密钥并配置，可用 MARS_SSH_CONFIG 提供本地专用配置文件绝对路径。下例别名仅为占位，使用已部署的受信实例。先跑 prepare，再在远端空的 local_only/bop-real 试验目录运行，每次新实验用隔离副本以保留原始预测。

```powershell
$py = '.\mars-platform\.venv\Scripts\python.exe'
$b = 'artifacts/2026-12-20/real-occlusion'
$d = 'local_only/bop-real'
$cfg = $env:MARS_SSH_CONFIG
& $py -X utf8 -B "$b/prepare.py"
ssh -F $cfg mars-4090 'umask 077; mkdir -p ~/mars-scan/local_only/bop-real'
scp -F $cfg "$b/infer.py" mars-4090:mars-scan/
scp -F $cfg -r "$d/input" mars-4090:mars-scan/local_only/bop-real/
ssh -F $cfg mars-4090 'cd ~/mars-scan && .venv/bin/python -B -u infer.py'
ssh -F $cfg mars-4090 'cd ~/mars-scan/local_only/bop-real/pred && sha256sum *.npz' | Set-Content -Encoding ascii "$d/pred.sha256"
scp -F $cfg -r mars-4090:mars-scan/local_only/bop-real/pred "$d/"
& $py -X utf8 -B "$b/evaluate.py"
& $py -X utf8 -B "$b/verify.py"
& $py -X utf8 -B "$b/review.py"
& $py -X utf8 -B "$b/transport.py" --ssh mars-4090
```

输出 local_only/bop-real/review/index.html 可离线逐组、逐帧点选对比；成功拟合的 NPZ 可用工作台“遮挡复核 → 导入 RGB-D”看切片。保留原始预测，禁止将预览与实验目录整体提交。

- 验证：桌面 CPU 回归 214/214（1 条 TestClient 弃用提示）；远端原始预测 19/19 双端哈希一致；verify.py 复查统计、拒绝状态、15 个 NPZ 回读和冲突禁空；Chrome 无 GPU 模式检查对照页首屏。本地配对页 HTTP 200、未配对状态接口 403，不代表已打通校园 Wi-Fi 设备间隔离。
- 下一步：保留本轮作为固定基线。先看 HOPE 41/42 的粘连、重复候选和暗部，使用独立新序列验收；用实测相机位姿/深度作隔离对照，定位虚假通视源，不放松冲突阈值掩盖错位。
