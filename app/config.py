"""Environment-driven application configuration."""

from pathlib import Path

from pydantic import PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated runtime settings."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    data_dir: Path = Path(".data")
    samples_dir: Path = Path(__file__).resolve().parents[1] / "samples"
    max_files: PositiveInt = 5
    max_file_mb: PositiveInt = 10
    max_pages: PositiveInt = 40
    session_ttl_hours: PositiveFloat = 24
    rate_session_per_hour: PositiveInt = 30
    rate_ip_per_min: PositiveInt = 20
    global_daily_cap: PositiveInt = 500
    top_k: PositiveInt = 6
    min_retrieval_score: float = 0.025
    keyword_only: bool = False
    enable_ocr: bool = False
    enable_reranker: bool = False
    enable_claim_check: bool = False
    enable_passage_answers: bool = False
    enable_example_document: bool = False
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = ""
    turnstile_secret: SecretStr = SecretStr("")
    turnstile_site_key: str = ""

    @property
    def max_file_bytes(self) -> int:
        """Return the upload limit in bytes."""
        return self.max_file_mb * 1024**2
