FROM python:3.12-alpine AS builder

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY requirements.txt .
RUN pip install --prefix=/install -r requirements.txt

FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN addgroup -S bot && adduser -S -G bot bot
COPY --from=builder /install /usr/local
WORKDIR /app
COPY bot ./bot
USER bot
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,time,sys; p=os.environ.get('HEARTBEAT_FILE','/tmp/ta-bot-heartbeat'); sys.exit(0 if os.path.exists(p) and time.time()-os.path.getmtime(p)<120 else 1)"
CMD ["python", "-m", "bot"]
