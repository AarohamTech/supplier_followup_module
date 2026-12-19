# upload-api: receives call recordings from the phones (python -m callsync serve).
# Data (recordings, index.db, server_config.json, releases) lives in the volume mounted at /data.
FROM python:3.12-slim

WORKDIR /app
COPY requirements.lock.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt

COPY callsync ./callsync

# Same uid as the "harmony" user that owns the existing data folder on the host.
RUN useradd --uid 1000 --create-home callsync
USER callsync

ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8090/health', timeout=8).status == 200 else 1)"

# 4 worker processes; stop grace (compose) lets uploads in progress finish.
CMD ["python", "-m", "callsync", "serve", "--host", "0.0.0.0", "--port", "8090", "--workers", "4", "--data-dir", "/data"]
