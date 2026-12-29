"""小物体点集 → 局部观测表面。只接受已分件、已做 L2.5 纠偏的柜体系毫米点。

对采样点附近的窄带距离场用 Surface Nets 提面；不做凸包、不跨大洞补背板。
窄带有约一格的厚度，不能当作真实壁厚或实心体积。包络独立保存。
"""

from __future__ import annotations

from hashlib import sha256
from itertools import product
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .low_poly import lightweight
from .meshing import surface_net
from .schemas import ItemL2Geometry, Length, MeshSection, ObjectMesh, Point


class RegisteredScan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capture_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    units: Literal["mm"]
    coordinate_frame: Literal["cabinet_l25", "floor_xyz"]
    scale_mm_per_unit: Length  # D 的原始比例仅留痕，不对已换算的点二次缩放。
    resolution: int = Field(default=52, ge=24, le=72, strict=True)
    points: list[Point] = Field(min_length=120, max_length=150000)


def _narrow_band(points: np.ndarray, pitch: float):
    """在有限格点上计算到邻近样本的截断距离，网格边长仅由目标分辨率决定。"""
    origin = points.min(axis=0) - 3 * pitch
    grid = (points - origin) / pitch
    nearest = np.rint(grid).astype(np.int32)
    shape = nearest.max(axis=0) + 4
    field = np.full(shape, 2.25, dtype=np.float32)
    residual = grid - nearest
    for offset in product((-1, 0, 1), repeat=3):
        d = residual - offset
        squared = np.einsum("ij,ij->i", d, d)
        np.minimum.at(field, tuple((nearest + offset).T), squared)
    return np.sqrt(field) - 1.12, origin


def reconstruct(points_mm: np.ndarray, item_id: str, comp_id: str, *,
                synthetic: bool = False, resolution: int = 46) -> ItemL2Geometry:
    """观测坐标和尖端均参与包络；不按预设品类替换网格。输入须已在约定柜体系。"""
    pts = np.asarray(points_mm, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] != 3 or not 120 <= len(pts) <= 150000 or not np.isfinite(pts).all():
        raise ValueError("需提供 120–150000 个有限 XYZ 毫米点")
    if not isinstance(resolution, int) or not 24 <= resolution <= 72 or np.max(np.abs(pts)) > 100000:
        raise ValueError("分辨率或柜体坐标超出支持范围")
    count = len(pts)
    digest = sha256(pts.astype("<f8", copy=False).tobytes()).hexdigest()
    pts = np.unique(pts, axis=0)
    if len(pts) < 120:
        raise ValueError("去重后不足 120 个采样点")
    span = np.ptp(pts, axis=0)
    pitch = float(span.max()) / resolution
    # 防止把一个倾斜的单面、少量飞点或重复像素捏成有厚度的物品。
    variances, axes = np.linalg.eigh(np.cov(pts.T))
    if pitch < 0.1 or variances[0] <= 0:
        raise ValueError("数据退化，需补拍不同侧面")
    if np.ptp(np.percentile(pts @ axes[:, 0], (1, 99))) < 2 * pitch:
        raise ValueError("仅见单面或厚度不足两格，需补拍侧面或补测")
    while True:
        if pitch * 2 > min(span):
            raise ValueError("网格分辨率不足以保留厚度，请检查分件及离群点")
        occupied = np.unique(np.rint((pts - pts.min(axis=0)) / pitch).astype(np.int32), axis=0)
        if len(occupied) < 64:
            raise ValueError("采样集中于过少的离散位置")
        field, origin = _narrow_band(pts, pitch)
        vertices, faces = surface_net(field)
        if len(vertices) < 120 or len(faces) < 120:
            raise ValueError("有效点支撑不足")
        if len(vertices) <= 20000 and len(faces) <= 40000:
            break
        pitch *= 1.25
    xyz = vertices * pitch + origin
    lo, hi = np.minimum(xyz.min(axis=0), pts.min(axis=0)), np.maximum(xyz.max(axis=0), pts.max(axis=0))
    center = (lo + hi) * 0.5
    dims = np.ceil((hi - lo) * 10) / 10
    local = (xyz - center).round(5)
    tris = local[faces]
    area = np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)
    faces = faces[area > 1e-9]
    # 使用确定性子集而非全帧点图，保留少量真实采样以便逐件对照。
    subset = pts[np.linspace(0, len(pts) - 1, min(1536, len(pts)), dtype=int)]
    mesh = ObjectMesh(
        source="synthetic_point_surface" if synthetic else "point_surface",
        vertices_mm=local.tolist(), triangles=faces.tolist(),
        sections=[MeshSection(material="body", faces=len(faces))],
        sample_count=count, pitch_mm=pitch, source_digest=digest, observed_span_mm=tuple(span),
        preview_mm=(subset - center).round(5).tolist(),
        notes=["窄带提面，边缘约有一格厚度；未观测的背面没有补齐。", "先核对包络、背面及突出部件再考虑摆放。"],
    )
    mesh = lightweight(mesh, dims, samples=pts - center)
    return ItemL2Geometry(
        item_id=item_id, comp_id_before=comp_id, center_before_mm=tuple(center.tolist()), dims_mm=tuple(dims.tolist()),
        surface=mesh, unreliable_axes=["X", "Y", "Z"], point_count=count,
    )
