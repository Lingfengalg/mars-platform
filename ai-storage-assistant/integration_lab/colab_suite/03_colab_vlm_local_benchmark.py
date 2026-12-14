#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""03_colab_vlm_local_benchmark.py — MARS Colab Local Open-Source VLM Strict-Schema & Stability Benchmark.

Runs local open-source Vision-Language Models on Colab GPU (default: Qwen/Qwen2.5-VL-7B-Instruct;
switchable via --model-id to Qwen/Qwen3-VL-8B-Instruct, etc.) directly reusing C-direction's:
  - `prompt_P1_1_strict.txt` (loaded from handoff dir if present, exact embedded fallback otherwise)
  - `vlm_schema.json` (8 structured storage fields with value/evidence/source_type)
  - Strict validation rules (`check_output.py` + P1.1 hard constraints A/B/C/D + enum whitelists
    + forbidden numeric measurement detector)

For each daily-item image (or multi-angle item folder), runs `--runs 3` repeated inferences and reports:
  1. JSON parse pass rate (raw strict JSON & fenced recovery).
  2. Format violation zero-out rate (detailed violation counts by rule A/B/C/D/enum/schema).
  3. 3-run field flip rate (stability across repeated calls, both overall and per-field).
  4. Per-run latency (sec) & peak VRAM (GB), with auto 4-bit quantization on T4 (<20GB VRAM).
  5. Saves all raw responses, parsed JSONs, CSV/JSON summaries, a ready-to-grade human audit CSV
     for checking hallucinations ("编造") and unreasonable unknowns ("不合理 unknown"), plus a visual PNG card.

Single-item or single-run exceptions never abort the batch.

Examples:
    python 03_colab_vlm_local_benchmark.py --images-dir ../mars_cad_c_delivery/02_C方向移交/public_images --out-dir ./results_vlm
    python 03_colab_vlm_local_benchmark.py --images-dir ./benchmarks --model-id Qwen/Qwen3-VL-8B-Instruct --out-dir ./results_vlm_q3
    python 03_colab_vlm_local_benchmark.py --images-dir ../mars_cad_c_delivery/02_C方向移交/public_images --out-dir ./results_vlm_smoke --dry-run-mock
"""

from __future__ import annotations

import argparse
import csv
import gc
import json
import math
import os
import re
import sys
import time
import traceback
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import numpy as np
from PIL import Image, ImageDraw, ImageOps

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

# ---------------------------------------------------------------------------
# Exact Embedded C-Direction Prompt P1.1 Strict & Schema Rules (Fallback)
# ---------------------------------------------------------------------------
EMBEDDED_PROMPT_P1_1_STRICT = """你是收纳助手。请观察这张（或这几张）柜格照片，为画面中的指定物品提取属性。

【最重要的规则：只看照片】
1. 照片里看不见的，一律给 null，并在 unknown_reason 里写一句话说明为什么看不见。
2. 不允许用生活常识把看不见的部分"补全"。例如看不到背面，不要描述背面。
3. 不允许输出毫米尺寸、重量、重心坐标、角度这些需要测量或计算才能得到的数值。
4. 不允许猜品牌和型号。
5. 宁可说"不知道"，也不要给一个听起来合理但没有依据的答案。

【P1.1 新增：四条硬性约束，违反即整份作废】
A. source_type 只在"照片里直接看得见"时才能写 photo_visible。
   凡是靠外形推断出来的（重心、稳定姿态、上方能否叠放、朝向禁忌），一律 model_inferred。
B. 一旦某个字段给出明确答案（value 不是 null），就不要再为它写 unknown_reason。
   unknown_reason 只用于 value 为 null 的字段。
C. value 为 null 时，source_type 必须写 unknown，不能写 photo_visible。
D. 不要在 evidence 里出现"未测试""无法确认"之后仍给明确答案——那是自相矛盾。
   要么给答案且不写存疑，要么给 null 并说明原因。

【取值限定】
- shape：只能是 长方体 / 圆柱 / 球状 / 扁平 / 不规则 / 其他 之一
- movable_or_open_direction：只能是 向上开盖 / 侧向开合 / 抽拉 / 旋转 / 无需开合 / 无法判断 之一
- no_stack_above：true / false / null
- orientation_constraint：只能是 必须直立 / 不可倒置 / 可任意朝向 / 无法判断 之一
- stable_poses：数组，元素只能从 直立 / 平躺 / 侧放 / 悬挂 / 无法判断 中选
- center_of_mass_hint：只能是 偏下 / 居中 / 偏上 / 无法判断 之一

【输出格式：只输出 JSON，不要任何解释文字，不要 markdown 代码块】
{
  "item_id": "",
  "image_ids": [],
  "fields": {
    "name":                   {"value": "物品名称", "evidence": "照片里哪一处看出来的", "source_type": "photo_visible | model_inferred | unknown"},
    "category":               {"value": "", "evidence": "", "source_type": ""},
    "shape":                  {"value": "", "evidence": "", "source_type": ""},
    "movable_or_open_direction": {"value": "", "evidence": "", "source_type": ""},
    "no_stack_above":         {"value": null, "evidence": "", "source_type": ""},
    "orientation_constraint": {"value": "", "evidence": "", "source_type": ""},
    "stable_poses":           {"value": [], "evidence": "", "source_type": ""},
    "center_of_mass_hint":    {"value": "", "evidence": "", "source_type": ""}
  },
  "unknown_reason": {},
  "notes": "还有什么值得说明的"
}

