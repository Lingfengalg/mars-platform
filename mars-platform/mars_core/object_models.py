"""物品局部三角网格。参数示意与观测面共用同一坐标、同一导出链路；规划仍看外包络。"""

from __future__ import annotations

from functools import lru_cache
from math import cos, pi, sin
import struct

import numpy as np

from .furnishings import BUILDERS, FURNITURE
from .resting import settle_side
from .schemas import MeshSection, ObjectMesh, Profile, SceneItem


class _Builder:
    """沿截面放样；每段有独立材质。最后一次性映射到明确指定的物品毫米外包络。"""

    def __init__(self):
        self.vertices = []
        self.faces = []
        self.sections = []
        self.component_ends = []

    def loft(self, rings, material, cap=True):
        start = len(self.faces)
        previous = None
        for ring in rings:
            ids = list(range(len(self.vertices), len(self.vertices) + len(ring)))
            self.vertices.extend(ring)
            if previous is None:
                first = ids
            else:
                for i in range(len(ids)):
                    j = (i + 1) % len(ids)
                    self.faces.extend([(previous[i], previous[j], ids[j]), (previous[i], ids[j], ids[i])])
            previous = ids
        if cap:
            for end, reverse in ((first, True), (ids, False)):
                center = np.mean([self.vertices[k] for k in end], axis=0)
                pole = len(self.vertices)
                self.vertices.append(center)
                for a, b in zip(end, end[1:] + end[:1]):
                    self.faces.append((pole, b, a) if reverse else (pole, a, b))
        self.component_ends.append(len(self.vertices))
        count = len(self.faces) - start
        if self.sections and self.sections[-1].material == material:
            self.sections[-1].faces += count
        else:
            self.sections.append(MeshSection(material=material, faces=count))

    def turn(self, profile, material="body", *, center=(0, 0, 0), axis="z", n=40):
        """(高度, 半径) 序列可沿内壁返回，如杯口、吹风口。"""
        x, y, z = center
        n = min(n, 12 if axis == "z" else 8)
        rings = []
        for h, r in profile:
            ring = []
            for i in range(n):
                a = i * 2 * pi / n
                u, v = r * cos(a), r * sin(a)
                delta = (u, v, h) if axis == "z" else (h, u, v)
                ring.append((x + delta[0], y + delta[1], z + delta[2]))
            rings.append(ring)
        self.loft(rings, material)

    def slab(self, center, size, radius, material="body", bevel=0.0):
        """圆角矩形放样，顶底可倒角。"""
        x, y, z = center
        w, d, h = size
        r = min(radius, w * 0.495, d * 0.495)
        b = min(bevel, r * 0.9, h * 0.45)
        levels = [(-h / 2, 0), (h / 2, 0)]
        if b > 0:
            levels = [(-h / 2, b), (-h / 2 + b, 0), (h / 2 - b, 0), (h / 2, b)]
        rings = []
        if min(w, d, h) < 5 or r <= 2 or (b == 0 and r <= 8 and min(w, d) >= r * 6):
            for dz in (-h / 2, h / 2):
                rings.append([(x + u*w/2, y + v*d/2, z + dz) for u, v in ((1, 1), (-1, 1), (-1, -1), (1, -1))])
            self.loft(rings, material)
            return
        for dz, inset in levels:
            ring = []
            for q, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
                for j in range(2):
                    a = (q + j) * pi / 2
                    ring.append((x + sx * (w / 2 - r) + (r - inset) * cos(a),
                                 y + sy * (d / 2 - r) + (r - inset) * sin(a), z + dz))
            rings.append(ring)
        self.loft(rings, material)

    def tube(self, path, radius, material, n=16):
        """平行移动截面，保留把手回环和线缆下方的空隙。"""
        n = min(n, 8)
        points = np.asarray(path, dtype=float)
        normal = np.array((0., 1., 0.))
        rings = []
        for i, p in enumerate(points):
            tangent = points[min(i + 1, len(points) - 1)] - points[max(0, i - 1)]
            tangent /= np.linalg.norm(tangent)
            normal = normal - tangent * np.dot(normal, tangent)
            normal /= np.linalg.norm(normal)
            binormal = np.cross(tangent, normal)
            r = radius[i] if isinstance(radius, list) else radius
            rings.append([p + r * (normal * cos(2 * pi * j / n) + binormal * sin(2 * pi * j / n))
                          for j in range(n)])
        self.loft(rings, material)

    def finish(self, dims):
        xyz = np.asarray(self.vertices)
        low = xyz.min(axis=0)
        xyz = (xyz - low) / np.ptp(xyz, axis=0) - 0.5
        return ObjectMesh(
            source="parametric", vertices_mm=(xyz * dims).round(6).tolist(),
            triangles=self.faces, sections=self.sections,
            notes=["参数示意，配件与开口不是扫描结果。"],
        )


