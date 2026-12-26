import logging
import os
import secrets
from pathlib import Path
from functools import lru_cache
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)


def _public_origin(value: str) -> str:
    """Keeps only scheme://host[:port]; '' (derive it from each request) if it is not an absolute URL."""
    value = value.strip()
    if not value:
        return ""
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        logger.warning(
            "PUBLIC_URL=%r no es una URL completa (https://dominio); se usará el host de cada petición", value
        )
        return ""
    return f"{parts.scheme}://{parts.netloc}"


def _resolve_secret_key(data_dir: Path) -> str:
    env_key = os.environ.get("SECRET_KEY", "").strip()
    if env_key:
        return env_key
    key_file = data_dir / ".secret_key"
    if key_file.is_file():
        stored = key_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_hex(32)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        key_file.write_text(generated, encoding="utf-8")
        key_file.chmod(0o600)
    except OSError:
        pass
    return generated


class Settings:
    def __init__(self) -> None:
        self.data_dir: Path = Path(os.environ.get("DATA_DIR", "/data"))
        self.secret_key: str = _resolve_secret_key(self.data_dir)
        self.app_name: str = os.environ.get("APP_NAME", "Inventario del Hogar")
        self.port: int = int(os.environ.get("PORT", "8081"))
        self.local_vlm_base_url: str = os.environ.get("LOCAL_VLM_BASE_URL", "").strip()
        self.local_vlm_api_key: str = os.environ.get("LOCAL_VLM_API_KEY", "").strip()
        self.local_vlm_model: str = os.environ.get("LOCAL_VLM_MODEL", "").strip()
        # auto: Gemini when GEMINI_API_KEY is set, local VLM as fallback. Or "gemini" / "local".
        self.ai_provider: str = os.environ.get("AI_PROVIDER", "auto").strip().lower() or "auto"
        self.gemini_api_key: str = os.environ.get("GEMINI_API_KEY", "").strip()
        self.gemini_model: str = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip()
        # Tried when the model in use fails (saturated, retired). Empty = none.
        self.gemini_fallback_model: str = os.environ.get("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
        self.gemini_thinking_level: str = os.environ.get("GEMINI_THINKING_LEVEL", "low").strip()
        self.ai_timeout_seconds: float = float(os.environ.get("AI_TIMEOUT_SECONDS", "45"))
        # Purchases from email: a Cloudflare Email Worker posts each message, signed with this secret.
        self.mail_webhook_secret: str = os.environ.get("MAIL_WEBHOOK_SECRET", "").strip()
        self.mail_address: str = os.environ.get("MAIL_ADDRESS", "").strip()
        self.mail_retention_days: int = int(os.environ.get("MAIL_RETENTION_DAYS", "30"))
        # Public origin of the MCP/OAuth endpoints, e.g. https://inventario.example.com
        self.public_url: str = _public_origin(os.environ.get("PUBLIC_URL", ""))
        # Captcha on logins that come from the internet. Both empty = off.
        self.turnstile_site_key: str = os.environ.get("TURNSTILE_SITE_KEY", "").strip()
        self.turnstile_secret: str = os.environ.get("TURNSTILE_SECRET", "").strip()
        self.cookie_name: str = "hi_session"
        self.token_expire_days: int = 30
        self.max_attachment_bytes: int = 15 * 1024 * 1024

    @property
    def turnstile_enabled(self) -> bool:
        return bool(self.turnstile_site_key and self.turnstile_secret)

    @property
    def mail_enabled(self) -> bool:
        return bool(self.mail_webhook_secret)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "inventory.db"

    @property
    def photos_dir(self) -> Path:
        return self.data_dir / "photos"

    @property
    def attachments_dir(self) -> Path:
        return self.data_dir / "attachments"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.photos_dir.mkdir(parents=True, exist_ok=True)
        self.attachments_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
