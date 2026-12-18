# callasr-api: the IndicConformer transcription model behind an HTTP API, on the NVIDIA GPU.
#
# The CUDA/cuDNN libraries come from the pip wheels (torch, nvidia-*), so a plain Python base is enough;
# the host only needs the NVIDIA driver and the NVIDIA Container Toolkit (docker run --gpus all).
# The model (2.4 GB, gated on Hugging Face) is NOT in the image: mount the folder at /models, read-only.
#
#   docker compose up -d --build          (see docker-compose.yml)
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

WORKDIR /app
COPY requirements.txt requirements-api.txt constraints.txt ./
# constraints.txt = exact versions frozen from the server's working venv (torch, onnxruntime, CUDA libs...),
# so the container runs the same tested stack.
RUN uv pip install --system --no-cache -r requirements.txt -r requirements-api.txt -c constraints.txt

COPY callasr ./callasr

RUN useradd --create-home --uid 1000 callasr
USER callasr

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONWARNINGS=ignore::FutureWarning \
    HF_HUB_OFFLINE=1 \
    CALLASR_MODELS=/models \
    CALLASR_ENGINE=multi-rnnt

EXPOSE 8100
HEALTHCHECK --interval=30s --timeout=10s --start-period=180s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=8).status == 200 else 1)"

CMD ["python", "-m", "callasr", "serve", "--host", "0.0.0.0", "--port", "8100"]
