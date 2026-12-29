"""Trusted SSH host selected by the PC operator, never from a phone request."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import Timer

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT.parent/"local_only"
REMOTE = "cd ~/mars-scan/mars-platform && exec ../.venv/bin/python -B -m mars_vision.phone_node --remote-gpu"
STAGES = {"decode", "reconstruct", "calibrate", "segment", "occlusion"}


def ssh_command(host):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", host):
        raise ValueError("请传入本机已配置、已核对主机指纹的 SSH 别名。")
    config = os.environ.get("MARS_SSH_CONFIG")
    args = ["ssh"]
    if config:
        path = Path(config)
        if not path.is_absolute() or not path.is_file():
            raise ValueError("MARS_SSH_CONFIG 必须是电脑端现有 SSH 配置的绝对路径。")
        args.extend(["-F", str(path)])
    return [*args, "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=15", host, REMOTE]


def request(folder, out):
    photos = sorted(folder.glob("*.photo"))
    head = {"area": (folder/"area").read_text("ascii"), "photos": [p.stat().st_size for p in photos]}
    out.write(json.dumps(head).encode("ascii")+b"\n")
    for p in photos:
        with p.open("rb") as src:
            shutil.copyfileobj(src, out)
    out.seek(0)


def response(folder, stream):
    for _ in range(8):
        info = json.loads(stream.readline(4096))
        if info.get("stage") in STAGES:
            (folder/"step").write_text(info["stage"], "ascii")
        elif "issue" in info:
            (folder/"issue").write_text(str(info["issue"])[:400], "utf8")
            raise ValueError("Rejected by node")
        else:
            sizes = info["sizes"]
            if len(sizes) != 2:
                raise ValueError("Missing results")
            for name, n in zip(("report.json.gz", "capture.npz"), sizes):
                if type(n) is not int or not 0 < n <= 36*1024**2:
                    raise ValueError("Invalid size")
                body = stream.read(n)
                if len(body) != n:
                    raise ValueError("Truncated result")
                (folder/name).write_bytes(body)
            return
    raise ValueError("Too many status messages")


def run_job(directory, command):
    # No console prompts, file names or credentials on the wire.
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="-1")
    with tempfile.TemporaryFile(dir=directory) as src, (directory/"worker.log").open("wb") as log:
        request(directory, src)
        with subprocess.Popen(command, cwd=ROOT, stdin=src, stdout=subprocess.PIPE, stderr=log, env=env) as proc:
            timer = Timer(900, proc.kill)
            timer.start()
            try:
                response(directory, proc.stdout)
                if proc.wait(timeout=20):
                    raise RuntimeError("Prediction process failed")
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
