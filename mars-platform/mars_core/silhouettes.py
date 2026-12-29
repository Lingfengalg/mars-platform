"""手量外包络 + 正交剪影。二值前景只表达投影约束，不把视觉外壳当作观测表面。"""

from __future__ import annotations

from base64 import b64decode, b64encode
from hashlib import sha256

import cv2
import numpy as np

from .low_poly import lightweight
from .meshing import surface_net
from .schemas import Dims, MeshSection, ObjectMesh, SilhouetteSet

SIZE = 256


def pack_mask(mask: np.ndarray) -> str:
    """静态样例与回归测试也走与画板相同的接口：从左上角开始，逐行高位在前。"""
    if mask.shape != (SIZE, SIZE):
        raise ValueError("轮廓分辨率不一致")
    return b64encode(np.packbits(mask != 0).tobytes()).decode("ascii")


def unpack_mask(data: str) -> np.ndarray:
    raw = b64decode(data, validate=True)
    if len(raw) != SIZE * SIZE // 8:
        raise ValueError("轮廓需为 256 × 256 二值图")
    mask = np.unpackbits(np.frombuffer(raw, dtype=np.uint8)).reshape(SIZE, SIZE)
    y, x = np.nonzero(mask)
    if len(x) < 256 or min(np.ptp(x), np.ptp(y)) < 14:
        raise ValueError("轮廓过小，请描出包含突出部件的完整外形")
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    if n != 2:
        raise ValueError("请只保留一个连通物体，擦掉背景碎片或补全断点")
    if stats[1, cv2.CC_STAT_AREA] > 0.98 * mask.size:
        raise ValueError("画面几乎全是前景，请给物品留出背景")
    # 转至物理坐标：横向为 X 或 Y；竖向下标从物品底部开始。
    return mask[y.min():y.max() + 1, x.min():x.max() + 1][::-1].copy()


def _profile(mask, w, h):
    # 面积重采样后在两侧插入外部保护带，避免提面时把边缘连到对面。
    coverage = cv2.resize(mask.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)
    cover = np.pad(coverage.T, 2)
    binary = (cover >= 0.5).astype(np.uint8)
    outside = cv2.distanceTransform(1 - binary, cv2.DIST_L2, 5)
    inside = cv2.distanceTransform(binary, cv2.DIST_L2, 5)
    signed = outside - inside
    signed[np.abs(signed) <= 1] = (0.5 - cover)[np.abs(signed) <= 1]
    return signed


def _field(method, front, side, counts):
    w, d, h = counts
    if method == "revolve":
        # 只有单连通、左右对称、近圆截面的物品才允许使用此显式假设。
        if np.any(np.sum(np.diff(np.pad(front, ((0, 0), (1, 1))).astype(int), axis=1) == 1, axis=1) != 1):
            raise ValueError("回转体不支持把手、分叉或孔洞，请改用双视图")
        if np.logical_xor(front, front[:, ::-1]).sum() > front.sum() * 0.15:
            raise ValueError("正面不够对称，请使用双视图或拉伸")
        widths = front.mean(axis=1)
        diameter = np.interp((np.arange(h) + 0.5) / h, (np.arange(len(widths)) + 0.5) / len(widths), widths)
        x = (np.arange(w) + 0.5) * 2 / w - 1
        y = (np.arange(d) + 0.5) * 2 / d - 1
        field = np.hypot(x[:, None], y[None, :])[:, :, None] - diameter
        return np.pad(field * min(w, d) / 2, 2, constant_values=0.5)
    xz = _profile(front, w, h)
    if method == "dual":
        yz = _profile(side, d, h)
    else:
        yz = np.abs(np.arange(d + 4) - (d + 3) / 2)[:, None] - d / 2
    return np.maximum(xz[:, None, :], yz[None, :, :])


def from_silhouettes(outline: SilhouetteSet, dims_mm: Dims) -> ObjectMesh:
    """厘米、像素等输入必须先由用户换成毫米。长宽高来自手量，不从照片比例猜测。"""
    if min(dims_mm) < 1 or max(dims_mm) > 10000 or not np.isfinite(dims_mm).all():
        raise ValueError("请核对实际包络尺寸，单位为毫米")
    front = unpack_mask(outline.front)
    side = unpack_mask(outline.side) if outline.side else None
    if outline.method == "revolve" and abs(dims_mm[0] / dims_mm[1] - 1) > 0.05:
        raise ValueError("回转体的宽和深应接近相等，请检查测量值或改用双视图")
    for resolution in (82, 72, 62, 52, 42):
        counts = np.maximum(14, np.rint(np.array(dims_mm) / max(dims_mm) * resolution).astype(int))
        field = _field(outline.method, front, side, counts)
        vertices, faces = surface_net(field)
        if len(vertices) < 100 or len(faces) < 100 or np.min(np.ptp(vertices, axis=0)) < 4:
            raise ValueError("有效轮廓过细或两幅投影不相交")
        if len(vertices) <= 22000 and len(faces) <= 44000:
            break
    else:
        raise ValueError("轮廓结构过于复杂，请简化后重试")
    lo = vertices.min(axis=0)
    xyz = ((vertices - lo) / np.ptp(vertices, axis=0) - 0.5) * dims_mm
    if outline.placement == "broad_face_down":
        # 由正视图的宽、侧视图厚度、竖直长度构图，落板时整件刚体换轴。
        # (X,Y,Z) -> (Z,X,Y) 为右手旋转；通孔轴由水平转为竖直，不压扁模型。
        xyz = xyz[:, [2, 0, 1]]
    xyz = xyz.round(6)
    tri = xyz[faces]
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    faces = faces[area > 1e-9]
    note = {
        "dual": "正、右视轮廓相交的视觉外壳；凹陷和两幅图都看不到的孔不能还原。",
        "revolve": "按正面宽度绕竖轴回转；假设各高度截面近圆，不推断内壁和材料。",
        "extrude": "沿深度等截面拉伸正面轮廓；孔为通孔，背面形状未观测。",
    }[outline.method]
    if outline.placement == "broad_face_down":
        note = "宽面朝下平放，厚度为占用高度。" + note
    mesh = ObjectMesh(
        source="silhouette", vertices_mm=xyz.tolist(), triangles=faces.tolist(),
        sections=[MeshSection(material="body", faces=len(faces))], outline=outline,
        pitch_mm=max(dims_mm) / resolution,
        source_digest=sha256(outline.model_dump_json().encode()).hexdigest(),
        notes=[note, "尺寸取自人工输入，轮廓按外包络配准；小于网格间距的特征可能丢失。"],
    )
    dims = (dims_mm[2], dims_mm[0], dims_mm[1]) if outline.placement == "broad_face_down" else dims_mm
    return lightweight(mesh, dims, budget=224 if outline.method == "revolve" else 256)
