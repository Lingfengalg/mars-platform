# -*- coding: utf-8 -*-
"""找低风险过滤规则：尽量不丢真边，同时降精确率分母。"""
import csv, os, sys, itertools, collections
import numpy as np

OUT = sys.argv[1]
rows = list(csv.DictReader(open(os.path.join(OUT, "edge_attribution.csv"), encoding="utf-8-sig")))
print("总", len(rows), "correct", sum(1 for r in rows if r["attribution"] == "correct"))

def ev(name, drop_fn):
    dropped = [r for r in rows if drop_fn(r)]
    kept = [r for r in rows if not drop_fn(r)]
    kc = sum(1 for r in kept if r["attribution"] == "correct")
    dc = sum(1 for r in dropped if r["attribution"] == "correct")
    print(f"{name:46s} drop={len(dropped):3d} (丢真边 {dc:2d}) -> kept={len(kept):3d} correct={kc:2d} "
          f"precision={kc/len(kept):.2%}")
    return len(kept), kc, dc

print("\n--- 单条规则 ---")
for th in (49, 59, 72, 100, 136):
    ev(f"drop support_px <= {th}", lambda r, t=th: int(r["support_px"]) <= t)
for th in (49, 59, 72, 100, 136):
    ev(f"drop single_source & support_px <= {th}",
       lambda r, t=th: r["n_sources"] == "1" and int(r["support_px"]) <= t)
for th in (10, 20, 40):
    ev(f"drop single_source & parallax<{th}? (n=1 already)",
       lambda r, t=th: r["n_sources"] == "1" and float(r["max_source_parallax_deg"]) < t)
ev("drop single_source", lambda r: r["n_sources"] == "1")
ev("drop n_sources<=1 & support<=59", lambda r: int(r["n_sources"]) <= 1 and int(r["support_px"]) <= 59)
ev("drop needs_review", lambda r: r["needs_review"] == "yes")

print("\n--- 组合：单来源 + 低支撑 ---")
for s in (49, 59, 72, 100):
    for ns in (1, 2, 3):
        ev(f"drop n_sources<={ns} & support<={s}",
           lambda r, ss=s, nn=ns: int(r["n_sources"]) <= nn and int(r["support_px"]) <= ss)

print("\n--- correct 在 single_source 里的 support 分布 ---")
ss_c = sorted(int(r["support_px"]) for r in rows if r["n_sources"] == "1" and r["attribution"] == "correct")
print("single-source correct support_px:", ss_c)
ss_a = sorted(int(r["support_px"]) for r in rows if r["n_sources"] == "1")
print("single-source all support_px (前 20):", ss_a[:20])
