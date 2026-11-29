"""Application configuration loaded from project root .env."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://alerts:alerts_pass@localhost:5433/notifications_alert"

    deltron_base_url: str = "https://api.deltron.com.pe/vadhsgytGn/partner-service"
    deltron_api_key: str = ""
    deltron_api_secret: str = ""

    ingram_env: str = "sandbox"
    ingram_base_url: str = "https://api.ingrammicro.com"
    ingram_customer_number: str = "402582"
    ingram_country_code: str = "PE"
    ingram_client_id: str = ""
    ingram_client_secret: str = ""

    openrouter_api_key: str = ""
    openrouter_model: str = "openai/gpt-6-luna"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_recipient_number: str = ""
    whatsapp_api_version: str = "v21.0"

    enable_scheduler: bool = True
    frontend_origin: str = "http://localhost:3000"
    data_dir: Path = ROOT_DIR / "data"


@lru_cache
def get_settings() -> Settings:
    return Settings()
