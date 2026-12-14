#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""00_fetch_public_benchmarks.py — MARS Colab Benchmark Fetcher & Procedural Stress-Test Generator.

Prepares a unified, standardized multi-view benchmark directory for unattended Colab GPU testing:
1. Built-in procedural multi-spec cabinet + clutter + 120x90x60 mm tri-arm calibration rig generator
   (widths 35 / 50 / 85 cm; pure-white weak texture; dark-corner cast shadows; partial occlusion;
    4 / 6 / 8 views; analytical box + cylinder raycasting with exact GT pointmaps, instance masks,
    per-view bboxes, landmarks, and individual item crops).
2. Lightweight ETH3D indoor multi-view scenes (e.g., office, delivery_area) with optional laser-scan GT.
3. Lightweight BOP-Benchmark subsets from HuggingFace (bop-benchmark/hope, bop-benchmark/ycbv),
   selectively extracting only a few scenes & views + CAD models without unpacking multi-GB archives.

Every failure on an external source is caught and logged cleanly so the pipeline never aborts.

Example:
    python 00_fetch_public_benchmarks.py --out-dir ./benchmarks --sources synthetic,eth3d,bop_hope
    python 00_fetch_public_benchmarks.py --out-dir ./benchmarks_smoke --sources synthetic --smoke-test
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

# ---------------------------------------------------------------------------
# Constants & Shared IO
# ---------------------------------------------------------------------------
FOV_DEG = 52.0
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

# 120 x 90 x 60 mm asymmetric tri-arm calibration rig lengths (world X, Y, Z)
TRI_CALIB_MM = {"X": 120.0, "Y": 90.0, "Z": 60.0}

# Distinct visualization palette for instance masks
PALETTE = [
    (28, 32, 42),     # 0: floor/bg
    (166, 128, 92),   # 1: cabinet
    (235, 52, 52),    # 2: tri-arm rig
    (46, 134, 222),   # 10+ items
    (243, 156, 18),
    (39, 174, 96),
    (142, 68, 173),
    (22, 160, 133),
    (231, 76, 60),
    (52, 73, 94),
    (211, 84, 0),
    (41, 128, 185),
]


