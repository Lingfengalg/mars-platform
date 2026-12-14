# -*- coding: utf-8 -*-
"""
极简 PLY 读写（只依赖 numpy）。
支持：ascii / binary_little_endian 两种格式，float32 / float64 坐标。
用途：读 VGGT、DA3、VGGT-1B 等模型导出的 .ply 点云，不装 open3d 也能用。
"""

import numpy as np

_TYPE_MAP = {
    "float": "f4", "float32": "f4", "double": "f8", "float64": "f8",
    "uchar": "u1", "uint8": "u1", "char": "i1", "int8": "i1",
    "ushort": "u2", "uint16": "u2", "short": "i2", "int16": "i2",
    "uint": "u4", "uint32": "u4", "int": "i4", "int32": "i4",
}


def read_ply(path):
    """返回 (N,3) float64 点坐标；附带的其他属性忽略。"""
    with open(path, "rb") as f:
        raw = f.read()

    if not raw.startswith(b"ply"):
        raise ValueError(f"{path} 不是 PLY 文件")

    # ---------- 解析头部 ----------
    end = raw.find(b"end_header")
    if end < 0:
        raise ValueError("找不到 end_header")
    header_end = raw.find(b"\n", end) + 1
    header = raw[:header_end].decode("ascii", errors="replace").splitlines()

    fmt = None
    n_vertex = 0
    props = []          # [(name, np_dtype)]
    in_vertex = False

    for line in header:
        t = line.strip()
        if t.startswith("format"):
            fmt = t.split()[1]
        elif t.startswith("element vertex"):
            n_vertex = int(t.split()[2])
            in_vertex = True
        elif t.startswith("element ") and not t.startswith("element vertex"):
            in_vertex = False
        elif t.startswith("property") and in_vertex:
            parts = t.split()
            if parts[1] == "list":
                raise ValueError("点属性里出现 list，暂不支持")
            props.append((parts[2], _TYPE_MAP.get(parts[1], "f4")))

    if fmt is None:
        raise ValueError("头部没有 format")
    if in_vertex and not props:
        raise ValueError("头部没有顶点属性")
    if not props:
        raise ValueError("这个 PLY 没有 vertex 元素")

    names = [p[0] for p in props]
    for need in ("x", "y", "z"):
        if need not in names:
            raise ValueError(f"缺少坐标属性 {need}")

    body = raw[header_end:]
    dtype = np.dtype([(n, d) for n, d in props])

    # ---------- 解析数据 ----------
    if fmt == "ascii":
        vals = np.array(body.decode("ascii", errors="replace").split(), dtype=np.float64)
        if vals.size % len(props) != 0:
            raise ValueError("ascii 数据个数与属性数对不上")
        arr = vals[: n_vertex * len(props)].reshape(-1, len(props))
        xyz = arr[:, [names.index("x"), names.index("y"), names.index("z")]]
    elif fmt in ("binary_little_endian", "binary_big_endian"):
        pick = "<" if fmt.endswith("little_endian") else ">"
        dt = np.dtype([(n, pick + d) for n, d in props])
        arr = np.frombuffer(body[: n_vertex * dt.itemsize], dtype=dt)[:n_vertex]
        xyz = np.stack([arr["x"], arr["y"], arr["z"]], axis=1).astype(np.float64)
    else:
        raise ValueError(f"不支持的 format: {fmt}")

    xyz = xyz[np.isfinite(xyz).all(axis=1)]
    return xyz


def write_ply(path, pts, binary=True):
    """把 (N,3) 点写成 PLY，方便在 CloudCompare / MeshLab 里目视检查。"""
    pts = np.asarray(pts, dtype=np.float32).reshape(-1, 3)
    n = len(pts)
    head = ["ply",
            "format binary_little_endian 1.0" if binary else "format ascii 1.0",
            f"element vertex {n}",
            "property float x", "property float y", "property float z",
            "end_header"]
    with open(path, "wb") as f:
        f.write(("\n".join(head) + "\n").encode("ascii"))
        if binary:
            rec = np.empty(n, dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4")])
            rec["x"], rec["y"], rec["z"] = pts[:, 0], pts[:, 1], pts[:, 2]
            f.write(rec.tobytes())
        else:
            np.savetxt(f, pts.astype(np.float32), fmt="%.6f")


def read_ply_mesh(path):
    """
    读带面的 PLY（BOP 的 models_eval 就是这种）。
    返回 (verts (N,3), faces (M,3))。支持 ascii / binary_little_endian。
    面属性只认 `property list <n> <t> vertex_indices` 这种标准写法。
    """
    with open(path, "rb") as f:
        raw = f.read()
    if not raw.startswith(b"ply"):
        raise ValueError("不是 PLY")

    end = raw.find(b"end_header")
    if end < 0:
        raise ValueError("找不到 end_header")
    header_end = raw.find(b"\n", end) + 1
    header = raw[:header_end].decode("ascii", errors="replace").splitlines()

    fmt = None
    n_vert = n_face = 0
    vprops, fcount_t, fidx_t = [], None, None
    cur = None
    for line in header:
        t = line.strip()
        if t.startswith("format"):
            fmt = t.split()[1]
        elif t.startswith("element vertex"):
            n_vert, cur = int(t.split()[2]), "v"
        elif t.startswith("element face"):
            n_face, cur = int(t.split()[2]), "f"
        elif t.startswith("element "):
            cur = None
        elif t.startswith("property list") and cur == "f":
            parts = t.split()
            fcount_t, fidx_t = _TYPE_MAP.get(parts[2], "u1"), _TYPE_MAP.get(parts[3], "i4")
        elif t.startswith("property") and cur == "v":
            parts = t.split()
            vprops.append((parts[2], _TYPE_MAP.get(parts[1], "f4")))

    if fmt is None or n_vert == 0:
        raise ValueError("头部不完整")
    names = [p[0] for p in vprops]
    body = raw[header_end:]

    if fmt == "ascii":
        vals = np.array(body.decode("ascii", errors="replace").split(), dtype=np.float64)
        k = len(vprops)
        vblock = vals[: n_vert * k].reshape(n_vert, k)
        verts = vblock[:, [names.index("x"), names.index("y"), names.index("z")]]
        faces = []
        if n_face:
            rest = vals[n_vert * k:].astype(int)
            pos = 0
            for _ in range(n_face):
                m = rest[pos]
                faces.append(rest[pos + 1: pos + 1 + m][:3])
                pos += 1 + m
        faces = np.array(faces, dtype=int) if faces else np.zeros((0, 3), int)
        return verts, faces

    pick = "<" if fmt.endswith("little_endian") else ">"
    dt = np.dtype([(n, pick + d) for n, d in vprops])
    verts = np.frombuffer(body[: n_vert * dt.itemsize], dtype=dt)[:n_vert]
    verts = np.stack([verts["x"], verts["y"], verts["z"]], axis=1).astype(np.float64)

    faces = np.zeros((0, 3), int)
    if n_face and fcount_t:
        cdt = np.dtype(pick + fcount_t)
        idt = np.dtype(pick + fidx_t)
        pos = n_vert * dt.itemsize
        out = []
        for _ in range(n_face):
            m = int(np.frombuffer(body, dtype=cdt, count=1, offset=pos)[0])
            pos += cdt.itemsize
            idx = np.frombuffer(body, dtype=idt, count=m, offset=pos)
            pos += idt.itemsize * m
            if m >= 3:
                out.append(idx[:3])
        if out:
            faces = np.array(out, dtype=int)
    return verts, faces
