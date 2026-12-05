import os
import secrets
import sys
from pathlib import Path
from typing import Set, Optional
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Load .env files from backend or root if present
env_paths = [
    Path(__file__).resolve().parent.parent / ".env",
    Path(__file__).resolve().parent.parent.parent / ".env",
    Path(".env")
]
for p in env_paths:
    if p.exists():
        load_dotenv(dotenv_path=str(p))

_EPHEMERAL_SESSION_SECRET = secrets.token_urlsafe(32)


def _get_windows_registry_env(name: str) -> Optional[str]:
    """Read User/Machine env var from Windows Registry when current shell has a stale env block."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        locations = [
            (winreg.HKEY_CURRENT_USER, r"Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ]
        for hive, subkey in locations:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, name)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
            except FileNotFoundError:
                continue
            except OSError:
                continue
    except Exception:
        return None
    return None


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    val = os.getenv(name)
    if val is not None and val != "":
        return val
    reg_val = _get_windows_registry_env(name)
    if reg_val is not None:
        return reg_val
    return default


class Settings(BaseModel):
    # Application Identity & URLs
    APP_NAME: str = Field(default_factory=lambda: os.getenv("APP_NAME", "Ferret-Unbury"))
    APP_BASE_URL: str = Field(
        default_factory=lambda: (
            os.getenv("APP_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://127.0.0.1:8420"
        ).rstrip("/")
    )
    FRONTEND_BASE_URL: str = Field(
        default_factory=lambda: (
            os.getenv("FRONTEND_BASE_URL")
            or os.getenv("APP_BASE_URL")
            or os.getenv("RENDER_EXTERNAL_URL")
            or "http://127.0.0.1:8420"
        ).rstrip("/")
    )

    # Database Configuration
    MYSQL_HOST: str = Field(default_factory=lambda: os.getenv("MYSQL_HOST", "127.0.0.1"))
    MYSQL_PORT: int = Field(default_factory=lambda: int(os.getenv("MYSQL_PORT", "3306")))
    MYSQL_USER: str = Field(default_factory=lambda: os.getenv("MYSQL_USER", "root"))
    MYSQL_PASSWORD: str = Field(default_factory=lambda: os.getenv("MYSQL_PASSWORD", ""))
    MYSQL_DATABASE: str = Field(default_factory=lambda: os.getenv("MYSQL_DATABASE", "file_archaeologist"))

    # API Configuration
    API_HOST: str = Field(default_factory=lambda: os.getenv("API_HOST", "127.0.0.1"))
    API_PORT: int = Field(default_factory=lambda: int(os.getenv("API_PORT") or os.getenv("PORT") or "8420"))
    API_KEY: Optional[str] = Field(default_factory=lambda: os.getenv("API_KEY", None))
    REQUIRE_AUTH: bool = Field(default_factory=lambda: os.getenv("REQUIRE_AUTH", "false").lower() in ("true", "1", "yes"))

    # Session, Auth & OTP Configuration
    SESSION_SECRET: str = Field(default_factory=lambda: os.getenv("SESSION_SECRET") or _EPHEMERAL_SESSION_SECRET)
    SESSION_TTL_HOURS: int = Field(default_factory=lambda: int(os.getenv("SESSION_TTL_HOURS", "24")))
    SESSION_COOKIE_NAME: str = Field(default_factory=lambda: os.getenv("SESSION_COOKIE_NAME", "ferret_session"))
    CSRF_COOKIE_NAME: str = Field(default_factory=lambda: os.getenv("CSRF_COOKIE_NAME", "ferret_csrf"))
    COOKIE_SECURE: Optional[bool] = Field(
        default_factory=lambda: (
            (_env("COOKIE_SECURE") or "").lower() in ("true", "1", "yes")
            if _env("COOKIE_SECURE") is not None
            else None
        )
    )
    OTP_EXPIRY_MINUTES: int = Field(
        default_factory=lambda: max(1, int(_env("OTP_EXPIRY_MINUTES", "1") or "1"))
    )
    OTP_EXPIRY_SECONDS: int = Field(
        default_factory=lambda: int(
            _env("OTP_EXPIRY_SECONDS")
            or str(max(1, int(_env("OTP_EXPIRY_MINUTES", "1") or "1")) * 60)
        )
    )
    OTP_MAX_ATTEMPTS: int = Field(default_factory=lambda: int(os.getenv("OTP_MAX_ATTEMPTS", "5")))
    OTP_RESEND_COOLDOWN_SECONDS: int = Field(default_factory=lambda: int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60")))
    OTP_MAX_RESENDS_PER_HOUR: int = Field(default_factory=lambda: int(os.getenv("OTP_MAX_RESENDS_PER_HOUR", "5")))

    # Token Encryption at Rest (AES-256-GCM)
    TOKEN_ENCRYPTION_KEY: Optional[str] = Field(default_factory=lambda: _env("TOKEN_ENCRYPTION_KEY"))

    # Email Provider Configuration (smtp)
    EMAIL_PROVIDER: str = Field(
        default_factory=lambda: (_env("EMAIL_PROVIDER") or "smtp").strip().lower()
    )
    EMAIL_FROM: str = Field(
        default_factory=lambda: (
            _env("EMAIL_FROM")
            or _env("SMTP_USERNAME")
            or _env("SMTP_USER")
            or "no-reply@ferret-unbury.local"
        )
    )
    SMTP_HOST: str = Field(default_factory=lambda: _env("SMTP_HOST", "") or "")
    SMTP_PORT: int = Field(default_factory=lambda: int(_env("SMTP_PORT", "587") or "587"))
    SMTP_USER: str = Field(default_factory=lambda: _env("SMTP_USERNAME") or _env("SMTP_USER") or "")
    SMTP_PASSWORD: str = Field(default_factory=lambda: _env("SMTP_PASSWORD", "") or "")
    SMTP_USE_TLS: bool = Field(default_factory=lambda: (_env("SMTP_USE_TLS", "true") or "true").lower() in ("true", "1", "yes"))

    # Google OAuth & Google Drive Configuration
    GOOGLE_CLIENT_ID: Optional[str] = Field(default_factory=lambda: _env("GOOGLE_CLIENT_ID"))
    GOOGLE_CLIENT_SECRET: Optional[str] = Field(default_factory=lambda: _env("GOOGLE_CLIENT_SECRET"))
    GOOGLE_REDIRECT_URI: Optional[str] = Field(default_factory=lambda: _env("GOOGLE_REDIRECT_URI"))
    GOOGLE_LOGIN_REDIRECT_URI: Optional[str] = Field(default_factory=lambda: _env("GOOGLE_LOGIN_REDIRECT_URI"))
    GOOGLE_LOGIN_SCOPES: str = Field(
        default_factory=lambda: _env("GOOGLE_LOGIN_SCOPES", "openid email profile") or "openid email profile"
    )
    GOOGLE_DRIVE_SCOPES: str = Field(
        default_factory=lambda: _env("GOOGLE_DRIVE_SCOPES", "https://www.googleapis.com/auth/drive.file") or "https://www.googleapis.com/auth/drive.file"
    )
    GOOGLE_PICKER_API_KEY: Optional[str] = Field(default_factory=lambda: _env("GOOGLE_PICKER_API_KEY"))
    DRIVE_DEFAULT_FOLDER_NAME: str = Field(
        default_factory=lambda: os.getenv("DRIVE_DEFAULT_FOLDER_NAME", "Ferret-Unbury Uploads")
    )
    DRIVE_MAX_FILE_SIZE_BYTES: int = Field(
        default_factory=lambda: int(os.getenv("DRIVE_MAX_FILE_SIZE_BYTES", "52428800"))
    )
    DRIVE_BLOCKED_EXTENSIONS: str = Field(
        default_factory=lambda: os.getenv(
            "DRIVE_BLOCKED_EXTENSIONS",
            ".exe,.dll,.sys,.bat,.cmd,.ps1,.sh,.msi,.com,.scr,.vbs,.iso,.dmg"
        )
    )

    # Vector Index & Model Configuration
    EMBEDDING_MODEL: str = Field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2"))
    INDEX_DIR: str = Field(default_factory=lambda: os.getenv("INDEX_DIR", "data/vector_index"))
    DATA_DIR: str = Field(default_factory=lambda: os.getenv("DATA_DIR", "data"))
    VECTOR_DIM: int = Field(default=384)

    # Extraction & Indexing Options
    OCR_ENABLED: bool = Field(default_factory=lambda: os.getenv("OCR_ENABLED", "false").lower() in ("true", "1", "yes"))
    TESSERACT_CMD: str = Field(default_factory=lambda: os.getenv("TESSERACT_CMD", ""))
    IGNORED_EXTENSIONS: str = Field(
        default_factory=lambda: os.getenv(
            "IGNORED_EXTENSIONS",
            ".tmp,.log,.bak,.git,.pyc,.bin,.exe,.dll,.sys,.iso,.dmg,.zip,.tar,.gz,.rar,.7z"
        )
    )
    MAX_FILE_SIZE_BYTES: int = Field(default_factory=lambda: int(os.getenv("MAX_FILE_SIZE_BYTES", "52428800")))
    MAX_PREVIEW_LENGTH: int = Field(default_factory=lambda: int(os.getenv("MAX_PREVIEW_LENGTH", "1000")))
    INDEX_SAVE_INTERVAL: int = Field(default_factory=lambda: int(os.getenv("INDEX_SAVE_INTERVAL", "100")))
    HISTORY_RETENTION_LIMIT: int = Field(default_factory=lambda: int(os.getenv("HISTORY_RETENTION_LIMIT", "500")))
    BATCH_CLAIM_SIZE: int = Field(default_factory=lambda: int(os.getenv("BATCH_CLAIM_SIZE", "10")))
    MAX_RETRIES: int = Field(default_factory=lambda: int(os.getenv("MAX_RETRIES", "3")))

    @property
    def database_url(self) -> str:
        pwd = f":{self.MYSQL_PASSWORD}" if self.MYSQL_PASSWORD else ""
        return f"mysql+pymysql://{self.MYSQL_USER}{pwd}@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DATABASE}?charset=utf8mb4"

    @property
    def google_redirect_uri(self) -> str:
        if self.GOOGLE_REDIRECT_URI:
            return self.GOOGLE_REDIRECT_URI
        return f"{self.APP_BASE_URL}/api/oauth/google/callback"

    @property
    def google_login_redirect_uri(self) -> str:
        if self.GOOGLE_LOGIN_REDIRECT_URI:
            return self.GOOGLE_LOGIN_REDIRECT_URI
        return self.google_redirect_uri

    @property
    def SMTP_USERNAME(self) -> str:
        return self.SMTP_USER

    @SMTP_USERNAME.setter
    def SMTP_USERNAME(self, value: str) -> None:
        self.SMTP_USER = value

    @property
    def is_production(self) -> bool:
        return bool(
            os.getenv("RENDER")
            or os.getenv("RENDER_EXTERNAL_URL")
            or os.getenv("ENVIRONMENT", "").strip().lower() == "production"
            or self.APP_BASE_URL.startswith("https://")
        )

    @property
    def is_cookie_secure(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return self.APP_BASE_URL.startswith("https://")

    @property
    def drive_blocked_extension_set(self) -> Set[str]:
        return {ext.strip().lower() for ext in self.DRIVE_BLOCKED_EXTENSIONS.split(",") if ext.strip()}

    @property
    def ignored_extension_set(self) -> Set[str]:
        return {ext.strip().lower() for ext in self.IGNORED_EXTENSIONS.split(",") if ext.strip()}

    def get_resolved_data_dir(self) -> Path:
        p = Path(self.DATA_DIR)
        if not p.is_absolute():
            root = Path(__file__).resolve().parent.parent.parent
            p = root / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    def get_resolved_index_dir(self) -> Path:
        p = Path(self.INDEX_DIR)
        if not p.is_absolute():
            root = Path(__file__).resolve().parent.parent.parent
            p = root / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    def get_resolved_index_path(self) -> Path:
        # Backward compatibility for legacy single-file references
        return self.get_resolved_index_dir() / "vectors.hnsw"


settings = Settings()
