"""Generate ready-to-slice 3D printable STL models (Option 3 TriScale & Option 4 SteppedBlock)
AND a clean engineering sketch/blueprint PNG for Role D Week 1 deliverable.

Zero external CAD dependency: pure NumPy + PIL!
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
CAD_DIR = ROOT / "cad"
DOCS_DIR = ROOT / "docs"


def box_triangles(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """Return 12 outward-facing triangles for an axis-aligned box [x0,x1] x [y0,y1] x [z0,z1]."""
    v = [
        np.array([x0, y0, z0], dtype=np.float32),  # 0
        np.array([x1, y0, z0], dtype=np.float32),  # 1
        np.array([x1, y1, z0], dtype=np.float32),  # 2
        np.array([x0, y1, z0], dtype=np.float32),  # 3
        np.array([x0, y0, z1], dtype=np.float32),  # 4
        np.array([x1, y0, z1], dtype=np.float32),  # 5
        np.array([x1, y1, z1], dtype=np.float32),  # 6
        np.array([x0, y1, z1], dtype=np.float32),  # 7
    ]
    faces = [
        (0, 3, 2, 1),  # bottom (-z)
        (4, 5, 6, 7),  # top (+z)
        (0, 1, 5, 4),  # front (-y)
        (2, 3, 7, 6),  # back (+y)
        (0, 4, 7, 3),  # left (-x)
        (1, 2, 6, 5),  # right (+x)
    ]
    tris = []
    for a, b, c, d in faces:
        tris.append((v[a], v[b], v[c]))
        tris.append((v[a], v[c], v[d]))
    return tris


def chamfered_box_triangles(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float, chamfer: float = 1.0):
    """Box with a bottom chamfer (z0 -> z0 + chamfer) to eliminate FDM first-layer elephant's foot."""
    c = min(chamfer, (x1 - x0) * 0.2, (y1 - y0) * 0.2, (z1 - z0) * 0.2)
    # Bottom ring inset by c at z0, full footprint at z0+c and z1
    b = [
        np.array([x0 + c, y0 + c, z0], dtype=np.float32),
        np.array([x1 - c, y0 + c, z0], dtype=np.float32),
        np.array([x1 - c, y1 - c, z0], dtype=np.float32),
        np.array([x0 + c, y1 - c, z0], dtype=np.float32),
    ]
    m = [
        np.array([x0, y0, z0 + c], dtype=np.float32),
        np.array([x1, y0, z0 + c], dtype=np.float32),
        np.array([x1, y1, z0 + c], dtype=np.float32),
        np.array([x0, y1, z0 + c], dtype=np.float32),
    ]
    t = [
        np.array([x0, y0, z1], dtype=np.float32),
        np.array([x1, y0, z1], dtype=np.float32),
        np.array([x1, y1, z1], dtype=np.float32),
        np.array([x0, y1, z1], dtype=np.float32),
    ]
    tris = []
    # Bottom face (-z)
    tris.extend([(b[0], b[3], b[2]), (b[0], b[2], b[1])])
    # Top face (+z)
    tris.extend([(t[0], t[1], t[2]), (t[0], t[2], t[3])])
    # 4 chamfered skirts + 4 vertical walls
    for i in range(4):
        j = (i + 1) % 4
        tris.extend([(b[i], b[j], m[j]), (b[i], m[j], m[i])])
        tris.extend([(m[i], m[j], t[j]), (m[i], t[j], t[i])])
    return tris