def write_ply_ascii(path: Path, xyz: np.ndarray, rgb: np.ndarray | None = None) -> None:
    """Write XYZ or XYZRGB ASCII PLY (no open3d required)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    xyz = np.asarray(xyz, dtype=np.float32).reshape(-1, 3)
    finite = np.isfinite(xyz).all(axis=1)
    xyz = xyz[finite]
    if rgb is not None:
        rgb = np.clip(np.asarray(rgb, dtype=np.int32).reshape(-1, 3)[finite], 0, 255)
    n = len(xyz)
    lines = [
        "ply\n",
        "format ascii 1.0\n",
        f"element vertex {n}\n",
        "property float x\n",
        "property float y\n",
        "property float z\n",
    ]
    if rgb is not None:
        lines.extend([
            "property uchar red\n",
            "property uchar green\n",
            "property uchar blue\n",
        ])
    lines.append("end_header\n")
    with path.open("w", encoding="utf-8") as f:
        f.writelines(lines)
        if rgb is not None:
            for (x, y, z), (r, g, b) in zip(xyz, rgb):
                f.write(f"{x:.4f} {y:.4f} {z:.4f} {r} {g} {b}\n")
        else:
            for x, y, z in xyz:
                f.write(f"{x:.4f} {y:.4f} {z:.4f}\n")


def read_ply_vertices(path: Path, max_points: int = 120000) -> np.ndarray:
    """Minimal ASCII/binary little-endian PLY vertex reader (numpy only)."""
    with path.open("rb") as f:
        fmt = "ascii"
        n_verts = 0
        props: list[tuple[str, str]] = []
        in_vertex = False
        while True:
            raw_line = f.readline()
            if not raw_line:
                break
            line = raw_line.decode("ascii", errors="ignore").strip()
            if line.startswith("format "):
                fmt = line.split()[1]
            elif line.startswith("element "):
                parts = line.split()
                in_vertex = parts[1] == "vertex"
                if in_vertex:
                    n_verts = int(parts[2])
            elif line.startswith("property ") and in_vertex:
                parts = line.split()
                if parts[1] != "list":
                    props.append((parts[1], parts[2]))
            elif line == "end_header":
                break

        if n_verts <= 0:
            return np.zeros((0, 3), dtype=np.float32)

        if fmt == "ascii":
            pts = np.empty((n_verts, 3), dtype=np.float32)
            names = [p[1] for p in props]
            ix = names.index("x") if "x" in names else 0
            iy = names.index("y") if "y" in names else 1
            iz = names.index("z") if "z" in names else 2
            for i in range(n_verts):
                toks = f.readline().decode("ascii", errors="ignore").split()
                if len(toks) > max(ix, iy, iz):
                    pts[i] = (float(toks[ix]), float(toks[iy]), float(toks[iz]))
        else:
            type_map = {
                "char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1",
                "short": "<i2", "int16": "<i2", "ushort": "<u2", "uint16": "<u2",
                "int": "<i4", "int32": "<i4", "uint": "<u4", "uint32": "<u4",
                "float": "<f4", "float32": "<f4", "double": "<f8", "float64": "<f8",
            }
            dt = np.dtype([(name, type_map.get(t, "<f4")) for t, name in props])
            arr = np.frombuffer(f.read(n_verts * dt.itemsize), dtype=dt, count=n_verts)
            pts = np.stack([arr["x"], arr["y"], arr["z"]], axis=-1).astype(np.float32)

    pts = pts[np.isfinite(pts).all(axis=1)]
    if len(pts) > max_points:
        idx = np.linspace(0, len(pts) - 1, max_points, dtype=int)
        pts = pts[idx]
    return pts


def make_contact_sheet(
    images: list[np.ndarray],
    titles: list[str],
    out_path: Path,
    cols: int = 4,
    thumb_w: int = 320,
    thumb_h: int = 240,
) -> None:
    """Create a labeled contact sheet PNG using PIL only."""
    if not images:
        return
    rows = math.ceil(len(images) / cols)
    header_h = 26
    pad = 8
    canvas_w = cols * (thumb_w + pad) + pad
    canvas_h = rows * (thumb_h + header_h + pad) + pad
    canvas = Image.new("RGB", (canvas_w, canvas_h), (24, 28, 36))
    draw = ImageDraw.Draw(canvas)
    for idx, (arr, title) in enumerate(zip(images, titles)):
        r = idx // cols
        c = idx % cols
        x0 = pad + c * (thumb_w + pad)
        y0 = pad + r * (thumb_h + header_h + pad)
        draw.rectangle((x0, y0, x0 + thumb_w, y0 + header_h), fill=(42, 49, 64))
        draw.text((x0 + 6, y0 + 6), title[:44], fill=(235, 240, 248))
        im = Image.fromarray(arr.astype(np.uint8)).resize((thumb_w, thumb_h), Image.BILINEAR)
        canvas.paste(im, (x0, y0 + header_h))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def colorize_instance_mask(mask: np.ndarray) -> np.ndarray:
    """Map integer instance IDs to RGB visualization."""
    h, w = mask.shape
    vis = np.zeros((h, w, 3), dtype=np.uint8)
    for uid in np.unique(mask):
        if uid == 0:
            col = PALETTE[0]
        elif uid == 1:
            col = PALETTE[1]
        elif uid == 2:
            col = PALETTE[2]
        else:
            col = PALETTE[3 + (int(uid) % (len(PALETTE) - 3))]
        vis[mask == uid] = col
    return vis


# ---------------------------------------------------------------------------
# Procedural Multi-Spec Cabinet + Clutter + 120x90x60 Tri-Arm Generator
# ---------------------------------------------------------------------------
@dataclass
class Primitive:
    kind: str                  # "box" or "cylinder"
    lo: np.ndarray             # meters (x, y, z)
    hi: np.ndarray             # meters (x, y, z)
    color: np.ndarray          # RGB in [0, 1]
    texture: str = "solid"
    instance_id: int = 0       # 0=bg/floor, 1=cabinet, 2=tri_calib, >=10=clutter item
    name: str = ""
    category: str = ""
    # Cylinder extras (axis aligned along world Y)
    cx: float = 0.0
    cz: float = 0.0
    radius: float = 0.0
    y0: float = 0.0
    y1: float = 0.0


@dataclass
class SyntheticSpec:
    scene_id: str
    width_cm: int              # 35 / 50 / 85
    height_cm: int
    depth_cm: int
    num_views: int             # 4 / 6 / 8
    white_weak_tex: bool = False
    dark_shadow: bool = False
    partial_occlusion: bool = False
    seed: int = 42
    tags: list[str] = field(default_factory=list)


def make_box_prim(
    xr: tuple[float, float],
    yr: tuple[float, float],
    zr: tuple[float, float],
    color: tuple[float, float, float],
    texture: str = "solid",
    instance_id: int = 0,
    name: str = "",
    category: str = "",
) -> Primitive:
    return Primitive(
        kind="box",
        lo=np.array([xr[0], yr[0], zr[0]], dtype=np.float64),
        hi=np.array([xr[1], yr[1], zr[1]], dtype=np.float64),
        color=np.array(color, dtype=np.float64),
        texture=texture,
        instance_id=instance_id,
        name=name,
        category=category,
    )


def make_cyl_prim(
    cx: float,
    cz: float,
    radius: float,
    y0: float,
    y1: float,
    color: tuple[float, float, float],
    texture: str = "label_band",
    instance_id: int = 0,
    name: str = "",
    category: str = "",
) -> Primitive:
    return Primitive(
        kind="cylinder",
        lo=np.array([cx - radius, y0, cz - radius], dtype=np.float64),
        hi=np.array([cx + radius, y1, cz + radius], dtype=np.float64),
        color=np.array(color, dtype=np.float64),
        texture=texture,
        instance_id=instance_id,
        name=name,
        category=category,
        cx=cx,
        cz=cz,
        radius=radius,
        y0=y0,
        y1=y1,
    )


def build_tri_arm_rig(origin_m: np.ndarray) -> tuple[list[Primitive], dict[str, list[float]]]:
    """Build 120x90x60 mm asymmetric tri-arm calibration rig at `origin_m`.

    Arm X (+X, width):  120.0 mm
    Arm Y (+Y, height):  90.0 mm
    Arm Z (+Z, depth):   60.0 mm
    """
    ox, oy, oz = float(origin_m[0]), float(origin_m[1]), float(origin_m[2])
    bar = 0.016  # 16 mm square arm cross-section
    lx = TRI_CALIB_MM["X"] / 1000.0  # 0.120 m
    ly = TRI_CALIB_MM["Y"] / 1000.0  # 0.090 m
    lz = TRI_CALIB_MM["Z"] / 1000.0  # 0.060 m

    # Place exact fiducial centers DEAD-CENTER on 28x28 mm unobstructed checkerboard pads
    # facing the cameras so zero occlusion / zero edge-bleed occurs across all views:
    #   X-arm (120 mm along +X): front face of origin block -> front face of X-tip block
    #   Y-arm ( 90 mm along +Y): front face of X-tip block  -> front face of Y-tip block (tower at X-tip)
    #   Z-arm ( 60 mm along -Z): top face of origin block   -> top face of Z-tip block (behind origin)
    pad = 0.028
    half = pad / 2.0
    o_front = np.array([ox + half, oy + half, oz + pad], dtype=np.float64)
    x_front = o_front + np.array([lx, 0.0, 0.0])
    y_front = x_front + np.array([0.0, ly, 0.0])
    o_top = np.array([ox + half, oy + pad, oz + half], dtype=np.float64)
    z_top = o_top + np.array([0.0, 0.0, -lz])

    prims = [
        # Origin block (28x28x28 mm) — front & top faces 100% unobstructed
        make_box_prim((ox, ox + pad), (oy, oy + pad), (oz, oz + pad),
                      (0.96, 0.96, 0.96), texture="calib_checker", instance_id=2, name="tri_origin"),
        # X-arm shaft (+X) + X-tip block
        make_box_prim((ox + pad - 0.002, ox + lx + 0.002), (oy, oy + bar), (oz + 0.004, oz + 0.004 + bar),
                      (0.84, 0.22, 0.20), texture="solid", instance_id=2, name="tri_arm_x"),
        make_box_prim((ox + lx, ox + lx + pad), (oy, oy + pad), (oz, oz + pad),
                      (0.96, 0.96, 0.96), texture="calib_checker", instance_id=2, name="tri_tip_x"),
        # Y-arm vertical tower rising from X-tip (+Y) + Y-tip block (front face coplanar at z=oz+pad)
        make_box_prim((ox + lx + 0.006, ox + lx + 0.006 + bar), (oy + pad - 0.002, oy + ly + 0.002),
                      (oz + 0.004, oz + 0.004 + bar),
                      (0.18, 0.72, 0.34), texture="solid", instance_id=2, name="tri_arm_y"),
        make_box_prim((ox + lx, ox + lx + pad), (oy + ly, oy + ly + pad), (oz, oz + pad),
                      (0.96, 0.96, 0.96), texture="calib_checker", instance_id=2, name="tri_tip_y"),
        # Z-arm shaft extending backward (-Z) from origin + Z-tip block (top face at y=oy+pad, unobstructed)
        make_box_prim((ox + 0.006, ox + 0.006 + bar), (oy, oy + 0.014), (oz - lz + pad - 0.002, oz + 0.002),
                      (0.20, 0.44, 0.88), texture="solid", instance_id=2, name="tri_arm_z"),
        make_box_prim((ox, ox + pad), (oy, oy + pad), (oz - lz, oz - lz + pad),
                      (0.96, 0.96, 0.96), texture="calib_checker", instance_id=2, name="tri_tip_z"),
    ]
    landmarks = {
        "tri_origin": o_front.tolist(),
        "tri_x_start": o_front.tolist(),
        "tri_x_tip": x_front.tolist(),
        "tri_y_start": x_front.tolist(),
        "tri_y_tip": y_front.tolist(),
        "tri_z_start": o_top.tolist(),
        "tri_z_tip": z_top.tolist(),
    }
    return prims, landmarks


def build_synthetic_cabinet_scene(spec: SyntheticSpec) -> tuple[list[Primitive], dict[str, list[float]], list[dict[str, Any]]]:
    """Assemble a procedural cabinet + clutter items + 120x90x60 tri-arm calibration rig."""
    rng = np.random.default_rng(spec.seed)
    w = spec.width_cm / 100.0
    h = spec.height_cm / 100.0
    d = spec.depth_cm / 100.0
    t = 0.018  # 18 mm board thickness
    hw = w / 2.0

    if spec.white_weak_tex:
        cab_col = (0.93, 0.93, 0.92)
        back_col = (0.90, 0.90, 0.89)
        cab_tex = "white_matte"
        floor_tex = "floor_weak"
    else:
        cab_col = (0.60, 0.44, 0.30)
        back_col = (0.50, 0.37, 0.25)
        cab_tex = "wood"
        floor_tex = "floor_tile"

    prims: list[Primitive] = [
        # Floor
        make_box_prim((-1.8, 1.8), (-0.03, 0.0), (-0.4, 1.8), (0.85, 0.85, 0.84), floor_tex, 0, "floor", "background"),
        # Back wall behind cabinet (gives realistic room context)
        make_box_prim((-1.8, 1.8), (0.0, 1.5), (-0.18, -0.15), (0.86, 0.86, 0.84),
                      "white_matte" if spec.white_weak_tex else "wall_subtle", 0, "wall", "background"),
        # Cabinet shell: left, right, bottom, middle shelf, top, back panel
        make_box_prim((-hw - t, -hw), (0.0, h + 2 * t), (0.0, d), cab_col, cab_tex, 1, "cabinet_left", "cabinet"),
        make_box_prim((hw, hw + t), (0.0, h + 2 * t), (0.0, d), cab_col, cab_tex, 1, "cabinet_right", "cabinet"),
        make_box_prim((-hw - t, hw + t), (0.0, t), (0.0, d), cab_col, cab_tex, 1, "cabinet_bottom", "cabinet"),
        make_box_prim((-hw, hw), (t + h * 0.48, t + h * 0.48 + t), (0.0, d), cab_col, cab_tex, 1, "cabinet_mid_shelf", "cabinet"),
        make_box_prim((-hw - t, hw + t), (h + t, h + 2 * t), (0.0, d), cab_col, cab_tex, 1, "cabinet_top", "cabinet"),
        make_box_prim((-hw - t, hw + t), (0.0, h + 2 * t), (-t, 0.0), back_col, cab_tex, 1, "cabinet_back", "cabinet"),
    ]

    shelf0_y = t
    shelf1_y = t + h * 0.48 + t

    # Clutter items scaled sensibly to cabinet width (35 / 50 / 85 cm)
    items_meta: list[dict[str, Any]] = []
    next_id = 10

    def add_box_item(x0, x1, y0, y1, z0, z1, col, tex, name, cat):
        nonlocal next_id
        iid = next_id
        next_id += 1
        if spec.white_weak_tex:
            # Push colors toward low-contrast cream / off-white / pale gray
            col = tuple(0.76 + 0.18 * c for c in col)
        prims.append(make_box_prim((x0, x1), (y0, y1), (z0, z1), col, tex, iid, name, cat))
        dims_mm = [round((x1 - x0) * 1000.0, 2), round((y1 - y0) * 1000.0, 2), round((z1 - z0) * 1000.0, 2)]
        center_mm = [round(0.5 * (x0 + x1) * 1000.0, 2), round(0.5 * (y0 + y1) * 1000.0, 2), round(0.5 * (z0 + z1) * 1000.0, 2)]
        items_meta.append({
            "instance_id": iid,
            "name": name,
            "category": cat,
            "shape": "box",
            "gt_dims_mm": dims_mm,
            "gt_center_mm": center_mm,
        })

    def add_cyl_item(cx, cz, r, y0, y1, col, tex, name, cat):
        nonlocal next_id
        iid = next_id
        next_id += 1
        if spec.white_weak_tex:
            col = tuple(0.74 + 0.20 * c for c in col)
        prims.append(make_cyl_prim(cx, cz, r, y0, y1, col, tex, iid, name, cat))
        dims_mm = [round(2 * r * 1000.0, 2), round((y1 - y0) * 1000.0, 2), round(2 * r * 1000.0, 2)]
        center_mm = [round(cx * 1000.0, 2), round(0.5 * (y0 + y1) * 1000.0, 2), round(cz * 1000.0, 2)]
        items_meta.append({
            "instance_id": iid,
            "name": name,
            "category": cat,
            "shape": "cylinder",
            "gt_dims_mm": dims_mm,
            "gt_center_mm": center_mm,
        })

    # Bottom shelf items
    if spec.width_cm <= 40:
        # 35 cm narrow cabinet
        add_box_item(-0.145, -0.015, shelf0_y, shelf0_y + 0.165, 0.05, 0.24,
                     (0.22, 0.42, 0.78), "cardboard_stripe", "blue_storage_box", "box")
        add_cyl_item(0.085, 0.16, 0.044, shelf0_y, shelf0_y + 0.185,
                     (0.84, 0.36, 0.18), "label_band", "orange_bottle", "bottle")
        # Top shelf
        add_box_item(-0.135, 0.025, shelf1_y, shelf1_y + 0.095, 0.06, 0.22,
                     (0.25, 0.62, 0.35), "book_spine", "green_book_stack", "book")
        add_cyl_item(0.095, 0.15, 0.038, shelf1_y, shelf1_y + 0.110,
                     (0.88, 0.75, 0.22), "label_band", "yellow_mug", "cup")
    elif spec.width_cm <= 60:
        # 50 cm standard cabinet
        add_box_item(-0.215, -0.045, shelf0_y, shelf0_y + 0.180, 0.06, 0.27,
                     (0.20, 0.38, 0.76), "cardboard_stripe", "blue_storage_bin", "storage bin")
        add_cyl_item(0.055, 0.18, 0.045, shelf0_y, shelf0_y + 0.210,
                     (0.82, 0.26, 0.24), "label_band", "red_thermos_bottle", "bottle")
        add_box_item(0.130, 0.225, shelf0_y, shelf0_y + 0.135, 0.08, 0.26,
                     (0.86, 0.56, 0.18), "cardboard_stripe", "snack_carton", "box")
        # Top shelf
        add_box_item(-0.210, -0.010, shelf1_y, shelf1_y + 0.115, 0.07, 0.25,
                     (0.24, 0.60, 0.34), "book_spine", "green_organizer_box", "box")
        add_cyl_item(0.075, 0.17, 0.040, shelf1_y, shelf1_y + 0.125,
                     (0.90, 0.78, 0.22), "label_band", "yellow_cup", "cup")
        add_box_item(0.145, 0.220, shelf1_y, shelf1_y + 0.185, 0.09, 0.26,
                     (0.55, 0.32, 0.68), "book_spine", "purple_binder", "book")
    else:
        # 85 cm wide cabinet
        add_box_item(-0.375, -0.155, shelf0_y, shelf0_y + 0.210, 0.05, 0.30,
                     (0.18, 0.38, 0.76), "cardboard_stripe", "large_blue_bin", "storage bin")
        add_box_item(-0.110, 0.060, shelf0_y, shelf0_y + 0.145, 0.07, 0.28,
                     (0.86, 0.48, 0.16), "cardboard_stripe", "orange_tissue_box", "box")
        add_cyl_item(0.145, 0.19, 0.048, shelf0_y, shelf0_y + 0.225,
                     (0.82, 0.22, 0.24), "label_band", "red_bottle", "bottle")
        add_box_item(0.235, 0.385, shelf0_y, shelf0_y + 0.170, 0.06, 0.29,
                     (0.26, 0.62, 0.56), "cardboard_stripe", "teal_package", "package")
        # Top shelf
        add_box_item(-0.370, -0.170, shelf1_y, shelf1_y + 0.150, 0.07, 0.27,
                     (0.24, 0.62, 0.32), "book_spine", "green_book_box", "book")
        add_cyl_item(-0.085, 0.18, 0.042, shelf1_y, shelf1_y + 0.130,
                     (0.90, 0.78, 0.20), "label_band", "yellow_mug", "cup")
        add_box_item(0.010, 0.190, shelf1_y, shelf1_y + 0.135, 0.08, 0.28,
                     (0.58, 0.34, 0.70), "cardboard_stripe", "purple_box", "box")
        add_cyl_item(0.295, 0.18, 0.046, shelf1_y, shelf1_y + 0.195,
                     (0.22, 0.56, 0.78), "label_band", "cyan_canister", "bottle")

    # Partial occlusion stress: place a foreground tall carton / front-row blocker overlapping rear items
    if spec.partial_occlusion:
        occ_x = -hw * 0.35
        add_box_item(occ_x - 0.055, occ_x + 0.055, shelf0_y, shelf0_y + 0.235, d - 0.075, d + 0.015,
                     (0.72, 0.28, 0.42), "cardboard_stripe", "front_occluder_box", "box")
        add_cyl_item(hw * 0.42, d - 0.030, 0.038, shelf1_y, shelf1_y + 0.190,
                     (0.30, 0.68, 0.66), "label_band", "front_occluder_bottle", "bottle")

    # Place 120x90x60 mm Tri-Arm Calibration Rig cleanly on floor in front of cabinet
    # (Z-arm extends -60mm behind origin, so place origin at d + 0.16m to keep full clearance)
    rig_origin = np.array([-0.06, 0.0, d + 0.16], dtype=np.float64)
    rig_prims, rig_landmarks = build_tri_arm_rig(rig_origin)
    prims.extend(rig_prims)

    # Independent cabinet verification landmarks (strictly separate from tri-arm calibration!)
    # Placed on inner front/back corners of the cabinet shell
    landmarks_m: dict[str, list[float]] = {
        **rig_landmarks,
        "cab_front_top_left":     [-hw, h + t, d],
        "cab_front_top_right":    [hw, h + t, d],
        "cab_front_bottom_left":  [-hw, t, d],
        "cab_front_bottom_right": [hw, t, d],
        "cab_back_top_left":      [-hw + 0.006, h + t - 0.006, 0.0],
        "cab_back_top_right":     [hw - 0.006, h + t - 0.006, 0.0],
        "cab_back_bottom_left":   [-hw + 0.006, t + 0.006, 0.0],
        "mid_shelf_front_left":   [-hw, shelf1_y, d],
        "mid_shelf_front_right":  [hw, shelf1_y, d],
        "mid_shelf_back_left":    [-hw + 0.006, shelf1_y + 0.006, 0.0],
        "mid_shelf_back_right":   [hw - 0.006, shelf1_y + 0.006, 0.0],
    }

    # Tiny deterministic jitter on clutter items isn't needed; keep exact GT dims for sharp evaluation
    _ = rng
    return prims, landmarks_m, items_meta


def camera_rays_and_matrices(
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    width: int,
    height: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return origin (3,), dirs (HW, 3), intrinsics K (3, 3), OpenCV w2c extrinsics [R|t] (3, 4)."""
    eye_v = np.asarray(eye, dtype=np.float64)
    forward = np.asarray(target, dtype=np.float64) - eye_v
    forward /= np.linalg.norm(forward)
    world_up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    right = np.cross(forward, world_up)
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)

    tan_half = math.tan(math.radians(FOV_DEG) / 2.0)
    aspect = width / height
    fy = height / (2.0 * tan_half)
    fx = width / (2.0 * tan_half * aspect)
    cx = (width - 1.0) / 2.0
    cy = (height - 1.0) / 2.0
    K = np.array([[fx, 0.0, cx], [0.0, fy, cy], [0.0, 0.0, 1.0]], dtype=np.float32)

    # OpenCV camera axes: +X right, +Y down (-up), +Z forward
    R = np.stack([right, -up, forward], axis=0)
    t_vec = -R @ eye_v
    ext = np.concatenate([R, t_vec[:, None]], axis=1).astype(np.float32)

    us = (np.arange(width) + 0.5) / width * 2.0 - 1.0
    vs = 1.0 - (np.arange(height) + 0.5) / height * 2.0
    uu, vv = np.meshgrid(us * tan_half * aspect, vs * tan_half)
    dirs = forward[None, None, :] + uu[..., None] * right + vv[..., None] * up
    dirs /= np.linalg.norm(dirs, axis=-1, keepdims=True)
    return eye_v, dirs.reshape(-1, 3), K, ext


