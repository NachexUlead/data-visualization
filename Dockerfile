# syntax=docker/dockerfile:1
FROM node:22.22.0-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/angular.json frontend/tsconfig.json ./
COPY frontend/src ./src
RUN npm run build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OBRA_CONFIG=/app/config.docker.json \
    YOLO_CONFIG_DIR=/data/ultralytics
WORKDIR /app
# Fuentes DejaVu para las leyendas de los PNG (mapa de calor e informe semanal).
RUN apt-get update \
    && apt-get install --no-install-recommends -y fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.lock pyproject.toml ./
RUN python -m pip install -r requirements.lock
COPY obra ./obra
RUN python -m pip install --no-deps -e . \
    && groupadd --gid 10001 obra \
    && useradd --uid 10001 --gid obra --no-create-home obra \
    && mkdir -p /data /models /images \
    && chown obra:obra /data
COPY --from=frontend /build/frontend/dist/obra/browser ./frontend/dist/obra/browser
COPY docker/config.docker.json docker/config.images.json docker/config.drive.json ./
USER obra
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/state', timeout=4).close()"]
CMD ["python", "-m", "uvicorn", "obra.api:app", "--host", "0.0.0.0", "--port", "8000"]

# Software tests only; the temporary fixtures are not project photographs.
FROM runtime AS test
COPY tests ./tests
RUN python -m pytest -q -p no:cacheprovider

# Optional CPU detector, built only when explicitly selecting this target.
FROM runtime AS detection
USER root
RUN apt-get update \
    && apt-get install --no-install-recommends -y libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu \
    && python -m pip install -e '.[detection]'
USER obra

# Default image does not install or download detector weights.
FROM runtime AS app
