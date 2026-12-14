#!/usr/bin/env bash
# Setup isolated Python venvs on the Ubuntu 24.04 GPU container (per v2 rule 2.4: one env per model)
# Usage:
#   bash scripts/setup_4090d_envs.sh vggt
#   bash scripts/setup_4090d_envs.sh da3
#   bash scripts/setup_4090d_envs.sh mapanything
set -euo pipefail

TARGET="${1:-all}"
WORK_ROOT="${MARS_WORK_ROOT:-$HOME/mars_role_a}"
PIP_INDEX="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"

mkdir -p "$WORK_ROOT/envs" "$WORK_ROOT/repos" "$WORK_ROOT/weights"
echo "[INFO] WORK_ROOT=$WORK_ROOT | HF_ENDPOINT=$HF_ENDPOINT | PIP_INDEX=$PIP_INDEX"

install_base_torch() {
  local venv_dir="$1"
  python3 -m venv "$venv_dir"
  "$venv_dir/bin/pip" install -U pip -i "$PIP_INDEX"
  # PyTorch 2.5.1 + cu124 works smoothly on RTX 4090 D (sm_89) and CUDA 12.2+ drivers
  "$venv_dir/bin/pip" install torch torchvision --index-url https://download.pytorch.org/whl/cu124
  "$venv_dir/bin/pip" install numpy pillow huggingface_hub safetensors -i "$PIP_INDEX"
}

setup_vggt() {
  local v="$WORK_ROOT/envs/mars_vggt"
  echo "=== Setting up mars_vggt ==="
  install_base_torch "$v"
  if [ ! -d "$WORK_ROOT/repos/vggt" ]; then
    git clone --depth 1 https://github.com/facebookresearch/vggt.git "$WORK_ROOT/repos/vggt"
  fi
  "$v/bin/pip" install -r "$WORK_ROOT/repos/vggt/requirements.txt" -i "$PIP_INDEX" || true
  "$v/bin/pip" freeze > "$WORK_ROOT/envs/requirements_mars_vggt.txt"
  echo "[OK] mars_vggt ready. Export VGGT_REPO=$WORK_ROOT/repos/vggt"
}

setup_da3() {
  local v="$WORK_ROOT/envs/mars_da3"
  echo "=== Setting up mars_da3 (Depth Anything 3) ==="
  install_base_torch "$v"
  if [ ! -d "$WORK_ROOT/repos/Depth-Anything-3" ]; then
    git clone --depth 1 https://github.com/ByteDance-Seed/Depth-Anything-3.git "$WORK_ROOT/repos/Depth-Anything-3"
  fi
  "$v/bin/pip" install -e "$WORK_ROOT/repos/Depth-Anything-3" -i "$PIP_INDEX"
  "$v/bin/pip" freeze > "$WORK_ROOT/envs/requirements_mars_da3.txt"
  echo "[OK] mars_da3 ready."
}

setup_mapanything() {
  local v="$WORK_ROOT/envs/mars_mapanything"
  echo "=== Setting up mars_mapanything ==="
  install_base_torch "$v"
  if [ ! -d "$WORK_ROOT/repos/map-anything" ]; then
    git clone --depth 1 https://github.com/facebookresearch/map-anything.git "$WORK_ROOT/repos/map-anything"
  fi
  "$v/bin/pip" install -e "$WORK_ROOT/repos/map-anything" -i "$PIP_INDEX"
  "$v/bin/pip" freeze > "$WORK_ROOT/envs/requirements_mars_mapanything.txt"
  echo "[OK] mars_mapanything ready."
}

case "$TARGET" in
  vggt) setup_vggt ;;
  da3) setup_da3 ;;
  mapanything) setup_mapanything ;;
  all)
    setup_vggt
    setup_da3
    setup_mapanything
    ;;
  *)
    echo "Usage: $0 {vggt|da3|mapanything|all}"
    exit 1
    ;;
esac
