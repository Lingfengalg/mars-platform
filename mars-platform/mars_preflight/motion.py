"""独立的毫米几何和离散步骤回放；不依赖规划器的网格、碰撞判定或完成标志。"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from functools import cached_property
from math import cos, radians, sin

from mars_core.poly import part_gap, placed_parts, polygon_gap, swept_parts
from mars_core.schemas import MoveStep

EPS = 1e-6  # 仅吸收数值舍入噪声，不给规划的毫米误差放宽阈值。
Vec = tuple[float, float, float]


@dataclass(frozen=True)
class Box:
    comp: str
    lo: Vec
    hi: Vec
    yaw: float
    parts: tuple = ()

    @classmethod
    def at(cls, comp: str, center: Vec, dims: Vec, yaw: float = 0, envelope=None) -> Box:
        """外尺寸仅用于边界、快速排除和兼容无模型的旧记录；有轮廓时再作部件级检查。"""
        c, s = abs(cos(radians(yaw))), abs(sin(radians(yaw)))
        w, d, h = dims
        half = ((w * c + d * s) / 2, (w * s + d * c) / 2, h / 2)
        return cls(comp, tuple(x - r for x, r in zip(center, half)),
                   tuple(x + r for x, r in zip(center, half)), yaw % 360,
                   placed_parts(envelope, center, yaw) if envelope else ())

    @cached_property
    def extraction(self):
        return swept_parts(self.parts, (0., -self.hi[1]))

    @property
    def center(self):
        return tuple((a + b)/2 for a, b in zip(self.lo, self.hi))

    def contact_above(self, other: Box) -> bool:
        if not self.overlaps(other, (0, 1)) or abs(self.hi[2] - other.lo[2]) > EPS:
            return False
        if not self.parts or not other.parts:
            return True
        return any(abs(z1 - other_z0) <= EPS and polygon_gap(xy, other_xy) < -EPS
                   for xy, _, z1 in self.parts for other_xy, other_z0, _ in other.parts)

    def same_pose(self, other: Box) -> bool:
        return self.comp == other.comp and all(
            abs(a - b) <= EPS for a, b in zip(self.lo + self.hi, other.lo + other.hi)
        ) and abs((self.yaw - other.yaw + 180) % 360 - 180) <= EPS

    def separation(self, other: Box, axis: int) -> float:
        return max(self.lo[axis] - other.hi[axis], other.lo[axis] - self.hi[axis])

    def overlaps(self, other: Box, axes=(0, 1, 2)) -> bool:
        return self.comp == other.comp and all(self.separation(other, a) < -EPS for a in axes)

    def supports(self, top: Box) -> bool:
        return (self.comp == top.comp and abs(top.lo[2] - self.hi[2]) <= EPS
                and all(self.lo[a] <= top.lo[a] + EPS and top.hi[a] <= self.hi[a] + EPS for a in (0, 1)))


Layout = dict[str, Box]


def blockers(key: str, box: Box, layout: Layout) -> list[str]:
    """从柜口沿 +Y 直放或沿 −Y 直取。承载上件时也需先移走上件。"""
    return sorted(k for k, b in layout.items() if k != key and (
        (box.overlaps(b, (0, 2)) and b.lo[1] < box.hi[1] - EPS
         and (not box.parts or not b.parts or part_gap(box.extraction, b.parts) < -EPS))
        or box.contact_above(b)
    ))


def simulate(initial: Layout, goal: Layout, fixed: set[str], supports: dict[str, str],
             steps: list[MoveStep], slots: int) -> dict:
    """只推进合法前缀；遇到非法步骤保留当时状态。动作取放均以目标位置为准，不解析描述文案。"""
    current = initial.copy()
    buffer = set()
    peak = actions = 0
    failures = []
    for i, step in enumerate(steps, 1):
        key, op = step.item_id, step.action
        error = None
        blocked_by = []
        if step.step_no != i or key not in goal or key not in initial:
            error = "INVALID_STEP"
        elif op == "keep_fixed":
            if key in fixed and current[key].same_pose(goal[key]):
                continue
            error = "FALSE_KEEP"
        elif key in fixed:
            error = "FIXED_ACTION"
        elif (op == "place_from_buffer") != (key in buffer):
            error = "BUFFER_STATE"
        elif op != "place_from_buffer" and (blocked_by := blockers(key, current[key], current)):
            error = "PICK_BLOCKED"
        elif op == "move_to_buffer":
            if len(buffer) >= slots:
                error = "BUFFER_CAPACITY"
            else:
                buffer.add(key)
                del current[key]
                peak = max(peak, len(buffer))
        elif (blocked_by := blockers(key, goal[key], current)):
            error = "PLACE_BLOCKED"
        elif key in supports and (supports[key] not in current or supports[key] not in goal
                                  or not current[supports[key]].same_pose(goal[supports[key]])
                                  or not current[supports[key]].supports(goal[key])):
            error = "MISSING_SUPPORT"
        else:
            buffer.discard(key)
            current[key] = goal[key]
        if error:
            failures.append(dict(code=error, step=i, item=key, blocked_by=blocked_by))
            break
        actions += 1
    replay_complete = not failures
    if buffer:
        failures.append(dict(code="BUFFER_NOT_EMPTY", items=sorted(buffer)))
    unfinished = sorted(k for k in initial if k not in goal or k not in current or not current[k].same_pose(goal[k]))
    if unfinished:
        failures.append(dict(code="FINAL_MISMATCH", items=unfinished))
    return {"actions_completed": actions, "buffer_peak": peak, "replay_complete": replay_complete, "failures": failures}


def search_order(initial: Layout, goal: Layout, fixed: set[str], slots: int,
                 supports: dict[str, str] | None = None) -> list[tuple[str, str]] | None:
    """小场景的研究对照。BFS 在 原位→[暂存]→目标 的有限模型中最小化动作数。"""
    if len(initial) > 8 or initial.keys() != goal.keys():
        raise ValueError("顺序搜索只支持完整的至多 8 件场景")
    if any(not initial[k].same_pose(goal[k]) for k in fixed):
        return None
    keys = sorted(initial)
    # 即便物品原位等于目标，也允许它暂时让路，而不是把它当固定件。
    start = (0,) * len(keys)
    queue = deque([(start, [])])
    visited = {start}
    while queue:
        state, path = queue.popleft()
        layout = {k: (initial if s == 0 else goal)[k] for k, s in zip(keys, state) if s != 1}
        if all(k in layout and layout[k].same_pose(goal[k]) for k in keys):
            return path
        for i, k in enumerate(keys):
            if k in fixed or state[i] == 2 or (state[i] == 0 and blockers(k, initial[k], layout)):
                continue
            choices = []
            base = (supports or {}).get(k)
            ready = base is None or (base in layout and layout[base].same_pose(goal[base])
                                     and layout[base].supports(goal[k]))
            if ready and not blockers(k, goal[k], layout) and (state[i] or not initial[k].same_pose(goal[k])):
                choices.append((2, "place_from_buffer" if state[i] == 1 else "place_direct"))
            if state[i] == 0 and state.count(1) < slots:
                choices.append((1, "move_to_buffer"))
            for next_state, op in choices:
                updated = state[:i] + (next_state,) + state[i + 1:]
                if updated not in visited:
                    visited.add(updated)
                    queue.append((updated, path + [(op, k)]))
    return None
