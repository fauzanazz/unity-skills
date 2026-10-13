#!/usr/bin/env bash
# Recreate the Kimodo GPU box from a clean Ubuntu host (tested on a V100; sm_70 needs kimodo_textencoder_v100.sh).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
KIMODO_DIR="${KIMODO_DIR:-$HOME/kimodo}"
PYTHON="${PYTHON:-python3}"
TORCH_VERSION="${TORCH_VERSION:-2.7.1}"
MODEL_REPO="${KIMODO_MODEL_REPO:-nvidia/Kimodo-SOMA-RP-v1.1}"

sudo DEBIAN_FRONTEND=noninteractive apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq blender python3-venv python3-dev python3-numpy build-essential cmake git tmux

if [ ! -d "$KIMODO_DIR/.git" ]; then
  git clone https://github.com/nv-tlabs/kimodo.git "$KIMODO_DIR"
fi
"$PYTHON" -m venv "$KIMODO_DIR/.venv"
# shellcheck disable=SC1091
source "$KIMODO_DIR/.venv/bin/activate"
python -m pip install --upgrade pip
python -m pip install --index-url https://download.pytorch.org/whl/cu126 "torch==${TORCH_VERSION}"
python -m pip install -e "$KIMODO_DIR"

# Download the diffusion checkpoint now; the text encoder downloads on first start
# because its Llama base is gated and must use the operator's Hugging Face token.
python - "$MODEL_REPO" <<'PY'
import sys
from huggingface_hub import snapshot_download

snapshot_download(repo_id=sys.argv[1])
PY

install -m 0755 "$HERE/kimodo_fbx.sh" "$HOME/kimodo_fbx.sh"
install -m 0755 "$HERE/bvh2fbx.py" "$HOME/bvh2fbx.py"
install -m 0755 "$HERE/kimodo_textencoder_v100.sh" "$HOME/kimodo_textencoder_v100.sh"
mkdir -p "$KIMODO_DIR/output"

python - <<'PY'
import torch

assert torch.cuda.is_available(), "CUDA is unavailable; Kimodo needs a CUDA GPU"
assert torch.cuda.get_device_capability() == (7, 0), torch.cuda.get_device_capability()
print(f"PyTorch {torch.__version__}; CUDA {torch.version.cuda}; GPU {torch.cuda.get_device_name(0)} sm_70")
PY
printf 'Installed %s in %s; text encoder: start with ~/kimodo_textencoder_v100.sh in tmux (fp16 for sm_70).\n' "$MODEL_REPO" "$KIMODO_DIR"
