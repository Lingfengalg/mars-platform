"""Rebuild the MARS marker from the week-2 figure, in millimetres. Python 3.10+."""
from collections import Counter
from hashlib import sha256
from math import prod
from pathlib import Path
from struct import iter_unpack, pack

OUT = Path(__file__).with_name("MARS_TriScale_X120_Y90_Z60_H70mm_Rebuilt.stl")
# Adjacent boxes share entire faces. Split at 110 to centre Z0 on x=60.
PARTS = (
    ((0, 0, 0), (10, 10, 10)),
    ((10, 0, 0), (110, 10, 10)),
    ((110, 0, 0), (120, 10, 10)),
    ((0, 10, 0), (10, 90, 10)),
    ((0, 0, 10), (10, 10, 70)),
)
# Z0 and Z1 are PLANE references. Do not measure between the two crosses.
MARKS = {(0, 5, 5), (120, 5, 5), (5, 0, 5), (5, 90, 5), (60, 5, 10), (5, 5, 70)}
SPAN, WIDTH, DEPTH = 6, 0.8, 0.6   # span and width inferred, not specified in the original figure


def sub(p, q):
    return tuple(a - b for a, b in zip(p, q))


def cross(p, q):
    return tuple(p[i-2] * q[i-1] - p[i-1] * q[i-2] for i in range(3))


def dot(p, q):
    return sum(a * b for a, b in zip(p, q))


def outer_faces():
    faces = {}
    for lo, hi in PARTS:
        for axis in range(3):
            i, j = (axis+1) % 3, (axis+2) % 3
            for sign, pos in [(-1, lo[axis]), (1, hi[axis])]:
                c = [(a+b)/2 for a, b in zip(lo, hi)]
                c[axis] = pos
                key = (axis, tuple(c), (hi[i]-lo[i])/2, (hi[j]-lo[j])/2)
                if key in faces:
                    assert faces.pop(key) == -sign   # remove shared faces, no internal walls
                else:
                    faces[key] = sign
    assert sum(k[1] in MARKS for k in faces) == len(MARKS)
    return faces


def facet_grid(axis, center, u, v, sign):
    # Local xy coordinates are right-handed when viewed from outside.
    def point(x, y, depth=0):
        p = list(center)
        p[(axis+1) % 3] += x
        p[(axis+2) % 3] += sign * y
        p[axis] -= sign * depth
        return tuple(p)

    def quad(a, b, c, d):
        yield a, b, c
        yield a, c, d

    outer = [point(-u, -v), point(u, -v), point(u, v), point(-u, v)]
    if center not in MARKS:
        yield from quad(*outer)
        return

    a, b = WIDTH / 2, SPAN / 2
    assert 0 < a < b < min(u, v)
    side = [(-a, -b), (a, -b), (a, -a)]
    ring = []
    for _ in range(4):
        ring.extend(side)
        side = [(-y, x) for x, y in side]
    rim = [point(*xy) for xy in ring]
    floor = [point(*xy, DEPTH) for xy in ring]
    for k in range(4):
        i = 3*k
        o, n = outer[k], outer[(k+1) % 4]
        yield from quad(o, n, rim[i+1], rim[i])
        yield n, rim[i+2], rim[i+1]
        yield n, rim[(i+3) % 12], rim[i+2]
        yield from quad(floor[i], floor[i+1], floor[i+2], floor[i-1])
    yield from quad(*floor[2::3])
    for i in range(12):
        yield from quad(rim[i-1], rim[i], floor[i], floor[i-1])


def build():
    faces = [t for key, sign in outer_faces().items() for t in facet_grid(*key, sign)]
    header = b"MARS tri-scale | REBUILT | mm | exterior 120x90x70 | datum 120/90/60"
    data = bytearray(pack("<80sI", header, len(faces)))
    for a, b, c in faces:
        n = cross(sub(b, a), sub(c, a))
        assert sum(e != 0 for e in n) == 1  # axis-aligned, nondegenerate
        normal = tuple((e > 0) - (e < 0) for e in n)
        data.extend(pack("<12fH", *normal, *a, *b, *c, 0))
    return data


def check(data):
    edges = Counter()
    adj = {}
    volume = 0
    surface = 0
    for r in iter_unpack("<12fH", data[84:]):
        a, b, c = r[3:6], r[6:9], r[9:12]
        n = cross(sub(b, a), sub(c, a))
        assert dot(n, r[:3]) > 0
        surface += dot(n, r[:3])/2
        volume += dot(a, n)/6
        for p, q in ((a, b), (b, c), (c, a)):
            edges[p, q] += 1
            adj.setdefault(p, set()).add(q)
    assert all(m == 1 and edges[q, p] == 1 for (p, q), m in edges.items())
    seen = set()
    todo = [next(iter(adj))]
    while todo:
        p = todo.pop()
        if p not in seen:
            seen.add(p)
            todo.extend(adj[p] - seen)
    count = int.from_bytes(data[80:84], 'little')
    assert len(data) == 84 + count * 50 and count == 332
    assert len(seen) == len(adj) and len(adj) - len(edges)//2 + count == 2
    assert tuple(map(min, zip(*adj))) == (0, 0, 0)
    assert tuple(map(max, zip(*adj))) == (120, 90, 70)
    nominal = sum(prod(sub(hi, lo)) for lo, hi in PARTS) - len(MARKS)*DEPTH*WIDTH*(2*SPAN-WIDTH)
    assert abs(volume-nominal) < 0.002
    assert abs(surface - (10600 + len(MARKS)*4*SPAN*DEPTH)) < 0.002
    print(f"{count} triangles, {len(adj)} vertices, {len(edges)//2} edges, one closed shell")
    print(f"120 x 90 x 70 mm; volume {volume:.3f} mm^3; surface {surface:.3f} mm^2")
    print("SHA256", sha256(data).hexdigest())


def section_check(data):
    """Check contour continuity and material area at each 0.2 mm layer centre."""
    rows = list(iter_unpack("<12fH", data[84:]))
    for layer in range(350):
        z = layer * 0.2 + 0.1
        contour = {}
        for row in rows:
            a, b, c = row[3:6], row[6:9], row[9:12]
            cuts = []
            for p, q in ((a, b), (b, c), (c, a)):
                if (p[2] < z) != (q[2] < z):
                    t = (z - p[2]) / (q[2] - p[2])
                    cuts.append(tuple(round(p[i] + t*(q[i] - p[i]), 7) for i in (0, 1)))
            if not cuts:
                continue
            p, q = cuts
            if dot(sub(q, p), (-row[1], row[0])) < 0:
                p, q = q, p
            assert p not in contour and p != q
            contour[p] = q
        assert set(contour) == set(contour.values())
        area = sum(p[0]*q[1] - p[1]*q[0] for p, q in contour.items()) / 2
        expected = 2000 if z < 10 else 100
        if abs(z - 5) < 3:
            expected -= 4 * 0.6 * (6 if abs(z - 5) < 0.4 else 0.8)
        if 9.4 < z < 10 or z > 69.4:
            expected -= 8.96
        assert abs(area - expected) < 0.001, (layer, area, expected)
    print("350/350 horizontal sections passed at 0.2 mm; not a physical print test.")


if __name__ == "__main__":
    mesh = build()
    check(mesh)
    section_check(mesh)
    OUT.write_bytes(mesh)