def write_binary_stl(path: Path, triangles: list[tuple[np.ndarray, np.ndarray, np.ndarray]], header_text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = header_text.encode("ascii", errors="ignore")[:80].ljust(80, b" ")
    with path.open("wb") as f:
        f.write(header)
        f.write(struct.pack("<I", len(triangles)))
        for v0, v1, v2 in triangles:
            n = np.cross(v1 - v0, v2 - v0)
            norm = float(np.linalg.norm(n))
            if norm > 1e-12:
                n = n / norm
            else:
                n = np.array([0.0, 0.0, 0.0], dtype=np.float32)
            f.write(struct.pack("<12fH", *n, *v0, *v1, *v2, 0))
    print(f"Wrote STL: {path} ({len(triangles)} tris, {path.stat().st_size} bytes)")


def build_triscale_stl() -> Path:
    """Option 3: Asymmetric Tri-Axis Coded Scale Rig (X=120mm, Y=95mm, Z=75mm), zero-support FDM."""
    tris = []
    # Origin block 30x30x24 with 1mm bottom chamfer
    tris.extend(chamfered_box_triangles(0.0, 0.0, 0.0, 30.0, 30.0, 24.0, chamfer=1.0))
    # X-arm extending to 120mm (width 24mm, height 20mm, bottom chamfer)
    tris.extend(chamfered_box_triangles(28.0, 0.0, 0.0, 94.0, 24.0, 20.0, chamfer=1.0))
    # X-arm tip marker pad (28x28x22mm, outer face strictly at X=120.0mm)
    tris.extend(chamfered_box_triangles(92.0, 0.0, 0.0, 120.0, 28.0, 22.0, chamfer=1.0))
    # Y-arm extending to 95mm (width 24mm, height 20mm)
    tris.extend(chamfered_box_triangles(0.0, 28.0, 0.0, 24.0, 69.0, 20.0, chamfer=1.0))
    # Y-arm tip marker pad (28x28x22mm, outer face strictly at Y=95.0mm)
    tris.extend(chamfered_box_triangles(0.0, 67.0, 0.0, 28.0, 95.0, 22.0, chamfer=1.0))
    # Z-tower strictly up to Z=75.0mm (24x24mm square column rising directly from origin block)
    tris.extend(box_triangles(0.0, 0.0, 22.0, 24.0, 24.0, 75.0))
    # Small corner gussets for rigidity (no overhang)
    tris.extend(box_triangles(24.0, 0.0, 20.0, 36.0, 12.0, 32.0))
    tris.extend(box_triangles(0.0, 24.0, 20.0, 12.0, 36.0, 32.0))

    out = CAD_DIR / "MARS_TriScale_120x95x75.stl"
    write_binary_stl(out, tris, "MARS Role D Option3 Asymmetric TriScale X120 Y95 Z75 mm")
    return out


def build_stepped_block_stl() -> Path:
    """Option 4: Asymmetric 3-Step Coded Gauge Block (120x80mm base, Z steps 25/50/75mm), zero-support FDM."""
    tris = []
    # Full base step (120x80x25mm with bottom chamfer)
    tris.extend(chamfered_box_triangles(0.0, 0.0, 0.0, 120.0, 80.0, 25.0, chamfer=1.0))
    # Mid step (80x55mm up to Z=50mm)
    tris.extend(box_triangles(0.0, 0.0, 24.0, 80.0, 55.0, 50.0))
    # Top step (40x35mm up to Z=75mm)
    tris.extend(box_triangles(0.0, 0.0, 49.0, 40.0, 35.0, 75.0))

    out = CAD_DIR / "MARS_SteppedBlock_120x80x75.stl"
    write_binary_stl(out, tris, "MARS Role D Option4 Stepped Block 120x80 Z25-50-75 mm")
    return out


def draw_blueprint():
    """Draw a clean 2-panel engineering sketch comparing Option 3 (Recommended) and Option 4."""
    w, h = 1360, 700
    img = Image.new("RGB", (w, h), (248, 250, 252))
    d = ImageDraw.Draw(img)

    navy = (27, 54, 93)
    slate = (51, 85, 125)
    dark = (30, 41, 59)
    fill_a = (203, 213, 225)
    fill_b = (148, 163, 184)
    tag_bg = (15, 23, 42)
    accent = (217, 119, 6)
    green = (22, 163, 74)

    # Header bar
    d.rectangle((0, 0, w, 68), fill=navy)
    d.text((28, 18), "MARS Role D — 3D Printed Scale Calibration Artifact Engineering Sketch (Units: mm)", fill=(255, 255, 255))
    d.text((28, 42), "Matte PLA | Zero-Support FDM | 1.0mm Bottom Chamfer (Anti-Elephant-Foot) | 24x24mm Laser-Printed AprilTag / ArUco 4x4 Pads", fill=(203, 213, 225))

    # Left panel: Option 3 TriScale (Top view + Front view)
    d.rectangle((24, 90, 668, 676), fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    d.rectangle((24, 90, 668, 130), fill=(238, 244, 251), outline=(203, 213, 225), width=1)
    d.text((40, 102), "Option 3 (RECOMMENDED): Asymmetric Tri-Axis Rig  X=120 / Y=95 / Z=75 mm", fill=navy)

    # Top view (scale 3.0 px/mm), origin at (100, 440) -> X right, Y up
    ox, oy, s = 110, 450, 3.0
    # X arm & pad
    d.rectangle((ox, oy - 24 * s, ox + 120 * s, oy), fill=fill_a, outline=dark, width=2)
    d.rectangle((ox + 92 * s, oy - 28 * s, ox + 120 * s, oy), fill=fill_b, outline=dark, width=2)
    # Y arm & pad
    d.rectangle((ox, oy - 95 * s, ox + 24 * s, oy), fill=fill_a, outline=dark, width=2)
    d.rectangle((ox, oy - 95 * s, ox + 28 * s, oy - 67 * s), fill=fill_b, outline=dark, width=2)
    # Origin / Z tower footprint
    d.rectangle((ox, oy - 30 * s, ox + 30 * s, oy), fill=(186, 200, 218), outline=dark, width=2)
    d.rectangle((ox, oy - 24 * s, ox + 24 * s, oy), fill=(120, 140, 165), outline=navy, width=2)

    # Mini tag indicators (black square with white inner border)
    for (tx, ty, tid) in [
        (ox + 4 * s, oy - 20 * s, "ID 3 (Z-top)"),
        (ox + 96 * s, oy - 24 * s, "ID 1 (X-tip)"),
        (ox + 4 * s, oy - 91 * s, "ID 2 (Y-tip)"),
    ]:
        d.rectangle((tx, ty, tx + 16 * s, ty + 16 * s), fill=(255, 255, 255), outline=dark, width=1)
        d.rectangle((tx + 6, ty + 6, tx + 16 * s - 6, ty + 16 * s - 6), fill=tag_bg)
        d.text((tx + 2, ty + 16 * s + 4), tid, fill=accent)

    # Dimension arrows (X=120mm, Y=95mm)
    d.line((ox, oy + 26, ox + 120 * s, oy + 26), fill=navy, width=2)
    d.text((ox + 130, oy + 32), "L_x = 120.0 mm (Caliper GT)", fill=navy)
    d.line((ox - 28, oy - 95 * s, ox - 28, oy), fill=navy, width=2)
    d.text((34, oy - 165), "L_y =\n95.0 mm", fill=navy)
    d.text((ox + 160, oy - 255), "TOP VIEW (X-Y Plane)", fill=slate)

    # Side Z-profile inset inside left panel
    zx, zy = 490, 625
    zs = 1.9
    d.rectangle((zx, zy - 75 * zs, zx + 24 * zs, zy), fill=(120, 140, 165), outline=navy, width=2)
    d.rectangle((zx, zy - 22 * zs, zx + 70 * zs, zy), fill=fill_a, outline=dark, width=2)
    d.rectangle((zx + 6, zy - 68 * zs, zx + 24 * zs - 6, zy - 48 * zs), fill=tag_bg, outline=(255, 255, 255), width=2)
    d.line((zx - 16, zy - 75 * zs, zx - 16, zy), fill=green, width=2)
    d.text((zx - 82, zy - 95), "L_z =\n75.0 mm", fill=green)
    d.text((zx - 10, zy + 8), "FRONT ELEVATION (Z-Arm + ID 4)", fill=slate)

    # Notes in left panel
    d.text((40, 520), "Why Best for VGGT / DA3 / MapAnything (518px pointmap):", fill=navy)
    d.text((40, 544), "1. Asymmetric (120 != 95 != 75 mm): zero axis ambiguity", fill=dark)
    d.text((40, 566), "2. Solves s_x, s_y, s_z separately -> detects Z/depth squash", fill=dark)
    d.text((40, 588), "3. Spans 35-65 model px -> keeps discretization error < 2%", fill=dark)
    d.text((40, 610), "4. Print 2 units (front ID 0-5, back ID 10-15) for check split", fill=dark)

    # Right panel: Option 4 Stepped Block
    d.rectangle((692, 90, 1336, 676), fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    d.rectangle((692, 90, 1336, 130), fill=(241, 245, 249), outline=(203, 213, 225), width=1)
    d.text((708, 102), "Option 4 (Backup): Asymmetric 3-Step Gauge Block  120 x 80 x 75 mm", fill=slate)

    # Top view of stepped block
    bx, by, bs = 780, 420, 3.0
    d.rectangle((bx, by - 80 * bs, bx + 120 * bs, by), fill=(226, 232, 240), outline=dark, width=2)
    d.rectangle((bx, by - 55 * bs, bx + 80 * bs, by), fill=(186, 200, 218), outline=dark, width=2)
    d.rectangle((bx, by - 35 * bs, bx + 40 * bs, by), fill=(120, 140, 165), outline=navy, width=2)
    d.text((bx + 8, by - 28 * bs), "Z=75\nID 0", fill=(255, 255, 255))
    d.text((bx + 46 * bs, by - 45 * bs), "Z=50\nID 1", fill=dark)
    d.text((bx + 88 * bs, by - 68 * bs), "Z=25\nID 2", fill=dark)
    d.line((bx, by + 22, bx + 120 * bs, by + 22), fill=slate, width=2)
    d.text((bx + 120, by + 28), "120.0 mm", fill=slate)
    d.line((bx - 24, by - 80 * bs, bx - 24, by), fill=slate, width=2)
    d.text((712, by - 130), "80.0 mm", fill=slate)
    d.text((bx + 130, by - 255), "TOP VIEW (3 Height Steps)", fill=slate)

    # Side step profile
    sx, sy, ss = 780, 625, 2.2
    d.rectangle((sx, sy - 25 * ss, sx + 120 * ss, sy), fill=(226, 232, 240), outline=dark, width=2)
    d.rectangle((sx, sy - 50 * ss, sx + 80 * ss, sy - 25 * ss), fill=(186, 200, 218), outline=dark, width=2)
    d.rectangle((sx, sy - 75 * ss, sx + 40 * ss, sy - 50 * ss), fill=(120, 140, 165), outline=navy, width=2)
    d.text((sx + 275, sy - 140), "Pros: Very stable low CG,\nzero supports, easy caliper.\n\nCons: 2x filament vs Opt 3,\nlow steps can be occluded\nfrom side views.", fill=dark)
    d.text((sx, sy + 8), "SIDE PROFILE (Z = 25 / 50 / 75 mm)", fill=slate)

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    out_png = DOCS_DIR / "D_标定物方案草图与尺寸图.png"
    img.save(out_png)
    print(f"Wrote blueprint PNG: {out_png}")


if __name__ == "__main__":
    build_triscale_stl()
    build_stepped_block_stl()
    draw_blueprint()
