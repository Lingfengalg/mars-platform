# -*- coding: utf-8 -*-
r"""
离线预演：不花钱、不需要 key，验证「调用 → 解析 → 落盘 → 记录 → 自查」整条链路是通的。

原理：用一个假的 openai 模块顶替真包，返回一段故意做脏的模型回复（带寒暄、带代码块、
带结尾废话），然后跑真正的 run_vlm.main()，再跑 check_output 验收。

用法：
    python offline_rehearsal.py           # 跑完自动清理演示产物
    python offline_rehearsal.py --keep    # 保留 outputs/offline-mock-vlm/ 供查看

预期结果：最后一行打印 [预演通过]。
如果这行不出现，说明是脚本环境问题（缺包、路径不对），跟 API 无关，先解决它再申请 key。
"""

import os
import subprocess
import sys
import types
from pathlib import Path

KEEP = "--keep" in sys.argv

CANNED = '''好的，我按你的要求分析了这张照片。

```json
{
  "item_id": "item_01",
  "image_ids": ["img_offline.png"],
  "prompt_version": "P1",
  "fields": {
    "name": {"value": "带盖塑料收纳盒", "evidence": "画面中央方形容器，顶面有横向缝隙与凸起卡扣", "source_type": "photo_visible"},
    "category": {"value": "收纳盒", "evidence": "长方体，带可开合盖子", "source_type": "photo_visible"},
    "shape": {"value": "长方体", "evidence": "可见三个面，棱边平直", "source_type": "photo_visible"},
    "movable_or_open_direction": {"value": "向上开盖", "evidence": "缝隙在顶面，卡扣朝上", "source_type": "photo_visible"},
    "no_stack_above": {"value": true, "evidence": "需要向上掀盖，上方要留空", "source_type": "model_inferred"},
    "orientation_constraint": {"value": "必须直立", "evidence": "盖子朝上，倒置会洒出", "source_type": "model_inferred"},
    "stable_poses": {"value": ["直立"], "evidence": "底面平整且面积最大", "source_type": "model_inferred"},
    "center_of_mass_hint": {"value": null, "evidence": "", "source_type": "unknown"}
  },
  "unknown_reason": {"center_of_mass_hint": "看不到内部装了什么"},
  "notes": "背面与底部不可见，未推测尺寸。"
}
```

以上就是我的判断，希望对您有帮助。'''


def make_fake_png(path: Path) -> None:
    """生成一张最简单的测试图，不依赖任何真实照片。"""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (640, 480), (238, 238, 238))
    d = ImageDraw.Draw(img)
    d.rectangle([160, 140, 480, 340], outline=(60, 60, 60), width=4, fill=(210, 214, 220))
    d.line([(160, 170), (480, 170)], fill=(60, 60, 60), width=3)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def install_fake_openai() -> None:
    fake = types.ModuleType("openai")

    class _Msg:
        content = CANNED

    class _Choice:
        message = _Msg()

    class _Resp:
        choices = [_Choice()]

    class _Completions:
        def create(self, **kwargs):                      # noqa: D401
            return _Resp()

    class _Chat:
        completions = _Completions()

    class OpenAI:
        def __init__(self, **kwargs):
            self.chat = _Chat()

    fake.OpenAI = OpenAI
    sys.modules["openai"] = fake


def main() -> int:
    here = Path(__file__).resolve().parent
    os.chdir(here)

    print("=" * 62)
    print("离线预演：不需要 API key，验证整条链路")
    print("=" * 62)

    for mod, pipname in (("PIL", "Pillow"), ("openpyxl", "openpyxl")):
        try:
            __import__(mod)
        except ImportError:
            print(f"[中止] 缺 {pipname}，先执行：pip install {pipname}")
            return 1

    os.environ["MARS_API_KEY"] = "offline-demo-key"
    os.environ["MARS_MODEL"] = "offline-mock-vlm"

    img = here / "_offline" / "img_offline.png"
    make_fake_png(img)
    print(f"[1/4] 测试图已生成：{img.relative_to(here)}")

    install_fake_openai()
    print("[2/4] 已用假 openai 模块顶替真包（不会产生任何网络请求）")

    sys.argv = ["run_vlm.py", "--image", str(img), "--item", "item_01",
                "--model", "offline-mock-vlm", "--runs", "2"]
    import run_vlm
    print("[3/4] 运行 run_vlm.main() ...")
    run_vlm.main()

    produced = sorted((here / "outputs" / "offline-mock-vlm").rglob("*.json"))
    if not produced:
        print("[失败] 没有生成 json，链路断在落盘这一步")
        return 1

    print("\n[4/4] 用 check_output.py 验收 ...")
    sys.stdout.flush()
    rc = subprocess.run([sys.executable, "check_output.py", str(produced[-1])]).returncode

    print("=" * 62)
    if rc == 0:
        print("[预演通过] 脚本、解析、落盘、记录、自查五步全通。")
        print("           换成真 key 之后，只差真实回复内容不同。")
    else:
        print("[预演失败] 链路有问题，先修脚本，不要急着申请 key。")
    print("=" * 62)

    if not KEEP:
        import shutil
        for p in (here / "outputs" / "offline-mock-vlm", here / "_offline"):
            if p.exists():
                shutil.rmtree(p, ignore_errors=True)
        # 记录表里删掉本次预演的两行，避免污染真实实验记录
        rec = here / "records.csv"
        if rec.exists():
            lines = rec.read_text(encoding="utf-8-sig").splitlines()
            keep = [ln for ln in lines if "offline-mock-vlm" not in ln]
            rec.write_text("\n".join(keep) + "\n", encoding="utf-8-sig")
        print("（演示产物已清理，未污染 records.csv）")
    else:
        print("（--keep：演示产物保留在 outputs/offline-mock-vlm/）")

    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
