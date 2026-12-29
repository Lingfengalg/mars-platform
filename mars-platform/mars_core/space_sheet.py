"""人工盘点清单：显式毫米与克，父子按行号关联。先在独立副本复核，整批提交或整批放弃。"""

import csv
from hashlib import sha256
from io import StringIO
from math import isfinite
import re
from typing import get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .catalog import NewObject, build_object
from .schemas import Profile
from .space_geometry import FLOOR
from .space_planner import PLAN_SCHEMA, compute_space_plan
from .spaces import verify_location
from .support import PLATFORMS

HEAD = ("编号", "名称", "造型", "宽mm", "深mm", "高mm", "中心Xmm", "中心Ymm", "转角度",
        "承托编号", "自重g", "承重上限g", "分组", "角色")
SHELF_HEAD = (*HEAD, "下层上限g", "中层上限g")
MEASURE_HEAD = (*SHELF_HEAD, "下层面高mm", "中层面高mm", "等板厚mm", "顶面留空", "正面留空mm")
GROUP_HEAD = (*MEASURE_HEAD, "顶面用途", "中层用途", "下层用途")
ROLE = {"": None, "物品": "object", "家具": "furniture", "重型家具": "furniture", "固定障碍": "obstacle"}
COLORS = ("#327F82", "#BB6B43", "#627F9D", "#AD8245", "#6D885D", "#97544A", "#566D78")
MAX_ROWS = 120
MAX_STORED = 160


class Sheet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=150_000)
    preview_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    confirmed: bool = Field(default=False, strict=True)


def number(row, name, *, optional=False):
    raw = row[name]
    if not raw and optional:
        return None
    # 不解释算式、混用单位或根据量级猜测小数点。
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", raw):
        raise ValueError(f"{name} 须填写十进制数字，不附带单位")
    value = float(raw)
    if not isfinite(value) or abs(value) > 1e8:
        raise ValueError(f"{name} 超出可登记范围")
    return value


def _rows(source):
    text = source.lstrip("\ufeff").strip("\r\n")
    if not text:
        raise ValueError("请先粘贴含单位的表头和物品行")
    sep = "\t" if "\t" in text.partition("\n")[0] else ","
    result = {}
    try:
        reader = csv.reader(StringIO(text, newline=""), delimiter=sep, strict=True)
        columns = tuple(v.strip() for v in next(reader))
        if columns not in (HEAD, SHELF_HEAD, MEASURE_HEAD, GROUP_HEAD):
            raise ValueError("表头或单位不匹配，请按示例保留列名和顺序")
        for values in reader:
            rowno = reader.line_num
            if not any(v.strip() for v in values):
                continue
            if len(result) >= MAX_ROWS:
                raise ValueError(f"一次最多 {MAX_ROWS} 行")
            if len(values) != len(columns):
                raise ValueError(f"第 {rowno} 行：需要 {len(columns)} 列，空值也须保留分隔符")
            if any(any(ord(c) < 32 for c in v) for v in values):
                raise ValueError(f"第 {rowno} 行：单元格内请勿换行或使用控制符")
            row = dict(zip(columns, (v.strip() for v in values)))
            ref = row["编号"]
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", ref) or ref in result or ref == FLOOR:
                raise ValueError(f"第 {rowno} 行：编号必须唯一，只使用字母、数字、短横线或下划线")
            result[ref] = rowno, row
    except (csv.Error, StopIteration):
        raise ValueError("无法解析，请检查 CSV 引号、分隔符和表头") from None
    if not result:
        raise ValueError("表头下至少需要一件物品")
    return result


def _item(scene, row, parent, level, key, colors):
    kind, role = row["造型"], row["角色"]
    if kind not in get_args(Profile):
        raise ValueError("造型代码无效，请参照造型对照表；直接模型请单独导入")
    if role not in ROLE:
        raise ValueError("角色应为空、物品、家具、重型家具或固定障碍")
    load = number(row, "承重上限g", optional=True)
    if load and (kind not in PLATFORMS or role == "固定障碍"):
        raise ValueError("该造型或角色不能承重，上限请留空或填 0")
    color = colors.setdefault(row["分组"] or kind, COLORS[len(colors) % len(COLORS)])
    limits = {k: number(row, col) for k, col in (("lower", "下层上限g"), ("middle", "中层上限g"))
              if row.get(col)}
    rack = None
    columns = MEASURE_HEAD[16:19]
    if any(row.get(col) for col in columns):
        if not all(row.get(col) for col in columns):
            raise ValueError("请填齐下层面高、中层面高、等板厚，或三项全部留空")
        rack = {k: number(row, col) for k, col in zip(("lower_mm", "middle_mm", "board_mm"), columns)}
    if row.get("顶面留空", "") not in ("", "是", "否"):
        raise ValueError("顶面留空填是、否或留空")
    body = NewObject(
        rack_mm=rack, reserve_top=row.get("顶面留空") == "是",
        front_clearance_mm=number(row, "正面留空mm") if row.get("正面留空mm") else 0,
        level_groups={k: row[col] for k, col in zip(("top", "middle", "lower"), GROUP_HEAD[-3:]) if row.get(col)},
        support_level=level, shelf_limits_g=limits,
        name=row["名称"], role=ROLE[role], comp_id=parent, group=row["分组"] or None, color_hex=color,
        profile=kind, dims_mm=tuple(number(row, name) for name in HEAD[3:6]),
        center_xy_mm=(number(row, "中心Xmm"), number(row, "中心Ymm")), yaw_deg=number(row, "转角度"),
        weight_g=number(row, "自重g", optional=True), max_load_g=load, support_verified=bool(load),
    )
    it = build_object(scene, body, key)
    if role == "重型家具":
        it.geometry.weight_class = "heavy"
    # 预览按整批核对后的结果试算；未经明确确认的副本永不写库。
    it.review_status = "confirmed"
    return it