def intersect_primitive(origin: np.ndarray, dirs: np.ndarray, prim: Primitive) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized ray intersection returning (t_hit, hit_mask) for box or Y-aligned cylinder."""
    if prim.kind == "box":
        lo, hi = prim.lo, prim.hi
        safe = np.where(np.abs(dirs) < 1e-12, 1e-12, dirs)
        t1 = (lo[None, :] - origin[None, :]) / safe
        t2 = (hi[None, :] - origin[None, :]) / safe
        t_enter = np.minimum(t1, t2).max(axis=1)
        t_exit = np.maximum(t1, t2).min(axis=1)
        hit = (t_exit >= np.maximum(t_enter, 1e-5)) & (t_enter > 1e-5)
        return np.where(hit, t_enter, np.inf), hit

    # Analytical Y-axis finite cylinder (side wall + top/bottom caps)
    ox = origin[0] - prim.cx
    oz = origin[2] - prim.cz
    dx = dirs[:, 0]
    dy = dirs[:, 1]
    dz = dirs[:, 2]
    r2 = prim.radius * prim.radius

    best_t = np.full(len(dirs), np.inf, dtype=np.float64)

    a = dx * dx + dz * dz
    b = 2.0 * (ox * dx + oz * dz)
    c = ox * ox + oz * oz - r2
    disc = b * b - 4.0 * a * c
    valid_q = (a > 1e-12) & (disc >= 0.0)
    if valid_q.any():
        sq = np.sqrt(np.maximum(disc[valid_q], 0.0))
        a_v = a[valid_q]
        b_v = b[valid_q]
        t_cand1 = (-b_v - sq) / (2.0 * a_v)
        t_cand2 = (-b_v + sq) / (2.0 * a_v)
        y_base = origin[1]
        dy_v = dy[valid_q]
        idx_q = np.flatnonzero(valid_q)
        for t_c in (t_cand1, t_cand2):
            y_hit = y_base + t_c * dy_v
            ok = (t_c > 1e-5) & (y_hit >= prim.y0) & (y_hit <= prim.y1)
            if ok.any():
                ii = idx_q[ok]
                best_t[ii] = np.minimum(best_t[ii], t_c[ok])

    # Top and bottom caps
    safe_dy = np.where(np.abs(dy) < 1e-12, 1e-12, dy)
    for y_cap in (prim.y0, prim.y1):
        t_cap = (y_cap - origin[1]) / safe_dy
        px = ox + t_cap * dx
        pz = oz + t_cap * dz
        ok = (np.abs(dy) >= 1e-12) & (t_cap > 1e-5) & ((px * px + pz * pz) <= r2)
        if ok.any():
            best_t[ok] = np.minimum(best_t[ok], t_cap[ok])

    return best_t, np.isfinite(best_t)


def compute_normal_and_albedo(prim: Primitive, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute outward unit normals and textured RGB albedo in [0, 1]."""
    p = points
    if prim.kind == "box":
        lo, hi = prim.lo, prim.hi
        gaps = np.stack([np.abs(p - lo[None, :]), np.abs(p - hi[None, :])], axis=-1)
        face_index = np.argmin(gaps.reshape(-1, 6), axis=1)
        axis = face_index // 2
        is_max = (face_index % 2) == 1
        normals = np.zeros_like(p)
        for a in range(3):
            m = axis == a
            if m.any():
                normals[m, a] = np.where(is_max[m], 1.0, -1.0)
    else:
        normals = np.zeros_like(p)
        top_m = np.abs(p[:, 1] - prim.y1) < 1.5e-3
        bot_m = np.abs(p[:, 1] - prim.y0) < 1.5e-3
        side_m = ~(top_m | bot_m)
        normals[top_m, 1] = 1.0
        normals[bot_m, 1] = -1.0
        if side_m.any():
            nx = p[side_m, 0] - prim.cx
            nz = p[side_m, 2] - prim.cz
            nn = np.maximum(np.hypot(nx, nz), 1e-9)
            normals[side_m, 0] = nx / nn
            normals[side_m, 2] = nz / nn

    albedo = np.tile(prim.color, (len(p), 1))
    tex = prim.texture
    if tex == "floor_tile":
        cell = np.floor(p[:, 0] / 0.12) + np.floor(p[:, 2] / 0.12)
        dark = (cell.astype(np.int64) % 2) == 0
        albedo = np.where(dark[:, None], 0.52, 0.80) * np.array([0.98, 0.96, 0.93])
    elif tex == "floor_weak":
        grain = 0.02 * np.sin(p[:, 0] * 18.0) * np.cos(p[:, 2] * 18.0)
        albedo = np.clip(0.86 + grain[:, None], 0.78, 0.92) * np.ones((1, 3))
    elif tex == "wood":
        grain = 0.06 * np.sin(p[:, 0] * 48.0 + 2.0 * np.sin(p[:, 1] * 22.0 + p[:, 2] * 30.0))
        albedo = np.clip(albedo + grain[:, None], 0.1, 0.98)
    elif tex == "white_matte":
        subtle = 0.008 * np.sin(p[:, 0] * 35.0 + p[:, 1] * 27.0)
        albedo = np.clip(albedo + subtle[:, None], 0.84, 0.97)
    elif tex == "wall_subtle":
        stripe = 0.025 * np.sin(p[:, 0] * 14.0)
        albedo = np.clip(albedo + stripe[:, None], 0.75, 0.95)
    elif tex == "calib_checker":
        # Crisp 6 mm checkerboard on calibration pads for exact visual localization
        c = (np.floor(p[:, 0] / 0.006).astype(np.int64)
             + np.floor(p[:, 1] / 0.006).astype(np.int64)
             + np.floor(p[:, 2] / 0.006).astype(np.int64)) % 2
        albedo = np.where((c == 0)[:, None], 0.07, 0.96) * np.ones((1, 3))
    elif tex == "cardboard_stripe":
        # Add realistic packaging stripe + barcode-like patch
        mid_y = 0.5 * (prim.lo[1] + prim.hi[1])
        band = np.abs(p[:, 1] - mid_y) < 0.018
        albedo = np.where(band[:, None], np.clip(albedo * 1.35 + 0.15, 0.0, 0.98), albedo)
    elif tex == "book_spine":
        stripes = (np.floor((p[:, 1] - prim.lo[1]) / 0.024).astype(np.int64) % 2) == 0
        albedo = np.where(stripes[:, None], albedo, np.clip(albedo * 0.72 + 0.18, 0.0, 0.98))
    elif tex == "label_band":
        mid_y = 0.5 * (prim.y0 + prim.y1)
        band = np.abs(p[:, 1] - mid_y) < 0.22 * (prim.y1 - prim.y0)
        albedo = np.where(band[:, None], np.array([0.94, 0.94, 0.91]), albedo)
        cap = p[:, 1] > (prim.y1 - 0.015)
        albedo = np.where(cap[:, None], np.array([0.18, 0.18, 0.20]), albedo)

    return normals, np.clip(albedo, 0.0, 1.0)


