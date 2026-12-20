"""两用扳手的参数低模：开口、贯通六角环、减薄的握柄。宽面平放，Z 是厚度。"""

from math import cos, pi, sin

import numpy as np

from .schemas import MeshSection, ObjectMesh


def spanner():
    # 先剖分一张带孔板；上下两面共用同一个剖分，只封单边界。环孔不是黑色贴片。
    points, triangles = [], []

    def point(x, y, half=4.5):
        points.append((x, y, half))
        return len(points) - 1

    def face(a, b, c):
        x, y, _ = points[a]
        u, v, _ = points[b]
        r, t, _ = points[c]
        triangles.append((a, b, c) if (u-x)*(t-y) > (v-y)*(r-x) else (a, c, b))

    def between(first, second):
        a, b = first
        c, d = second
        face(a, b, c)
        face(c, b, d)

    ring = []
    for i in range(12):
        t = (i + .5) * pi / 6
        r = 10 if i % 2 == 0 else 10 * cos(pi / 6)
        outside = point(65, 7 if i == 5 else -7) if i in (5, 6) else point(82+17*cos(t), 17*sin(t))
        ring.append((outside, point(82+r*cos(t), r*sin(t))))
    for i, section in enumerate(ring):
        between(ring[i - 1], section)
    collar = (ring[5][0], ring[6][0])
    for x, radius, half in ((54, 5.8, 3.4), (-46, 5.8, 3.4), (-57, 7.5, 4), (-66, 15, 4.5)):
        next_section = point(x, radius, half), point(x, -radius, half)
        between(collar, next_section)
        collar = next_section
    throat = point(-73, 5), point(-73, -5)
    between(collar, throat)
    for sign, high, low in ((1, collar[0], throat[0]), (-1, collar[1], throat[1])):
        for (x, y), (u, v) in (((-76, 20), (-77, 9)), ((-85, 20), (-85, 9)),
                               ((-94, 16), (-93, 9)), ((-98, 11), (-98, 9))):
            high2, low2 = point(x, y*sign), point(u, v*sign)
            between((high, low), (high2, low2))
            high, low = high2, low2

    n = len(points)
    boundary = set()
    top = list(triangles)
    for a, b, c in top:
        triangles.append((a+n, c+n, b+n))
        for i, j in ((a, b), (b, c), (c, a)):
            if (j, i) in boundary:
                boundary.remove((j, i))
            else:
                boundary.add((i, j))
    for i, j in sorted(boundary):
        triangles.extend([(i, i+n, j+n), (i, j+n, j)])

    xyz = np.asarray(points + [(x, y, -h) for x, y, h in points], dtype=float)
    xyz = ((xyz - xyz.min(axis=0)) / np.ptp(xyz, axis=0) - .5) * 100
    # 握柄两面与两头分色，不添加浮在表面的贴片。
    sections = []
    for face_ids in triangles:
        material = "body" if all(-47 < points[i % n][0] < 55 for i in face_ids) else "metal"
        if sections and sections[-1].material == material:
            sections[-1].faces += 1
        else:
            sections.append(MeshSection(material=material, faces=1))
    return ObjectMesh(
        source="parametric", vertices_mm=xyz.round(6).tolist(), triangles=triangles, sections=sections,
        notes=["两用扳手示意。按平放姿势量总长、最大头宽、厚度；两端触底，柄部减薄，六角孔贯通。"],
    )
