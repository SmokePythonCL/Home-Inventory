import os
from pathlib import Path
from functools import lru_cache


class Settings:
    def __init__(self) -> None:
        self.secret_key: str = os.environ.get(
            "SECRET_KEY", "dev-insecure-secret-key-change-me"
        )
        self.app_name: str = os.environ.get("APP_NAME", "Inventario del Hogar")
        self.data_dir: Path = Path(os.environ.get("DATA_DIR", "/data"))
        self.port: int = int(os.environ.get("PORT", "8081"))
        self.local_vlm_base_url: str = os.environ.get("LOCAL_VLM_BASE_URL", "").strip()
        self.local_vlm_api_key: str = os.environ.get("LOCAL_VLM_API_KEY", "").strip()
        self.local_vlm_model: str = os.environ.get("LOCAL_VLM_MODEL", "").strip()
        self.cookie_name: str = "hi_session"
        self.token_expire_days: int = 30
        self.max_attachment_bytes: int = 15 * 1024 * 1024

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
