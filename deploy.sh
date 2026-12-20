#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

SKIP_TESTS=0
BUILD_ONLY=0
TARGET_ARCH="arm64"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-tests)
      SKIP_TESTS=1
      shift
      ;;
    --build-only)
      BUILD_ONLY=1
      shift
      ;;
    --arch)
      TARGET_ARCH="${2:-arm64}"
      shift 2
      ;;
    -h|--help)
      cat <<'EOF'
Uso: ./deploy.sh [opciones]
  --skip-tests    Omitir pytest y tsc/vite previos al build
  --build-only    Solo compilar la imagen localmente (no transferir por SSH)
  --arch <arch>   Arquitectura destino: arm64 (por defecto) o amd64
EOF
      exit 0
      ;;
    *)
      echo "Opción desconocida: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -f ".deploy.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source ".deploy.env"
  set +a
fi

DEPLOY_HOST="${DEPLOY_HOST:-}"
DEPLOY_USER="${DEPLOY_USER:-}"
DEPLOY_DIR="${DEPLOY_DIR:-~/home-inventory}"
DEPLOY_SSH_PORT="${DEPLOY_SSH_PORT:-22}"
APP_PORT="${APP_PORT:-8081}"
IMAGE_NAME="${IMAGE_NAME:-home-inventory:latest}"

# Detectar motor de contenedores (Podman o Docker)
if command -v podman >/dev/null 2>&1; then
  ENGINE="podman"
elif command -v docker >/dev/null 2>&1; then
  ENGINE="docker"
else
  echo "Error: no se encontró ni podman ni docker en el PATH." >&2
  exit 1
fi

echo "==> Motor de contenedores: $ENGINE (plataforma destino: linux/$TARGET_ARCH)"

if [[ "$SKIP_TESTS" -eq 0 ]]; then
  echo "==> [1/4] Ejecutando pruebas backend (pytest)..."
  if [[ -x "backend/.venv/bin/python" ]]; then
    (cd backend && .venv/bin/python -m pytest -v)
  else
    echo "Aviso: backend/.venv no encontrado, omitiendo pytest local."
  fi

  echo "==> [2/4] Verificando compilación frontend (tsc + vite)..."
  (cd frontend && npm run build)
else
  echo "==> Pruebas omitidas (--skip-tests)."
fi

echo "==> [3/4] Compilando imagen $IMAGE_NAME para linux/$TARGET_ARCH..."
$ENGINE build --platform "linux/$TARGET_ARCH" -t "$IMAGE_NAME" .

if [[ "$BUILD_ONLY" -eq 1 ]]; then
  echo "==> Build completado (--build-only). Imagen lista: $IMAGE_NAME"
  exit 0
fi

if [[ -z "$DEPLOY_HOST" || -z "$DEPLOY_USER" ]]; then
  echo "Error: define DEPLOY_HOST y DEPLOY_USER en .deploy.env (usa .deploy.env.example como base)." >&2
  exit 1
fi

SSH_TARGET="${DEPLOY_USER}@${DEPLOY_HOST}"
SSH_OPTS=(-p "$DEPLOY_SSH_PORT" -o StrictHostKeyChecking=accept-new)

echo "==> [4/4] Transfiriendo imagen a $SSH_TARGET..."
POST_LOAD=""
if [[ "$ENGINE" == "podman" && "$IMAGE_NAME" != */* ]]; then
  POST_LOAD=" && docker tag 'localhost/$IMAGE_NAME' '$IMAGE_NAME' 2>/dev/null || true"
fi

if command -v zstd >/dev/null 2>&1 && ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "command -v zstd >/dev/null 2>&1"; then
  echo "    Usando compresión zstd..."
  $ENGINE save "$IMAGE_NAME" | zstd -T0 -3 | ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "zstd -d | docker load${POST_LOAD}"
else
  echo "    Usando compresión gzip..."
  $ENGINE save "$IMAGE_NAME" | gzip -3 | ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "gzip -d | docker load${POST_LOAD}"
fi

echo "==> Sincronizando docker-compose.prod.yml y reiniciando servicio en $SSH_TARGET..."
ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "mkdir -p $DEPLOY_DIR/data && \
  if [ ! -f $DEPLOY_DIR/.env ]; then \
    KEY=\$(python3 -c 'import secrets; print(secrets.token_hex(32))' 2>/dev/null || openssl rand -hex 32); \
    printf 'SECRET_KEY=%s\nAPP_NAME=Inventario del Hogar\nDATA_DIR=/data\nPORT=%s\n' \"\$KEY\" '${APP_PORT}' > $DEPLOY_DIR/.env; \
    echo '    .env generado automáticamente en $DEPLOY_DIR/.env'; \
  fi"
scp -P "$DEPLOY_SSH_PORT" docker-compose.prod.yml "${SSH_TARGET}:${DEPLOY_DIR}/docker-compose.prod.yml"

ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "cd $DEPLOY_DIR && \
  IMAGE_NAME='$IMAGE_NAME' docker compose -f docker-compose.prod.yml up -d --force-recreate && \
  docker image prune -f >/dev/null"

# The container takes a few seconds to start uvicorn (migrations run on boot): retry for up to ~45 s.
echo "==> Esperando a que la app responda en /api/health..."
HEALTH_CMD="docker exec home-inventory python3 -c \"import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:${APP_PORT}/api/health', timeout=5).read().decode())\""
for attempt in $(seq 1 15); do
  if ssh "${SSH_OPTS[@]}" "$SSH_TARGET" "$HEALTH_CMD" 2>/dev/null; then
    break
  fi
  if [[ "$attempt" -eq 15 ]]; then
    echo "Error: la app no respondió en /api/health. Revisa: ssh $SSH_TARGET docker logs home-inventory" >&2
    exit 1
  fi
  sleep 3
done

echo ""
echo "==> Despliegue completado con éxito en $SSH_TARGET (puerto $APP_PORT)."
