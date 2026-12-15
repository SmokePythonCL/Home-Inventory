# Inventario del Hogar (`Home-Inventory`)

Aplicación web progresiva (**PWA móvil-first**) autoalojada en Docker (`linux/arm64` / `linux/amd64`) para catalogar herramientas, activos y productos/consumibles del hogar, con ubicaciones jerárquicas, etiquetas **NFC / QR**, escáner de códigos de barras, lista de compras automática, préstamos, boletas/manuales PDF y respaldo semanal automático.

> 📖 **Documentación completa de funcionamiento y operación**: [docs/OPERACION.md](docs/OPERACION.md)

## Características principales

- **Ubicaciones jerárquicas + NFC / QR**: Árbol ilimitado (`Habitación → Mueble → Caja`) con código corto `/l/{short_code}` para grabar en tags NFC (Web NFC en Chrome Android), imprimir códigos QR y escanearlos desde la cámara.
- **Herramientas y Consumibles**:
  - Activos/herramientas con marca, modelo, número de serie, estado, garantía y control de **préstamos**.
  - Consumibles con stock actual, unidad, umbral `min_quantity` y **Lista de Compras** automática.
- **Modo Ráfaga**: Fija una caja/ubicación (manual, NFC o QR) y carga foto + nombre + cantidad de múltiples ítems seguidos.
- **Búsqueda instantánea FTS5**: Sin tildes (`unicode61 remove_diacritics 2`) sobre nombre, marca, modelo, código de barras, serie y notas.
- **Medios y Adjuntos**: Fotos optimizadas en WebP (máx. 1200 px) + boletas, garantías y manuales PDF (hasta 15 MB).
- **Excel/CSV y Respaldo semanal + Restauración**: Importación con creación automática de ubicaciones jerárquicas, respaldo semanal único `.zip` atómico (`inventory-backup-latest.zip`) y restauración `.zip` desde Ajustes.

## Compilación local y despliegue directo (Edge 50 Pro)

Este proyecto se compila localmente en tu computador (`x86_64` con Podman/Docker + `qemu-aarch64`) y se transfiere directamente por SSH/Tailscale sin usar GitHub Actions ni GHCR:

```bash
cp .deploy.env.example .deploy.env
# Configura DEPLOY_HOST, DEPLOY_USER y DEPLOY_DIR en .deploy.env
./deploy.sh
```

Opciones útiles: `./deploy.sh --build-only`, `./deploy.sh --skip-tests`, `./deploy.sh --arch amd64`.

## Desarrollo local

### Backend
```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --reload --port 8081
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

### Tests
```bash
cd backend
.venv/bin/python -m pytest -v
```

## Variables de entorno (`.env`)

| Variable | Descripción | Por defecto |
| --- | --- | --- |
| `SECRET_KEY` | Clave JWT (mín. 32 bytes aleatorios) | — |
| `APP_NAME` | Título de la aplicación | `Inventario del Hogar` |
| `DATA_DIR` | Ruta de datos persistentes | `/data` |
| `PORT` | Puerto HTTP del servicio | `8081` |
| `LOCAL_VLM_BASE_URL` | Endpoint OpenAI-compatible opcional | *(vacío)* |
