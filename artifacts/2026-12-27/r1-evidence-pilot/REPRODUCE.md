# R1-E 补充实验｜运行与核查

所有命令在受控工作目录执行，示例变量均指绝对路径。CPU 回放和远端推理是两条独立流程，不需要把标注压缩包交给模型。不要把任何原图、模型或填好的网页复制到共享目录。使用全新输出目录；脚本不覆盖旧结果。

## 1. 没有数据包，先做这一步

在本目录运行：

~~~sh
python -B audit_tables.py
~~~

仅需 Python 标准库（建议 3.11+）。核对 31 表的场景、分母、增减、阶段平衡、后件归因及保护条件。预期末行以 PASS 开头。表内核查不是模型推理。任何复算若有差异，保留失败输出，不重写 tables。

## 2. 已获授权的完整 CPU 回放

本次 CPU 环境：Python 3.14.7、NumPy 2.5.5、OpenCV 5.1.0，关闭 OpenCL 和 CUDA。不同版本的 SVD、连通域实现可能导致差异。需要：

|变量|内容|
|---|---|
|P、A|原受控 R1-P 和 R1-A 解包根目录，保持目录结构、源码、冻结预测、评分数据及清单不变。P 的 run.verify() 核验冻结文件。不要把原包加入共享目录。|
|PR14|[工作面诊断](https://github.com/Lingfengalg/mars-platform/pull/14) 版本 e257759a37953e2776699d7e7e47da7427762342 中含 diagnose_candidates.py、candidate_diagnostics.csv 的目录。脚本 SHA-256 为 8a8fc0c6165d05fb5356086a8c0bacc8fa266bca2e1586f8a7260746d52ac647。原样取出，避免行尾转换。|
|R1|含 hope_test_vicon.zip 和 ycbv_test_bop19.zip 的原始 BOP 受控目录；准备输入时另需其 input 下 19 份原 RGB 的 NPZ。原始 sha、帧号见相邻周报 split_manifest.csv。|
|NEW|含 hope_val_realsense.zip、icbin_test_all.zip、lmo_test_bop19.zip 的工作目录，来源见 RESULT.md 与 EXTERNAL_PLAN.md。校验值固定在 prepare_dev.py、prepare_extra.py 中。|
|DEV、SCALE、SAM|三份冻结 GPU 结果目录：新增开发集 pred、四种检测变体 scale（含 S0–S3 子目录）、提示结果 prompt。分别带 pred_manifest.csv、scale_manifest.csv、prompt_manifest.csv。|
|INPUTX、X|INPUTX 是 4 组另留输入及 rgb_manifest.csv。X 下为该批的 pred、scale、prompt 三个目录，分开保存。|
|OUT|尚未创建的私有结果目录，放在源码、原始包和预测目录之外。|

~~~sh
python -B replay_cpu.py --package "$P" --a-package "$A" --pr14 "$PR14" \
  --r1-sources "$R1" --folder "$NEW" --pred "$DEV" --scale "$SCALE" \
  --prompt "$SAM" --inputs "$INPUTX" --results "$X" --out "$OUT"
~~~

- 默认依次运行 11 个脚本，核对 24 张 CPU 表。可分别给 `--suite core`（7 项 16 表）和 `--suite extended`（4 项 8 表）指定不同新目录；后者读取归档的前序评分表作交叉检查。每个进程单独写日志。数据校验失败先核对文件、版本、压缩与行尾，不把手改的数替代实测。
- 只在私有目录给 extended 或完整运行加 `--private-viewer`，生成 `review_cases/local_review.html`。浏览器离线打开，支持显示原图、侧边轮廓、局部放大、左右键切换。内含真实 RGB 和评分掩码，不外发、不纳入 Git。
- 冻结 GPU 文件哈希对应本批。换推理环境重建可能产生不同浮点值、压缩字节或时间。核验独立重推时，用其自己的新清单检测完整性，再检查逐图 RGB、S0 掩码/分数、分组和指标漂移，不能与旧清单混用。计时不作为精度判据。

## 3. 需要重算模型时（仅限获授权远程 GPU）

本轮使用 Python 3.12.3，PyTorch 2.8.0 + CUDA 12.8、TorchVision 0.23.0，项目已安装 DA3 依赖。沿用 d015e24 的 mars_vision.phone_worker 模型路径和原基准权重，不修改生产服务。ROOT 是包含 mars-platform 子目录的授权运行根目录，PILOT 是这里的脚本目录。运行时禁用联网下载，不会切换到本地 GPU 或 CPU 推理。

1. CPU 端生成仅 RGB 的新输入。按各自数据条款取源文件，脚本核对 SHA，未打开评分掩码。

~~~sh
python -B prepare_dev.py --archive "$NEW/hope_val_realsense.zip" --r1-input "$R1/input" --output "$INPUT"
python -B prepare_extra.py --folder "$NEW" --r1-input "$R1/input" --dev-input "$INPUT" --out "$INPUTX"
~~~

2. 将 INPUT、INPUTX 两份授权 RGB 输入和必要脚本放入隔离任务目录。R1PRED 是远端已有 19 份原预测，不是评分包。脚本检查设备和权重，要求至少 12 GiB 空余显存作为保守启动条件。所有输入输出分别指定，不把密钥、账户或访问配置写入参数清单。

~~~sh
umask 077
python -B "$PILOT/infer_dev.py" --root "$ROOT" --input "$INPUT" --out "$DEV"
python -B "$PILOT/infer_scale.py" --root "$ROOT" --r1 "$R1PRED" --dev "$DEV" --out "$SCALE"
python -B "$PILOT/infer_dev.py" --root "$ROOT" --input "$INPUTX" --out "$X/pred" --extra
python -B "$PILOT/infer_scale.py" --root "$ROOT" --extra "$X/pred" --out "$X/scale"
~~~

3. SAM 单独使用任务级依赖目录 SAMLIB，不升级共用环境。本次版本 transformers 4.57.6、huggingface-hub 0.36.0、tokenizers 0.22.1、regex 2025.11.3。由 [官方固定版本](https://huggingface.co/facebook/sam2.1-hiera-tiny/tree/de431c4043854a71d8101e17995dfe596bf101a5) 按许可准备 WEIGHTS，含 config.json、processor_config.json、preprocessor_config.json、model.safetensors；四份摘要在 infer_prompt.py。禁止远程自定义代码。没有视频追踪。

~~~sh
PYTHONPATH="$SAMLIB" python -B "$PILOT/infer_prompt.py" --model "$WEIGHTS" --r1 "$R1PRED" --dev "$DEV" --out "$SAM"
PYTHONPATH="$SAMLIB" python -B "$PILOT/infer_prompt.py" --model "$WEIGHTS" --extra "$X/pred" --out "$X/prompt"
PYTHONPATH="$SAMLIB" python -B "$PILOT/verify_prompt.py" --model "$WEIGHTS" --sample "$R1PRED/hope_000041.npz" --pred "$SAM/hope_000041.npz"
~~~

4. 只将私有预测目录和清单带回受控 CPU 端，按第 2 节复算。脚本无服务器管理或定时任务。七份摘要对应 DEV、SCALE、SAM、INPUTX、X/pred、X/scale、X/prompt，归档名分别为 dev_manifest、scale_manifest、prompt_manifest、extra_inputs、extra_predictions、extra_scale、extra_prompt。

|本次远端独立进程|处理范围|推理脚本内部计时（秒）|PyTorch 峰值已分配 / 保留（MiB）|
|---|---|---:|---:|
|新开发集几何 + 原检测|50 帧|18.88|3,662 / 5,286|
|四个前端变体|202 帧 × 4|36.36|1,256 / 1,714|
|SAM 框及点阵|202 帧|40.51|1,718 / 2,982|
|新来源几何 + 原检测|32 帧|9.49|4,601 / 7,960|
|新来源 S2、S3|32 帧 × 2|4.89|1,090 / 1,498|
|新来源 SAM|32 帧|6.89|1,716 / 2,808|

不是手机端耗时或吞吐承诺，不包括全部依赖导入、传输和 CPU 关联。已排除形状检查失败的不完整首轮。后续传感器核验固定使用原来的选角帧；将未选择阶段尚不可用的深度与体素状态清零后，25 组的选择和打分不变。仍共享整批估计的位姿和首帧比例，不能当作在线预测。

## 4. 查表说明

- `scale_results`、`prompt_results`、`extra_results`：每组 + ALL。frozen 为原始，S0 为原配置重推。matched / eligible 是召回，matched / visible 是与标注匹配的候选比例；heavy_hit / heavy 只看重遮挡。没有预测时精确率是 NA。gained / lost 与原始同机位同标注比。原始提议过工作面后才在主表评分，额外来源另存 extra_frontend_all，不把未过关的原始提议算作可用结果。
- `*_heavy`：按物品 × 机位记录三阶段。frame 为源帧号，view0 为采样序号，gt0 为该帧标注序号，均从零开始。extra_refusal 单独说明碎片保护；失败不删除。s2_cases 的 gain/loss 与 hard_gain 全列；hard_miss 仅每组首例，不可据此统计总漏判。
- `b_results` 对照 B0/B1/B2，`anchor_results` 是三种前端各自加 B3，后者损益相对同前端 B0。mixed 为跨高度层轨迹，possible_stacks 只是可能的上下提示。overlap_alerts 为后验风险，不是人工裁决。mapped_directions 将 12 组 YCB-V 按互斥类型汇总；back_missing 包含在 unmapped 中。
- `a_visibility` 中 raw 与 common_A0 不可合并；original_fraction 逐格比对位置，不等于表面总格数比。sensor_depth 只统计非定标帧且模型、传感器都有测量的区域。p_view_choice 的 oracle_hits 仅作回看上界；sensor_views 的 predicted / agreement 分别是预测遮挡区与双来源遮挡交集。表面命中不是可用空位。
- `d_contacts` 的“近面”只看非家具掩码下沿，不说明载荷能力。coverage_bound 为可达性计数，coverage_exclusions 逐例分解缺失像素。spatial / spatial_diagnostics 分别记录空间处理得失和位移、原位置表面留存及候选分数。不同平面上的体素未直接作差。
