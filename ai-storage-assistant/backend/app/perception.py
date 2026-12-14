"""Perception & 3D reconstruction adapter interface (Directions A & B).

Connects multi-view VGGT geometry recovery + SAM 3 instance masks + vocabulary-constrained
classification to the integer-millimetre domain contract, while providing TidyBot-adapted
helper algorithms (static ignore-region filtering & 2D mask principal-axis orientation).
"""

import math

from .geometry import fits, footprint, overlaps
from .models import (
    Item,
    PerceptionCandidate,
    PerceptionCandidateResponse,
    PerceptionSimulateRequest,
    Placement,
    Scene,
    Shelf,
    Size,
)


def estimate_mask_principal_axis_deg(
    points_xy: list[tuple[float, float]],
) -> tuple[float, float, int]:
    """TidyBot `get_grasp` (server/demo.py#L28-L44) adapted for 2D mask points:
    computes centroid and principal orientation angle in degrees via second-order central moments.
    """
    if not points_xy:
        return 0.0, 0.0, 0
    n = float(len(points_xy))
    cx = sum(p[0] for p in points_xy) / n
    cy = sum(p[1] for p in points_xy) / n
    mu20 = sum((p[0] - cx) ** 2 for p in points_xy) / n
    mu02 = sum((p[1] - cy) ** 2 for p in points_xy) / n
    mu11 = sum((p[0] - cx) * (p[1] - cy) for p in points_xy) / n
    theta_rad = 0.5 * math.atan2(2.0 * mu11, mu20 - mu02)
    deg = round(math.degrees(theta_rad)) % 180
    return cx, cy, deg


def build_static_ignore_regions(scene: Scene) -> list[str]:
    """TidyBot `filter_detection_output` (server/demo.py#L88-L191) adapted for MARS:
    lists known shelf structures and immobile locked items to exclude from foreground detection.
    """
    regions = [f"层板结构:{s.id}({s.name},{s.size.width}x{s.size.depth}mm)" for s in scene.shelves]
    for item in scene.items:
        if item.status == "stored" and not item.movable:
            p = item.placement
            regions.append(f"锁定物品:{item.id}({item.name}@{p.shelf_id}:x={p.x},y={p.y})")
    return regions


def _find_free_slot(
    size: Size,
    clearance_mm: int,
    shelves: list[Shelf],
    placed_items: list[Item],
) -> Placement:
    probe = Item(
        id="__probe__",
        name="probe",
        category="数码",
        size=size,
        placement=Placement(shelf_id=shelves[0].id, column=0, x=0, y=0),
        clearance_above_mm=clearance_mm,
    )
    for shelf in shelves:
        for col in range(shelf.columns):
            xs, ys = {0}, {0}
            for other in placed_items:
                if other.placement.shelf_id == shelf.id and other.placement.column == col:
                    w, d = footprint(other, other.placement)
                    xs.add(other.placement.x + w)
                    ys.add(other.placement.y + d)
            for y in sorted(ys):
                for x in sorted(xs):
                    pos = Placement(shelf_id=shelf.id, column=col, x=x, y=y, rotated=False)
                    if fits(probe, pos, shelf) and not any(
                        overlaps(probe, pos, other, other.placement) for other in placed_items
                    ):
                        return pos
    return Placement(shelf_id=shelves[0].id, column=0, x=0, y=0)


def simulate_perception_candidates(
    scene: Scene, request: PerceptionSimulateRequest
) -> PerceptionCandidateResponse:
    """Return structured visual candidates for testing the photo->candidate->confirm pipeline."""
    existing_ids = {i.id for i in scene.items}
    vocab = sorted({i.category for i in scene.items} | {"数码", "工具", "学习", "生活"})
    ignored = build_static_ignore_regions(scene)
    virtual_placed = [i.model_copy(deep=True) for i in scene.items if i.status == "stored"]

    def make_cand(
        base_id: str,
        name: str,
        cat: str,
        size: Size,
        movable: bool,
        freq: str,
        clearance: int,
        conf: float,
        notes: str,
    ) -> PerceptionCandidate:
        cid = base_id if base_id not in existing_ids else f"{base_id}-{len(existing_ids) + 1}"
        existing_ids.add(cid)
        slot = _find_free_slot(size, clearance, scene.shelves, virtual_placed)
        virtual_placed.append(
            Item(
                id=cid,
                name=name,
                category=cat,
                size=size,
                placement=slot,
                movable=movable,
                clearance_above_mm=clearance,
            )
        )
        return PerceptionCandidate(
            candidate_id=cid,
            name=name,
            suggested_category=cat,
            size=size,
            suggested_placement=slot,
            movable=movable,
            usage_freq=freq,  # type: ignore[arg-type]
            clearance_above_mm=clearance,
            confidence=conf,
            measurement_source="visual_est",
            pose_yaw_deg=0,
            notes=notes,
        )

    if request.preset == "desk_three_items":
        raw_candidates = [
            make_cand(
                "router",
                "固定路由器",
                "数码",
                Size(width=180, depth=140, height=140),
                False,
                "low",
                0,
                0.96,
                "检测到背部线缆连接，建议设为固定不移动（IMMOBILE）",
            ),
            make_cand(
                "toolbox",
                "常开翻盖工具盒",
                "生活",
                Size(width=220, depth=160, height=120),
                True,
                "medium",
                140,
                0.93,
                "检测到顶部铰链翻盖结构，建议预留 140 mm 开盖活动空间",
            ),
            make_cand(
                "daily_earphones",
                "高频头戴耳机",
                "数码",
                Size(width=160, depth=140, height=90),
                True,
                "high",
                0,
                0.95,
                "依据词表收敛归入数码类，高频使用建议排布于前排 y=0 附近",
            ),
        ]
    else:
        raw_candidates = [
            make_cand(
                f"notebook-{len(existing_ids) + 1}",
                "实验记录本",
                "学习",
                Size(width=140, depth=180, height=35),
                True,
                "high",
                0,
                0.91,
                "通过 A4 标定边推算尺寸，待用户确认后入库",
            )
        ]

    return PerceptionCandidateResponse(
        provider="vggt-sam3-adapter-stub (synthetic candidate preview)",
        calibrated=True,
        calibration_edge_mm=request.calibration_edge_mm,
        extracted_categories=vocab,
        ignored_static_regions=ignored,
        candidates=raw_candidates,
    )
