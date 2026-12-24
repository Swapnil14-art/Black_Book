from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = "development"
    debug: bool = True

    # Database
    database_url: str = "postgresql+asyncpg://copo_user:copo_password@localhost:5432/copo_db"
    database_pool_size: int = 15
    database_max_overflow: int = 15

    # Redis & Worker
    redis_url: str = "redis://localhost:6379/0"
    worker_max_jobs: int = 8

    # Auth / Security
    jwt_secret: str = "change-me-to-a-long-random-secret"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    cors_origins: str = "http://localhost:3000"

    # LLM / Vision OCR (API Key Mode)
    llm_provider: str = "gemini"
    llm_api_key: str = ""
    llm_model: str = "gemini-2.0-flash"
    llm_base_url: str = ""
    ocr_fallback_mode: str = "vision_llm"
    vision_llm_api_key: str = ""
    vision_llm_model: str = "gemini-2.0-flash"

    # S3-Compatible Storage
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_bucket_name: str = "copo-documents"
    s3_region: str = "auto"
    local_storage_fallback_dir: str = "./storage_local"

    # Upload limits
    max_spreadsheet_bytes: int = 10 * 1024 * 1024
    max_document_bytes: int = 25 * 1024 * 1024

    @property
    def effective_vision_api_key(self) -> str:
        return self.vision_llm_api_key or self.llm_api_key

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
