# Stage 1: Build Frontend PWA natively on build host (x86_64)
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Resolve precompiled Python 3.12 wheels for target architecture natively on build host
FROM --platform=$BUILDPLATFORM python:3.12-slim AS backend-builder

ARG TARGETARCH
WORKDIR /build
COPY backend/requirements.txt ./requirements.txt

RUN set -eux; \
    case "$TARGETARCH" in \
      arm64) PLAT_FLAGS="--platform manylinux_2_28_aarch64 --platform manylinux_2_27_aarch64 --platform manylinux2014_aarch64 --platform linux_aarch64" ;; \
      amd64) PLAT_FLAGS="--platform manylinux_2_28_x86_64 --platform manylinux_2_27_x86_64 --platform manylinux2014_x86_64 --platform linux_x86_64" ;; \
      *) echo "Unsupported TARGETARCH: $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    pip install --no-cache-dir $PLAT_FLAGS --python-version 3.12 --implementation cp --abi cp312 --only-binary=:all: --target /app/site-packages -r requirements.txt

# Stage 3: Final Target Runtime (no RUN commands -> works without QEMU binfmt_misc)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/site-packages \
    DATA_DIR=/data \
    PORT=8081

WORKDIR /app

COPY --from=backend-builder /app/site-packages /app/site-packages
COPY backend/app ./app
COPY --from=frontend-builder /app/frontend/dist ./static

EXPOSE 8081

CMD ["sh", "-c", "python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8081} --no-proxy-headers"]
