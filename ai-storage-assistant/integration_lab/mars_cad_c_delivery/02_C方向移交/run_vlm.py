# -*- coding: utf-8 -*-
r"""
MARS · C 方向（多模态识别与物理属性）最小运行脚本
=================================================
作用：把一张（或几张）照片送给视觉语言模型，要求它按 schema 输出结构化属性，
      并把原始返回 + 解析结果 + 耗时 全部存盘，方便判对错和写周报。

怎么用（Windows PowerShell）：
    pip install openai
    $env:MARS_API_KEY="LOCAL_ONLY"
    python run_vlm.py --image .\images\img_001.jpg --item item_01

多角度对照（一次送两张）：
    python run_vlm.py --image .\images\img_001.jpg --image .\images\img_002.jpg --item item_01 --tag multiangle

换模型：改下面 MODEL 一行，或者命令行加 --model
输出的东西全部在 outputs/ 下，一张图一个文件夹。
"""

import argparse
import base64
import csv
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

# ============================================================
# 1) 改这里：模型接入信息
# ============================================================
BASE_URL = os.environ.get("MARS_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
API_KEY = os.environ.get("MARS_API_KEY", "")
MODEL = os.environ.get("MARS_MODEL", "qwen3-vl-plus")

# 其他可选的 BASE_URL / MODEL 组合（改哪一行就把哪一组取消注释）：
#   阿里云百炼  BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1   MODEL=qwen3-vl-plus
#   硅基流动    BASE_URL=https://api.siliconflow.cn/v1                        MODEL=Qwen/Qwen3-VL-30B-A3B-Instruct
#   ModelScope  BASE_URL=https://api-inference.modelscope.cn/v1               MODEL=Qwen/Qwen3-VL-235B-A22B-Instruct
#   智谱        BASE_URL=https://open.bigmodel.cn/api/paas/v4                 MODEL=glm-4.5v
#   本地 vLLM   BASE_URL=http://127.0.0.1:8000/v1                             MODEL=Qwen/Qwen3-VL-8B-Instruct

RUNS = 3          # 同一输入跑几次（看稳定性，指南 2.6 要求）
TEMPERATURE = 0.0
MAX_TOKENS = 2000

# ============================================================
# 2) 以下一般不用改
# ============================================================
HERE = Path(__file__).resolve().parent
OUT_ROOT = HERE / "outputs"
RECORD_CSV = HERE / "records.csv"
RECORD_HEADER = ["实验编号", "时间", "模型", "Prompt版本", "图片", "耗时秒",
                 "原始输出路径", "解析成功", "字段数", "unknown数", "备注"]

MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".webp": "image/webp", ".bmp": "image/bmp"}


def b64_image(path: Path) -> str:
    """把图片读成 base64 data URL。"""
    suf = path.suffix.lower()
    if suf not in MIME:
        sys.exit(f"[错误] 不支持的图片格式：{path.name}")
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{MIME[suf]};base64,{data}"


def pull_json(text: str) -> dict:
    """从模型回复里抠出 JSON：模型经常套 ```json``` 或者前后加解释。"""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("回复里找不到 JSON 对象")
    return json.loads(text[start:end + 1])


def append_record(row: list) -> None:
    new = not RECORD_CSV.exists()
    with open(RECORD_CSV, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(RECORD_HEADER)
        w.writerow(row)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", action="append", required=True, help="图片路径，可重复传多张")
    ap.add_argument("--item", default="item_01", help="物品编号，如 item_01")
    ap.add_argument("--prompt", default="prompt_P1_free.txt", help="prompt 文件名")
    ap.add_argument("--prompt-version", default="P1", help="Prompt 版本号，如 P1 / P2")
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--runs", type=int, default=RUNS)
    ap.add_argument("--tag", default="", help="给这次实验加个后缀，如 multiangle")
    args = ap.parse_args()

    if not API_KEY:
        sys.exit("[错误] 没找到 API key。先执行：$env:MARS_API_KEY=\"你的key\"")

    try:
        from openai import OpenAI
    except ImportError:
        sys.exit("[错误] 缺 openai 包。先执行：pip install openai")

    imgs = [Path(p) for p in args.image]
    for p in imgs:
        if not p.exists():
            sys.exit(f"[错误] 找不到图片：{p}")

    prompt_path = HERE / args.prompt
    if not prompt_path.exists():
        sys.exit(f"[错误] 找不到 prompt 文件：{prompt_path}")
    prompt = prompt_path.read_text(encoding="utf-8")
    # 运行时把本次任务的编号注入 prompt，避免模型照抄模板里的示例值
    prompt += (f"\n\n【本次任务】物品编号 = {args.item}；图片文件名 = "
               f"{', '.join(p.name for p in imgs)}。请把这两个值原样填入 item_id 和 image_ids。")

    client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=120)

    stem = imgs[0].stem + (f"_{args.tag}" if args.tag else "")
    out_dir = OUT_ROOT / args.model.replace("/", "_") / stem
    out_dir.mkdir(parents=True, exist_ok=True)

    content = [{"type": "text", "text": prompt}]
    for p in imgs:
        content.append({"type": "image_url", "image_url": {"url": b64_image(p)}})

    print(f"模型      : {args.model}")
    print(f"图片      : {', '.join(p.name for p in imgs)}")
    print(f"Prompt    : {args.prompt} ({args.prompt_version})")
    print(f"重复次数  : {args.runs}")
    print("-" * 60)

    for run in range(1, args.runs + 1):
        exp_id = f"C_{stem}_run{run:02d}"
        t0 = time.time()
        raw, parsed, ok, n_fields, n_unknown, note = "", None, False, 0, 0, ""
        try:
            resp = client.chat.completions.create(
                model=args.model,
                messages=[{"role": "user", "content": content}],
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
            )
            raw = resp.choices[0].message.content or ""
            parsed = pull_json(raw)
            ok = True
            # 兜底：无论模型写什么，都以命令行参数为准
            parsed["item_id"] = args.item
            parsed["image_ids"] = [p.name for p in imgs]
            fields = parsed.get("fields", {})
            n_fields = len(fields)
            n_unknown = sum(1 for v in fields.values()
                            if not isinstance(v, dict) or v.get("value") in (None, "", "null"))
        except Exception as e:                                    # noqa: BLE001
            note = f"{type(e).__name__}: {e}"
            print(f"  run{run}: 失败 —— {note}")
        cost = round(time.time() - t0, 1)

        raw_path = out_dir / f"{exp_id}_raw.txt"
        raw_path.write_text(raw or note, encoding="utf-8")
        if parsed is not None:
            (out_dir / f"{exp_id}.json").write_text(
                json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")

        append_record([exp_id, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), args.model,
                       args.prompt_version, ";".join(p.name for p in imgs), cost,
                       str(raw_path.relative_to(HERE)), "是" if ok else "否",
                       n_fields, n_unknown, note])
        if ok:
            print(f"  run{run}: 成功 | {cost}s | 字段 {n_fields} 个 | unknown {n_unknown} 个")

    print("-" * 60)
    print(f"结果目录：{out_dir}")
    print(f"实验记录：{RECORD_CSV}")


if __name__ == "__main__":
    main()
