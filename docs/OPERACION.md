# Documentación de Funcionamiento — Inventario del Hogar (`Home-Inventory`)

Esta guía describe la arquitectura, el despliegue directo desde el computador hacia el **Edge 50 Pro** (sin GitHub Actions ni registros externos), el uso diario de la PWA y los procedimientos de respaldo y recuperación.

---

## 1. Arquitectura y Recursos

`Home-Inventory` corre en un **único contenedor Docker ARM64** en el puerto `8081` (`network_mode: host`):

- **Backend**: FastAPI + Uvicorn (Python 3.12), SQLite en modo `WAL` con búsqueda full-text **FTS5** (`unicode61 remove_diacritics 2` para buscar sin tildes).
- **Frontend**: PWA React + Vite + Tailwind v4 servida como archivos estáticos desde el mismo contenedor, con *code-splitting* para carga rápida en móvil.
- **Consumo de memoria**: ~80–120 MB de RAM (no incluye OpenCV ni RapidOCR).
- **Datos persistentes** (montados en `./data:/data` en el teléfono):
  - `/data/inventory.db`: base de datos SQLite principal.
  - `/data/photos/*.webp`: fotos optimizadas (máx. 1200 px, formato WebP).
  - `/data/attachments/*`: boletas, garantías y manuales PDF (hasta 15 MB por archivo).
  - `/data/backups/inventory-backup-latest.zip`: respaldo semanal único reemplazado de forma atómica.

---

## 2. Instalación Inicial en el Edge 50 Pro

En el teléfono (dentro del directorio de despliegue, por ejemplo `~/home-inventory`):

1. Crea el archivo `.env` con una clave `SECRET_KEY` aleatoria de al menos 32 caracteres:
   ```bash
   mkdir -p ~/home-inventory/data
   cd ~/home-inventory
   cat <<EOF > .env
   SECRET_KEY=$(openssl rand -hex 32)
   APP_NAME=Inventario del Hogar
   DATA_DIR=/data
   PORT=8081
   EOF
   ```
2. En **este computador**, copia la plantilla de despliegue y ajusta los datos Tailscale/SSH de tu teléfono:
   ```bash
   cp .deploy.env.example .deploy.env
   # Edita DEPLOY_HOST, DEPLOY_USER, DEPLOY_DIR y DEPLOY_SSH_PORT
   ```
3. Ejecuta el primer despliegue desde la raíz del proyecto:
   ```bash
   ./deploy.sh
   ```
4. Al abrir la app por primera vez en `http://<ip-o-dominio>:8081` (idealmente vía HTTPS con Tailscale Serve / Caddy para habilitar **Web NFC** y cookie `Secure`), crea la cuenta administradora inicial.

---

## 3. Flujo de Compilación Local y Actualización (`./deploy.sh`)

En lugar de compilar en GitHub Actions o dentro del teléfono, el script `./deploy.sh` realiza todo desde este computador (`x86_64`):

1. Ejecuta `pytest` (backend) y `npm run build` (frontend).
2. Compila el frontend y resuelve los *wheels* binarios Python 3.12 para `linux/arm64` de forma nativa en `x86_64` (`--platform=$BUILDPLATFORM`), sin ejecutar comandos dentro de QEMU ni requerir `binfmt_misc`.
3. Transfiere la imagen comprimida con `zstd` (o `gzip` como respaldo automático) directo por SSH:
   ```
   podman save | zstd | ssh <telefono> "zstd -d | docker load"
   ```
4. Sincroniza `docker-compose.prod.yml`, recrea el contenedor y verifica `/api/health`.

Opciones disponibles:
- `./deploy.sh --skip-tests`: omite las pruebas previas para un despliegue rápido.
- `./deploy.sh --build-only`: compila la imagen localmente sin subirla por SSH.
- `./deploy.sh --arch amd64`: compila para `linux/amd64` en lugar de `arm64`.

---

## 4. Guía de Uso Diario de la PWA

### Ubicaciones jerárquicas, NFC y QR
- En **Ubicaciones**, organiza tu hogar en árbol ilimitado (`Habitación → Mueble / Estante → Caja / Cajón`).
- Cada ubicación genera automáticamente un código corto (`/l/{short_code}`) y un **código QR imprimible**.
- **Grabar tag NFC** (Chrome Android sobre HTTPS): entra a la ficha de una caja y toca **«Grabar tag NFC»** acercando un tag `NTAG213/215/216`. Al acercar el teléfono luego, abrirá directamente el contenido de esa caja.
- **Escanear QR** (universal para Android e iOS): en **Ubicaciones** o al **Agregar ítem**, usa el botón **«Escanear QR»** para abrir o asignar una caja con la cámara.

### Agregar ítems y Modo Ráfaga
- En **+ Agregar**, elige entre **Herramienta / Activo** (prestable, con serie y garantía) o **Consumible** (con unidad, stock actual y `stock mínimo`).
- **Modo Ráfaga**: activa el botón **«Modo Ráfaga»** para fijar una ubicación y registrar múltiples objetos seguidos (foto + nombre + cantidad) sin volver a seleccionar la caja.
- **Escáner de códigos de barras**: consulta primero tu inventario local (si existe, permite sumar `+1` en un toque) y luego Open Food Facts / Open Products Facts.

### Compras, Préstamos y Excel/CSV
- **Compras**: muestra automáticamente todos los consumibles con `cantidad <= stock mínimo`, permite marcar **«Marcar repuesto (+N)»** y copiar la lista formateada para WhatsApp.
- **Préstamos**: registra quién tiene cada herramienta, fecha límite y un botón **«Recordatorio»** listo para copiar.
- **Excel / CSV**: importa planillas `.xlsx`/`.csv` creando ubicaciones jerárquicas automáticamente usando `>` (ejemplo: `Bodega > Estante 1 > Caja Roja`) y exporta en `.xlsx`, `.csv` o `.json`.

---

## 5. Respaldos y Recuperación ante Desastres

- El backend genera automáticamente el archivo único `/data/backups/inventory-backup-latest.zip` cada 7 días (reemplazando al anterior de forma atómica con `sqlite3.Connection.backup`).
- Desde **Ajustes**:
  - Cualquier usuario puede generar un respaldo manual (**«Respaldar ahora»**) o descargarlo (**«Descargar»**).
  - Un usuario **Admin** puede restaurar un respaldo completo mediante **«Restaurar .zip»** (`POST /api/backup/restore`), el cual valida la integridad de `inventory.db` antes de reemplazar los datos actuales.
