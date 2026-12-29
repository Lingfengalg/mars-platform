#!/usr/bin/env bash
# Run ONLY on the allocated Ubuntu GPU node, in ~/mars-scan. No server port is opened.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
  echo "Expected the Linux x86_64 GPU container." >&2
  exit 1
fi
nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv
if [[ ! -x .venv/bin/python ]]; then python3.12 -m venv --without-pip .venv; fi
py=.venv/bin/python
export PIP_DISABLE_PIP_VERSION_CHECK=1
if ! "$py" -m pip --version >/dev/null 2>&1; then
  # Minimal Ubuntu containers may lack both pip and ensurepip. Never change system Python.
  "$py" - <<'PY'
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen

wheel = Path("local_only/pip-25.3-py3-none-any.whl")
wheel.parent.mkdir(exist_ok=True)
expected = "9655943313a94722b7774661c21049070f6bbb0a1516bf02f7c8d5d9201514cd"
if not wheel.exists():
    with urlopen("https://pypi.org/pypi/pip/25.3/json", timeout=30) as src:
        url = next(f["url"] for f in json.load(src)["urls"] if f["filename"] == wheel.name)
    if not url.startswith("https://files.pythonhosted.org/"):
        raise SystemExit("Unexpected pip distribution host")
    with urlopen(url, timeout=60) as src:
        wheel.write_bytes(src.read(3000000))
if hashlib.sha256(wheel.read_bytes()).hexdigest() != expected:
    raise SystemExit("pip wheel digest mismatch")
subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", str(wheel)],
               env=dict(os.environ, PYTHONPATH=str(wheel.resolve())), check=True)
PY
fi
"$py" -m pip install --index-url https://download.pytorch.org/whl/cu128 torch==2.8.0 torchvision==0.23.0
"$py" -c 'import torch; assert torch.cuda.is_available(), "Check the allocated GPU and driver before continuing"'
"$py" -m pip install numpy==1.26.4 opencv-python-headless==4.11.0.86 pillow-heif einops \
  huggingface_hub imageio omegaconf evo e3nn moviepy==1.0.3 plyfile safetensors trimesh \
  pycolmap timm addict scikit-learn
"$py" -m pip install --no-deps depth-anything-3==0.1.1
"$py" -c 'from depth_anything_3.api import DepthAnything3; import torchvision'
mkdir -p local_only/DA3-LARGE-1.1
fetch() {
  if [[ -f "$1" ]] && echo "$2  $1" | sha256sum --check --status; then return; fi
  curl --fail --location --retry 2 --output "$1.part" "$3"
  echo "$2  $1.part" | sha256sum --check
  mv "$1.part" "$1"
}
model=https://huggingface.co/depth-anything/DA3-LARGE-1.1/resolve/0e109ae307c5982f319a67cf6f9f99ccdc0ec97c
fetch local_only/DA3-LARGE-1.1/config.json 744dcaf53859490ed92fc6cb98d68d3daf624b8c54533aaf604bdb53f06321f5 "$model/config.json"
fetch local_only/DA3-LARGE-1.1/model.safetensors 739905c423cf0d6ccaf9e61a8401d82ba1ac32d7f4d3ee6dca8f92b377633f64 "$model/model.safetensors"
fetch local_only/maskrcnn.pth 73cbd0190fcbe3ba339921fbce2c3a0b6bb9126c9a133c85e43a2a8e060a109e https://download.pytorch.org/models/maskrcnn_resnet50_fpn_v2_coco-73cbd019.pth
cd mars-platform
../.venv/bin/python -B -c 'from mars_vision.phone_worker import WEIGHTS, DETECTOR; assert DETECTOR.exists() and WEIGHTS.is_dir()'
echo "MARS scan worker installed. Run a smoke capture before using private photos."
