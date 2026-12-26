# Documentación de Funcionamiento — Inventario del Hogar (`Home-Inventory`)

Esta guía describe la arquitectura, el despliegue directo desde el computador hacia el **Edge 50 Pro** (sin GitHub Actions ni registros externos), el uso diario de la PWA y los procedimientos de respaldo y recuperación.

---

## 1. Arquitectura y Recursos

`Home-Inventory` corre en un **único contenedor Docker ARM64** en el puerto `8081` (`network_mode: host`):

- **Backend**: FastAPI + Uvicorn (Python 3.12), SQLite en modo `WAL` con dos índices **FTS5**: palabras con prefijo (`unicode61 remove_diacritics 2`) y `trigram` para subcadenas y errores de tipeo. Las migraciones de esquema se aplican solas al iniciar (`PRAGMA user_version`).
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

### Buscador global
- Lupa en la barra superior, `Ctrl/Cmd + K` o `/` desde cualquier pantalla. Busca ítems (nombre, marca, modelo, código, serie, notas) y ubicaciones (nombre o código corto).
- Tolera tildes, texto a mitad de palabra («aladro» → taladro) y errores de tipeo («taldro»). **«Ver todos en Inventario»** abre la lista completa con filtros.

### Ubicaciones jerárquicas, NFC y QR
- En **Ubicaciones**, organiza tu hogar en árbol ilimitado (`Habitación → Mueble / Estante → Caja / Cajón`).
- Cada ubicación genera automáticamente un código corto (`/l/{short_code}`) y un **código QR imprimible**.
- **Grabar tag NFC** (Chrome Android sobre HTTPS): entra a la ficha de una caja y toca **«Grabar tag NFC»** acercando un tag `NTAG213/215/216`. Al acercar el teléfono luego, abrirá directamente el contenido de esa caja.
- **Escanear QR** (universal para Android e iOS): en **Ubicaciones** o al **Agregar ítem**, usa el botón **«Escanear QR»** para abrir o asignar una caja con la cámara.

### Agregar ítems y Modo Ráfaga
- En **+ Agregar**, elige entre **Herramienta / Activo** (prestable, con serie y garantía) o **Consumible** (con unidad, stock actual y `stock mínimo`).
- **Modo Ráfaga**: activa el botón **«Modo Ráfaga»** para fijar una ubicación y registrar múltiples objetos seguidos (foto + nombre + cantidad) sin volver a seleccionar la caja.
- **Foto bonita**: en «Agregar» o en la ficha (ícono de imagen sobre la foto) puedes **buscar una foto en la web** o **pegar la URL** de una imagen. La búsqueda usa el código de barras (Open Food/Products Facts) y, con `GEMINI_API_KEY`, la búsqueda de Google vía Gemini (fotos citadas y la imagen principal de las páginas de tiendas). La imagen elegida queda como foto principal y tu foto se guarda como adjunto «Foto propia». El servidor descarga la imagen y rechaza URLs que apunten a tu red local.
- **Stock por cantidad**: toca la cantidad (en la lista o en la ficha) para registrar **Usé**, **Repuse** o **Conté** con cualquier cantidad, incluidos decimales (0,75 L). Los botones −/+ siguen sumando de a uno.
- **Varios objetos en una foto**: la IA cuenta sola los objetos. Si hay uno, rellena la ficha. Si hay varios, muestra una tarjeta por objeto con su recorte, para revisar, corregir, sumar al stock de algo que ya tienes u omitir, y se guardan juntos. Los objetos idénticos van en una sola ficha con su cantidad, y un maletín con sus piezas cuenta como uno. Si se equivoca, «Es un solo objeto» repite el análisis. Máximo 20 por foto; para que lea bien marcas y modelos, conviene fotografiar 5 o 6 a la vez.
- **Rellenar con IA**: la foto se analiza sola al elegirla (se apaga en Ajustes → Inteligencia artificial). Si quieres, agrega fotos de la etiqueta, placa de serie o la boleta (imagen o PDF) con **«Etiqueta/boleta»**. **«Rellenar con IA»** completa solo los campos vacíos (los marca en morado) y avisa si ya tienes algo parecido. Después aparece **«Ajustar con IA»**: un chat para corregir la lectura («la marca es Makita», «son 2 unidades», «¿qué voltaje dice la placa?»). Cada mensaje reenvía las fotos y el formulario tal como está, y solo se cambian los campos que el modelo modifica. Requiere `GEMINI_API_KEY` o un VLM local (ver sección 6).
- **Escáner de códigos de barras**: consulta primero tu inventario local (si existe, permite sumar `+1` en un toque) y luego Open Food Facts / Open Products Facts.

