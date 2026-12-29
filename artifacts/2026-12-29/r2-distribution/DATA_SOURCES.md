# MARS R2 公开实验资料 · 署名与来源

2026-12-29 · 本说明随每个公开实验包分发。不同来源保持各自的许可。以下许可说明仅适用于对应数据，不改变仓库其他文件的授权。

## HOPE

Tyree et al., HOPE benchmark contributors; HOPEv2 Vicon scenes by Anas Gouda.
[BOP HOPE 数据与题录](https://huggingface.co/datasets/bop-benchmark/hope) · [BOP 数据说明](https://bop.felk.cvut.cz/datasets/) · [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)

HOPE 数据及本包中对其进行的改编以 CC BY-SA 4.0 提供。使用的是实物基准场景，不是用户手机或家庭数据。变换包括：选择视角、重采样到模型分辨率、深度换算、掩码位压缩、去除对象名称与类别、计算几何特征与汇总评分。不同角色只取所需部分；不包含原始图像或原始数据集归档。HOPE val_realsense 的 10 组与原回归使用的 HOPE Vicon 场景分开统计。

## YCB-Video

Yu Xiang et al., PoseCNN / YCB-Video Dataset. [BOP YCB-V 数据与题录](https://huggingface.co/datasets/bop-benchmark/ycbv)
仅在使用该来源的回归汇总和选角数值中涉及此数据集；取样、推断和几何坐标换算均已在打包前完成。原始图片与逐实例映射不分发。

MIT License
Copyright (c) 2017 Yu Xiang

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## 其余对照

[IC-BIN](https://huggingface.co/datasets/bop-benchmark/icbin) 和 [LM-O](https://huggingface.co/datasets/bop-benchmark/lmo) 仅使用项目的统计结果，未附原始数据。没有分发模型、权重、运行环境或原始图像。各来源作者不为本实验结果背书。
