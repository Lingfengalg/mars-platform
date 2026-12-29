"""Assemble releasable R2 kits by allowlist. Never copy a private ZIP or its metadata."""
import argparse
import hashlib
import io
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DEC = ROOT / "artifacts/2026-12-27"
LAB = DEC / "r2-exploration"
PILOT = DEC / "r1-evidence-pilot"
WEEK = DEC / "r1-weekly"
NEW_D = HERE.parent / "r2-d"
ROLES = {"A": "depth", "B": "overlap", "D": "foreground", "P": "next-view", "E": "selection"}
TASKS = dict(zip(ROLES, range(8, 13)))
COMMON = "depth_mm confidence valid"
FIELDS = {
    "A": COMMON + " region veto intrinsics axes eye_mm",
    "B": COMMON + " " + " ".join(f"{s}_{f}" for s in ("S0", "S2", "S3", "grid")
                                  for f in ("views", "scores", "masks")),
    "D": COMMON + " xyz_mm available extent_mm noise_mm",
    "P": "visible_mm hidden_mm eye_mm axes intrinsics early_depth_mm cell_mm noise_mm",
}
SCORING = {"A": "sensor_mm", "B": "offsets hw visible full_area", "D": "offsets hw visible full_area"}
DEV = {f"hopeval_{k:06d}" for k in range(1, 11)}
CHOICES = DEV | {f"hope_{k:06d}" for k in (41, 42, 46, 47)} | {
    f"ycbv_{k:06d}" for k in range(48, 60) if k != 52}
URL = "https://github.com/Lingfengalg/mars-platform"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def numbers(path, permitted):
    """Re-encode only numeric derived fields. Ignore RGB, paths, IDs and object arrays."""
    allowed = permitted.split()
    with np.load(path, allow_pickle=False) as a:
        check(set(a.files) - set(allowed) <= {"rgb"}, "unexpected field")
        filtered = {k: a[k] for k in allowed}
    for name, x in filtered.items():
        check(x.dtype.kind in "biuf" and x.ndim <= 4, name)
        if x.ndim == 4:
            check(name == "xyz_mm" and x.dtype.kind == "f" and x.shape == (5, 252, 448, 3), name)
    buf = io.BytesIO()
    np.savez_compressed(buf, **filtered)
    return buf.getvalue()


def start(role):
    if role == "all":
        return """# MARS R2 · 五题轻量合集

只含公开表格、说明、可编辑策略与五题预期结果。Python 3.11+ 标准库即可，不访问网络。
在本目录运行 python -B public_trial.py --out trial-01。单题示例：python -B public_trial.py --role B。
从 TASKS.md 中选自己的问题，修改 strategy.py；评分前先冻结策略，不能反查评分表。
要处理像素或几何，使用 Releases 中对应角色的独立 ZIP。
"""
    more = {
        "A": "可选：改 methods.py 的 custom_a，执行 python -B pixel_trial.py --out pixel-01。",
        "B": "可选：改 methods.py 的 custom_b，执行 python -B pixel_trial.py --out pixel-01。",
        "D": "可选：改 methods.py 的 custom_d，执行 python -B pixel_trial.py --out pixel-01。"
             "用 python -B example/pixel_trial.py --root . --role D --out submitted-01 复跑 #18，"
             "对照 example/scores.csv。提交方法用了已见样本，只是开发集结果。",
        "P": "可选：改 pose_trial.py 的 propose，执行 python -B pose_trial.py --out poses-01.csv。",
        "E": "四种对照和 33 组的评分已在 tables 中，不需要 NumPy。"
    }
    return f"""# MARS R2-{role} · 独立实验包

[任务 #{TASKS[role]}]({URL}/issues/{TASKS[role]}) · 本地题目见 TASKS.md 的 R2-{role} 小节。
完整解压到新目录，在含 run.py 的目录打开终端，不要直接在压缩包中双击脚本。

1. Python 3.11+：python -B run.py --strict 检查文件，python -B run.py 运行基线。不用联网、显卡或其他人的包。
2. 改 strategy.py 的 pick，运行 python -B run.py --out trial-01。目录名每次换一个。初始结果见 expected.csv。
3. {more[role]} 像素或几何进阶实验另需 NumPy；表格路线已足够独立完成。
4. reports 是脱敏周报、实验和复核记录。历史报告中的旧任务不必做。先锁定方法再评分，交 SUBMISSION.md 和逐组结果即可。

公开包剔除 RGB、原图、身份清单和原始 Office 附件。已保留本题所需数值和独立评分；输入字段见 GUIDE.md。
来源、修改与许可见 DATA_SOURCES.md。
"""


def add_reports(entries):
    for name, path in {
        "01-weekly.md": WEEK/"weekly.md", "02-experiments.md": PILOT/"SUMMARY.md",
        "03-review.md": WEEK/"acceptance.md", "04-literature.md": PILOT/"LITERATURE.md",
        "05-r2-baselines.md": LAB/"RESULT.md", "06-foreground.md": NEW_D/"RESULT.md",
        "a_edge_check.csv": WEEK/"a_edge_check.csv", "a_intrinsics_check.csv": WEEK/"a_intrinsics_check.csv",
        "comparison.csv": WEEK/"compare.csv"
    }.items():
        entries["reports/"+name] = portable(path)