def prepare(scene, source):
    if not scene.space:
        raise ValueError("仅开放空间支持地面盘点清单")
    rows = _rows(source)
    existing = {it.item_id for it in scene.items if it.inventory_status == "stored"}
    if len(existing) + len(rows) > MAX_STORED:
        raise ValueError(f"批量导入后在场物品不能超过 {MAX_STORED} 件，请分区建档")
    candidate = scene.model_copy(update={"items": list(scene.items)})
    digest = sha256(f"{PLAN_SCHEMA}\0{scene.scene_id}\0{scene.revision}\0{source}".encode("utf-8")).hexdigest()
    created, colors = {}, {}
    pending = dict(rows)
    while pending:
        done = []
        for ref, (lineno, row) in pending.items():
            parent, _, tier = row["承托编号"].partition(":")
            level = {"": "top", "顶面": "top", "下层": "lower", "中层": "middle"}.get(tier)
            if not level:
                raise ValueError(f"第 {lineno} 行：层板请填 编号:中层 或 编号:下层")
            if parent in {"地面", FLOOR}:
                parent = FLOOR
            elif parent.startswith("@") and parent[1:] in existing:
                parent = parent[1:]
            elif parent in created:
                parent = created[parent].item_id
            elif parent in pending:
                continue
            else:
                raise ValueError(f"第 {lineno} 行：承托编号不存在；请填地面、表内编号或在场物品的 @编号")
            key = f"list_{digest[:12]}_{lineno}"
            try:
                it = _item(candidate, row, parent, level, key, colors)
            except ValidationError as exc:
                field = exc.errors(include_input=False)[0]["loc"][0]
                label = {"name": "名称", "group": "分组", "dims_mm": "宽深高",
                         "center_xy_mm": "中心坐标", "weight_g": "自重", "max_load_g": "承重上限"}.get(field, field)
                raise ValueError(f"第 {lineno} 行：{label} 为空或超出范围") from None
            except ValueError as exc:
                raise ValueError(f"第 {lineno} 行：{exc}") from exc
            candidate.items.append(it)
            created[ref] = it
            done.append(ref)
        if not done:
            raise ValueError("承托成环，请检查编号：" + "、".join(list(pending)[:6]))
        for ref in done:
            del pending[ref]

    keys = [it.item_id for it in created.values()]
    verify_location(candidate, keys)
    if candidate.input_kind != "manual":
        candidate.input_kind = "mixed"
    candidate.plan = compute_space_plan(candidate, candidate.plan)
    audit = candidate.plan.audit
    summary = []
    for ref in rows:
        it = created[ref]
        g, k = it.geometry, it.item_id
        info = audit["support"][k]
        summary.append({
            "ref": ref, "name": it.attributes.name.value, "profile": g.profile, "role": it.role,
            "group": audit["guide"][k]["group"], "center_mm": g.center_before_mm, "dims_mm": g.dims_mm,
            "yaw_deg": g.yaw_deg, "locked": k in audit["fixed"], "weight_g": it.weight_g,
            "rack_mm": g.rack_mm.model_dump() if g.rack_mm else None, "front_clearance_mm": g.front_clearance_mm,
            "usable_levels": info["usable_levels"], "level_groups": it.level_groups,
            "max_load_g": it.max_load_g, "support": info["status"], "shelf_limits_g": it.shelf_limits_g,
            "from": audit["guide"][k]["from"], "to": audit["guide"][k]["to"],
            "color": g.color_hex, "parts": [part["xy"] for part in audit["envelopes"][k]["parts"]],
        })
    return candidate, {
        "preview_id": digest, "rows": summary, "total": len(candidate.plan.placements),
        "status": audit["status"], "moves": len(candidate.plan.move_steps),
        "issues": [i["detail"] for i in (audit["failures"] + audit["before_issues"]) if not i.get("clearable")],
        "retained": len(audit["retained"]), "metrics": audit["metrics"],
    }
