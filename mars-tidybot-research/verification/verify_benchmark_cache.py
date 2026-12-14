"""
TidyBot 官方基准缓存离线复现脚本（无需 OpenAI API Key / 已停服的 text-davinci-003 接口）。

说明：
1. 原始仓库在 benchmark/data/openai-cache.pkl 中随库附带了官方运行时生成的 821 条 OpenAI text-davinci-003 响应缓存。
2. 直接运行 `python openai_cache.py` 会因缺少 `openai` 包而报错 (`ModuleNotFoundError: No module named 'openai'`)。
3. 本脚本仅注入最小 `openai.openai_object.OpenAIObject` 反序列化存根以读取官方缓存；若发生任何缓存未命中 (cache miss)，会显式抛出 RuntimeError，绝不伪造推理结果。
"""

import json
import os
import sys
import types
from pathlib import Path
import numpy as np
import yaml

# 注入最小反序列化存根，避免调用联网 API
openai_mod = types.ModuleType("openai")
openai_obj_mod = types.ModuleType("openai.openai_object")


class OpenAIObject(dict):
    def __init__(self, *args, **kwargs):
        super().__init__()

    def __setstate__(self, state):
        self.update(state)


class DummyRateLimitError(Exception):
    pass


def _fail_on_live_api(**kwargs):
    raise RuntimeError("CACHE MISS: attempted live OpenAI API call")


openai_mod.error = types.SimpleNamespace(RateLimitError=DummyRateLimitError)
openai_mod.Completion = types.SimpleNamespace(create=_fail_on_live_api)
openai_mod.openai_object = openai_obj_mod
openai_obj_mod.OpenAIObject = OpenAIObject
sys.modules["openai"] = openai_mod
sys.modules["openai.openai_object"] = openai_obj_mod

ROOT = Path(__file__).resolve().parent.parent
TIDYBOT_DIR = ROOT / "sources" / "tidybot-main"
BENCH_DIR = TIDYBOT_DIR / "benchmark"
SERVER_DIR = TIDYBOT_DIR / "server"

sys.path.insert(0, str(BENCH_DIR))
import benchmark  # noqa: E402
from openai_cache import Completion  # noqa: E402


def load_notebook_namespace(nb_path: Path):
    with open(nb_path, "r", encoding="utf-8") as f:
        nb = json.load(f)
    ns = {
        "np": np,
        "benchmark": benchmark,
        "Completion": Completion,
        "yaml": yaml,
        "tqdm": lambda x: x,
        "utils": types.SimpleNamespace(print_colored=lambda *a, **kw: None),
    }
    for cell in nb["cells"]:
        if cell["cell_type"] != "code":
            continue
        src = "".join(cell["source"])
        # 跳过顶层执行单元格，只加载函数定义
        if "def " not in src:
            continue
        exec(src, ns)
    return ns


