from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    APP_NAME: str = "BoardVerse AI"
    API_V1_PREFIX: str = "/api/v1"
    SECRET_KEY: str = "boardverse-dev-secret-change-in-production-64-bytes-minimum-key"
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3100,http://127.0.0.1:3100"
    CORS_ORIGIN_REGEX: str = r"https://.*\.vercel\.app"
    PUBLIC_BASE_URL: str = "http://localhost:3000"
    API_BASE_URL: str = "http://localhost:8000"

    DATABASE_URL: str = f"sqlite:///{(ROOT_DIR / 'data' / 'boardverse.db').as_posix()}"

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        if isinstance(value, str):
            raw = value.strip()
            if raw.startswith("postgres://"):
                return "postgresql+psycopg2://" + raw[len("postgres://") :]
            if raw.startswith("postgresql://"):
                return "postgresql+psycopg2://" + raw[len("postgresql://") :]
            return raw
        return value

    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    USE_LOCAL_TASK_RUNNER: bool = True

    STORAGE_BACKEND: str = "local"
    LOCAL_STORAGE_DIR: str = str((ROOT_DIR / "data" / "storage").as_posix())
    S3_ENDPOINT_URL: str = ""
    S3_BUCKET_NAME: str = "boardverse-lectures"
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""
    SIGNED_URL_TTL_SECONDS: int = 300
    MAX_UPLOAD_SIZE_MB: int = 2048

    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    FIREBASE_PROJECT_ID: str = ""
    FIREBASE_CREDENTIALS_PATH: str = ""
    ALLOW_DEV_OTP_CODE: bool = True

    YOUTUBE_API_KEY: str = ""
    ALLOW_AUTHORIZED_YTDLP: bool = True
    YTDLP_COOKIES_TXT: str = ""

    GEMINI_API_KEY: str = ""
    GEMINI_VISION_MODEL: str = ""
    OPENAI_API_KEY: str = ""
    OPENAI_VISION_MODEL: str = ""
    LOCAL_VLM_ENDPOINT: str = ""
    LOCAL_VLM_MODEL: str = ""
    WHISPER_MODEL: str = "base"
    OCR_PRIMARY_PROVIDER: str = "auto"
    TESSERACT_CMD: str = ""
    DEFAULT_MAX_LECTURE_COST_INR: float = 25.0
    DEFAULT_STARTER_CREDITS: float = 200_000_000.0  # 2,000 lakh credits for extended testing

    FFMPEG_BIN: str = "ffmpeg"
    FFPROBE_BIN: str = "ffprobe"
    ADAPTIVE_STATIC_FPS: float = 0.5
    ADAPTIVE_ACTIVE_FPS: float = 2.0
    CHUNK_DURATION_SECONDS: int = 120
    MAX_CONCURRENT_JOBS: int = 4

    RAZORPAY_MODE: str = "test"
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""
    ALLOW_TEST_BILLING_SIMULATION: bool = True

    ENABLE_SYMPY_VERIFICATION: bool = True
    ENABLE_SVG_DIAGRAMS: bool = True
    ENABLE_PLAYWRIGHT_PDF: bool = True

    @property
    def cors_origin_list(self) -> List[str]:
        origins = [o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()]
        pub = self.PUBLIC_BASE_URL.strip().rstrip("/")
        if pub.startswith(("http://", "https://")) and pub not in origins:
            origins.append(pub)
        return origins

    @property
    def storage_root(self) -> Path:
        path = Path(self.LOCAL_STORAGE_DIR)
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    Path(ROOT_DIR / "data").mkdir(parents=True, exist_ok=True)
    settings.storage_root
    return settings
