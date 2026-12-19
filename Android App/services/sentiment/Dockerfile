# sentiment-api: Marathi sentiment (L3Cube MahaBERT marathi-sentiment-md) on the CPU.
# The model (CC-BY-4.0, ~900 MB) is downloaded at build time, so the service never needs the internet.
FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir "transformers>=4.50,<6" "fastapi>=0.115,<1" "uvicorn[standard]>=0.34,<1" huggingface_hub

ARG SENTIMENT_MODEL=l3cube-pune/marathi-sentiment-md
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('${SENTIMENT_MODEL}', local_dir='/models/marathi-sentiment-md', allow_patterns=['*.json','*.txt','model.safetensors'])"

COPY app.py ./
RUN useradd --uid 1000 --create-home svc
USER svc
ENV PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 SENTIMENT_MODEL=${SENTIMENT_MODEL}
EXPOSE 8200
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8200/health', timeout=8).status == 200 else 1)"
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8200", "--workers", "1", "--no-access-log"]
