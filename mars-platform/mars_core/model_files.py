"""本地几何接入。只解析三角面，不读取材质路径、贴图、注释、对象名或其他外部资源。"""

from __future__ import annotations

from base64 import b64decode
from hashlib import sha256
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .resting import settle_side
from .schemas import MeshSection, ObjectMesh

MAX_FACES = 48_000
MAX_VERTICES = 24_000
MAX_BYTES = 8 * 1024 * 1024


class MeshFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["stl", "obj"]
    units: Literal["mm", "cm", "m"]
    up_axis: Literal["Z", "Y"]
    placement: Literal["as_drawn", "broad_face_down"] = "as_drawn"
    data_base64: str = Field(min_length=1, max_length=4 * ((MAX_BYTES + 2) // 3))


def _obj(raw: bytes):
    """仅接收几何三角面；非凸多边形扇形三角化会改变实际边界，要求在源工具三角化。"""
    vertices, faces = [], []
    for line in raw.decode("utf-8-sig").splitlines():
        tokens = line.partition("#")[0].split()
        if not tokens:
            continue
        if tokens[0] == "v":
            if len(tokens) != 4 or len(vertices) >= MAX_VERTICES:
                raise ValueError("OBJ 只支持 XYZ 顶点且最多 24000 个")
            vertices.append(tuple(float(x) for x in tokens[1:]))
        if tokens[0] == "f":
            if len(tokens) != 4 or len(faces) >= MAX_FACES:
                raise ValueError("OBJ 需先三角化并控制在 48000 面以内")
            indices = [int(t.split("/", 1)[0]) for t in tokens[1:]]
            if any(i == 0 or abs(i) > len(vertices) for i in indices):
                raise ValueError("OBJ 面引用了不存在的顶点")
            faces.append(tuple(i - 1 if i > 0 else len(vertices) + i for i in indices))
    if not vertices or not faces:
        raise ValueError("OBJ 未包含三角几何")
    return np.asarray(vertices, dtype=np.float64)[np.asarray(faces)]


def _stl(raw: bytes):
    if len(raw) >= 84:
        count = int.from_bytes(raw[80:84], "little")
        if len(raw) == 84 + count * 50 and 1 <= count <= MAX_FACES:
            dtype = np.dtype([("normal", "<f4", 3), ("xyz", "<f4", (3, 3)), ("attr", "<u2")])
            return np.frombuffer(raw, dtype=dtype, offset=84)["xyz"].astype(np.float64)
    # 不按开头 solid 猜二进制；带 solid 头的标准二进制 STL 也已在上面按长度验证。
    text = raw.decode("ascii").strip()
    if not text.lower().startswith("solid") or "endsolid" not in text.lower():
        raise ValueError("STL 头或长度错误，最多支持 48000 个三角面")
    faces = []
    current = None
    for line in text.splitlines():
        tokens = line.split()
        if not tokens:
            continue
        key = tokens[0].lower()
        if key == "facet":
            if current is not None or len(faces) >= MAX_FACES:
                raise ValueError("STL 面数量或结构错误")
            current = []
        elif key == "vertex":
            if current is None or len(tokens) != 4 or len(current) >= 3:
                raise ValueError("STL 顶点无效")
            current.append(tuple(float(x) for x in tokens[1:]))
        elif key == "endfacet":
            if current is None or len(current) != 3:
                raise ValueError("STL 三角面不完整")
            faces.append(current)
            current = None
    if not faces or current is not None:
        raise ValueError("STL 不含完整三角面")
    return np.asarray(faces, dtype=np.float64)


def from_file(asset: MeshFile) -> tuple[ObjectMesh, tuple[float, float, float]]:
    """单位和向上轴必须由用户声明，不依据包围盒大小猜测。保留三角面、孔洞和非凸结构。"""
    try:
        raw = b64decode(asset.data_base64, validate=True)
        if len(raw) > MAX_BYTES:
            raise ValueError("文件上限为 8 MiB")
        triangles = (_obj if asset.format == "obj" else _stl)(raw)
    except (UnicodeDecodeError, OverflowError) as exc:
        raise ValueError("请核对三维模型格式和大小") from exc
    except ValueError as exc:
        if str(exc).startswith(("OBJ ", "STL ")):
            raise
        raise ValueError("请核对三维模型编码与坐标") from exc
    if not np.isfinite(triangles).all() or np.max(np.abs(triangles)) > 1e8:
        raise ValueError("模型坐标越界或包含非有限数")
    if asset.up_axis == "Y":
        triangles = triangles[..., [0, 2, 1]] * (1, -1, 1)
    triangles *= {"mm": 1, "cm": 10, "m": 1000}[asset.units]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    if np.min(np.linalg.norm(normals, axis=1)) < 1e-9:
        raise ValueError("存在零面积三角面，请先清理模型")
    vertices, remap = np.unique(triangles.reshape(-1, 3), axis=0, return_inverse=True)
    if len(vertices) > MAX_VERTICES:
        raise ValueError("焊接后顶点仍超过 24000 个，请先减面")
    dims = np.ptp(vertices, axis=0)
    if min(dims) < 1 or max(dims) > 10000 or np.linalg.matrix_rank(vertices - vertices[0]) < 3:
        raise ValueError("请检查物体厚度与单位，各轴应在 1–10000 mm 内且不能是单平面")
    faces = remap.reshape(-1, 3)
    note = "按原文件方向。"
    if asset.placement == "broad_face_down":
        # 保持右手性，不镜像有方向性的零件。最短轴优先朝上，再找附近的支撑姿态。
        order = np.argsort(-dims, kind="stable")
        rotation = np.eye(3)[order]
        if np.linalg.det(rotation) < 0:
            rotation[1] *= -1
        vertices = settle_side(vertices @ rotation.T, faces, up=(0., 0., 1.))
        dims = np.ptp(vertices, axis=0)
        note = "已按宽面寻找低位支撑，仅为均质几何近似。"
    xyz = vertices - (vertices.min(axis=0) + dims / 2)
    mesh = ObjectMesh(
        source="asset", vertices_mm=xyz.tolist(), triangles=faces.tolist(),
        sections=[MeshSection(material="body", faces=len(faces))],
        source_digest=sha256(raw).hexdigest(),
        notes=[f"{asset.format.upper()} 原始三角面 · {asset.units} / {asset.up_axis} 向上。{note}请核对实物。",
               "仅保留几何，未读取外部纹理、原点或材质引用。"],
    )
    return mesh, tuple(float(v) for v in np.ceil(np.round(dims, 7) * 1000) / 1000)
