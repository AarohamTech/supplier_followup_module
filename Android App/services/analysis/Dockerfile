# analysis-api: call summary, follow-up tasks and contact mood with Claude (Anthropic SDK).
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "anthropic>=2.20,<3" "fastapi>=0.115,<1" "uvicorn[standard]>=0.34,<1"
COPY analysis.py app.py ./
RUN useradd --uid 1000 --create-home svc
USER svc
ENV PYTHONUNBUFFERED=1
EXPOSE 8300
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8300/health', timeout=8).status == 200 else 1)"
# 2 workers: Claude calls are network-bound and can overlap.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8300", "--workers", "2", "--no-access-log"]
