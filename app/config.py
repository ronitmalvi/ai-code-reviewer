"""All settings come from environment variables (or a .env file).

See .env.example for what each one means.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- GitHub App ---
    github_app_id: str = ""
    github_private_key_path: str = "private-key.pem"
    github_webhook_secret: str = ""
    github_api_url: str = "https://api.github.com"

    # --- LLM ---
    llm_provider: str = "anthropic"  # "anthropic" or "openai"
    llm_api_key: str = ""
    llm_model: str = ""  # e.g. a current Claude or GPT model id
    llm_timeout_seconds: float = 120.0

    # --- Infrastructure ---
    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "sqlite:///./reviewer.db"
    # True = review in the web process (handy for local dev without a worker)
    run_inline: bool = False

    # --- Review behaviour ---
    max_files_per_pr: int = 20
    max_prompt_patch_chars: int = 40_000
    min_confidence: float = 0.6
    max_comments_per_review: int = 15


@lru_cache
def get_settings() -> Settings:
    return Settings()
