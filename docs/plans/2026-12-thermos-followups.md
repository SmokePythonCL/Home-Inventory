# Seguimiento de la revisión thermos (rama `feat/search-ai-mail-mcp`)

Lo que se corrigió antes del PR está en el commit `fix: address thermos review`. Esta lista es lo que quedó fuera a propósito: no son bugs abiertos, salvo donde se indica, sino deuda de estructura para atacar en PRs chicos.

## Estructura (prioridad alta)

1. **Dueño único de las transacciones.** Hoy conviven `commit=` como flag (`services/items.py`: `create_item`, `adjust_stock`) con servicios que hacen commit siempre (`update_item`, `move_items`, OAuth). Objetivo: los servicios nunca hacen commit; `get_db` hace `commit` al terminar bien y `rollback` ante excepción; el loop de correo y el MCP usan `with db:`. Eliminar todos los `commit=`.
2. **Separar `routers/oauth.py` (≈480 líneas).** `app/oauth/store.py` (registrar cliente, crear/canjear código, rotar refresh, revocar, listar conexiones), `app/oauth/pages.py` (plantillas HTML) y el router solo con HTTP. Mover `app/mcp/oauth.py` a `app/oauth/` (no es específico de MCP). Que `_validate_request` devuelva el cliente y cubra PKCE para no llamarlo dos veces.
3. **Terminar la extracción a servicios.** `routers/locations.py` (crear, editar, borrar) y `routers/items.py` (borrar, bulk, foto, adjuntos) siguen con SQL y `HTTPException`. `routers/locations.py` repite "el padre existe" en vez de usar `ensure_location_exists`.
4. **Captura con IA en un servicio.** La orquestación de `routers/ai.py` (barcode, lookup externo, similares, tags) pasa a `services/capture.py`; el router queda con multipart y respuesta.

## Frontend (prioridad media)

5. **`AddItemPage.tsx` (≈820 líneas).** Un solo estado `form` con las claves de `ItemCreate`, una función pura `mergeSuggestion(form, suggestion) → { form, filledKeys }`, resaltado por clave de campo y no por etiqueta en español, y extraer `useAiCapture` + `<AiCapturePanel>`. `ai_enabled` debería venir de `App` en vez de otro fetch a `/api/stats`.
6. **`GlobalSearch.tsx`.** Renderizar con `results.map((r, idx) => …)` y encabezados al cambiar `r.kind`, en vez del contador mutable `index` durante el render.
7. **`InboxPage.tsx`.** Extraer `PurchaseCard` a `components/inbox/` y resetear borradores sin depender de la `key` compuesta.

## Operación y tests (prioridad baja)

8. ~~Purgar `oauth_codes` vencidos y `oauth_tokens` revocados o expirados.~~ Hecho en `feat/login-hardening`.
9. `verify_access_token` hace un commit por request MCP para `last_used_at`; escribirlo como mucho una vez por minuto.
10. Tests: resetear todos los limitadores en `conftest.py`; `FakeImap` sin estado a nivel de clase; separar `test_search_and_hardening.py` por dominio; evitar `asyncio.run` por sync con un `asyncio.Lock` de módulo.
11. Migraciones atómicas de verdad (`BEGIN` explícito con DDL y `user_version` juntos) en vez de depender de `IF NOT EXISTS`.

# Seguimiento de la revisión thermos (rama `feat/login-hardening`)

Los hallazgos de seguridad y los de mantenibilidad que convenía cerrar antes del merge están en el commit de revisión. Quedó para después:

12. **Un solo flujo de inicio de sesión.** `routers/auth.py` y `routers/oauth.py` repiten captcha → contraseña → TOTP → sesión. Moverlo a `app/login.py` (`start_login`, `finish_login`) con errores tipados; cada router solo traduce a JSON o HTML. Hacerlo junto con el punto 2.
13. **Dividir `auth.py`.** Tokens y versiones de sesión a `app/sessions.py`; en `auth.py` solo las dependencias de FastAPI.
14. **Limitador por clave.** `totp_limiter` y `confirm_limiter` pasan su clave en el parámetro `ip` de `LoginRateLimiter`. Un `FailureLimiter(*keys)` quita el flag `per_user`.
15. **Forma única del usuario.** `totp_enabled` no viene en setup ni en `/api/users`; por eso es opcional en `types.ts`.
16. **Frontend.** Separar el paso TOTP de `LoginPage.tsx` y compartir el mínimo de 10 caracteres entre `LoginPage` y `SettingsPage`.