def run_benchmark_verification():
    scenarios = benchmark.load_scenarios(str(BENCH_DIR / "scenarios.yml"))
    print(f"Loaded {len(scenarios)} benchmark scenarios from benchmark/scenarios.yml")

    # 统计基准数据集基本信息
    total_seen = sum(len(s.seen_placements) for s in scenarios)
    total_unseen = sum(len(s.unseen_placements) for s in scenarios)
    unique_receps = sorted({r for s in scenarios for r in s.receptacles})
    unique_objs = sorted({o for s in scenarios for o in s.seen_objects + s.unseen_objects})
    print(f"Stats: seen_placements={total_seen}, unseen_placements={total_unseen}, unique_receptacles={len(unique_receps)}, unique_objects={len(unique_objs)}")

    methods = [
        ("method_summarization.ipynb", ["unseen", "seen"]),
        ("method_examples_only.ipynb", [None]),
        ("method_commonsense.ipynb", ["unseen", "seen"]),
        ("method_placement_only.ipynb", ["unseen", "seen"]),
    ]

    results = {}
    for nb_name, splits in methods:
        ns = load_notebook_namespace(BENCH_DIR / nb_name)
        for sp in splits:
            if sp is None:
                accs = ns["evaluate"](scenarios)
                key = f"{nb_name} (unseen)"
            else:
                accs = ns["evaluate"](scenarios, sp)
                key = f"{nb_name} ({sp})"
            mean_acc = float(np.mean(accs))
            results[key] = {
                "mean_raw": mean_acc,
                "mean_pct": round(mean_acc * 100, 1),
                "n_scenarios": len(accs),
            }
            print(f"  {key}: {mean_acc:.6f} ({mean_acc*100:.1f}%)")

    # 逐一输出各 sorting criteria（tag）的分组精度，核对论文 Table 3
    ns_sum = load_notebook_namespace(BENCH_DIR / "method_summarization.ipynb")
    accs_sum_unseen = ns_sum["evaluate"](scenarios, "unseen")
    ns_ex = load_notebook_namespace(BENCH_DIR / "method_examples_only.ipynb")
    accs_ex_unseen = ns_ex["evaluate"](scenarios)

    tags_order = ["category", "attribute", "function", "subcategory", "multiple categories"]
    print("\nBreakdown by sorting criteria (unseen):")
    for tag in tags_order:
        idxs = [i for i, s in enumerate(scenarios) if tag in s.tags]
        m_sum = float(np.mean([accs_sum_unseen[i] for i in idxs])) * 100
        m_ex = float(np.mean([accs_ex_unseen[i] for i in idxs])) * 100
        print(f"  {tag:20s} ({len(idxs):2d}/96): Summarization={m_sum:.1f}% | Examples-only={m_ex:.1f}%")

    # 展示 2 个具体样例的真实输入、LLM 总结与预测结果
    completion = Completion()
    print("\nSample Scenarios (Cached LLM Trace):")
    for idx in [0, 24]:
        s = scenarios[idx]
        sum_prompt = ns_sum["construct_summarization_prompt"](s.seen_objects, s.receptacles, s.seen_placements)
        sum_text = completion.create(sum_prompt)["choices"][0]["text"]
        summary = benchmark.parse_summary(sum_text)
        plc_prompt = ns_sum["construct_placement_prompt"](summary, s.unseen_objects, s.receptacles)
        plc_text = completion.create(plc_prompt)["choices"][0]["text"]
        preds = benchmark.parse_placements(plc_text, s.unseen_objects)
        corrects, acc = benchmark.check_placements(preds, s.unseen_placements)
        print(f"--- Scenario #{idx+1} ({s.room}, tags={s.tags}) ---")
        print(f"  Receptacles: {s.receptacles}")
        print(f"  Seen placements: {s.seen_placements}")
        print(f"  Annotator notes (ground truth summary): {s.annotator_notes}")
        print(f"  LLM summary: {summary}")
        print(f"  Predicted unseen placements: {preds}")
        print(f"  Ground truth unseen: {s.unseen_placements}")
        print(f"  Accuracy: {acc:.3f} ({sum(corrects)}/{len(corrects)})")

    return results


def run_server_summarization_verification():
    print("\n=== Verifying server/summarization.ipynb (9 real-world scenarios) ===")
    ns = load_notebook_namespace(SERVER_DIR / "summarization.ipynb")
    cwd_old = os.getcwd()
    try:
        os.chdir(SERVER_DIR)
        completion = Completion()
        for name in ["test"] + [f"scenario-{i:02d}" for i in range(1, 9)]:
            scenario = ns["load_scenario"](name)
            sum_p = ns["construct_summarization_prompt"](scenario.seen_objects, scenario.receptacles, scenario.seen_placements)
            sum_c = completion.create(sum_p)["choices"][0]["text"]
            summary = benchmark.parse_summary(sum_c)

            cat_p = ns["construct_category_prompt"](summary)
            cat_c = completion.create(cat_p)["choices"][0]["text"]
            categories = ns["parse_categories"](cat_c)

            cat_plc_p = ns["construct_placement_prompt"](summary, categories, scenario.receptacles)
            cat_plc_c = completion.create(cat_plc_p)["choices"][0]["text"]
            cat_placements = dict(benchmark.parse_placements(cat_plc_c, categories))

            prim_sum_p = ns["construct_summarization_primitive_prompt"](scenario.seen_objects, scenario.seen_primitives)
            prim_sum_c = completion.create(prim_sum_p)["choices"][0]["text"]
            summary_prim = benchmark.parse_summary(prim_sum_c)

            cat_prim_p = ns["construct_primitive_prompt"](summary_prim, categories)
            cat_prim_c = completion.create(cat_prim_p)["choices"][0]["text"]
            cat_primitives = dict(ns["parse_primitives"](cat_prim_c))

            with open(SERVER_DIR / "preferences" / f"{name}.yml", "r", encoding="utf-8") as f:
                saved_pref = yaml.safe_load(f)

            match = (
                saved_pref["categories"] == categories
                and saved_pref["placements"] == cat_placements
                and saved_pref["primitives"] == cat_primitives
            )
            print(f"  {name:12s} | match_repo_yaml={match} | categories={categories} | placements={cat_placements} | primitives={cat_primitives}")
    finally:
        os.chdir(cwd_old)


if __name__ == "__main__":
    run_benchmark_verification()
    run_server_summarization_verification()
