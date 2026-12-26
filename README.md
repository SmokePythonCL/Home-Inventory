# Inventario del Hogar (`Home-Inventory`)

Aplicación web progresiva (**PWA móvil-first**) autoalojada en Docker (`linux/arm64` / `linux/amd64`) para catalogar herramientas, activos y productos/consumibles del hogar, con ubicaciones jerárquicas, etiquetas **NFC / QR**, escáner de códigos de barras, lista de compras automática, préstamos, boletas/manuales PDF y respaldo semanal automático.

> 📖 **Documentación completa de funcionamiento y operación**: [docs/OPERACION.md](docs/OPERACION.md)

## Capturas de pantalla

### Inventario principal

![Inventario principal](docs/screenshots/inventory.png)

### Vistas clave

| Detalle de ítem | Ubicaciones jerárquicas |
| :---: | :---: |
| ![Detalle de ítem](docs/screenshots/item-detail.png) | ![Ubicaciones jerárquicas](docs/screenshots/locations.png) |

| Etiqueta QR / NFC de ubicación | Compras por correo |
| :---: | :---: |
| ![Etiqueta QR de ubicación](docs/screenshots/location-qr.png) | ![Compras por correo](docs/screenshots/inbox.png) |

### Vista móvil (PWA)

<p align="center">
  <img src="docs/screenshots/mobile-add-item.png" alt="Agregar ítem en vista móvil PWA" width="320" />
</p>

## Características principales

- **Ubicaciones jerárquicas + NFC / QR**: Árbol ilimitado (`Habitación → Mueble → Caja`) con código corto `/l/{short_code}` para grabar en tags NFC (Web NFC en Chrome Android), imprimir códigos QR y escanearlos desde la cámara.
- **Herramientas y Consumibles**:
  - Activos/herramientas con marca, modelo, número de serie, estado, garantía y control de **préstamos**.
  - Consumibles con stock actual, unidad, umbral `min_quantity` y **Lista de Compras** automática.
- **Modo Ráfaga**: Fija una caja/ubicación (manual, NFC o QR) y carga foto + nombre + cantidad de múltiples ítems seguidos.
- **Buscador global** (`Ctrl/Cmd+K`): ítems y ubicaciones, sin tildes, por subcadena y con tolerancia a errores de tipeo (FTS5 + trigram).
- **Fichas con IA**: Gemini (o un VLM local) lee la foto, la etiqueta y la boleta y rellena la ficha.
- **Compras desde el correo**: reenvía tus compras a una dirección de servicio (Cloudflare Email Worker); un filtro automático descarta la publicidad y cada compra queda lista para importar al inventario.
- **Servidor MCP con OAuth 2.1** en `/api/mcp` para Claude, Gemini y otros asistentes ([docs/MCP_SETUP.md](docs/MCP_SETUP.md)).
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
| `GEMINI_API_KEY` / `GEMINI_MODEL` | IA para fichas y correos; el modelo se puede cambiar en Ajustes | *(vacío)* / `gemini-3.8-flash` |
| `GEMINI_FALLBACK_MODEL` | Modelo que se intenta si el principal falla | `gemini-3.5-flash-lite` |
| `AI_PROVIDER` | `auto`, `gemini` o `local` | `auto` |
| `LOCAL_VLM_BASE_URL` | Endpoint OpenAI-compatible opcional (respaldo de Gemini) | *(vacío)* |
| `MAIL_WEBHOOK_SECRET` | Secreto compartido con el Worker de correo (`mail-worker/`) | *(vacío)* |
| `MAIL_ADDRESS` | Dirección a la que se reenvían las compras | *(vacío)* |
| `MAIL_RETENTION_DAYS` | Días que se guardan los correos ya revisados | `30` |
| `PUBLIC_URL` | Origen público del MCP/OAuth | *(vacío)* |
| `TURNSTILE_SITE_KEY` / `TURNSTILE_SECRET` | Captcha en los inicios de sesión desde internet | *(vacío)* |

Detalle de cada integración en [docs/OPERACION.md](docs/OPERACION.md) (secciones 6–9).