### Compras, Préstamos y Excel/CSV
- **Compras**: muestra automáticamente todos los consumibles con `cantidad <= stock mínimo`, permite marcar **«Marcar repuesto (+N)»** y copiar la lista formateada para WhatsApp.
- **Préstamos**: registra quién tiene cada herramienta, fecha límite y un botón **«Recordatorio»** listo para copiar.
- **Excel / CSV**: importa planillas `.xlsx`/`.csv` creando ubicaciones jerárquicas automáticamente usando `>` (ejemplo: `Bodega > Estante 1 > Caja Roja`) y exporta en `.xlsx`, `.csv` o `.json`.

---

## 5. Respaldos y Recuperación ante Desastres

- El backend genera automáticamente el archivo único `/data/backups/inventory-backup-latest.zip` cada 7 días (reemplazando al anterior de forma atómica con `sqlite3.Connection.backup`).
- Desde **Ajustes**:
  - Solo los **Admin** ven la sección de respaldos: generar (**«Respaldar ahora»**), descargar (**«Descargar»**) y restaurar. El `.zip` contiene la base completa, incluidos los hashes de contraseñas.
  - Un usuario **Admin** puede restaurar un respaldo completo mediante **«Restaurar .zip»** (`POST /api/backup/restore`), el cual valida la integridad de `inventory.db` antes de reemplazar los datos actuales.

---

## 6. IA para fichas y correos (Gemini o VLM local)

