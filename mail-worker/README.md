# home-inventory-mail

Email Worker de Cloudflare para `compras@kran.superx.cl`. Recibe cada correo reenviado y lo envía, crudo y firmado, a `POST /api/inbox/email` de la app. No guarda nada salvo cuando la app no responde: entonces deja el correo en KV (`PENDING`, 7 días como máximo) y el cron lo reintenta cada 15 minutos.

- **Remitentes:** solo acepta correos cuyo remitente de sobre, primera dirección de `X-Forwarded-For` (filtros de Gmail) o `From` esté en `ALLOWED_SENDERS`. El resto se rechaza en SMTP. La lista solo frena spam y gasto de IA. La autenticidad la da la firma: `From` se puede falsificar.
- **Firma:** `X-Inventory-Signature` = HMAC-SHA256 hex de `"<X-Inventory-Timestamp>.<cuerpo>"` con `WEBHOOK_SECRET`. La app rechaza firmas de más de 5 minutos.
- **Respuestas de la app:**
  - 2xx: entregado.
  - 400 o 413: se descarta, porque nunca va a funcionar.
  - Cualquier otro error, o sin conexión: se encola y se reintenta.

## Despliegue

```bash
cd mail-worker
npm install
npx wrangler login
npx wrangler deploy                       # crea el KV PENDING la primera vez
openssl rand -hex 32 | npx wrangler secret put WEBHOOK_SECRET
npx wrangler secret put ALLOWED_SENDERS   # p. ej. yo@gmail.com,forwarding-noreply@google.com
```

El mismo valor de `WEBHOOK_SECRET` va en el `.env` del servidor como `MAIL_WEBHOOK_SECRET`.

Después, en el dashboard: `superx.cl` → Email Routing → Routing rules → `compras@kran.superx.cl` → *Send to a Worker* → `home-inventory-mail`.

## Prueba local

```bash
cp .dev.vars.example .dev.vars   # WEBHOOK_URL a un backend local
npm run dev
curl -X POST "http://localhost:8787/cdn-cgi/handler/email?from=yo@gmail.com&to=compras@kran.superx.cl" --data-binary @correo.eml
curl "http://localhost:8787/cdn-cgi/handler/scheduled"   # fuerza el reintento de la cola
```
