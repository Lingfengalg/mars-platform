"""Exercise actual network handlers and actual CPU worker on the repository's synthetic JPEGs."""
import argparse
from functools import partial
from pathlib import Path
import json
import sys
import tempfile
import time

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/"mars-platform"))

from backend.phone import create_app, PRIVATE
from backend.phone_link import run_job, ssh_command
from mars_vision.io import unpack


def smoke(ssh=None):
    source = ROOT/"ai-storage-assistant/role_a_recon/data/dev_synthetic_cabinet/00_raw_images"
    photos = sorted(source.glob("*.jpg"))
    assert len(photos) == 8
    python = PRIVATE/"scan_env"/("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    command = ssh_command(ssh) if ssh else [str(python), "-X", "utf8", "-B", "-m", "mars_vision.phone_node"]
    worker = partial(run_job, command=command)
    start = time.monotonic()
    stages = []
    with tempfile.TemporaryDirectory(dir=PRIVATE) as tmp, TestClient(
        create_app("127.0.0.1", 8098, Path(tmp), runner=worker), base_url="http://127.0.0.1:8098",
        client=("127.0.0.1", 4000),
    ) as c:
        token = c.post("/api/pair", headers={"x-mars": "pair"}).raise_for_status().json()["token"]
        c.headers["Authorization"] = "Bearer "+token
        job = c.post("/api/batches/desk/8").raise_for_status().json()["id"]
        for i, photo in enumerate(photos):
            c.put(f"/api/batches/{job}/{i}", content=photo.read_bytes()).raise_for_status()
        while True:
            state = c.get("/api/status").raise_for_status().json()
            if state["stage"] not in stages:
                stages.append(state["stage"])
                print(stages[-1], flush=True, file=sys.stderr)
            if state["stage"] == "done":
                break
            if state["stage"] == "failed":
                logfile = next(Path(tmp).glob("*/worker.log"))
                print(logfile.read_text("utf8", errors="replace")[-1800:], file=sys.stderr)
                raise RuntimeError(state["message"])
            assert time.monotonic()-start < 650
            time.sleep(.5)
        doc = c.get(f"/api/result/{job}/report").raise_for_status().json()
        cap = unpack(c.get(f"/api/result/{job}/capture").raise_for_status().content)
        assert doc['device'] == ('cuda' if ssh else 'cpu')
        assert len(cap.frames) == len(photos) and doc["cloud"] and not doc["execution_authorized"]
        assert not list(Path(tmp).rglob("*.photo"))
        c.delete(f"/api/batches/{job}").raise_for_status()
        assert not list(Path(tmp).iterdir())
    return dict(source="dev_synthetic_cabinet JPEGs only", views=len(photos), stages=stages,
                elapsed_seconds=round(time.monotonic()-start, 1), method=doc["method"], device=doc["device"],
                reference=doc["calibration"], candidate_count=len(doc["tracks"]),
                category_hints=[t["category"] for t in doc["tracks"] if "category" in t],
                edges_by_view=[len(f["edges"]) for f in doc["frames"]],
                voxels=dict(zip(doc["states"], doc["totals"])), alignment_warning=doc["alignment_warning"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ssh", help="Explicitly test a trusted remote alias with synthetic fixtures only")
    print(json.dumps(smoke(parser.parse_args().ssh), indent=2, ensure_ascii=False))
