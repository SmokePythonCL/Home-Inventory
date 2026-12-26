# Servidor MCP (`/api/mcp`) con OAuth 2.1

El inventario expone un servidor **MCP** sobre Streamable HTTP (JSON-RPC 2.0, respuestas JSON, sin sesiones) protegido con **OAuth 2.1**: metadatos RFC 8414 y RFC 9728, registro dinámico RFC 7591, PKCE `S256` obligatorio, revocación RFC 7009. Es el mismo diseño que el MCP del sitio personal, así que funciona con claude.ai, la app de Claude, Claude Code, Gemini y Antigravity sin tokens manuales.

- Access token: 1 hora. Refresh token: 30 días, rotado en cada uso. Ambos se guardan solo como hash SHA-256.
- Permisos: `inventory:read` siempre; `inventory:write` es opcional y se puede desmarcar en la pantalla de consentimiento.
- Cada token actúa como el usuario que lo autorizó. No hay herramientas de borrado ni de restauración.
- Conexiones activas y revocación: **Ajustes → Conexiones MCP** (solo administradores).

## 1. Rutas públicas

Hoy el túnel publica la app completa, protegida como se explica en `docs/OPERACION.md` (sección 9). Si prefieres dejar la PWA solo en Tailscale, limita el túnel a estas rutas y a `/api/inbox/email` (correo de compras):

| Ruta | Uso |
| --- | --- |
| `/.well-known/oauth-protected-resource[/api/mcp]` | Metadatos del recurso (RFC 9728) |
| `/.well-known/oauth-authorization-server` | Metadatos del servidor de autorización (RFC 8414) |
| `/api/oauth/register`, `/api/oauth/token`, `/api/oauth/revoke` | Registro, tokens, revocación |
| `/oauth/authorize` | Login y consentimiento (HTML propio, sin la PWA) |
| `/api/mcp` | Servidor MCP |

Configuración de `cloudflared` en `eqe` (`/etc/cloudflared/config.yml`), con un hostname nuevo:

```yaml
tunnel: <TUNNEL_ID>
credentials-file: /etc/cloudflared/<TUNNEL_ID>.json
ingress:
  - hostname: inventario.example.com
    path: ^/(\.well-known/|api/oauth/|oauth/authorize$|api/mcp$)
    service: http://localhost:8081
  - hostname: inventario.example.com
    service: http_status:404
  - service: http_status:404
```

```bash
cloudflared tunnel route dns <TUNNEL_ID> inventario.example.com
```

En el `.env` del teléfono:

```env
PUBLIC_URL=https://inventario.example.com
```

`cloudflared` corre en el mismo equipo, así que la app ve las peticiones desde `127.0.0.1` y toma la IP real de `CF-Connecting-IP` para el límite de intentos de login (5 fallos cada 15 minutos por IP y por usuario).

## 2. Conectar un cliente

Solo hace falta la URL; el cliente descubre el resto:

```
https://inventario.example.com/api/mcp
```

- **claude.ai / app de Claude**: Ajustes → Conectores → Agregar conector personalizado → pega la URL.
- **Claude Code**: `claude mcp add --transport http inventario https://inventario.example.com/api/mcp`, luego `/mcp` para autorizar.
- **Gemini CLI / Antigravity**: en la configuración de servidores MCP:

  ```json
  { "mcpServers": { "inventario": { "httpUrl": "https://inventario.example.com/api/mcp" } } }
  ```

Al conectar se abre `/oauth/authorize`: inicias sesión con tu usuario del inventario, eliges si permites modificaciones y autorizas.

## 3. Herramientas

| Lectura (`inventory:read`) | Escritura (`inventory:write`) |
| --- | --- |
| `search_items` (tolera errores de tipeo) | `create_item` |
| `get_item` | `update_item` |
| `list_locations` | `adjust_stock` |
| `get_location_contents` (id o código NFC/QR) | `move_items` |
| `shopping_list` | `create_loan` |
| `list_loans` | `return_loan` |
| `inventory_stats` | `import_inbox_purchase` |
| `list_inbox_purchases` | |

Con un token de solo lectura, las herramientas de escritura no aparecen en `tools/list`.

## 4. Verificación

```bash
curl -s https://inventario.example.com/.well-known/oauth-authorization-server | jq .
curl -i -X POST https://inventario.example.com/api/mcp
curl -i https://inventario.example.com/
```

La segunda debe responder `401` con `WWW-Authenticate: Bearer resource_metadata="…/.well-known/oauth-protected-resource/api/mcp"`, y la tercera `404` (la PWA no está publicada).

Para probar en local sin túnel: `npx @modelcontextprotocol/inspector` apuntando a `http://localhost:8081/api/mcp`.
