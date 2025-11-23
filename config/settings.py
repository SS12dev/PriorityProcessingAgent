"""Configuration settings for the Policy Document Agent."""
from typing import Optional
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )

    # OpenAI Configuration
    openai_api_key: str = Field(..., description="OpenAI API key")
    openai_model_primary: str = Field(
        default="gpt-4o-mini",
        description="Primary model for standard processing"
    )
    openai_model_complex: str = Field(
        default="gpt-4o",
        description="Model for complex sections requiring higher capability"
    )
    openai_max_retries: int = Field(default=3, description="Max retry attempts for API calls")
    openai_timeout: int = Field(default=60, description="Timeout for API calls in seconds")

    # Redis Configuration
    redis_host: str = Field(default="localhost", description="Redis host")
    redis_port: int = Field(default=6379, description="Redis port")
    redis_db: int = Field(default=0, description="Redis database number")
    redis_password: Optional[str] = Field(default=None, description="Redis password")
    redis_default_ttl: int = Field(default=3600, description="Default TTL for Redis keys in seconds")

    # Processing Configuration
    max_chunk_size: int = Field(
        default=3000,
        description="Maximum token size for document chunks"
    )
    chunk_overlap: int = Field(
        default=200,
        description="Token overlap between chunks"
    )
    max_workers: int = Field(
        default=4,
        description="Maximum concurrent workers for processing"
    )
    confidence_threshold: float = Field(
        default=0.7,
        description="Minimum confidence score for accepting extractions"
    )

    # API Configuration
    api_host: str = Field(default="0.0.0.0", description="API host")
    api_port: int = Field(default=8000, description="API port")
    api_reload: bool = Field(default=False, description="Enable auto-reload for development")
    log_level: str = Field(default="INFO", description="Logging level")

    # Performance Settings
    stream_chunk_size: int = Field(
        default=1024,
        description="Chunk size for streaming responses"
    )
    max_concurrent_requests: int = Field(
        default=10,
        description="Maximum concurrent API requests"
    )
    request_timeout: int = Field(
        default=300,
        description="Request timeout in seconds"
    )

    @property
    def redis_url(self) -> str:
        """Construct Redis URL from configuration."""
        if self.redis_password:
            return f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/{self.redis_db}"
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"


# Global settings instance
settings = Settings()
