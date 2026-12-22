FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STONE_DATA_MODE=json \
    STONE_STATE_FILE=/var/lib/stone/state.json \
    STONE_FIXTURE_PATH=/app/backend/fixtures/demo_db.json \
    STONE_CONFIG_DIR=/app/config

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# 前端是零构建静态资源（vendored Vue），后端直接托管；不需要 Node 构建阶段。
COPY stone_core /app/stone_core
COPY config /app/config
COPY backend /app/backend
COPY frontend /app/frontend

RUN useradd --create-home --shell /usr/sbin/nologin appuser \
    && mkdir -p /var/lib/stone \
    && chown -R appuser:appuser /var/lib/stone /app
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
