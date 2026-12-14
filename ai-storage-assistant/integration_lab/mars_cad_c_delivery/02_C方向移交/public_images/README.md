# 公开图片预演集（public_images）

## 这组图能干什么、不能干什么

| 能 | 不能 |
|---|---|
| 验证「调用 → 解析 → 落盘 → 自查」整条链路 | 替代 scene_v1 做 72 格判错 |
| 试 Prompt 措辞、试 schema 字段、试多角度输入 | 写进报告当"我们场景的实测结果" |
| 在没拿到统筹照片前，先把第一周第三项交付掉 | 和 scene_v1 的结果混在同一张统计表里 |

依据：《视觉攻坚三周任务准则》2.3 节对 C 方向的规定——"可用 HOPE / CO3D 图片预演，
先测 Prompt 和 JSON 格式"，并明确"**公开图上的结论不能直接当成我们的结论**"。

所以这两条轨道必须分开记：
- **预演轨**：public_images/ → 只回答"跑没跑通"
- **正式轨**：scene_v1 → 才回答"哪个模型好"

两轨都用同一套 item_01/02/03 编号会混淆。跑预演时加 `--tag pub`，结果会落在
`outputs/<模型>/img_pub_01_pub/`，文件名自带区分。

---

## 图片清单与考核意图

| 编号 | 文件 | 本地 / 原图 | 缩放 | 许可证 | 为什么选它 |
|---|---|---|---|---|---|
| item_01 | img_pub_01.jpg | 662×496 / 662×496 | 1.00 | CC BY 2.0 | 带盖玻璃保鲜盒。**图里盖子是拆开的、叠在盒子下方**——模型很可能答"向上开盖"，但照片里的盖子根本不在盒子上。用来检验 evidence 是否真的指向照片 |
| item_02 | img_pub_02.jpg | 1920×1309 / 3940×2686 | 0.49 | CC0 | 冒热气的敞口马克杯。敞口、无盖，考"朝向禁忌"和"上方是否禁叠" |
| item_03 | img_pub_03.jpg | 1920×2880 / 3456×5184 | 0.56 | CC0 | 陶俑（舞姿），双臂张开、重心偏高、底座窄。异形物，考稳定姿态与重心，最容易诱发编造 |

注意 item_02 和 item_03 下的是 1920 宽的**缩略图**，不是原图，缩放比例已记在 manifest 里。
这正好符合"任何缩放都要记录比例"的要求——送模型前如果你再压一次，记得把新的比例补进记录。

作者、许可链接、来源页见 `manifest.csv`（机器可读，供报告附录引用）。

---

## 署名要求（重要）

item_01 是 **CC BY 2.0**，不是公有领域。**任何场合展示或引用这张图都必须署名**。
item_02、item_03 是 CC0，无强制署名义务，但仍建议标注来源。

最省事的做法：在报告里加一句脚注，指向 `manifest.csv`：

> 预演用图来自 Wikimedia Commons，其中 item_01 为 CC BY 2.0，其余为 CC0；
> 作者、许可证与来源链接见 `public_images/manifest.csv`。

如果要公开发表（论文、公众号、答辩 PPT 公开版），把 manifest 里三行作者名
原样贴进图注即可。

---

## 怎么用

```powershell
# 单张跑通
python run_vlm.py --image .\public_images\img_pub_01.jpg --item item_01 --tag pub

# 三张都跑一遍
python run_vlm.py --image .\public_images\img_pub_01.jpg --item item_01 --tag pub
python run_vlm.py --image .\public_images\img_pub_02.jpg --item item_02 --tag pub
python run_vlm.py --image .\public_images\img_pub_03.jpg --item item_03 --tag pub

# 验收
python check_output.py
```

跑完请**只把 [通过] 的截图发给组里**，作为"链路跑通"的证据；等你拿到 scene_v1，
正式数据另起一份，别覆盖这批。