def _mug(b):
    # 同一条截面曲线从外底、外壁、翻圆的口沿一路返回内底，杯口不封盖。
    b.turn([(0, 29), (5, 35), (12, 37), (96, 40),
            (97, 39), (97, 37), (96, 36), (12, 33), (7, 28)])
    # 与主体共用杯底，避免同面重叠。
    b.tube([(35 + 32 * sin(pi * i / 8), 0, 51 + 30 * cos(pi * i / 8)) for i in range(9)],
           5.4, "body", n=6)
    # 口沿与内壁连续，底部不再叠加封口圆片。


def _sprayer(b):
    b.turn([(0, 28), (5, 35), (18, 37), (116, 37), (139, 31), (157, 15), (165, 15)])
    b.turn([(32, 37.4), (94, 37.4)], "light")
    b.turn([(38, 37.7), (42, 37.7)], "body")
    b.turn([(159, 16), (161, 19), (177, 19)], "dark", n=8)
    b.turn([(177, 8), (193, 8)], "metal", n=8)
    b.slab((0, 0, 196), (33, 25, 11), 8, "dark")
    b.slab((-19, 0, 197), (53, 13, 8), 5, "dark")
    b.turn([(185, 4), (196, 4)], "dark", center=(-42, 0, 0), n=6)


def _dryer(b):
    b.turn([(-87, 13), (-75, 14), (-48, 25), (-44, 25)], "dark", axis="x")
    b.turn([(-87.5, 10), (-86.8, 11)], "rubber", axis="x")
    b.turn([(-46, 25), (-43, 28), (-20, 32), (9, 39), (42, 42), (55, 39), (62, 32)], axis="x")
    b.turn([(-45, 27), (-41, 28)], "metal", axis="x")
    b.turn([(56, 38), (62, 35), (65, 30), (66, 16)], "dark", axis="x")
    b.turn([(65, 25), (67, 25), (67, 23), (65.6, 23)], "metal", axis="x")
    b.tube([(22, 0, -24), (22, 0, -44), (27, 0, -74), (38, 0, -113)],
           [19, 18, 14, 14], "body", n=8)
    b.tube([(37, 0, -110), (39, 0, -119), (40, 0, -122)], [14.5, 14, 9], "dark")
    b.slab((24, -15, -59), (10, 5, 17), 2, "switch", 1)
    b.tube([(40, 0, -120), (42, 0, -132), (53, 0, -138), (68, 3, -137),
            (72, 4, -130), (71, 5, -125)], 3, "rubber", n=6)
    # 不能让线缆末端撑起整机；喷筒与握把一起落板，开关朝上。
    b.vertices = settle_side(b.vertices, b.faces).tolist()


def _strip(b):
    b.slab((0, 0, 12), (180, 58, 24), 9, "body", 3)
    b.slab((0, 0, 23), (178, 56, 5), 8, "light", 1)
    for x in (-63, -19, 25):
        b.slab((x, 0, 26), (37, 43, 2), 6, "rim", 0.6)
        for dx, dy in ((-8, 6), (8, 6), (0, -8)):
            b.slab((x + dx, dy, 27.3), (3.2, 8, 1), 1, "rubber")
    b.slab((65, 0, 26), (23, 30, 4), 4, "dark", 1)
    b.slab((65, 0, 29), (16, 21, 4), 2, "switch", 1)
    b.tube([(-85, 0, 12), (-102, 0, 12), (-110, 2, 9), (-118, 9, 6)], 4, "dark")


def _bin(b):
    b.slab((0, 0, 42), (96, 76, 84), 8, "body", 4)
    b.slab((0, 0, 80), (98, 78, 7), 6, "rim", 1)
    b.slab((0, 0, 88), (100, 80, 9), 7, "light", 2)
    b.slab((0, 0, 92), (85, 65, 2), 6, "rim", 0.8)
    for x in (-27, 27):
        b.slab((x, -40, 80), (15, 5, 18), 2, "dark", 1)
        b.slab((x, -43, 81), (11, 2, 8), 0.6, "metal")
        b.turn([(-10, 4), (10, 4)], "dark", center=(x, 38, 84), axis="x", n=16)


def _book(b):
    b.slab((1, 0, 14), (96, 69, 24), 2, "light")
    for z in (1, 27):
        b.slab((0, 0, z), (100, 72, 2), 2, "body", 0.5)
    b.slab((-48, 0, 14), (5, 72, 27), 2, "body")
    b.slab((27, 0, 27.5), (6, 72, 1), 0.5, "dark")
    for z in (7, 11, 16, 22):
        b.slab((0, -34.5, z), (92, 0.4, 0.3), 0.1, "rim")


def _pouch(b):
    rings = []
    for z, w, d in [(0, 35, 14), (5, 45, 18), (30, 48, 27), (70, 42, 20),
                    (92, 46, 12), (97, 45, 3), (100, 45, 3)]:
        rings.append([(w * cos(t), d * sin(t) + 2 * sin(5 * t + z / 15), z + sin(4 * t) * 1.4)
                      for t in np.arange(16) * (2 * pi / 16)])
    b.loft(rings, "body")
    b.slab((0, 0, 99), (92, 10, 5), 2, "dark", 1)