def portable(file):
    if file.suffix != ".md":
        return file.read_bytes()
    def link(m):
        url = m[1]
        if url.startswith(("https://", "http://", "#")):
            return m.group(0)
        path, sep, fragment = url.partition("#")
        target = (file.parent/path).resolve()
        route = "tree" if target.is_dir() else "blob"
        return f"]({URL}/{route}/r2-2026-12-29/{target.relative_to(ROOT).as_posix()}{sep}{fragment})"
    text = file.read_text("utf-8-sig")
    if file.parent == NEW_D:
        text = re.sub(r"(?m)^- 日期 / 人员 / 关联 Issue：.*$", "- 2026-12-29 · R2-D · #10", text)
    return re.sub(r"\]\(([^)]+)\)", link, text).encode()


def archive(path, entries):
    checks = "".join(f"{hashlib.sha256(raw).hexdigest()}  {name}\n"
                     for name, raw in sorted(entries.items()))
    entries["SHA256SUMS.txt"] = checks.encode()
    with zipfile.ZipFile(path, "x") as z:
        for name, raw in sorted(entries.items()):
            check(name.isascii() and not any(x in name for x in ("..", "\\", ":")) and not name.startswith("/"),
                  "bad filename")
            check(Path(name).suffix in (".py", ".md", ".csv", ".txt", ".npz"), "bad content type")
            if name.endswith(".npz"):
                check(name.split("/")[0] in ("inputs", "scoring"), name)
            else:
                text = raw.decode("utf-8-sig")
                check(not re.search(r"(?i)://[^/\s:@]+:[^/\s@]+@|github_pat_|-----BEGIN .*PRIVATE KEY"
                                    r"|[A-Z]:[\\/](?:Users|Windows|home|Blog)|wxid_|file://", text), name)
            info = zipfile.ZipInfo(name, (2026, 12, 29, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED if name.endswith(".npz") else zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, raw)


def build(role, data, dest, expected):
    lite = role == "all"
    entries = {"START.md": start(role).encode(), "TASKS.md": portable(ROOT/"team/2026-12-28.md"),
               "GUIDE.md": portable(LAB/"README.md"), "DATA_SOURCES.md": portable(HERE/"DATA_SOURCES.md")}
    for name in ("strategy.py", "public_trial.py", "SUBMISSION.md"):
        entries[name] = portable(LAB/name)
    add_reports(entries)
    for r in ROLES if lite else [role]:
        for kind in ("features", "scores"):
            key = f"tables/{r}_{kind}.csv"
            entries[key] = (LAB/key).read_bytes()
        entries[f"expected/{r}.csv" if lite else "expected.csv"] = (expected/f"{r}.csv").read_bytes()
    if not lite:
        entries["run.py"] = (LAB/"kit_start.py").read_bytes()
        entries["ROLE.txt"] = (role+"\n").encode()
    if role in SCORING:
        for name in ("methods.py", "pixel_trial.py"):
            entries[name] = (LAB/name).read_bytes()
    if role == "P":
        entries["pose_trial.py"] = (LAB/"pose_trial.py").read_bytes()
    if role == "D":
        entries["example/pixel_trial.py"] = (LAB/"pixel_trial.py").read_bytes()
        for name in ("methods.py", "scores.csv", "per_scene.csv"):
            entries["example/"+name] = (NEW_D/name).read_bytes()
    if role in FIELDS:
        for scene in sorted(CHOICES if role == "P" else DEV):
            for group, schema in (("inputs", FIELDS), ("scoring", SCORING)):
                if role in schema:
                    key = f"{group}/{scene}.npz"
                    entries[key] = numbers(data/role/key, schema[role])
    filename = "MARS-R2-all-lite.zip" if lite else f"MARS-R2-{role}-{ROLES[role]}.zip"
    archive(dest/filename, entries)
    print(filename, len(entries), (dest/filename).stat().st_size, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, required=True, help="approved R2 conversion from build_local.py")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    check(not a.out.resolve().is_relative_to(ROOT), "keep archives outside the checkout")
    a.out.mkdir(exist_ok=True, parents=True)
    check(not any(a.out.iterdir()), "expected an empty destination")
    with tempfile.TemporaryDirectory() as temp:
        expected = Path(temp)/"out"
        subprocess.run([sys.executable, "-B", str(LAB/"public_trial.py"), "--out", str(expected)],
                       check=True, stdout=subprocess.DEVNULL)
        for role in ("all", *ROLES):
            build(role, a.data, a.out, expected)
    checks = []
    for p in sorted(a.out.glob("*.zip")):
        with p.open("rb") as f:
            checks.append(f"{hashlib.file_digest(f, 'sha256').hexdigest()}  {p.name}\n")
    (a.out/"SHA256SUMS.txt").write_text("".join(checks), "utf-8", newline="\n")


if __name__ == "__main__":
    main()
