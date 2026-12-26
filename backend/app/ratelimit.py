"""Brute-force protection for password logins (PWA and OAuth consent page).

In-memory on purpose: the app runs as one process. Failures are counted per
client IP and per username; either one over the limit blocks the attempt.
"""

import ipaddress
import threading
import time
from typing import Optional

from fastapi import Request

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    try:
        is_loopback = ipaddress.ip_address(peer).is_loopback
    except ValueError:
        is_loopback = False
    # Forwarding headers are trusted only from a local proxy (cloudflared, Tailscale Serve).
    if is_loopback:
        forwarded = request.headers.get("cf-connecting-ip") or request.headers.get(
            "x-forwarded-for", ""
        ).split(",")[0]
        if forwarded.strip():
            return forwarded.strip()
    return peer or "unknown"


def is_public_request(request: Request) -> bool:
    """True for requests that came from the internet, through the Cloudflare tunnel.

    Only the header is checked, never the peer address: uvicorn may have replaced it with the
    visitor's. Cloudflare always sets the header, and forging it from the LAN only adds a captcha.
    """
    return "cf-connecting-ip" in request.headers


class LoginRateLimiter:
    def __init__(self, max_failures: int = MAX_FAILURES, window: int = WINDOW_SECONDS) -> None:
        self.max_failures = max_failures
        self.window = window
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        stamps = [t for t in self._failures.get(key, []) if now - t < self.window]
        if stamps:
            self._failures[key] = stamps
        else:
            self._failures.pop(key, None)
        return stamps

    @staticmethod
    def _keys(ip: str, username: str, per_user: bool) -> list[str]:
        # The per-user counter is skipped for logins from the internet: otherwise anyone on the
        # internet could keep an account locked by failing 5 times every 15 minutes.
        return [f"ip:{ip}"] + ([f"user:{username.lower()}"] if per_user else [])

    def retry_after(self, ip: str, username: str, per_user: bool = True) -> Optional[int]:
        """Seconds to wait if blocked, else None."""
        now = time.monotonic()
        with self._lock:
            waits = []
            for key in self._keys(ip, username, per_user):
                stamps = self._recent(key, now)
                if len(stamps) >= self.max_failures:
                    waits.append(int(self.window - (now - stamps[0])) + 1)
            return max(waits) if waits else None

    def record_failure(self, ip: str, username: str, per_user: bool = True) -> None:
        now = time.monotonic()
        with self._lock:
            for key in self._keys(ip, username, per_user):
                self._failures.setdefault(key, []).append(now)

    def record_success(self, ip: str, username: str) -> None:
        with self._lock:
            self._failures.pop(f"ip:{ip}", None)
            self._failures.pop(f"user:{username.lower()}", None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


login_limiter = LoginRateLimiter()
# Second-factor codes, per account: reaching this step already takes the password.
totp_limiter = LoginRateLimiter(max_failures=10)
# A signed-in user confirming their own password, so a stolen session cannot guess it.
confirm_limiter = LoginRateLimiter()


class SlidingWindowLimiter:
    """At most `limit` hits per key in the last `window` seconds."""

    def __init__(self, limit: int, window: float) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> Optional[int]:
        """Records a hit. Returns seconds to wait if over the limit, else None."""
        now = time.monotonic()
        with self._lock:
            stamps = [t for t in self._hits.get(key, []) if now - t < self.window]
            if len(stamps) >= self.limit:
                self._hits[key] = stamps
                return int(self.window - (now - stamps[0])) + 1
            stamps.append(now)
            self._hits[key] = stamps
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


oauth_register_limiter = SlidingWindowLimiter(20, 60)
oauth_token_limiter = SlidingWindowLimiter(30, 60)
ai_request_limiter = SlidingWindowLimiter(30, 60)
mcp_request_limiter = SlidingWindowLimiter(120, 60)
