"""Build a code-only archive for one authorised Linux worker. Never archive a whole workspace."""
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[1]
PARTS = ("__init__", "capture", "fragments", "identity", "interfaces", "io", "occlusion", "report",
         "volume", "phone_geometry", "phone_node", "phone_worker")


def build():
    out = ROOT/"local_only"/"mars-scan.tar.gz"
    out.parent.mkdir(exist_ok=True)
    members = {f"mars-platform/mars_vision/{module}.py": f"mars-platform/mars_vision/{module}.py"
               for module in PARTS}
    mapper = "ai-storage-assistant/integration_lab/pixel_to_3d_map.py"
    members[mapper] = mapper
    members["setup_node.sh"] = "artifacts/2026-12-20/phone-scan/setup_node.sh"
    with tarfile.open(out, "w:gz") as tar:
        for name, src in members.items():
            path = ROOT/src
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError(src)
            entry = tarfile.TarInfo(name)
            entry.size = path.stat().st_size
            entry.mode = 0o600
            with path.open("rb") as f:
                tar.addfile(entry, f)
    print(out)


if __name__ == "__main__":
    build()
