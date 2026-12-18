#!/usr/bin/env bash
# Sets up callasr on a Linux box with an NVIDIA GPU (tested: RTX 4060 Ti, driver 595 / CUDA 13.2).
# No sudo. Needs ffmpeg and uv (https://docs.astral.sh/uv/). Run from the asr/ folder.
set -e
export PATH=$HOME/.local/bin:$PATH
uv venv --python 3.12 .venv
export VIRTUAL_ENV=$PWD/.venv
uv pip install -r requirements.txt
.venv/bin/python - <<PY
import torch, onnxruntime as ort
ort.preload_dlls()
print("torch", torch.__version__, "| GPU:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "NONE")
print("onnxruntime", ort.__version__, ort.get_available_providers())
PY
echo
echo "Next: accept the terms at https://huggingface.co/ai4bharat/indic-conformer-600m-multilingual,"
echo "then: uvx hf auth login   (read token). The model (2.4 GB) downloads on first use."
