"""Real-photo negative control: no verified A4. Exercise the actual SSH transport and phone API."""
from functools import partial
import argparse
from pathlib import Path
import sys
import tempfile
import time
from zipfile import ZipFile

from fastapi.testclient import TestClient
from prepare import ROOT, DATA, DATASETS, scenes

sys.path.insert(0, str(ROOT/"mars-platform"))
from backend.phone import create_app
from backend.phone_link import run_job, ssh_command


def check(host):
    worker = partial(run_job, command=ssh_command(host))
    with ZipFile(DATA/DATASETS["hope"][0]) as z, tempfile.TemporaryDirectory(dir=DATA) as tmp, TestClient(
        create_app("127.0.0.1", 8098, Path(tmp), runner=worker), base_url="http://127.0.0.1:8098",
        client=("127.0.0.1", 4000),
    ) as client:
        key, folder, _, take = next(scenes("hope", z))
        pair = client.post("/api/pair", headers={"x-mars": "pair"}).raise_for_status().json()
        client.headers["Authorization"] = "Bearer "+pair["token"]
        job = client.post("/api/batches/desk/8").raise_for_status().json()["id"]
        for seq, frame in enumerate(take):
            body = z.read(f"{folder}/rgb/{frame:06}.png")
            client.put(f"/api/batches/{job}/{seq}", content=body).raise_for_status()
        stages = []
        until = time.monotonic()+240
        while time.monotonic() < until:
            status = client.get("/api/status").raise_for_status().json()
            if status["stage"] not in stages:
                stages.append(status["stage"])
            if status["stage"] in ("done", "failed"):
                break
            time.sleep(.5)
        print(key, stages, status["message"])
        assert status["stage"] == "failed" and "A4" in status["message"]
        assert client.get(f"/api/result/{job}/report").status_code == 409
        client.delete("/api/batches/"+job).raise_for_status()
        assert not list(Path(tmp).iterdir())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ssh", required=True)
    check(parser.parse_args().ssh)
