"""One isolated prediction per SSH session. No HTTP port, ledger, remote path or pickle."""
import json
import os
from pathlib import Path
import sys
import tempfile


def receive(src, folder):
    head = json.loads(src.readline(1024))
    sizes = head["photos"]
    if (head["area"] not in ("desk", "floor") or not 4 <= len(sizes) <= 12
            or any(type(n) is not int or not 0 < n <= 24*1024**2 for n in sizes)
            or sum(sizes) > 144*1024**2):
        raise ValueError("Invalid request")
    (folder/"area").write_text(head["area"], "ascii")
    for i, n in enumerate(sizes):
        body = src.read(n)
        if len(body) != n:
            raise ValueError("Short photo")
        (folder/f"{i:02}.photo").write_bytes(body)


def serve(src, dest, device):
    from .phone_worker import PRIVATE, run, ScanError

    def send(**data):
        dest.write(json.dumps(data, ensure_ascii=False).encode("utf8")+b"\n")
        dest.flush()

    with tempfile.TemporaryDirectory(dir=PRIVATE, prefix="scan_") as tmp:
        folder = Path(tmp)
        receive(src, folder)
        try:
            run(folder, lambda stage: send(stage=stage), device)
        except ScanError as exc:
            send(issue=str(exc))
            return
        except Exception as exc:
            if "out of memory" in str(exc).lower():
                send(issue="推理节点内存不足，请减至 4–6 张重试。")
                return
            raise
        blobs = [(folder/name).read_bytes() for name in ("report.json.gz", "capture.npz")]
        send(sizes=list(map(len, blobs)))
        for blob in blobs:
            dest.write(blob)
        dest.flush()


if __name__ == "__main__":
    # GPU is opt-in only on the remote Linux node. No device auto-selection.
    device = "cuda" if sys.argv[1:] == ["--remote-gpu"] and sys.platform == "linux" else "cpu"
    if device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1")
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as channel:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        serve(sys.stdin.buffer, channel, device)
