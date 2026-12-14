#!/usr/bin/env bash
# Role A GPU Container Health Check (run right after logging into GPU_HOST)
set -e

echo "=== 1. GPU & CUDA ==="
nvidia-smi || echo "NO NVIDIA GPU DETECTED"

echo ""
echo "=== 2. OS, Python & Conda ==="
cat /etc/os-release | grep PRETTY_NAME || true
which python3 python pip conda uv 2>/dev/null || true
python3 --version || true

echo ""
echo "=== 3. Disk & Persistent Mounts ==="
df -h
echo "Home / Root / Data dirs:"
ls -la /root /data /workspace /mnt 2>/dev/null | head -n 40 || true

echo ""
echo "=== 4. Network & Mirror Connectivity (5s timeout) ==="
for url in "https://hf-mirror.com" "https://modelscope.cn" "https://pypi.tuna.tsinghua.edu.cn/simple/" "https://github.com"; do
  code=$(curl -I -s -o /dev/null -w "%{http_code}" --max-time 5 "$url" || echo "FAIL")
  printf "  %-42s -> %s\n" "$url" "$code"
done

echo ""
echo "=== 5. Check Pre-existing Local Model Weights (if any) ==="
find /root /data /workspace /mnt -maxdepth 3 \( -name "*vggt*" -o -name "*depth*" -o -name "*map*" -o -name "*.safetensors" \) 2>/dev/null | head -n 30 || true
