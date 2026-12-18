# pipeline: coordinates upload-api -> asr-api -> sentiment-api + analysis-api, stores and serves results.
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115,<1" "uvicorn[standard]>=0.34,<1" "httpx>=0.27,<1"
COPY store.py clients.py worker.py bridge.py app.py migrate.py ./
RUN useradd --uid 1000 --create-home svc
USER svc
ENV PYTHONUNBUFFERED=1 PIPELINE_DB=/data/pipeline.db
EXPOSE 8400
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8400/health', timeout=8).status == 200 else 1)"
# One process: the stage threads run inside it.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8400", "--workers", "1", "--no-access-log", "--timeout-graceful-shutdown", "150"]