_BUILDERS = {"mug": _mug, "sprayer": _sprayer, "dryer": _dryer, "strip": _strip, "lidded_bin": _bin,
             "book": _book, "pouch": _pouch}


@lru_cache(maxsize=32)
def template(profile: Profile) -> ObjectMesh:
    """模板以 100 mm 参考包络传输；调用方只读，按本件的尺寸实例化。"""
    if profile == "spanner":
        from .spanner import spanner
        return spanner()
    b = _Builder()
    if profile in BUILDERS:
        BUILDERS[profile](b)
    elif profile in _BUILDERS:
        _BUILDERS[profile](b)
    elif profile == "sphere":
        b.turn([(sin(a), cos(a)) for a in np.linspace(-1.56, 1.56, 12)])
    elif profile == "bottle":
        b.turn([(0, 29), (4, 33), (17, 35), (112, 35), (128, 33),
                (145, 22), (153, 15), (162, 14), (173, 14)])
        b.turn([(166, 16), (183, 16), (185, 14)], "rim")
        b.turn([(32, 35.3), (94, 35.3)], "light")
    elif profile == "can":
        b.turn([(0, 27), (4, 31), (9, 33), (104, 33), (111, 30), (114, 29)])
        for z in (0, 114):
            b.turn([(z, 30), (z + 2, 30)], "metal")
        b.slab((0, 5, 117), (12, 18, 2), 5, "dark")
    elif profile == "cylinder":
        b.turn([(0, 49), (1, 50), (99, 50), (100, 49)])
    elif profile == "case":
        b.slab((0, 0, 0), (100, 100, 100), 3, "body", 1)
    else:
        raise ValueError("未知造型")
    mesh = b.finish((100, 100, 100))
    if profile in FURNITURE:
        mesh.component_ends = b.component_ends
        mesh.notes = ["家具各部件单独占位，腿间保留空隙。可用台面和承重另行核定。"]
    if profile == "sprayer":
        mesh.notes = ["按泵头完全弹起时的最高点量取。取出使用，不预留柜内按压行程。"]
    return mesh


def profile_of(item: SceneItem) -> Profile:
    if item.geometry.profile:
        return item.geometry.profile
    return {"圆柱": "cylinder", "球状": "sphere", "扁平": "book"}.get(item.attributes.shape.value, "case")


@lru_cache(maxsize=128)
def measured_rack_z(height, spec):
    """对齐三块板件上下缘；立柱及挡条也跟随同一分段映射，不拉伸已量好的板厚。"""
    spec.check(height)
    rack = template("rack")
    z = np.asarray(rack.vertices_mm)[:, 2]
    # _rack 前三件按从低到高顺序生成。由原网格提取边界，避免两套几何常数。
    knots, target, start = [-50.], [0.], 0
    for end, top in zip(rack.component_ends[:3], (spec.lower_mm, spec.middle_mm, height)):
        knots += [z[start:end].min(), z[start:end].max()]
        target += [top - spec.board_mm, top]
        start = end
    return tuple((np.interp(z, knots, target) - height / 2).round(7).tolist())


def profile_vertices(profile, dims, spec=None):
    xyz = np.asarray(template(profile).vertices_mm) * (np.asarray(dims) / 100)
    if spec:
        xyz[:, 2] = measured_rack_z(dims[2], spec)
    return xyz


def item_mesh(item: SceneItem) -> ObjectMesh:
    if item.geometry.surface:
        return item.geometry.surface
    model = template(profile_of(item))
    xyz = profile_vertices(profile_of(item), item.geometry.dims_mm, item.geometry.rack_mm)
    return model.model_copy(update={"vertices_mm": [tuple(row) for row in xyz.tolist()]})


def stl_bytes(mesh: ObjectMesh) -> bytes:
    """局部 XYZ 毫米，不应用工作台的米制显示、相机或轴置换。多部件不承诺可直接打印。"""
    vertices = np.asarray(mesh.vertices_mm, dtype=np.float64)
    triangles = vertices[np.asarray(mesh.triangles)]
    normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    lengths = np.linalg.norm(normal, axis=1)
    if np.any(lengths < 1e-10):
        raise ValueError("存在零面积三角面")
    normals = normal / lengths[:, None]
    record = np.zeros(len(triangles), dtype=[("normal", "<f4", (3,)), ("xyz", "<f4", (3, 3)), ("attr", "<u2")])
    record["normal"], record["xyz"] = normals, triangles
    header = f"MARS | {mesh.source} | local XYZ mm | review mesh".encode("ascii")
    return header.ljust(80, b" ") + struct.pack("<I", len(record)) + record.tobytes()
