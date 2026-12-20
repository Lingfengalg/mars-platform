"""从 mars-platform/ 运行 python -m mars_preflight --help。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .evidence import FirstPiece, GroundTruth, Prediction, evaluate, freeze, inspect_marker, manual


def _unique(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("JSON 出现重复键")
        data[key] = value
    return data


def _invalid(token):
    raise ValueError("JSON 不允许非有限数")


def read(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique, parse_constant=_invalid)
    if not isinstance(data, dict):
        raise ValueError("JSON 顶层必须是对象")
    return data


def dispatch(args):
    if args.mode == "marker":
        return inspect_marker(FirstPiece.model_validate(read(args.input)))
    if args.mode == "manual":
        return manual(read(args.input))
    if args.mode == "freeze":
        return freeze(Prediction.model_validate(read(args.input)))
    if args.mode == "replay":
        from .replay import replay

        return replay(args.run_dir, fit=args.fit, erode_px=args.erode_px)
    if args.mode == "evaluate":
        return evaluate(read(args.snapshot), GroundTruth.model_validate(read(args.truth)))
    if args.mode == "audit":
        from mars_core.schemas import SceneState
        from .audit import audit

        raw = json.dumps(read(args.input), allow_nan=False)
        scene = SceneState.model_validate_json(raw, strict=True)
        return audit(scene, gap_mm=args.gap_mm, lid_mm=args.lid_mm, slots=args.slots, search=args.search_order)
    raise ValueError("未知模式")


def main(argv=None):
    parser = argparse.ArgumentParser(description="MARS 独立预检：只读输入，不访问业务库，不发布执行指令。")
    sub = parser.add_subparsers(dest="mode", required=True)
    for mode, help_text in (
        ("marker", "三臂首件复测：冷却、翘曲、刻槽和三轴各三次读数"),
        ("manual", "清点旧版登记表，不评分"),
        ("freeze", "冻结外部预测；不接受验算数据"),
        ("replay", "只回放仓内两组八视角合成点图及真值掩码"),
        ("evaluate", "独立真值与冻结预测比对"),
        ("audit", "复核已有 SceneState JSON 中的布局和搬移步骤"),
    ):
        p = sub.add_parser(mode, help=help_text, description=help_text)
        p.add_argument("--out", type=Path, help="写入新 JSON，不覆盖已有文件；默认标准输出")
        if mode == "replay":
            p.add_argument("--run-dir", type=Path, required=True)
            p.add_argument("--fit", choices=["app", "lab"], default="app")
            p.add_argument("--erode-px", type=int, choices=[1, 2], default=2)
        elif mode == "evaluate":
            p.add_argument("--snapshot", type=Path, required=True)
            p.add_argument("--truth", type=Path, required=True)
        else:
            p.add_argument("--input", type=Path, required=True)
        if mode == "audit":
            p.add_argument("--gap-mm", type=float, required=True, help="同层物品之间的最小水平间距")
            p.add_argument("--lid-mm", type=float, required=True, help="翻盖物品默认顶部净空")
            p.add_argument("--slots", type=int, required=True, help="暂存区同时可容纳的件数")
            p.add_argument("--search-order", action="store_true", help="仅对至多 8 件的合规平放布局搜索动作对照")
    args = parser.parse_args(argv)
    try:
        report = dispatch(args)
        text = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        if args.out is None:
            sys.stdout.write(text)
        else:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8", newline="\n") as f:
                f.write(text)
        return int(report.get("status") in ("BLOCKED", "NEEDS_REVIEW", "RECHECK"))
    except ValidationError as exc:
        # 不回显整份场景、借用人、照片路径或错误输入值。
        problem = exc.errors(include_input=False, include_url=False)[0]
        parser.error(f"契约不符：{'.'.join(map(str, problem['loc']))} ({problem['type']})")
    except FileExistsError:
        parser.error("输出已存在，不覆盖。请指定新文件名")
    except OSError:
        parser.error("输入无法读取或输出不可写，请检查路径与权限")
    except (ValueError, RuntimeError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
