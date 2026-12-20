"""导出单件 GLB 2.0：工作台同源网格，右手 Y 向上、米；不携带台账、照片或用户命名。"""

from __future__ import annotations

import json
import struct

import numpy as np

from .schemas import ObjectMesh


def _linear(rgb: str) -> np.ndarray:
    channels = np.array(list(bytes.fromhex(rgb.lstrip("#")))) / 255.0
    return np.where(channels <= 0.04045, channels / 12.92, ((channels + 0.055) / 1.055) ** 2.4)


def glb_bytes(mesh: ObjectMesh, color: str) -> bytes:
    positions = np.asarray(mesh.vertices_mm, dtype=np.float64)[:, [0, 2, 1]] * [0.001, 0.001, -0.001]
    faces = np.asarray(mesh.triangles, dtype="<u4")
    tri = positions[faces]
    area_vectors = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals = np.zeros_like(positions)
    for col in faces.T:
        np.add.at(normals, col, area_vectors)
    normals[np.linalg.norm(normals, axis=1) < 1e-18] = (0, 1, 0)
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    base = _linear(color)
    colors = {
        "body": base, "rim": base * 0.65 + 0.35, "light": _linear("f8f3e6"),
        "dark": _linear("2c3a46"), "metal": _linear("b8c5ca"),
        "switch": _linear("ff774c"), "rubber": _linear("16202b"),
        "wood": _linear("d6aa77"), "fabric": base, "screen": _linear("233745"),
    }
    blob = bytearray()
    views, accessors, materials, primitives = [], [], [], []

    def add(data, indices=False, bounds=False):
        array = data.astype("<u4" if indices else "<f4")
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": array.nbytes,
                      "target": 34963 if indices else 34962})
        blob.extend(array.tobytes())
        accessor = {"bufferView": len(views) - 1, "count": len(array),
                    "type": "SCALAR" if indices else "VEC3", "componentType": 5125 if indices else 5126}
        if bounds:
            accessor.update(min=array.min(0).tolist(), max=array.max(0).tolist())
        accessors.append(accessor)
        return len(accessors) - 1

    attributes = {"POSITION": add(positions, bounds=True), "NORMAL": add(normals)}
    material_ids = {}
    offset = 0
    for section in mesh.sections:
        kind = section.material
        if kind not in material_ids:
            material_ids[kind] = len(materials)
            materials.append({
                "name": kind, "doubleSided": True,
                "pbrMetallicRoughness": {"baseColorFactor": colors[kind].tolist() + [1.0],
                    "metallicFactor": 0.36 if kind == "metal" else 0.035,
                    "roughnessFactor": 0.28 if kind == "metal" else 0.54},
            })
        ix = add(faces[offset:offset + section.faces].ravel(), indices=True)
        primitives.append({"attributes": attributes, "indices": ix, "material": material_ids[kind]})
        offset += section.faces
    root = {
        "asset": {"version": "2.0", "generator": "MARS"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"name": mesh.source, "primitives": primitives}],
        "materials": materials, "accessors": accessors, "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    meta = json.dumps(root, separators=(",", ":"), allow_nan=False).encode()
    meta += b" " * (-len(meta) % 4)
    # float32 / uint32 分块天然四字节对齐。
    length = 12 + 8 + len(meta) + 8 + len(blob)
    return (struct.pack("<4sIII4s", b"glTF", 2, length, len(meta), b"JSON") + meta
            + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob))
