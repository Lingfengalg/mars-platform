# MARS 离线预检

从团队工作树的 `mars-platform/` 目录运行，依赖与 CPU 回放相同。命令不连接工作台、不写库存库。所有原始输入、导出 JSON 及真实结果留在受控位置（例如仓内忽略的 `local_only/`）；下例均为模拟或合成数据。

```powershell
python -m mars_preflight manual --input docs/scene_real_v1_gt_template.json
python -m mars_preflight replay --run-dir ../ai-storage-assistant/role_a_recon/outputs/A_run_08_da3large_syn8 --out ../local_only/r01.json
python -m mars_preflight evaluate --snapshot ../local_only/r01.json --truth mars_preflight/examples/synthetic_truth.json
python -m mars_preflight audit --input mars_preflight/examples/p06_scene.json --gap-mm 10 --lid-mm 65 --slots 1 --search-order
```

最后一条命令应退出 1：原步骤只暂存 B 没有归位；对照搜索得到先 A 后 B 的两步平放候选，峰值 0。**不会**把原方案改成通过。可把 input 换成受控的 SceneState 导出，显式传入当次间距、开盖净空和可同时暂存件数。不要上传正式场景。

## 真值隔离

1. 有打印件时复制 [首件空表](examples/marker_blank.json)，填匿名编号、是否冷却、无翘曲、刻槽可用及每轴三次卡尺读数（mm）。X/Y 外端面，Z 从水平臂上表面到柱顶 60，不是总高 70。运行 `python -m mars_preflight marker --input ../local_only/marker.json`。三轴均值与 120、90、60 的差都 ≤0.3 mm 且外观合格才给出标定长度。未实测不要代填。
2. 无预测时用 manual 清点旧表，不评价预填值。独立点云算法已有输出时，按 [预测空表](examples/prediction_blank.json) 提供 capture_id、run_id、单位和 D 的正有限比例；不得在此文件加入验算值。boxes 是柜体系 X/Y/Z 包络，cabinet 是内宽、内深和总内高，未知写 null。ID 只能用字母、数字、下划线、短横线，匿名且在同一批次内稳定；每条边的 ID 是对象 ID 加 .X/.Y/.Z。A4 只有平面参考，Z 未独立标定。三臂改为 tri_arm_3d，将首件输入对象嵌入 calibration.first_piece，另填 cloud_xyz_units 数组，edge_ids 按首件 ID 的 .X/.Y/.Z 顺序。
3. `python -m mars_preflight freeze --input ../local_only/prediction.json --out ../local_only/frozen.json`。封存并另记摘要。外部输入仅表示提供者声明的独立预测，摘要用于核对内容，不能证明采集真实性。不要将人工登记改名为预测。
4. 由验算人另填 [验算空表](examples/truth_blank.json)。运行 `python -m mars_preflight evaluate --snapshot ../local_only/frozen.json --truth ../local_only/truth.json`。只转换 relative 一次。分表给出覆盖、缺失、复核、MAE、MRE、最大低估和相对误差 ≤2% 的比例。比例仅针对可比较边；无分母返回 null，不把缺测当达标。未匹配预测另列；同一实物不能通过换名重复计分。
5. replay 仅支持锁定的两个仓内八视角包（DA3 主线、VGGT 对照）。依次进行 A4、L2.5 纠偏、已知身份的渲染掩码投射及 L2，非真实物品识别。应用版与联调版通过 --fit app / lab 对照，--erode-px 只能是 1 或 2。原历史包未记录 use_ray_pose 时保留 null。

## 判读

- 退出码 2：输入无效、输出路径已存在等；1：首件或方案被拦截或待核对；0：计算结束，不表示可以执行。--out 只创建新文件，省略时输出 JSON。
- audit 独立核对原位、目标、身份、间距、禁叠、顶部空间和逐步状态；以在库物体为分母。间距定义为 Z 重叠时 X/Y 至少一个方向的分离下限，不含贴墙预留；上方净空是竖直长方体，不是铰链扫掠体。非直角原姿态使用保守包络。
- 直取模型只考虑正面开放柜，沿 Y 直进直出，柜外可水平转向。失败后只报告成功前缀；高频物品阻挡数看 frequent_item_blockers。搜索仅用于无静态失败、无堆叠、至多 8 件的平放场景，每件最多暂存一次，最小化该模型内动作数。NO_ORDER_IN_MODEL 不代表现实无解。桌面面积、手部和实际承重等均未验证。状态最多 PREVIEW。
