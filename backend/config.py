from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        validate_by_name=True,
    )

    app_environment: Literal["development", "test", "production"] = Field(
        default="development",
        validation_alias="APP_ENVIRONMENT",
    )
    frontend_origins: str = Field(
        default="http://localhost:5500,http://127.0.0.1:5500",
        validation_alias="FRONTEND_ORIGINS",
    )
    llm_provider: Literal["groq"] = Field(
        default="groq",
        validation_alias="LLM_PROVIDER",
    )
    groq_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="GROQ_API_KEY",
    )
    groq_model: str = Field(
        default="llama-3.3-70b-versatile",
        validation_alias="GROQ_MODEL",
    )
    llm_timeout_seconds: int = Field(
        default=60,
        ge=1,
        le=300,
        validation_alias="LLM_TIMEOUT_SECONDS",
    )
    workflow_timeout_seconds: int = Field(
        default=300,
        ge=1,
        le=3600,
        validation_alias="WORKFLOW_TIMEOUT_SECONDS",
    )

    pubmed_email: str = Field(default="", validation_alias="PUBMED_EMAIL")
    pubmed_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="PUBMED_API_KEY",
    )
    pubmed_timeout_seconds: int = Field(
        default=20,
        ge=1,
        le=120,
        validation_alias="PUBMED_TIMEOUT_SECONDS",
    )

    rag_dataset_path: Path = Field(
        default=Path("backend/data/synthetic_clinical_abstracts.json"),
        validation_alias="RAG_DATASET_PATH",
    )
    rag_index_path: Path = Field(
        default=Path("backend/data/index"),
        validation_alias="RAG_INDEX_PATH",
    )
    rag_embedding_model: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        validation_alias="RAG_EMBEDDING_MODEL",
    )
    rag_top_k: int = Field(default=8, ge=1, le=100, validation_alias="RAG_TOP_K")

    langsmith_tracing: bool = Field(
        default=False,
        validation_alias="LANGSMITH_TRACING",
    )
    langsmith_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="LANGSMITH_API_KEY",
    )
    langsmith_project: str = Field(
        default="litscope",
        validation_alias="LANGSMITH_PROJECT",
    )

    gmail_credentials_path: Path = Field(
        default=Path("backend/secrets/gmail_credentials.json"),
        validation_alias=AliasChoices(
            "gmail_credentials_path",
            "GMAIL_CREDENTIALS_PATH",
        ),
    )
    gmail_token_path: Path = Field(
        default=Path("backend/secrets/gmail_token.json"),
        validation_alias=AliasChoices(
            "gmail_token_path",
            "GMAIL_TOKEN_PATH",
        ),
    )

    @field_validator("gmail_credentials_path", "gmail_token_path", mode="before")
    @classmethod
    def resolve_gmail_paths_from_project_root(cls, value: str | Path) -> Path:
        path = Path(value)
        if not path.is_absolute():
            path = Path(__file__).resolve().parents[1] / path
        return path.resolve()

    mysql_host: str = Field(default="127.0.0.1", validation_alias="MYSQL_HOST")
    mysql_port: int = Field(default=3306, ge=1, le=65535, validation_alias="MYSQL_PORT")
    mysql_database: str = Field(default="clinical_screener", validation_alias="MYSQL_DATABASE")
    mysql_user: str = Field(default="root", validation_alias="MYSQL_USER")
    mysql_password: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="MYSQL_PASSWORD",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
