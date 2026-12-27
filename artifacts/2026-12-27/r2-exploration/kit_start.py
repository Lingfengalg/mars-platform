"""Run as run.py from one extracted role kit. Standard library, entirely offline."""
import hashlib
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
EDITABLE = {"strategy.py", "methods.py", "pose_trial.py", "SUBMISSION.md"}


def verify():
    entries = {}
    for line in (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8-sig").splitlines():
        digest, name = line.split("  ", 1)
        path = PurePosixPath(name)
        if (path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name
                or not name or name in entries or not (ROOT/path).resolve().is_relative_to(ROOT)):
            raise ValueError("invalid manifest entry")
        entries[name] = digest
    required = {"ROLE.txt", "public_trial.py", "strategy.py", "run.py"}
    if not required.issubset(entries):
        raise ValueError("incomplete manifest")
    for name, expected in entries.items():
        with (ROOT/name).open("rb") as f:
            actual = hashlib.file_digest(f, "sha256").hexdigest()
        if actual != expected:
            if name not in EDITABLE or "--strict" in sys.argv:
                raise ValueError("changed file: " + name)
            print("Your edited candidate:", name)
    print("Kit checked:", len(entries), "entries")


if __name__ == "__main__":
    verify()
    if "--strict" not in sys.argv:
        import public_trial
        public_trial.main()
