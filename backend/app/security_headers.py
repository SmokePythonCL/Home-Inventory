"""Security headers for every response. Plain ASGI, so streamed MCP replies are not buffered."""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TURNSTILE_ORIGIN = "https://challenges.cloudflare.com"

PWA_CSP = "; ".join(
    (
        "default-src 'self'",
        f"script-src 'self' {TURNSTILE_ORIGIN}",
        f"frame-src {TURNSTILE_ORIGIN}",
        # React and the barcode scanner set style attributes.
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "media-src 'self' blob:",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_headers = dict(scope["headers"])
        forwarded_proto = request_headers.get(b"x-forwarded-proto", b"").decode("latin-1").split(",")[0].strip().lower()
        https = scope.get("scheme") == "https" or forwarded_proto == "https"

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "same-origin")
                headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=(), payment=(), usb=()")
                if https:
                    headers.setdefault("Strict-Transport-Security", "max-age=31536000")
                # Only documents: a CSP on a PDF breaks the browser's own viewer.
                if headers.get("content-type", "").startswith("text/html"):
                    headers.setdefault("Content-Security-Policy", PWA_CSP)
            await send(message)

        await self.app(scope, receive, send_with_headers)