| Variable | Uso |
| --- | --- |
| `GEMINI_API_KEY` | Clave de [Google AI Studio](https://aistudio.google.com/apikey). |
| `GEMINI_MODEL` | Modelo inicial, por defecto `gemini-3.8-flash`. Se puede cambiar en Ajustes. |
| `GEMINI_FALLBACK_MODEL` | Se intenta si el modelo en uso está saturado, agotó su cuota o fue retirado. `gemini-3.5-flash-lite` por defecto; vacío = ninguno. |
| `GEMINI_THINKING_LEVEL` | `low` por defecto (más rápido); vacío para el valor del modelo. |
| `AI_PROVIDER` | `auto` (Gemini y, si falla, el VLM local), `gemini` o `local`. |
| `LOCAL_VLM_BASE_URL` / `_MODEL` / `_API_KEY` | VLM OpenAI-compatible en la LAN. Lee imágenes, no PDF. |

**Elegir el modelo.** En **Ajustes → Inteligencia artificial** (solo administradores) aparecen los modelos que Google ofrece a tu clave y el VLM local si está configurado. Al tocar **«Probar y guardar»** la app le envía una imagen de prueba y lo guarda solo si responde bien: Google a veces lista modelos que ya no acepta para claves nuevas. Si eliges el modelo local, las fotos y los correos no salen de tu red: no hay respaldo en Gemini. La búsqueda de fotos en la web sí sigue usando Gemini si hay clave, solo con el nombre del producto.

La clave viaja en el header `x-goog-api-key`, nunca en la URL. En el plan gratuito de Gemini, Google puede usar el contenido enviado (fotos, correos) para mejorar sus modelos; con facturación activa no.

## 7. Compras desde el correo (`compras@kran.superx.cl`)

No se lee ningún buzón: los correos de compra se **reenvían** a `compras@kran.superx.cl`. Cloudflare Email Routing los entrega al Worker `home-inventory-mail` (`mail-worker/`), que los envía firmados (HMAC-SHA256) a `POST /api/inbox/email` y no guarda nada. Si el teléfono está apagado, el Worker deja el correo en KV hasta 7 días y lo reintenta cada 15 minutos.

```
Gmail (filtro o reenvío manual) → compras@kran.superx.cl → Email Worker → https://inventario.superx.cl/api/inbox/email
```

**Puesta en marcha** (detalle en `mail-worker/README.md`):

1. Genera el secreto y guárdalo en el `.env` del teléfono como `MAIL_WEBHOOK_SECRET` (más `MAIL_ADDRESS=compras@kran.superx.cl`). Redespliega.
2. Despliega el Worker con el mismo secreto y la lista de remitentes permitidos (`ALLOWED_SENDERS`: tus direcciones y `forwarding-noreply@google.com`).
3. En Cloudflare → `superx.cl` → Email Routing → Routing rules: `compras@kran.superx.cl` → *Send to a Worker* → `home-inventory-mail`.
4. En Gmail → Configuración → Reenvío, agrega `compras@kran.superx.cl`. Google envía un código a esa dirección: aparece en **Ajustes → Compras por correo** (y en la bandeja). Escríbelo en Gmail.
5. Crea un filtro en Gmail que reenvíe las compras, por ejemplo `from:(mercadolibre.cl OR falabella.com OR sodimac.cl OR easy.cl OR paris.cl OR lider.cl)` → *Reenviar a* `compras@kran.superx.cl`. También puedes reenviar a mano cualquier correo («Fwd:»): la app toma el remitente original del bloque citado.

**Filtro automático.** Antes de gastar una llamada a la IA:

- Las reglas por dominio de la tienda mandan. Se aprenden solas: importar una compra marca la tienda como confiable, y tres correos descartados (por la IA o con «No es una compra») sin ninguna compra la silencian. Un silencio aprendido deja pasar igual los correos con número de pedido. Las reglas puestas a mano (en la tarjeta o en Ajustes) no se sobrescriben.
- Para tiendas sin regla, una puntuación de palabras (pedido, boleta, total… contra oferta, descuento, `List-Unsubscribe`) descarta la publicidad evidente como «Parece publicidad».
- Un aviso de despacho del mismo pedido (misma tienda y número) no crea una segunda compra.

Todo lo descartado queda en **Ignoradas** con su motivo y el botón **«Analizar igual»**.

**Retención.** Una vez al día se borran los correos importados, ignorados o con error de más de `MAIL_RETENTION_DAYS` (30) días, con sus archivos. Los pendientes de revisar no se borran. Al importar, la boleta ya queda copiada como adjunto del ítem.

Cada correo pasa por la IA: los que no son compras quedan en **Ignoradas**, y las compras en **Compras por correo** (menú «Más» o «Correo» en escritorio) con una línea por producto. Por línea eliges **crear ítem** (con ubicación y cantidad), **sumar stock** al ítem existente sugerido o **descartar**; la boleta PDF adjunta se copia a cada ítem como adjunto `receipt`. Si la IA falla, el correo queda en **Con error** y se puede volver a analizar. Mientras no hayas importado ninguna línea, **«Ajustar con IA»** permite corregir la lectura conversando («las pilas no venían», «el precio es por caja»): el modelo relee el correo y reemplaza las líneas. Si la llamada falla, las líneas actuales no se tocan.

## 8. Servidor MCP para asistentes

Claude, Gemini y otros clientes MCP pueden consultar y editar el inventario mediante OAuth 2.1. Configuración, túnel con rutas restringidas y herramientas: [MCP_SETUP.md](MCP_SETUP.md).

## 9. Seguridad del acceso

**Captcha (Turnstile).** Se exige solo a los inicios de sesión que llegan por el túnel de Cloudflare, tanto en la PWA como en la página que autoriza asistentes MCP. Por la red local o Tailscale no se pide, así que sin internet puedes entrar igual. Si Cloudflare no puede verificar el captcha, el inicio de sesión público se rechaza.

1. En Cloudflare → Turnstile crea un widget *Managed* para el dominio de `PUBLIC_URL`.
2. Pon `TURNSTILE_SITE_KEY` y `TURNSTILE_SECRET` en el `.env` y redespliega.

**Verificación en dos pasos.** Cada usuario la activa en **Ajustes → Seguridad de tu cuenta** con cualquier app TOTP. Al activarla se muestran 8 códigos de recuperación de un solo uso: guárdalos fuera del teléfono. Si pierdes la app y los códigos, desactívala desde el servidor:

```bash
docker exec home-inventory python -m app.cli disable-2fa <usuario>
```

Los respaldos `.zip` incluyen la clave TOTP y los hashes de contraseñas: trátalos como secretos.

**Sesiones.** Duran 30 días. Se cierran todas las de un usuario al cambiar o restablecer su contraseña, al activar o desactivar los dos pasos y con **«Cerrar mis otras sesiones»**. Cambiar la contraseña también desconecta sus asistentes MCP. Restaurar un respaldo cierra las sesiones de todos y devuelve contraseñas y segundo factor a como estaban en esa fecha: si el respaldo es anterior a activarlo, vuelve a activarlo.

**Límites.** 5 contraseñas fallidas en 15 minutos bloquean la IP; en la red local también bloquean al usuario. 10 códigos fallidos en 15 minutos bloquean el segundo paso de esa cuenta. Las funciones de IA aceptan 30 consultas por minuto y usuario.