def render_synthetic_view(
    prims: list[Primitive],
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    width: int,
    height: int,
    dark_shadow: bool,
    spec_depth_m: float,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Raycast RGB, exact world points (mm), depth (mm), instance masks, K, extrinsics."""
    origin, dirs, K, ext = camera_rays_and_matrices(eye, target, width, height)
    n_rays = dirs.shape[0]
    best_t = np.full(n_rays, np.inf, dtype=np.float64)
    best_prim = np.full(n_rays, -1, dtype=np.int32)

    for idx, prim in enumerate(prims):
        t_hit, hit = intersect_primitive(origin, dirs, prim)
        better = hit & (t_hit < best_t)
        if better.any():
            best_t[better] = t_hit[better]
            best_prim[better] = idx

    rgb = np.full((n_rays, 3), 0.10 if dark_shadow else 0.18, dtype=np.float64)
    world_pts = np.full((n_rays, 3), np.nan, dtype=np.float64)
    inst_mask = np.zeros(n_rays, dtype=np.int32)

    light_dir = np.array([0.48, 0.78, 0.40], dtype=np.float64) if dark_shadow else np.array([0.28, 0.84, 0.46], dtype=np.float64)
    light_dir /= np.linalg.norm(light_dir)

    hit_all = best_prim >= 0
    if hit_all.any():
        pts_all = origin[None, :] + dirs[hit_all] * best_t[hit_all, None]
        world_pts[hit_all] = pts_all

        # Compute soft cavity ambient occlusion (back/corners inside cabinet get darker, especially in dark_shadow mode)
        for idx, prim in enumerate(prims):
            m = best_prim == idx
            if not m.any():
                continue
            p = world_pts[m]
            normals, albedo = compute_normal_and_albedo(prim, p)
            ndotl = np.maximum(normals @ light_dir, 0.0)
            if dark_shadow:
                # Harsh directional contrast + strong cavity darkening near cabinet back (z -> 0)
                cavity_ao = np.clip(0.32 + 0.68 * (p[:, 2] / max(spec_depth_m, 0.20)), 0.25, 1.0)
                in_cab = (p[:, 2] <= spec_depth_m + 0.02) & (p[:, 1] > 0.005)
                ao = np.where(in_cab, cavity_ao, 0.92)
                shade_val = (0.14 + 0.86 * ndotl) * ao
            else:
                cavity_ao = np.clip(0.70 + 0.30 * (p[:, 2] / max(spec_depth_m, 0.20)), 0.68, 1.0)
                in_cab = (p[:, 2] <= spec_depth_m + 0.02) & (p[:, 1] > 0.005)
                ao = np.where(in_cab, cavity_ao, 1.0)
                shade_val = (0.42 + 0.58 * ndotl) * ao

            rgb[m] = albedo * shade_val[:, None]
            inst_mask[m] = prim.instance_id

        # Hard cast shadow test in dark_shadow mode (shoot shadow rays toward light source)
        if dark_shadow:
            hit_indices = np.flatnonzero(hit_all)
            shadow_origins = world_pts[hit_indices] + light_dir[None, :] * 3e-3
            in_shadow = np.zeros(len(hit_indices), dtype=bool)
            # Vectorized box shadow check against cabinet & clutter primitives (skip floor/wall idx 0,1)
            for prim in prims[2:]:
                if prim.kind != "box":
                    continue
                lo, hi = prim.lo, prim.hi
                safe = np.where(np.abs(light_dir) < 1e-12, 1e-12, light_dir)
                t1 = (lo[None, :] - shadow_origins) / safe[None, :]
                t2 = (hi[None, :] - shadow_origins) / safe[None, :]
                te = np.minimum(t1, t2).max(axis=1)
                tf = np.maximum(t1, t2).min(axis=1)
                occl = (tf >= np.maximum(te, 1e-4)) & (te > 1e-4)
                in_shadow |= occl
            if in_shadow.any():
                rgb[hit_indices[in_shadow]] *= 0.36

    # Subtle realistic sensor noise (stronger in dark_shadow)
    noise_sigma = 0.018 if dark_shadow else 0.005
    rgb = np.clip(rgb + rng.normal(0.0, noise_sigma, rgb.shape), 0.0, 1.0)

    rgb_u8 = (rgb.reshape(height, width, 3) * 255.0).astype(np.uint8)
    pts_mm = (world_pts.reshape(height, width, 3) * 1000.0).astype(np.float32)
    # Depth along OpenCV +Z camera axis in mm
    forward = np.asarray(target, dtype=np.float64) - origin
    forward /= np.linalg.norm(forward)
    z_m = np.where(hit_all, (world_pts - origin[None, :]) @ forward, np.nan)
    depth_mm = (z_m.reshape(height, width) * 1000.0).astype(np.float32)
    inst_2d = inst_mask.reshape(height, width)
    return rgb_u8, pts_mm, depth_mm, inst_2d, K, ext


def project_point_with_visibility(
    pt_m: np.ndarray,
    eye: tuple[float, float, float],
    target: tuple[float, float, float],
    width: int,
    height: int,
    depth_mm: np.ndarray,
) -> tuple[list[float] | None, bool]:
    """Project 3D point (meters) to pixel (u, v) and test occlusion against rendered depth_mm."""
    eye_v = np.asarray(eye, dtype=np.float64)
    forward = np.asarray(target, dtype=np.float64) - eye_v
    forward /= np.linalg.norm(forward)
    world_up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    right = np.cross(forward, world_up)
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)

    rel = np.asarray(pt_m, dtype=np.float64) - eye_v
    z_cam = float(rel @ forward)
    if z_cam <= 1e-5:
        return None, False
    x_cam = float(rel @ right)
    y_cam = float(rel @ up)

    tan_half = math.tan(math.radians(FOV_DEG) / 2.0)
    aspect = width / height
    u_ndc = (x_cam / z_cam) / (tan_half * aspect)
    v_ndc = (y_cam / z_cam) / tan_half
    u = (u_ndc + 1.0) / 2.0 * width - 0.5
    v = (1.0 - v_ndc) / 2.0 * height - 0.5
    if not (0.0 <= u < width and 0.0 <= v < height):
        return None, False

    iu = int(np.clip(round(u), 0, width - 1))
    iv = int(np.clip(round(v), 0, height - 1))
    y0, y1 = max(0, iv - 1), min(height, iv + 2)
    x0, x1 = max(0, iu - 1), min(width, iu + 2)
    patch = depth_mm[y0:y1, x0:x1]
    fin = patch[np.isfinite(patch)]
    if len(fin) == 0:
        return [round(u, 2), round(v, 2)], False
    # Allow 18 mm tolerance on corners/edges
    visible = bool(float(fin.min()) >= z_cam * 1000.0 - 25.0)
    return [round(u, 2), round(v, 2)], visible


def build_camera_orbit(spec: SyntheticSpec) -> tuple[list[tuple[tuple[float, float, float], str]], tuple[float, float, float]]:
    """Build 4 / 6 / 8 multi-view camera poses covering horizontal parallax + elevation diversity."""
    w = spec.width_cm / 100.0
    h = spec.height_cm / 100.0
    d = spec.depth_cm / 100.0
    target = (0.0, h * 0.46, d * 0.60)
    dist = max(1.15, w * 1.45 + 0.55)

    # Full 8-view trajectory (ordered left-to-right + high/low so SAM2 video tracking has natural sequence!)
    ring_8 = [
        ((-dist * 0.52, h * 0.72, d + dist * 0.84), "view_00_wide_left"),
        ((-dist * 0.30, h * 0.92, d + dist * 0.92), "view_01_high_left"),
        ((-dist * 0.14, h * 0.66, d + dist * 0.98), "view_02_front_left"),
        ((0.02,         h * 0.78, d + dist * 1.00), "view_03_front_center"),
        ((0.00,         h * 0.42, d + dist * 1.02), "view_04_low_center"),
        ((dist * 0.16,  h * 0.68, d + dist * 0.98), "view_05_front_right"),
        ((dist * 0.32,  h * 0.94, d + dist * 0.90), "view_06_high_right"),
        ((dist * 0.52,  h * 0.70, d + dist * 0.84), "view_07_wide_right"),
    ]
    if spec.num_views <= 4:
        sel = [ring_8[1], ring_8[3], ring_8[4], ring_8[6]]
    elif spec.num_views <= 6:
        sel = [ring_8[0], ring_8[1], ring_8[3], ring_8[4], ring_8[6], ring_8[7]]
    else:
        sel = ring_8
    return sel, target


def default_synthetic_specs(smoke_test: bool = False) -> list[SyntheticSpec]:
    if smoke_test:
        return [
            SyntheticSpec("syn_w35_narrow_4v", 35, 62, 30, 4, False, False, False, 101,
                          ["w35", "normal", "4v"]),
            SyntheticSpec("syn_w50_white_shadow_6v", 50, 68, 34, 6, True, True, False, 102,
                          ["w50", "white_weaktex", "dark_shadow", "6v"]),
            SyntheticSpec("syn_w85_occluded_8v", 85, 74, 36, 8, False, False, True, 103,
                          ["w85", "partial_occlusion", "8v"]),
        ]
    return [
        SyntheticSpec("syn_w35_narrow_6v", 35, 62, 30, 6, False, False, False, 201,
                      ["w35", "narrow", "6v"]),
        SyntheticSpec("syn_w50_std_4v", 50, 68, 34, 4, False, False, False, 202,
                      ["w50", "sparse_4v", "4v"]),
        SyntheticSpec("syn_w50_white_weaktex_6v", 50, 68, 34, 6, True, False, False, 203,
                      ["w50", "white_weaktex", "6v"]),
        SyntheticSpec("syn_w50_dark_shadow_6v", 50, 68, 34, 6, False, True, False, 204,
                      ["w50", "dark_shadow", "6v"]),
        SyntheticSpec("syn_w50_occluded_8v", 50, 68, 34, 8, False, False, True, 205,
                      ["w50", "partial_occlusion", "8v"]),
        SyntheticSpec("syn_w85_wide_4v", 85, 74, 36, 4, False, False, False, 206,
                      ["w85", "wide", "4v"]),
        SyntheticSpec("syn_w85_wide_8v", 85, 74, 36, 8, False, False, False, 207,
                      ["w85", "wide", "8v"]),
        SyntheticSpec("syn_w85_hard_combo_8v", 85, 74, 36, 8, True, True, True, 208,
                      ["w85", "white_weaktex", "dark_shadow", "partial_occlusion", "8v"]),
    ]


def generate_synthetic_scene(
    spec: SyntheticSpec,
    out_root: Path,
    width: int,
    height: int,
) -> dict[str, Any]:
    """Render one procedural stress-test scene and write all standardized GT files."""
    scene_dir = out_root / "synthetic" / spec.scene_id
    rgb_dir = scene_dir / "rgb"
    crops_dir = scene_dir / "item_crops"
    rgb_dir.mkdir(parents=True, exist_ok=True)
    crops_dir.mkdir(parents=True, exist_ok=True)

    prims, landmarks_m, items_meta = build_synthetic_cabinet_scene(spec)
    views, target = build_camera_orbit(spec)
    rng = np.random.default_rng(spec.seed)

    all_rgb = []
    all_pts_mm = []
    all_depth_mm = []
    all_masks = []
    all_K = []
    all_ext = []
    view_names = []
    projections_px: dict[str, dict[str, Any]] = {}

    # Track best view per clutter instance for clean item_crops export
    best_crop: dict[int, tuple[int, np.ndarray, tuple[int, int, int, int]]] = {}
    for item in items_meta:
        item["per_view_bboxes"] = {}

    for i, (eye, tag) in enumerate(views):
        fname = f"{i:04d}.jpg"
        view_names.append(fname)
        rgb, pts_mm, depth_mm, inst_mask, K, ext = render_synthetic_view(
            prims, eye, target, width, height, spec.dark_shadow, spec.depth_cm / 100.0, rng
        )
        Image.fromarray(rgb).save(rgb_dir / fname, quality=94)

        all_rgb.append(rgb)
        all_pts_mm.append(pts_mm)
        all_depth_mm.append(depth_mm)
        all_masks.append(inst_mask)
        all_K.append(K)
        all_ext.append(ext)

        # Landmark projections & visibility
        proj_view: dict[str, Any] = {}
        for lk, pt_m in landmarks_m.items():
            uv, vis = project_point_with_visibility(np.array(pt_m), eye, target, width, height, depth_mm)
            proj_view[lk] = {"uv": uv, "visible": vis}
        projections_px[fname] = proj_view

        # Per-instance GT 2D bboxes & visibility
        for item in items_meta:
            iid = item["instance_id"]
            ys, xs = np.nonzero(inst_mask == iid)
            pix_cnt = int(len(xs))
            if pix_cnt >= 24:
                bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
                item["per_view_bboxes"][fname] = {"bbox_xyxy": bbox, "pixels": pix_cnt}
                prev = best_crop.get(iid)
                if prev is None or pix_cnt > prev[0]:
                    best_crop[iid] = (pix_cnt, rgb, tuple(bbox))
            else:
                item["per_view_bboxes"][fname] = {"bbox_xyxy": None, "pixels": pix_cnt}

    # Save item crops for Script 03 (VLM local benchmark)
    saved_crops = []
    for item in items_meta:
        iid = item["instance_id"]
        if iid not in best_crop:
            continue
        _, rgb_best, (x0, y0, x1, y1) = best_crop[iid]
        pad = 14
        cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
        cx1, cy1 = min(width, x1 + pad), min(height, y1 + pad)
        crop_path = crops_dir / f"{spec.scene_id}_id{iid}_{item['name']}.jpg"
        Image.fromarray(rgb_best[cy0:cy1, cx0:cx1]).save(crop_path, quality=94)
        item["crop_path"] = str(crop_path.relative_to(scene_dir)).replace("\\", "/")
        saved_crops.append(str(crop_path))

    wp_arr = np.stack(all_pts_mm, axis=0)      # (N, H, W, 3) in mm
    depth_arr = np.stack(all_depth_mm, axis=0) # (N, H, W) in mm
    mask_arr = np.stack(all_masks, axis=0)     # (N, H, W) int32
    rgb_arr = np.stack(all_rgb, axis=0)        # (N, H, W, 3) uint8

    np.savez_compressed(
        scene_dir / "gt_pointmaps.npz",
        world_points=wp_arr,
        depth_mm=depth_arr,
        instance_masks=mask_arr,
        intrinsics=np.stack(all_K, axis=0),
        extrinsics_w2c=np.stack(all_ext, axis=0),
        image_names=np.array(view_names),
    )

    # Subsample full visible GT surface point cloud for apples-to-apples Sim(3) Chamfer/RMSE
    vis_all = np.isfinite(wp_arr).all(axis=-1)
    pts_all = wp_arr[vis_all]
    rgb_all = rgb_arr[vis_all]
    if len(pts_all) > 70000:
        idx = np.linspace(0, len(pts_all) - 1, 70000, dtype=int)
        pts_all, rgb_all = pts_all[idx], rgb_all[idx]
    write_ply_ascii(scene_dir / "gt_cloud.ply", pts_all, rgb_all)

    metadata = {
        "scene_id": spec.scene_id,
        "source": "synthetic_cabinet",
        "units": "mm",
        "image_size": [width, height],
        "num_views": len(view_names),
        "view_names": view_names,
        "tags": spec.tags,
        "stress_flags": {
            "width_cm": spec.width_cm,
            "height_cm": spec.height_cm,
            "depth_cm": spec.depth_cm,
            "white_weak_tex": spec.white_weak_tex,
            "dark_shadow": spec.dark_shadow,
            "partial_occlusion": spec.partial_occlusion,
        },
        "cabinet_dims_mm": [spec.width_cm * 10.0, spec.height_cm * 10.0, spec.depth_cm * 10.0],
        "tri_calib_gt_mm": TRI_CALIB_MM,
        "landmarks_3d_mm": {k: [round(v * 1000.0, 2) for v in pt] for k, pt in landmarks_m.items()},
        "verification_edges_gt_mm": {
            "cabinet_width": round(spec.width_cm * 10.0, 2),
            "cabinet_height": round(spec.height_cm * 10.0, 2),
            "cabinet_depth": round(spec.depth_cm * 10.0, 2),
        },
        "projections_px": projections_px,
        "instances": items_meta,
        "has_gt_pointmaps": True,
        "has_gt_cloud": True,
        "has_tri_calib": True,
        "has_instance_masks": True,
    }
    (scene_dir / "gt_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Save RGB + instance mask contact sheet preview
    vis_imgs = []
    vis_titles = []
    for i in range(min(4, len(all_rgb))):
        vis_imgs.append(all_rgb[i])
        vis_titles.append(f"{view_names[i]} (RGB)")
    for i in range(min(4, len(all_masks))):
        vis_imgs.append(colorize_instance_mask(all_masks[i]))
        vis_titles.append(f"{view_names[i]} (GT Inst Masks)")
    make_contact_sheet(vis_imgs, vis_titles, scene_dir / "preview_grid.png", cols=4)

    return {
        "scene_id": spec.scene_id,
        "source": "synthetic_cabinet",
        "scene_dir": str(scene_dir.resolve()),
        "rgb_dir": str(rgb_dir.resolve()),
        "num_views": len(view_names),
        "num_instances": len(items_meta),
        "has_gt_cloud": True,
        "has_gt_pointmaps": True,
        "has_tri_calib": True,
        "has_instance_masks": True,
        "tags": ";".join(spec.tags),
        "status": "ok",
        "note": f"w={spec.width_cm}cm, crops={len(saved_crops)}",
    }


# ---------------------------------------------------------------------------
# ETH3D Lightweight Multi-View Indoor Downloader
# ---------------------------------------------------------------------------
def download_file_with_retry(url: str, dst: Path, timeout_sec: int = 120) -> Path:
    """Download URL to dst with resume/skip if already exists."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size > 1024:
        return dst
    tmp = dst.with_suffix(dst.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "MARS-Colab-Benchmark/1.0"})
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp, tmp.open("wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 1024)
    tmp.replace(dst)
    return dst


def extract_7z(archive: Path, out_dir: Path) -> None:
    """Extract .7z using system 7z binary or py7zr."""
    out_dir.mkdir(parents=True, exist_ok=True)
    seven_z = shutil.which("7z") or shutil.which("7za") or shutil.which("7zr")
    if seven_z:
        subprocess.run([seven_z, "x", "-y", f"-o{out_dir}", str(archive)], check=True, stdout=subprocess.DEVNULL)
        return
    try:
        import py7zr  # type: ignore
        with py7zr.SevenZipFile(archive, mode="r") as z:
            z.extractall(path=out_dir)
        return
    except ImportError as exc:
        raise RuntimeError(
            "Cannot extract .7z archive: install `p7zip-full` (`apt-get install -y p7zip-full`) or `pip install py7zr`."
        ) from exc


def fetch_eth3d_scenes(
    scene_names: list[str],
    out_root: Path,
    max_views: int = 8,
    max_edge: int = 1280,
    with_gt_scan: bool = True,
    timeout_sec: int = 180,
) -> list[dict[str, Any]]:
    """Download selected ETH3D undistorted DSLR scenes + optional laser-scan GT."""
    records: list[dict[str, Any]] = []
    cache_dir = out_root / "_downloads" / "eth3d"
    cache_dir.mkdir(parents=True, exist_ok=True)

    for scene in scene_names:
        scene = scene.strip()
        if not scene:
            continue
        scene_id = f"eth3d_{scene}"
        scene_dir = out_root / "eth3d" / scene_id
        rgb_dir = scene_dir / "rgb"
        rgb_dir.mkdir(parents=True, exist_ok=True)
        try:
            img_url = f"https://www.eth3d.net/data/{scene}_dslr_undistorted.7z"
            img_arc = cache_dir / f"{scene}_dslr_undistorted.7z"
            print(f"[ETH3D] Downloading {img_url} ...")
            download_file_with_retry(img_url, img_arc, timeout_sec=timeout_sec)
            raw_extract = cache_dir / f"extract_{scene}"
            extract_7z(img_arc, raw_extract)

            # Locate undistorted DSLR images
            all_imgs = sorted(
                p for p in raw_extract.rglob("*")
                if p.is_file() and p.suffix.lower() in IMG_EXTS and "images" in [q.name.lower() for q in p.parents]
            )
            if not all_imgs:
                all_imgs = sorted(p for p in raw_extract.rglob("*") if p.is_file() and p.suffix.lower() in IMG_EXTS)
            if not all_imgs:
                raise FileNotFoundError(f"No images extracted from {img_arc}")

            # Evenly subsample views
            if len(all_imgs) > max_views:
                idx = np.linspace(0, len(all_imgs) - 1, max_views, dtype=int)
                sel_imgs = [all_imgs[i] for i in idx]
            else:
                sel_imgs = all_imgs

            view_names = []
            preview_imgs = []
            for i, src in enumerate(sel_imgs):
                im = Image.open(src).convert("RGB")
                if max(im.size) > max_edge:
                    scale = max_edge / max(im.size)
                    im = im.resize((int(round(im.width * scale)), int(round(im.height * scale))), Image.LANCZOS)
                fname = f"{i:04d}.jpg"
                im.save(rgb_dir / fname, quality=93)
                view_names.append(fname)
                if len(preview_imgs) < 4:
                    preview_imgs.append(np.asarray(im))

            has_gt_cloud = False
            gt_note = "no_gt_scan"
            if with_gt_scan:
                try:
                    gt_url = f"https://www.eth3d.net/data/{scene}_dslr_scan_eval.7z"
                    gt_arc = cache_dir / f"{scene}_dslr_scan_eval.7z"
                    print(f"[ETH3D] Downloading GT scan {gt_url} ...")
                    download_file_with_retry(gt_url, gt_arc, timeout_sec=timeout_sec)
                    gt_extract = cache_dir / f"extract_{scene}_gt"
                    extract_7z(gt_arc, gt_extract)
                    plys = sorted(gt_extract.rglob("*.ply"))
                    if plys:
                        pts_list = [read_ply_vertices(p, max_points=60000) for p in plys[:4]]
                        pts = np.concatenate([x for x in pts_list if len(x) > 0], axis=0)
                        if len(pts) > 0:
                            # ETH3D laser scans are in meters -> convert to mm for unified benchmark scale
                            diag = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))
                            if diag < 50.0:
                                pts = pts * 1000.0
                            if len(pts) > 80000:
                                pts = pts[np.linspace(0, len(pts) - 1, 80000, dtype=int)]
                            write_ply_ascii(scene_dir / "gt_cloud.ply", pts)
                            has_gt_cloud = True
                            gt_note = f"gt_scan_pts={len(pts)}"
                except Exception as gt_exc:
                    gt_note = f"gt_scan_skipped:{type(gt_exc).__name__}"

            meta = {
                "scene_id": scene_id,
                "source": "eth3d",
                "units": "mm",
                "num_views": len(view_names),
                "view_names": view_names,
                "tags": ["eth3d", "real_indoor", scene],
                "has_gt_pointmaps": False,
                "has_gt_cloud": has_gt_cloud,
                "has_tri_calib": False,
                "has_instance_masks": False,
            }
            (scene_dir / "gt_metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
            make_contact_sheet(preview_imgs, [f"{scene_id} {n}" for n in view_names[:4]], scene_dir / "preview_grid.png", cols=4)

            records.append({
                "scene_id": scene_id,
                "source": "eth3d",
                "scene_dir": str(scene_dir.resolve()),
                "rgb_dir": str(rgb_dir.resolve()),
                "num_views": len(view_names),
                "num_instances": 0,
                "has_gt_cloud": has_gt_cloud,
                "has_gt_pointmaps": False,
                "has_tri_calib": False,
                "has_instance_masks": False,
                "tags": f"eth3d;{scene}",
                "status": "ok",
                "note": gt_note,
            })
        except Exception as exc:
            print(f"[WARN] ETH3D scene '{scene}' failed (skipping, batch continues): {exc}")
            records.append({
                "scene_id": scene_id,
                "source": "eth3d",
                "scene_dir": str(scene_dir.resolve()),
                "rgb_dir": str(rgb_dir.resolve()),
                "num_views": 0,
                "num_instances": 0,
                "has_gt_cloud": False,
                "has_gt_pointmaps": False,
                "has_tri_calib": False,
                "has_instance_masks": False,
                "tags": f"eth3d;{scene}",
                "status": "failed",
                "note": f"{type(exc).__name__}: {exc}",
            })
    return records


# ---------------------------------------------------------------------------
# BOP (HOPE / YCB-V) Lightweight HuggingFace Downloader
# ---------------------------------------------------------------------------
def fetch_bop_subset(
    dataset: str,
    out_root: Path,
    max_scenes: int = 2,
    max_views: int = 8,
) -> list[dict[str, Any]]:
    """Download a lightweight subset of bop-benchmark/{hope|ycbv} from HuggingFace."""
    records: list[dict[str, Any]] = []
    repo_id = f"bop-benchmark/{dataset}"
    cache_dir = out_root / "_downloads" / f"bop_{dataset}"
    cache_dir.mkdir(parents=True, exist_ok=True)

    try:
        from huggingface_hub import HfApi, hf_hub_download  # type: ignore

        api = HfApi()
        files = api.list_repo_files(repo_id=repo_id, repo_type="dataset")
        zip_files = [f for f in files if f.endswith(".zip")]

        # Prefer smallest labeled split (val / test_bop19 / test_all) + models_eval / models
        def pick_first(patterns: list[str]) -> str | None:
            for pat in patterns:
                for zf in zip_files:
                    if pat in zf.lower():
                        return zf
            return None

        models_zip = pick_first([f"{dataset}_models_eval.zip", f"{dataset}_models.zip", "models"])
        split_zip = pick_first([
            f"{dataset}_val.zip",
            f"{dataset}_test_bop19.zip",
            f"{dataset}_test_bop24.zip",
            f"{dataset}_test_all.zip",
            "val.zip",
            "test",
        ])
        if not split_zip:
            raise FileNotFoundError(f"No val/test zip archive found in {repo_id}: {zip_files[:10]}")

        print(f"[BOP:{dataset}] Downloading {split_zip} from {repo_id} ...")
        split_local = Path(hf_hub_download(repo_id=repo_id, filename=split_zip, repo_type="dataset", local_dir=str(cache_dir)))

        models_info: dict[str, Any] = {}
        models_dir = out_root / f"bop_{dataset}" / "models"
        if models_zip:
            try:
                print(f"[BOP:{dataset}] Downloading {models_zip} ...")
                m_local = Path(hf_hub_download(repo_id=repo_id, filename=models_zip, repo_type="dataset", local_dir=str(cache_dir)))
                models_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(m_local, "r") as mz:
                    for member in mz.namelist():
                        if member.endswith("models_info.json") or member.endswith(".ply"):
                            out_p = models_dir / Path(member).name
                            if not out_p.exists():
                                out_p.write_bytes(mz.read(member))
                info_p = models_dir / "models_info.json"
                if info_p.exists():
                    models_info = json.loads(info_p.read_text(encoding="utf-8"))
            except Exception as m_exc:
                print(f"[WARN] BOP:{dataset} models fetch skipped: {m_exc}")

        # Inspect scenes inside split_local zip WITHOUT unpacking everything
        with zipfile.ZipFile(split_local, "r") as zf:
            names = zf.namelist()
            # Find scene directories containing rgb/
            scene_prefixes: dict[str, list[str]] = {}
            for nm in names:
                parts = nm.strip("/").split("/")
                if "rgb" in parts and Path(nm).suffix.lower() in IMG_EXTS:
                    r_idx = parts.index("rgb")
                    prefix = "/".join(parts[:r_idx])
                    scene_prefixes.setdefault(prefix, []).append(nm)

            chosen_prefixes = sorted(scene_prefixes.keys())[:max_scenes]
            if not chosen_prefixes:
                raise FileNotFoundError(f"No BOP scene rgb/ folders found inside {split_local}")

            for prefix in chosen_prefixes:
                scene_code = Path(prefix).name or "000000"
                scene_id = f"bop_{dataset}_{scene_code}"
                scene_dir = out_root / f"bop_{dataset}" / scene_id
                rgb_dir = scene_dir / "rgb"
                crops_dir = scene_dir / "item_crops"
                rgb_dir.mkdir(parents=True, exist_ok=True)
                crops_dir.mkdir(parents=True, exist_ok=True)

                rgb_members = sorted(scene_prefixes[prefix])
                if len(rgb_members) > max_views:
                    idxs = np.linspace(0, len(rgb_members) - 1, max_views, dtype=int)
                    rgb_members = [rgb_members[i] for i in idxs]

                def load_zip_json(rel: str) -> dict[str, Any]:
                    cand = f"{prefix}/{rel}" if prefix else rel
                    if cand in zf.namelist():
                        return json.loads(zf.read(cand).decode("utf-8"))
                    return {}

                scene_cam = load_zip_json("scene_camera.json")
                scene_gt = load_zip_json("scene_gt.json")
                scene_gt_info = load_zip_json("scene_gt_info.json")
                name_set = set(zf.namelist())

                view_names = []
                all_rgb = []
                all_masks = []
                all_pts_mm = []
                all_depth_mm = []
                all_K = []
                all_ext = []
                instances_by_id: dict[int, dict[str, Any]] = {}
                best_crop: dict[int, tuple[int, np.ndarray, tuple[int, int, int, int]]] = {}
                has_depth = False

                for v_idx, member in enumerate(rgb_members):
                    stem = Path(member).stem
                    im_id_str = str(int(stem)) if stem.isdigit() else stem
                    out_fname = f"{v_idx:04d}.jpg"
                    raw_bytes = zf.read(member)
                    tmp_p = rgb_dir / f"_tmp_{v_idx}.img"
                    tmp_p.write_bytes(raw_bytes)
                    im = Image.open(tmp_p).convert("RGB")
                    tmp_p.unlink(missing_ok=True)
                    im.save(rgb_dir / out_fname, quality=94)
                    rgb_np = np.asarray(im)
                    h, w = rgb_np.shape[:2]
                    view_names.append(out_fname)
                    all_rgb.append(rgb_np)

                    # Camera intrinsics & extrinsics
                    cam_rec = scene_cam.get(im_id_str, {})
                    K = np.array(cam_rec.get("cam_K", [500, 0, w / 2, 0, 500, h / 2, 0, 0, 1]), dtype=np.float32).reshape(3, 3)
                    depth_scale = float(cam_rec.get("depth_scale", 1.0))
                    if "cam_R_w2c" in cam_rec and "cam_t_w2c" in cam_rec:
                        R_w2c = np.array(cam_rec["cam_R_w2c"], dtype=np.float32).reshape(3, 3)
                        t_w2c = np.array(cam_rec["cam_t_w2c"], dtype=np.float32).reshape(3, 1)
                    else:
                        R_w2c = np.eye(3, dtype=np.float32)
                        t_w2c = np.zeros((3, 1), dtype=np.float32)
                    ext = np.concatenate([R_w2c, t_w2c], axis=1)
                    all_K.append(K)
                    all_ext.append(ext)

                    # Depth map -> world pointmap (mm) if present
                    d_member = f"{prefix}/depth/{stem}.png" if prefix else f"depth/{stem}.png"
                    if d_member in name_set:
                        has_depth = True
                        dtmp = scene_dir / f"_tmp_d_{v_idx}.png"
                        dtmp.write_bytes(zf.read(d_member))
                        d_raw = np.asarray(Image.open(dtmp), dtype=np.float32) * depth_scale
                        dtmp.unlink(missing_ok=True)
                        d_raw = np.where(d_raw > 1.0, d_raw, np.nan)
                        uu, vv = np.meshgrid(np.arange(w, dtype=np.float64), np.arange(h, dtype=np.float64))
                        pix = np.stack([uu, vv, np.ones_like(uu)], axis=-1).reshape(-1, 3)
                        cam_pts = (pix @ np.linalg.inv(K.astype(np.float64)).T) * d_raw.reshape(-1, 1)
                        w_pts = (cam_pts - t_w2c.reshape(1, 3)) @ R_w2c.astype(np.float64)
                        all_pts_mm.append(w_pts.reshape(h, w, 3).astype(np.float32))
                        all_depth_mm.append(d_raw.astype(np.float32))
                    else:
                        all_pts_mm.append(np.full((h, w, 3), np.nan, dtype=np.float32))
                        all_depth_mm.append(np.full((h, w), np.nan, dtype=np.float32))

                    # GT instances & visible masks
                    inst_map = np.zeros((h, w), dtype=np.int32)
                    gt_list = scene_gt.get(im_id_str, [])
                    info_list = scene_gt_info.get(im_id_str, [])
                    for g_idx, g_obj in enumerate(gt_list):
                        obj_id = int(g_obj.get("obj_id", g_idx + 1))
                        # Use unique instance ID = obj_id (or obj_id*10+dup if repeated)
                        iid = 10 + obj_id
                        info = info_list[g_idx] if g_idx < len(info_list) else {}
                        vis_fract = float(info.get("visib_fract", 1.0))
                        bbox_xywh = info.get("bbox_visib") or info.get("bbox_obj")
                        bbox_xyxy = None
                        if bbox_xywh and len(bbox_xywh) == 4 and bbox_xywh[2] > 2 and bbox_xywh[3] > 2:
                            x0, y0, bw, bh = [int(round(v)) for v in bbox_xywh]
                            bbox_xyxy = [max(0, x0), max(0, y0), min(w, x0 + bw), min(h, y0 + bh)]

                        # Load visible mask png if present
                        m_member = f"{prefix}/mask_visib/{stem}_{g_idx:06d}.png" if prefix else f"mask_visib/{stem}_{g_idx:06d}.png"
                        pix_cnt = 0
                        if m_member in name_set:
                            mtmp = scene_dir / f"_tmp_m_{v_idx}_{g_idx}.png"
                            mtmp.write_bytes(zf.read(m_member))
                            m_img = np.asarray(Image.open(mtmp)) > 0
                            mtmp.unlink(missing_ok=True)
                            if m_img.ndim == 3:
                                m_img = m_img[..., 0]
                            inst_map[m_img] = iid
                            pix_cnt = int(m_img.sum())
                        elif bbox_xyxy is not None and vis_fract > 0.1:
                            x0, y0, x1, y1 = bbox_xyxy
                            inst_map[y0:y1, x0:x1] = iid
                            pix_cnt = max(0, (x1 - x0) * (y1 - y0))

                        minfo = models_info.get(str(obj_id), {})
                        gt_dims = [
                            round(float(minfo.get("size_x", 0.0)), 2),
                            round(float(minfo.get("size_y", 0.0)), 2),
                            round(float(minfo.get("size_z", 0.0)), 2),
                        ]
                        rec = instances_by_id.setdefault(iid, {
                            "instance_id": iid,
                            "bop_obj_id": obj_id,
                            "name": f"{dataset}_obj_{obj_id:02d}",
                            "category": "grocery_item",
                            "shape": "object",
                            "gt_dims_mm": gt_dims,
                            "per_view_bboxes": {},
                        })
                        rec["per_view_bboxes"][out_fname] = {
                            "bbox_xyxy": bbox_xyxy if vis_fract > 0.05 else None,
                            "pixels": pix_cnt,
                            "visib_fract": round(vis_fract, 3),
                        }
                        if bbox_xyxy is not None and pix_cnt > 100:
                            prev = best_crop.get(iid)
                            if prev is None or pix_cnt > prev[0]:
                                best_crop[iid] = (pix_cnt, rgb_np, tuple(bbox_xyxy))
                    all_masks.append(inst_map)

                # Save item crops
                for iid, (_, rgb_b, (x0, y0, x1, y1)) in best_crop.items():
                    h_b, w_b = rgb_b.shape[:2]
                    crop_p = crops_dir / f"{scene_id}_id{iid}.jpg"
                    Image.fromarray(rgb_b[max(0, y0 - 8):min(h_b, y1 + 8), max(0, x0 - 8):min(w_b, x1 + 8)]).save(crop_p, quality=93)
                    instances_by_id[iid]["crop_path"] = str(crop_p.relative_to(scene_dir)).replace("\\", "/")

                has_masks = any((m > 0).any() for m in all_masks)
                if has_depth or has_masks:
                    np.savez_compressed(
                        scene_dir / "gt_pointmaps.npz",
                        world_points=np.stack(all_pts_mm, axis=0),
                        depth_mm=np.stack(all_depth_mm, axis=0),
                        instance_masks=np.stack(all_masks, axis=0),
                        intrinsics=np.stack(all_K, axis=0),
                        extrinsics_w2c=np.stack(all_ext, axis=0),
                        image_names=np.array(view_names),
                    )

                has_gt_cloud = False
                if has_depth:
                    wp_stack = np.stack(all_pts_mm, axis=0)
                    rgb_stack = np.stack(all_rgb, axis=0)
                    fin = np.isfinite(wp_stack).all(axis=-1)
                    pts_v = wp_stack[fin]
                    rgb_v = rgb_stack[fin]
                    if len(pts_v) > 60000:
                        sel = np.linspace(0, len(pts_v) - 1, 60000, dtype=int)
                        pts_v, rgb_v = pts_v[sel], rgb_v[sel]
                    if len(pts_v) > 500:
                        write_ply_ascii(scene_dir / "gt_cloud.ply", pts_v, rgb_v)
                        has_gt_cloud = True

                meta = {
                    "scene_id": scene_id,
                    "source": f"bop_{dataset}",
                    "units": "mm",
                    "num_views": len(view_names),
                    "view_names": view_names,
                    "tags": [f"bop_{dataset}", "real_objects", scene_code],
                    "instances": list(instances_by_id.values()),
                    "has_gt_pointmaps": has_depth,
                    "has_gt_cloud": has_gt_cloud,
                    "has_tri_calib": False,
                    "has_instance_masks": has_masks,
                }
                (scene_dir / "gt_metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
                make_contact_sheet(all_rgb[:4], [f"{scene_id} {n}" for n in view_names[:4]], scene_dir / "preview_grid.png", cols=4)

                records.append({
                    "scene_id": scene_id,
                    "source": f"bop_{dataset}",
                    "scene_dir": str(scene_dir.resolve()),
                    "rgb_dir": str(rgb_dir.resolve()),
                    "num_views": len(view_names),
                    "num_instances": len(instances_by_id),
                    "has_gt_cloud": has_gt_cloud,
                    "has_gt_pointmaps": has_depth,
                    "has_tri_calib": False,
                    "has_instance_masks": has_masks,
                    "tags": f"bop_{dataset};{scene_code}",
                    "status": "ok",
                    "note": f"split={split_zip}, objs={len(instances_by_id)}",
                })
    except Exception as exc:
        print(f"[WARN] BOP '{dataset}' fetch failed (skipping, batch continues): {exc}")
        records.append({
            "scene_id": f"bop_{dataset}",
            "source": f"bop_{dataset}",
            "scene_dir": str((out_root / f"bop_{dataset}").resolve()),
            "rgb_dir": "",
            "num_views": 0,
            "num_instances": 0,
            "has_gt_cloud": False,
            "has_gt_pointmaps": False,
            "has_tri_calib": False,
            "has_instance_masks": False,
            "tags": f"bop_{dataset}",
            "status": "failed",
            "note": f"{type(exc).__name__}: {exc}",
        })
    return records


# ---------------------------------------------------------------------------
# Main CLI
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(
        description="Fetch lightweight public benchmarks (ETH3D / BOP-HOPE / YCB-V) and generate procedural MARS cabinet stress suite."
    )
    ap.add_argument("--out-dir", required=True, help="Output root directory for standardized benchmarks")
    ap.add_argument(
        "--sources",
        default="synthetic,eth3d,bop_hope",
        help="Comma-separated sources: synthetic,eth3d,bop_hope,bop_ycbv (default: synthetic,eth3d,bop_hope)",
    )
    ap.add_argument("--smoke-test", action="store_true", help="Fast lightweight mode (3 synthetic scenes @ 320x240)")
    ap.add_argument("--syn-width", type=int, default=640, help="Synthetic render width (default 640; smoke-test uses 320)")
    ap.add_argument("--syn-height", type=int, default=480, help="Synthetic render height (default 480; smoke-test uses 240)")
    ap.add_argument("--eth3d-scenes", default="office,delivery_area", help="ETH3D scenes to fetch")
    ap.add_argument("--eth3d-no-gt", action="store_true", help="Skip ETH3D laser scan GT archives")
    ap.add_argument("--bop-max-scenes", type=int, default=2, help="Max BOP scenes per dataset")
    ap.add_argument("--max-views", type=int, default=8, help="Max views per downloaded public scene")
    ap.add_argument("--timeout", type=int, default=180, help="HTTP download timeout in seconds")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    syn_w = 320 if args.smoke_test else args.syn_width
    syn_h = 240 if args.smoke_test else args.syn_height

    t0 = time.perf_counter()
    all_records: list[dict[str, Any]] = []

    if "synthetic" in sources:
        specs = default_synthetic_specs(smoke_test=args.smoke_test)
        print(f"=== [1/3] Generating {len(specs)} procedural cabinet stress scenes ({syn_w}x{syn_h}) ===")
        for spec in specs:
            try:
                rec = generate_synthetic_scene(spec, out_dir, syn_w, syn_h)
                all_records.append(rec)
                print(f"  [OK] {spec.scene_id:<26} | {rec['num_views']}v | items={rec['num_instances']} | tags={rec['tags']}")
            except Exception as exc:
                print(f"  [FAIL] {spec.scene_id}: {exc}")
                traceback.print_exc()
                all_records.append({
                    "scene_id": spec.scene_id,
                    "source": "synthetic_cabinet",
                    "scene_dir": "",
                    "rgb_dir": "",
                    "num_views": 0,
                    "num_instances": 0,
                    "has_gt_cloud": False,
                    "has_gt_pointmaps": False,
                    "has_tri_calib": False,
                    "has_instance_masks": False,
                    "tags": ";".join(spec.tags),
                    "status": "failed",
                    "note": f"{type(exc).__name__}: {exc}",
                })

    if "eth3d" in sources:
        eth_list = [s.strip() for s in args.eth3d_scenes.split(",") if s.strip()]
        print(f"=== [2/3] Fetching ETH3D scenes: {eth_list} ===")
        all_records.extend(fetch_eth3d_scenes(
            eth_list, out_dir, max_views=args.max_views, with_gt_scan=not args.eth3d_no_gt, timeout_sec=args.timeout
        ))

    if "bop_hope" in sources:
        print("=== [3/3] Fetching BOP-HOPE lightweight subset ===")
        all_records.extend(fetch_bop_subset("hope", out_dir, max_scenes=args.bop_max_scenes, max_views=args.max_views))

    if "bop_ycbv" in sources:
        print("=== [Extra] Fetching BOP-YCBV lightweight subset ===")
        all_records.extend(fetch_bop_subset("ycbv", out_dir, max_scenes=args.bop_max_scenes, max_views=args.max_views))

    # Build overview montage across all OK scenes (first frame of each scene)
    overview_imgs = []
    overview_titles = []
    for rec in all_records:
        if rec["status"] != "ok":
            continue
        first_imgs = sorted(Path(rec["rgb_dir"]).glob("*.jpg"))
        if first_imgs:
            overview_imgs.append(np.asarray(Image.open(first_imgs[0]).convert("RGB")))
            overview_titles.append(f"{rec['scene_id']} ({rec['num_views']}v)")
    if overview_imgs:
        make_contact_sheet(overview_imgs, overview_titles, out_dir / "benchmark_overview.png", cols=4)

    # Save manifest JSON + summary CSV
    elapsed = round(time.perf_counter() - t0, 2)
    manifest = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "elapsed_sec": elapsed,
        "smoke_test": args.smoke_test,
        "tri_calib_gt_mm": TRI_CALIB_MM,
        "scenes": all_records,
    }
    (out_dir / "benchmark_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    csv_fields = [
        "scene_id", "source", "num_views", "num_instances",
        "has_gt_cloud", "has_gt_pointmaps", "has_tri_calib", "has_instance_masks",
        "tags", "status", "note", "scene_dir", "rgb_dir",
    ]
    with (out_dir / "fetch_summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=csv_fields)
        w.writeheader()
        for r in all_records:
            w.writerow({k: r.get(k, "") for k in csv_fields})

    n_ok = sum(1 for r in all_records if r["status"] == "ok")
    print(f"\n[DONE] Prepared {n_ok}/{len(all_records)} scenes in {elapsed}s -> {out_dir}")
    print(f"       Manifest: {out_dir / 'benchmark_manifest.json'}")
    print(f"       Summary : {out_dir / 'fetch_summary.csv'}")


if __name__ == "__main__":
    main()