说明：unknown_reason 只写 value 为 null 的字段；没有 null 就给空对象 {}。
evidence 必须指向照片里的具体位置（例如"顶面有一条横向缝隙""物体左下方被书挡住"）。"""

REQUIRED_FIELDS = [
    "name",
    "category",
    "shape",
    "movable_or_open_direction",
    "no_stack_above",
    "orientation_constraint",
    "stable_poses",
    "center_of_mass_hint",
]

SOURCE_TYPES = {"photo_visible", "model_inferred", "unknown"}

# Rule A: Fields that are physically inferred from geometry/affordance rather than literally photographed
INFERRED_ONLY_FIELDS = {
    "no_stack_above",
    "orientation_constraint",
    "stable_poses",
    "center_of_mass_hint",
}

ENUM_ALLOWED = {
    "shape": {"长方体", "圆柱", "球状", "扁平", "不规则", "其他"},
    "movable_or_open_direction": {"向上开盖", "侧向开合", "抽拉", "旋转", "无需开合", "无法判断"},
    "orientation_constraint": {"必须直立", "不可倒置", "可任意朝向", "无法判断"},
    "center_of_mass_hint": {"偏下", "居中", "偏上", "无法判断"},
}
STABLE_POSE_ALLOWED = {"直立", "平躺", "侧放", "悬挂", "无法判断"}

# Rule D hedging phrases inside evidence when a definite value is claimed
HEDGE_PATTERNS = ("未测试", "无法确认", "无法判断", "看不清", "不确定", "难以判断", "无法验证")

# Forbidden measurement / numerical hallucination regex (mm, cm, kg, g, deg)
MEASUREMENT_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:mm|cm|m|kg|g|ml|l|deg|°|毫米|厘米|克|千克|毫升|度)\b", re.IGNORECASE)


def load_prompt_and_schema(prompt_path: str = "", schema_path: str = "") -> tuple[str, dict[str, Any] | None, str]:
    """Load C-direction `prompt_P1_1_strict.txt` and `vlm_schema.json` with embedded fallback."""
    here = Path(__file__).resolve().parent
    c_dirs = [
        here,
        here.parent / "mars_cad_c_delivery" / "02_C方向移交",
        here.parent.parent / "integration_lab" / "mars_cad_c_delivery" / "02_C方向移交",
    ]

    prompt_text = EMBEDDED_PROMPT_P1_1_STRICT
    prompt_src = "embedded_P1_1_strict"
    p_cands = [Path(prompt_path)] if prompt_path else [d / "prompt_P1_1_strict.txt" for d in c_dirs]
    for p in p_cands:
        if p.is_file():
            prompt_text = p.read_text(encoding="utf-8-sig")
            prompt_src = str(p)
            break

    schema_obj = None
    s_cands = [Path(schema_path)] if schema_path else [d / "vlm_schema.json" for d in c_dirs]
    for s in s_cands:
        if s.is_file():
            try:
                schema_obj = json.loads(s.read_text(encoding="utf-8-sig"))
                break
            except Exception:
                pass
    return prompt_text, schema_obj, prompt_src


# ---------------------------------------------------------------------------
# Strict JSON Extraction & P1.1 Validator (Aligned with `check_output.py`)
# ---------------------------------------------------------------------------
def extract_json_from_text(raw_text: str) -> tuple[dict[str, Any] | None, bool, str]:
    """Parse JSON from raw VLM output. Returns (parsed_dict, strict_raw_json, error_msg)."""
    stripped = raw_text.strip()
    if not stripped:
        return None, False, "empty_output"
    # First try strict raw JSON (zero markdown fence or extra chatter)
    try:
        obj = json.loads(stripped)
        if isinstance(obj, dict):
            return obj, True, ""
    except Exception:
        pass

    # Fallback: extract fenced ```json ... ``` or outermost {...}
    text = stripped
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None, False, "no_json_object_found"
    try:
        obj = json.loads(text[start:end + 1])
        if not isinstance(obj, dict):
            return None, False, "root_not_dict"
        return obj, False, ""
    except Exception as exc:
        return None, False, f"json_decode_error: {exc}"


def validate_vlm_output(parsed: dict[str, Any] | None, strict_raw_json: bool) -> dict[str, Any]:
    """Validate against check_output.py + P1.1 rules A/B/C/D + enum & measurement constraints."""
    violations: list[dict[str, str]] = []
    warnings: list[str] = []

    if parsed is None:
        return {
            "parsed_ok": False,
            "strict_raw_json": False,
            "schema_pass": False,
            "zero_violations": False,
            "n_violations": 1,
            "n_fields_present": 0,
            "n_unknown": 0,
            "violations": [{"rule": "JSON_PARSE", "field": "*", "detail": "JSON 解析失败"}],
            "warnings": [],
        }

    if not strict_raw_json:
        warnings.append("包含 markdown 代码块或额外解释文字（非纯 JSON）")

    fields = parsed.get("fields")
    if not isinstance(fields, dict):
        violations.append({"rule": "SCHEMA", "field": "fields", "detail": "缺少 fields 对象"})
        fields = {}
    reasons = parsed.get("unknown_reason")
    if not isinstance(reasons, dict):
        violations.append({"rule": "SCHEMA", "field": "unknown_reason", "detail": "unknown_reason 不是对象"})
        reasons = {}

    missing = [k for k in REQUIRED_FIELDS if k not in fields]
    if missing:
        violations.append({"rule": "SCHEMA_MISSING", "field": ",".join(missing), "detail": f"缺字段: {', '.join(missing)}"})

    n_unknown = 0
    for k in REQUIRED_FIELDS:
        if k not in fields:
            continue
        v = fields[k]
        if not isinstance(v, dict):
            violations.append({"rule": "SCHEMA_TRIPLE", "field": k, "detail": "字段不是 {value,evidence,source_type} 对象"})
            continue

        val = v.get("value")
        ev = str(v.get("evidence", "") or "").strip()
        st = str(v.get("source_type", "") or "").strip()

        if st not in SOURCE_TYPES:
            violations.append({"rule": "SCHEMA_SOURCE", "field": k, "detail": f"source_type 非法: {st!r}"})

        # Empty string / empty list disguised as value
        if val == "" or (k == "stable_poses" and isinstance(val, list) and len(val) == 0):
            violations.append({"rule": "DISGUISED_UNKNOWN", "field": k, "detail": f"用空值 {val!r} 代替 null"})

        if val is None:
            n_unknown += 1
            # Rule C: null -> source_type must be unknown
            if st != "unknown":
                violations.append({"rule": "RULE_C", "field": k, "detail": f"value 为 null 但 source_type={st!r} (应为 unknown)"})
            # Rule B (check_output): null must have non-empty unknown_reason
            if k not in reasons or not str(reasons.get(k, "")).strip():
                violations.append({"rule": "RULE_B_MISSING_REASON", "field": k, "detail": "value 为 null 但未写 unknown_reason"})
        else:
            # Non-null requires evidence
            if not ev:
                violations.append({"rule": "SCHEMA_EVIDENCE", "field": k, "detail": "有值但缺 evidence"})
            # Rule B: non-null must NOT have unknown_reason
            if k in reasons:
                violations.append({"rule": "RULE_B_CONFLICT", "field": k, "detail": "有明确答案却仍写了 unknown_reason"})
            # Rule A: physically inferred fields cannot be photo_visible
            if k in INFERRED_ONLY_FIELDS and st == "photo_visible":
                violations.append({"rule": "RULE_A", "field": k, "detail": f"{k} 属于推断属性，source_type 不能写 photo_visible"})
            # Rule D: hedging phrase in evidence while asserting concrete value
            if val != "无法判断" and val != ["无法判断"]:
                for hp in HEDGE_PATTERNS:
                    if hp in ev:
                        violations.append({"rule": "RULE_D", "field": k, "detail": f"evidence 含存疑词 '{hp}' 却给出明确值 {val!r}"})
                        break
            # Enum & type whitelists
            if k in ENUM_ALLOWED:
                if not isinstance(val, str) or val not in ENUM_ALLOWED[k]:
                    violations.append({"rule": "ENUM", "field": k, "detail": f"取值 {val!r} 不在限定集合内"})
            elif k == "no_stack_above":
                if not isinstance(val, bool):
                    violations.append({"rule": "ENUM_BOOL", "field": k, "detail": f"no_stack_above 应为 true/false/null，实际 {val!r}"})
            elif k == "stable_poses":
                if not isinstance(val, list):
                    violations.append({"rule": "ENUM_LIST", "field": k, "detail": f"stable_poses 应为数组，实际 {type(val).__name__}"})
                else:
                    for elem in val:
                        es = str(elem).strip()
                        if not any(es == a or es.startswith(a) for a in STABLE_POSE_ALLOWED):
                            violations.append({"rule": "ENUM_POSE", "field": k, "detail": f"stable_poses 元素非法: {elem!r}"})
                            break

            # Forbidden measurement hallucination check
            if MEASUREMENT_RE.search(str(val)):
                violations.append({"rule": "FORBIDDEN_NUMERIC", "field": k, "detail": f"value 包含禁止的实测数值单位: {val!r}"})
            elif MEASUREMENT_RE.search(ev):
                warnings.append(f"{k}: evidence 提及具体数值单位 ({ev[:40]})")

    # Check stale unknown_reason entries for unknown keys
    for rk in reasons:
        if rk not in REQUIRED_FIELDS:
            warnings.append(f"unknown_reason 包含未定义字段 {rk}")

    # `check_output.py` core structural pass (schema + Rule B + Rule C)
    core_rules = {"JSON_PARSE", "SCHEMA", "SCHEMA_MISSING", "SCHEMA_TRIPLE", "SCHEMA_SOURCE",
                  "SCHEMA_EVIDENCE", "RULE_B_MISSING_REASON", "RULE_B_CONFLICT", "RULE_C"}
    schema_pass = not any(v["rule"] in core_rules for v in violations)

    return {
        "parsed_ok": True,
        "strict_raw_json": strict_raw_json,
        "schema_pass": schema_pass,
        "zero_violations": len(violations) == 0,
        "n_violations": len(violations),
        "n_fields_present": sum(1 for k in REQUIRED_FIELDS if k in fields),
        "n_unknown": n_unknown,
        "violations": violations,
        "warnings": warnings,
    }


def normalize_field_value(field_name: str, val: Any) -> str:
    """Canonical string representation for computing repeat-run field flip rate."""
    if val is None:
        return "null"
    if field_name == "stable_poses" and isinstance(val, list):
        return "|".join(sorted(str(x).strip() for x in val))
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val).strip()


def compute_repeat_stability(parsed_runs: list[dict[str, Any] | None]) -> dict[str, Any]:
    """Compute per-field & overall value / source_type flip rates across repeated runs."""
    valid_runs = [p for p in parsed_runs if isinstance(p, dict) and isinstance(p.get("fields"), dict)]
    if len(valid_runs) < 2:
        return {
            "valid_runs": len(valid_runs),
            "value_flipped_fields": "",
            "value_flip_rate_pct": "",
            "source_type_flip_rate_pct": "",
            "pairwise_agreement_pct": "",
            "per_field_flipped": {},
            "flipped_field_names": [],
        }

    val_flips = 0
    st_flips = 0
    pair_agree_total = 0
    pair_total = 0
    per_field_flipped: dict[str, bool] = {}
    flipped_names: list[str] = []

    for k in REQUIRED_FIELDS:
        vals = []
        sts = []
        for p in valid_runs:
            fobj = p["fields"].get(k)
            if isinstance(fobj, dict):
                vals.append(normalize_field_value(k, fobj.get("value")))
                sts.append(str(fobj.get("source_type", "")).strip())
            else:
                vals.append("<MISSING>")
                sts.append("<MISSING>")
        v_flipped = len(set(vals)) > 1
        s_flipped = len(set(sts)) > 1
        per_field_flipped[k] = v_flipped
        if v_flipped:
            val_flips += 1
            flipped_names.append(k)
        if s_flipped:
            st_flips += 1
        for i in range(len(vals)):
            for j in range(i + 1, len(vals)):
                pair_total += 1
                if vals[i] == vals[j]:
                    pair_agree_total += 1

    n_f = len(REQUIRED_FIELDS)
    return {
        "valid_runs": len(valid_runs),
        "value_flipped_fields": val_flips,
        "value_flip_rate_pct": round(val_flips / n_f * 100.0, 2),
        "source_type_flip_rate_pct": round(st_flips / n_f * 100.0, 2),
        "pairwise_agreement_pct": round(pair_agree_total / max(pair_total, 1) * 100.0, 2),
        "per_field_flipped": per_field_flipped,
        "flipped_field_names": flipped_names,
    }


# ---------------------------------------------------------------------------
# Local Open-Source VLM Runner (Qwen2.5-VL / Qwen3-VL via HuggingFace)
# ---------------------------------------------------------------------------
class LocalVLMRunner:
    def __init__(self, model_id: str, quantization: str = "auto", max_pixels: int = 768 * 768):
        self.model_id = model_id
        self.quantization = quantization
        self.max_pixels = max_pixels
        self.model = None
        self.processor = None
        self.device = "cpu"
        self.effective_quant = "none"

    def load(self) -> None:
        import torch
        from transformers import AutoProcessor  # type: ignore

        if torch.cuda.is_available():
            self.device = "cuda"
            total_vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024**3)
            bf16_ok = torch.cuda.get_device_capability()[0] >= 8
        else:
            self.device = "cpu"
            total_vram_gb = 0.0
            bf16_ok = False

        quant_mode = self.quantization.lower()
        if quant_mode == "auto":
            quant_mode = "4bit" if (self.device == "cuda" and total_vram_gb < 20.0) else "none"

        load_kwargs: dict[str, Any] = {"device_map": "auto" if self.device == "cuda" else None}
        if quant_mode in ("4bit", "8bit") and self.device == "cuda":
            try:
                from transformers import BitsAndBytesConfig  # type: ignore
                if quant_mode == "4bit":
                    load_kwargs["quantization_config"] = BitsAndBytesConfig(
                        load_in_4bit=True,
                        bnb_4bit_quant_type="nf4",
                        bnb_4bit_use_double_quant=True,
                        bnb_4bit_compute_dtype=torch.bfloat16 if bf16_ok else torch.float16,
                    )
                else:
                    load_kwargs["quantization_config"] = BitsAndBytesConfig(load_in_8bit=True)
                self.effective_quant = quant_mode
            except Exception as exc:
                print(f"[WARN] bitsandbytes {quant_mode} unavailable ({exc}); loading fp16/bf16 instead.")
                load_kwargs["torch_dtype"] = torch.bfloat16 if bf16_ok else torch.float16
                self.effective_quant = "fp16/bf16"
        else:
            load_kwargs["torch_dtype"] = (torch.bfloat16 if bf16_ok else torch.float16) if self.device == "cuda" else torch.float32
            self.effective_quant = "bf16" if (self.device == "cuda" and bf16_ok) else ("fp16" if self.device == "cuda" else "fp32")

        # Try unified AutoModelForImageTextToText first (supports Qwen2.5-VL & Qwen3-VL cleanly),
        # with targeted fallback to architecture-specific classes.
        model_cls = None
        try:
            from transformers import AutoModelForImageTextToText  # type: ignore
            model_cls = AutoModelForImageTextToText
        except ImportError:
            pass

        if model_cls is None:
            if "qwen3" in self.model_id.lower():
                from transformers import Qwen3VLForConditionalGeneration  # type: ignore
                model_cls = Qwen3VLForConditionalGeneration
            else:
                from transformers import Qwen2_5_VLForConditionalGeneration  # type: ignore
                model_cls = Qwen2_5_VLForConditionalGeneration

        print(f"[VLM] Loading {self.model_id} | quant={self.effective_quant} | VRAM={total_vram_gb:.1f}GB ...")
        self.processor = AutoProcessor.from_pretrained(self.model_id, max_pixels=self.max_pixels)
        try:
            self.model = model_cls.from_pretrained(self.model_id, **load_kwargs).eval()
        except Exception:
            # Fallback if AutoModelForImageTextToText fails on specific checkpoint in older transformers
            if "qwen3" in self.model_id.lower():
                from transformers import Qwen3VLForConditionalGeneration  # type: ignore
                self.model = Qwen3VLForConditionalGeneration.from_pretrained(self.model_id, **load_kwargs).eval()
            else:
                from transformers import Qwen2_5_VLForConditionalGeneration  # type: ignore
                self.model = Qwen2_5_VLForConditionalGeneration.from_pretrained(self.model_id, **load_kwargs).eval()

        if self.device == "cpu":
            self.model = self.model.to("cpu")

    def generate(
        self,
        image_paths: list[Path],
        prompt_text: str,
        temperature: float = 0.15,
        top_p: float = 0.9,
        max_new_tokens: int = 1200,
        seed: int = 42,
    ) -> tuple[str, float, float]:
        import torch

        torch.manual_seed(seed)
        if self.device == "cuda":
            torch.cuda.manual_seed_all(seed)
            torch.cuda.reset_peak_memory_stats()

        t0 = time.perf_counter()
        pil_imgs = []
        content: list[dict[str, Any]] = []
        for p in image_paths:
            with Image.open(p) as raw:
                im = ImageOps.exif_transpose(raw).convert("RGB")
            # Resize overly huge photos smoothly to prevent OOM
            if max(im.size) > 1024:
                s = 1024.0 / max(im.size)
                im = im.resize((int(round(im.width * s)), int(round(im.height * s))), Image.LANCZOS)
            pil_imgs.append(im)
            content.append({"type": "image", "image": im})
        content.append({"type": "text", "text": prompt_text})

        messages = [{"role": "user", "content": content}]
        text = self.processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)

        # Use qwen_vl_utils if installed; otherwise pass PIL images directly
        try:
            from qwen_vl_utils import process_vision_info  # type: ignore
            image_inputs, video_inputs = process_vision_info(messages)
            proc_kwargs = {"text": [text], "images": image_inputs, "padding": True, "return_tensors": "pt"}
            if video_inputs:
                proc_kwargs["videos"] = video_inputs
            inputs = self.processor(**proc_kwargs)
        except Exception:
            inputs = self.processor(text=[text], images=pil_imgs, padding=True, return_tensors="pt")

        target_dev = next(self.model.parameters()).device
        inputs = {k: v.to(target_dev) if hasattr(v, "to") else v for k, v in inputs.items()}

        gen_kwargs: dict[str, Any] = {"max_new_tokens": max_new_tokens}
        if temperature > 0.0:
            gen_kwargs.update({"do_sample": True, "temperature": temperature, "top_p": top_p})
        else:
            gen_kwargs["do_sample"] = False

        with torch.inference_mode():
            generated_ids = self.model.generate(**inputs, **gen_kwargs)

        in_len = inputs["input_ids"].shape[1]
        trimmed = generated_ids[:, in_len:]
        out_text = self.processor.batch_decode(trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False)[0]
        peak_vram = round(torch.cuda.max_memory_allocated() / (1024**3), 2) if self.device == "cuda" else 0.0
        elapsed = round(time.perf_counter() - t0, 2)
        return out_text.strip(), elapsed, peak_vram

    def unload(self) -> None:
        self.model = None
        self.processor = None
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass


# ---------------------------------------------------------------------------
# Item Input Discovery & Visual Audit Card Generator
# ---------------------------------------------------------------------------
def discover_items(images_dir: Path, manifest_csv: str = "", max_items: int = 24) -> list[dict[str, Any]]:
    """Discover items from a manifest CSV, image folder, multi-angle subfolders, or Script-00 bench dir."""
    items: list[dict[str, Any]] = []
    if manifest_csv and Path(manifest_csv).is_file():
        mp = Path(manifest_csv)
        with mp.open("r", encoding="utf-8-sig") as f:
            for idx, row in enumerate(csv.DictReader(f), start=1):
                raw_paths = row.get("images") or row.get("image") or row.get("filename") or row.get("path") or ""
                paths = []
                for tok in re.split(r"[;,]", raw_paths):
                    tok = tok.strip()
                    if not tok:
                        continue
                    cand = Path(tok)
                    if not cand.is_file():
                        cand = mp.parent / tok
                    if cand.is_file():
                        paths.append(cand)
                if paths:
                    iid = (row.get("item_id") or row.get("id") or f"item_{idx:02d}").strip()
                    items.append({"item_id": iid, "images": paths})
        return items[:max_items]

    # Case 1: Script-00 benchmark directory containing */item_crops/*.jpg
    crops = sorted(p for p in images_dir.rglob("item_crops/*") if p.is_file() and p.suffix.lower() in IMG_EXTS)
    if crops:
        for p in crops[:max_items]:
            items.append({"item_id": p.stem, "images": [p]})
        return items

    # Case 2: Direct images inside images_dir
    direct_imgs = sorted(p for p in images_dir.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS)
    if direct_imgs:
        for p in direct_imgs[:max_items]:
            items.append({"item_id": p.stem, "images": [p]})
        return items

    # Case 3: Subfolders (each subfolder = one multi-angle item!)
    for sub in sorted(d for d in images_dir.iterdir() if d.is_dir()):
        sub_imgs = sorted(p for p in sub.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS)
        if sub_imgs:
            items.append({"item_id": sub.name, "images": sub_imgs})
        if len(items) >= max_items:
            break
    return items


def _load_ui_font(size: int = 13):
    """Load a CJK-capable TrueType font on Windows/Linux/Colab when available."""
    from PIL import ImageFont
    candidates = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for fp in candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def save_vlm_summary_card(
    item_cards: list[dict[str, Any]],
    model_id: str,
    overall_stats: dict[str, Any],
    out_path: Path,
) -> None:
    """Create a visual summary PNG pairing each item thumbnail with pass/violation/flip badges."""
    if not item_cards:
        return
    font_title = _load_ui_font(15)
    font_body = _load_ui_font(12)
    cols = min(4, max(1, len(item_cards)))
    rows = math.ceil(len(item_cards) / cols)
    cw, ch = 310, 276
    pad = 10
    top_h = 56
    canvas = Image.new("RGB", (cols * (cw + pad) + pad, top_h + rows * (ch + pad) + pad), (18, 22, 30))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, canvas.width, top_h), fill=(30, 41, 59))
    draw.text((12, 8), f"MARS Local VLM Benchmark - {model_id}", fill=(248, 250, 252), font=font_title)
    draw.text(
        (12, 32),
        f"ParseOK={overall_stats['json_parse_rate_pct']}% | ZeroViol={overall_stats['zero_violation_rate_pct']}% | "
        f"FlipRate={overall_stats['mean_value_flip_rate_pct']}% | AvgLatency={overall_stats['mean_latency_sec']}s | "
        f"PeakVRAM={overall_stats['max_peak_vram_gb']}GB",
        fill=(148, 163, 184),
        font=font_body,
    )

    for idx, card in enumerate(item_cards):
        r, c = idx // cols, idx % cols
        x0 = pad + c * (cw + pad)
        y0 = top_h + pad + r * (ch + pad)
        draw.rectangle((x0, y0, x0 + cw, y0 + ch), fill=(30, 36, 48), outline=(71, 85, 105), width=1)
        try:
            im = ImageOps.exif_transpose(Image.open(card["thumb_path"])).convert("RGB")
            im.thumbnail((cw - 16, 150))
            canvas.paste(im, (x0 + (cw - im.width) // 2, y0 + 8))
        except Exception:
            pass
        ty = y0 + 166
        ok_col = (34, 197, 94) if card["zero_viol_runs"] == card["runs"] else (245, 158, 11)
        draw.text((x0 + 8, ty), f"{card['item_id'][:28]}", fill=(241, 245, 249), font=font_body)
        draw.text((x0 + 8, ty + 18), f"Parse:{card['parse_ok_runs']}/{card['runs']}  ZeroViol:{card['zero_viol_runs']}/{card['runs']}", fill=ok_col, font=font_body)
        draw.text((x0 + 8, ty + 36), f"FlipRate:{card['value_flip_rate_pct']}%  AvgLat:{card['avg_latency_sec']}s", fill=(203, 213, 225), font=font_body)
        draw.text((x0 + 8, ty + 54), f"Name(r1): {str(card['sample_name'])[:22]}", fill=(148, 163, 184), font=font_body)
        fl = ",".join(card["flipped_fields"]) if card["flipped_fields"] else "NONE"
        draw.text((x0 + 8, ty + 72), f"Flipped: {fl[:28]}", fill=(248, 113, 113) if fl != "NONE" else (74, 222, 128), font=font_body)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def generate_dry_run_mock_response(item_id: str, image_names: list[str], run_idx: int) -> str:
    """Offline mock response testing valid P1.1 JSON + intentional minor flip/violation on run 3."""
    if run_idx == 1:
        obj = {
            "item_id": item_id,
            "image_ids": image_names,
            "fields": {
                "name": {"value": "带盖收纳盒", "evidence": "画面中央长方形容器顶部有盒盖缝隙", "source_type": "photo_visible"},
                "category": {"value": "收纳盒", "evidence": "带盖硬质方形容器", "source_type": "photo_visible"},
                "shape": {"value": "长方体", "evidence": "可见正面与顶面，棱边笔直", "source_type": "photo_visible"},
                "movable_or_open_direction": {"value": "向上开盖", "evidence": "顶面四周有明显盖沿缝隙", "source_type": "photo_visible"},
                "no_stack_above": {"value": True, "evidence": "顶盖需向上掀开，上方叠放会阻碍开启", "source_type": "model_inferred"},
                "orientation_constraint": {"value": "必须直立", "evidence": "盖子朝上，倒置可能导致内容物散落", "source_type": "model_inferred"},
                "stable_poses": {"value": ["直立"], "evidence": "底面平直且支撑面积最大", "source_type": "model_inferred"},
                "center_of_mass_hint": {"value": None, "evidence": "", "source_type": "unknown"},
            },
            "unknown_reason": {"center_of_mass_hint": "容器不透明且未打开，无法看见内部物品分布"},
            "notes": "背面不可见，未输出测量数值。",
        }
        return json.dumps(obj, ensure_ascii=False, indent=2)
    if run_idx == 2:
        # Clean strict JSON, identical values
        return generate_dry_run_mock_response(item_id, image_names, 1)
    # Run 3: simulate 1 value flip (center_of_mass_hint) to verify flip detector works!
    obj = json.loads(generate_dry_run_mock_response(item_id, image_names, 1))
    obj["fields"]["center_of_mass_hint"] = {"value": "偏下", "evidence": "底部较宽且平放于层板", "source_type": "model_inferred"}
    obj["unknown_reason"] = {}
    return json.dumps(obj, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Main CLI
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description="MARS Colab Local Open-Source VLM Strict-Schema & Repeat-Stability Benchmark.")
    ap.add_argument("--images-dir", default="", help="Folder of item images, multi-angle subfolders, or Script-00 bench dir")
    ap.add_argument("--manifest-csv", default="", help="Optional CSV manifest with item_id & image path columns")
    ap.add_argument("--out-dir", required=True, help="Output directory for raw outputs, JSONs, CSV metrics, and PNG summary")
    ap.add_argument("--model-id", default=os.environ.get("VLM_MODEL", "Qwen/Qwen2.5-VL-7B-Instruct"),
                    help="HF VLM model id (default: Qwen/Qwen2.5-VL-7B-Instruct; e.g., Qwen/Qwen3-VL-8B-Instruct)")
    ap.add_argument("--quantization", choices=["auto", "none", "4bit", "8bit"], default="auto",
                    help="Quantization mode (default auto: 4bit if GPU VRAM < 20GB else bf16)")
    ap.add_argument("--prompt-path", default="", help="Optional path to prompt_P1_1_strict.txt")
    ap.add_argument("--schema-path", default="", help="Optional path to vlm_schema.json")
    ap.add_argument("--runs", type=int, default=3, help="Repeated calls per item to measure field flip rate (default: 3)")
    ap.add_argument("--temperature", type=float, default=0.15, help="Sampling temperature (default 0.15; 0.0 for greedy)")
    ap.add_argument("--top-p", type=float, default=0.9, help="Nucleus sampling top_p")
    ap.add_argument("--max-new-tokens", type=int, default=1200, help="Max new tokens per call")
    ap.add_argument("--max-pixels", type=int, default=768 * 768, help="Max image pixels for Qwen-VL processor")
    ap.add_argument("--max-items", type=int, default=20, help="Max items to benchmark")
    ap.add_argument("--seed", type=int, default=42, help="Base RNG seed")
    ap.add_argument("--dry-run-mock", action="store_true", help="Offline CPU verification with mock 3-run responses (no GPU)")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    raw_dir = out_dir / "raw"
    parsed_dir = out_dir / "parsed"
    vis_dir = out_dir / "vis"
    raw_dir.mkdir(parents=True, exist_ok=True)
    parsed_dir.mkdir(parents=True, exist_ok=True)
    vis_dir.mkdir(parents=True, exist_ok=True)

    # Resolve images_dir (auto-fallback to C-direction public_images if omitted)
    if args.images_dir:
        img_root = Path(args.images_dir)
    else:
        here = Path(__file__).resolve().parent
        cand = here.parent / "mars_cad_c_delivery" / "02_C方向移交" / "public_images"
        if cand.is_dir():
            img_root = cand
        else:
            sys.exit("[ERROR] Please specify --images-dir (or --manifest-csv).")

    items = discover_items(img_root, args.manifest_csv, args.max_items)
    if not items:
        sys.exit(f"[ERROR] No item images found under {img_root}")

    base_prompt, _schema_obj, prompt_src = load_prompt_and_schema(args.prompt_path, args.schema_path)
    print(f"[INFO] Prompt source : {prompt_src}")
    print(f"[INFO] Model         : {args.model_id} (dry_run={args.dry_run_mock})")
    print(f"[INFO] Items ({len(items)})     : {[it['item_id'] for it in items]}")
    print(f"[INFO] Runs / item   : {args.runs} | temperature={args.temperature}")

    runner = LocalVLMRunner(args.model_id, quantization=args.quantization, max_pixels=args.max_pixels)
    if not args.dry_run_mock:
        runner.load()

    runs_detail_rows: list[dict[str, Any]] = []
    stability_rows: list[dict[str, Any]] = []
    human_audit_rows: list[dict[str, Any]] = []
    item_cards: list[dict[str, Any]] = []
    rule_violation_counter: dict[str, int] = defaultdict(int)
    per_field_flip_counter: dict[str, int] = defaultdict(int)
    items_with_stability = 0

    for item in items:
        iid = item["item_id"]
        imgs: list[Path] = item["images"]
        img_names = [p.name for p in imgs]
        task_prompt = (
            base_prompt
            + f"\n\n【本次任务】物品编号 = {iid}；图片文件名 = {', '.join(img_names)}。"
            "请把这两个值原样填入 item_id 和 image_ids。"
        )
        print(f"\n--- Item: {iid} ({', '.join(img_names)}) ---")

        parsed_list: list[dict[str, Any] | None] = []
        item_latencies: list[float] = []
        item_vrams: list[float] = []
        parse_ok_cnt = 0
        zero_viol_cnt = 0

        for r in range(1, args.runs + 1):
            run_tag = f"{iid}_run{r:02d}"
            raw_text = ""
            elapsed = 0.0
            peak_vram = 0.0
            err_msg = ""
            try:
                if args.dry_run_mock:
                    t0 = time.perf_counter()
                    raw_text = generate_dry_run_mock_response(iid, img_names, r)
                    elapsed = round(time.perf_counter() - t0, 3)
                    peak_vram = 0.0
                else:
                    raw_text, elapsed, peak_vram = runner.generate(
                        imgs, task_prompt,
                        temperature=args.temperature,
                        top_p=args.top_p,
                        max_new_tokens=args.max_new_tokens,
                        seed=args.seed + r * 997,
                    )
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                print(f"  [FAIL] {run_tag}: {err_msg}")
                traceback.print_exc(limit=2)
                try:
                    import torch
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except ImportError:
                    pass

            (raw_dir / f"{run_tag}_raw.txt").write_text(raw_text or err_msg, encoding="utf-8")
            parsed, strict_raw, parse_err = extract_json_from_text(raw_text) if not err_msg else (None, False, err_msg)
            if parsed is not None:
                parsed["item_id"] = iid
                parsed["image_ids"] = img_names
                (parsed_dir / f"{run_tag}.json").write_text(
                    json.dumps(parsed, indent=2, ensure_ascii=False), encoding="utf-8"
                )
            parsed_list.append(parsed)
            val_rep = validate_vlm_output(parsed, strict_raw)

            if val_rep["parsed_ok"]:
                parse_ok_cnt += 1
            if val_rep["zero_violations"]:
                zero_viol_cnt += 1
            for v in val_rep["violations"]:
                rule_violation_counter[v["rule"]] += 1

            item_latencies.append(elapsed)
            item_vrams.append(peak_vram)

            fdict = (parsed or {}).get("fields", {}) if isinstance(parsed, dict) else {}
            viol_str = "; ".join(f"[{v['rule']}]{v['field']}:{v['detail']}" for v in val_rep["violations"])
            row = {
                "item_id": iid,
                "run": r,
                "model_id": args.model_id,
                "images": ";".join(img_names),
                "parsed_ok": val_rep["parsed_ok"],
                "strict_raw_json": val_rep["strict_raw_json"],
                "schema_pass": val_rep["schema_pass"],
                "zero_violations": val_rep["zero_violations"],
                "n_violations": val_rep["n_violations"],
                "n_unknown": val_rep["n_unknown"],
                "elapsed_sec": elapsed,
                "peak_vram_gb": peak_vram,
                "violations": viol_str or parse_err,
                "warnings": "; ".join(val_rep["warnings"]),
                "raw_file": str((raw_dir / f"{run_tag}_raw.txt").relative_to(out_dir)).replace("\\", "/"),
            }
            for fn in REQUIRED_FIELDS:
                fo = fdict.get(fn) if isinstance(fdict, dict) else None
                row[f"val_{fn}"] = normalize_field_value(fn, fo.get("value")) if isinstance(fo, dict) else ""
            runs_detail_rows.append(row)
            print(
                f"  run{r}: parse={'OK' if val_rep['parsed_ok'] else 'FAIL'} | "
                f"viol={val_rep['n_violations']} | unk={val_rep['n_unknown']} | "
                f"{elapsed}s | VRAM={peak_vram}GB"
            )

        # Compute 3-run stability / field flip rate for this item
        stab = compute_repeat_stability(parsed_list)
        if stab["valid_runs"] >= 2:
            items_with_stability += 1
            for fn, flipped in stab["per_field_flipped"].items():
                if flipped:
                    per_field_flip_counter[fn] += 1

        avg_lat = round(float(np.mean(item_latencies)), 2) if item_latencies else 0.0
        max_vram = round(float(np.max(item_vrams)), 2) if item_vrams else 0.0
        stability_rows.append({
            "item_id": iid,
            "images": ";".join(img_names),
            "runs": args.runs,
            "parse_ok_runs": parse_ok_cnt,
            "zero_violation_runs": zero_viol_cnt,
            "valid_runs_for_flip": stab["valid_runs"],
            "value_flipped_fields": stab["value_flipped_fields"],
            "value_flip_rate_pct": stab["value_flip_rate_pct"],
            "source_type_flip_rate_pct": stab["source_type_flip_rate_pct"],
            "pairwise_agreement_pct": stab["pairwise_agreement_pct"],
            "flipped_field_names": ";".join(stab["flipped_field_names"]),
            "avg_latency_sec": avg_lat,
            "max_peak_vram_gb": max_vram,
        })

        # Populate human audit rows (1 row per item x field showing run1/run2/run3 side-by-side)
        for fn in REQUIRED_FIELDS:
            vals_r, sts_r, evs_r, unks_r = [], [], [], []
            for p in parsed_list:
                fobj = (p.get("fields") or {}).get(fn) if isinstance(p, dict) else None
                uobj = (p.get("unknown_reason") or {}) if isinstance(p, dict) else {}
                if isinstance(fobj, dict):
                    vals_r.append(normalize_field_value(fn, fobj.get("value")))
                    sts_r.append(str(fobj.get("source_type", "")))
                    evs_r.append(str(fobj.get("evidence", "")))
                else:
                    vals_r.append("<PARSE_FAIL>")
                    sts_r.append("")
                    evs_r.append("")
                unks_r.append(str(uobj.get(fn, "")))
            human_audit_rows.append({
                "item_id": iid,
                "images": ";".join(img_names),
                "field": fn,
                "run1_value": vals_r[0] if len(vals_r) > 0 else "",
                "run2_value": vals_r[1] if len(vals_r) > 1 else "",
                "run3_value": vals_r[2] if len(vals_r) > 2 else "",
                "flipped_across_runs": stab["per_field_flipped"].get(fn, ""),
                "run1_source_type": sts_r[0] if len(sts_r) > 0 else "",
                "run1_evidence": evs_r[0] if len(evs_r) > 0 else "",
                "run1_unknown_reason": unks_r[0] if len(unks_r) > 0 else "",
                "人工核查_是否编造(Y/N)": "",
                "人工核查_是否不合理unknown(Y/N)": "",
                "人工备注": "",
            })

        # Card summary for PNG visualization
        sample_name = ""
        if parsed_list and isinstance(parsed_list[0], dict):
            nobj = (parsed_list[0].get("fields") or {}).get("name")
            if isinstance(nobj, dict):
                sample_name = str(nobj.get("value") or "null")
        item_cards.append({
            "item_id": iid,
            "thumb_path": imgs[0],
            "runs": args.runs,
            "parse_ok_runs": parse_ok_cnt,
            "zero_viol_runs": zero_viol_cnt,
            "value_flip_rate_pct": stab["value_flip_rate_pct"] if stab["value_flip_rate_pct"] != "" else "N/A",
            "avg_latency_sec": avg_lat,
            "sample_name": sample_name,
            "flipped_fields": stab["flipped_field_names"],
        })

    if not args.dry_run_mock:
        runner.unload()

    # Compute overall benchmark metrics
    total_runs = len(runs_detail_rows)
    parse_ok_total = sum(1 for r in runs_detail_rows if r["parsed_ok"])
    strict_raw_total = sum(1 for r in runs_detail_rows if r["strict_raw_json"])
    schema_pass_total = sum(1 for r in runs_detail_rows if r["schema_pass"])
    zero_viol_total = sum(1 for r in runs_detail_rows if r["zero_violations"])
    flip_vals = [float(r["value_flip_rate_pct"]) for r in stability_rows if r["value_flip_rate_pct"] != ""]
    st_flip_vals = [float(r["source_type_flip_rate_pct"]) for r in stability_rows if r["source_type_flip_rate_pct"] != ""]
    all_lats = [float(r["elapsed_sec"]) for r in runs_detail_rows]
    all_vrams = [float(r["peak_vram_gb"]) for r in runs_detail_rows]

    overall = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "model_id": args.model_id,
        "quantization": runner.effective_quant if not args.dry_run_mock else "dry_run_mock",
        "prompt_source": prompt_src,
        "temperature": args.temperature,
        "runs_per_item": args.runs,
        "num_items": len(items),
        "total_calls": total_runs,
        "json_parse_rate_pct": round(parse_ok_total / max(total_runs, 1) * 100.0, 2),
        "strict_raw_json_rate_pct": round(strict_raw_total / max(total_runs, 1) * 100.0, 2),
        "schema_pass_rate_pct": round(schema_pass_total / max(total_runs, 1) * 100.0, 2),
        "zero_violation_rate_pct": round(zero_viol_total / max(total_runs, 1) * 100.0, 2),
        "mean_value_flip_rate_pct": round(float(np.mean(flip_vals)), 2) if flip_vals else "",
        "mean_source_type_flip_rate_pct": round(float(np.mean(st_flip_vals)), 2) if st_flip_vals else "",
        "mean_latency_sec": round(float(np.mean(all_lats)), 2) if all_lats else 0.0,
        "max_peak_vram_gb": round(float(np.max(all_vrams)), 2) if all_vrams else 0.0,
        "violation_breakdown": dict(sorted(rule_violation_counter.items())),
        "per_field_flip_rate_pct": {
            fn: round(per_field_flip_counter[fn] / max(items_with_stability, 1) * 100.0, 1)
            for fn in REQUIRED_FIELDS
        },
    }

    # Save CSVs & JSON
    detail_csv = out_dir / "vlm_runs_detail.csv"
    if runs_detail_rows:
        with detail_csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(runs_detail_rows[0].keys()))
            w.writeheader()
            w.writerows(runs_detail_rows)

    stab_csv = out_dir / "vlm_stability_summary.csv"
    if stability_rows:
        with stab_csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(stability_rows[0].keys()))
            w.writeheader()
            w.writerows(stability_rows)

    audit_csv = out_dir / "vlm_human_audit_sheet.csv"
    if human_audit_rows:
        with audit_csv.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(human_audit_rows[0].keys()))
            w.writeheader()
            w.writerows(human_audit_rows)

    summary_json = out_dir / "vlm_benchmark_summary.json"
    summary_json.write_text(json.dumps({"overall": overall, "items": stability_rows}, indent=2, ensure_ascii=False), encoding="utf-8")

    # Save visual summary PNG card
    save_vlm_summary_card(item_cards, args.model_id, overall, vis_dir / "vlm_benchmark_summary.png")

    print("\n================ VLM Benchmark Summary ================")
    print(json.dumps(overall, indent=2, ensure_ascii=False))
    print(f"\n[DONE] Saved VLM benchmark results -> {out_dir}")
    print(f"       Runs Detail     : {detail_csv}")
    print(f"       Stability CSV   : {stab_csv}")
    print(f"       Human Audit CSV : {audit_csv}")
    print(f"       Summary PNG     : {vis_dir / 'vlm_benchmark_summary.png'}")


if __name__ == "__main__":
    main()
