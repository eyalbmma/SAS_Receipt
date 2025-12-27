"""
Application configuration settings for the new POC backend.
Uses Pydantic Settings for environment variable management.
"""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    # OpenAI Configuration
    OPENAI_API_KEY: str = ""
    OPENAI_VISION_MODEL: str = "gpt-4o-mini"
    OPENAI_VISION_MAX_OUTPUT_TOKENS: int = 1500
    OPENAI_VISION_INPUT_PRICE_PER_1K: float = 0.00015
    OPENAI_VISION_OUTPUT_PRICE_PER_1K: float = 0.0006
    
    # Database Configuration
    DATABASE_URL: str = "sqlite:///./receipts_poc.db"
    
    # Usage Limits
    FREE_RECEIPT_LIFETIME_LIMIT: int = 10
    
    # Image Preprocessing Configuration (deprecated - no longer used)
    # MAX_IMAGE_WIDTH: int = 1024
    # JPEG_QUALITY: int = 75
    
    # API Configuration
    API_TITLE: str = "Receipt Parser API (POC)"
    API_VERSION: str = "2.0.0"
    API_DESCRIPTION: str = "Receipt parsing API using OpenAI Vision with SQLite persistence"
    
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        env_file_encoding="utf-8"
    )


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance (singleton pattern)."""
    settings = Settings()
    if not settings.OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY environment variable is required")
    return settings

