"""Settings from the environment and .env (spec section 13.6)."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from gateway.middleware import LOCAL_HOSTS


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gateway_port: int = 8000
    mock_cloud_port: int = 8001
    worker_port: int = 8002
    allowed_hosts: list[str] = [*LOCAL_HOSTS]  # names that clients may use for the gateway

    local_model: str = "mlx-community/granite-4.1-3b-4bit"
    embed_model: str = "BAAI/bge-small-en-v1.5"  # "fake": hashing embedder for tests and CI
    embed_device: str = "cpu"  # CPU leaves unified memory to the LLM on 8 GB Macs
    inference_backend: Literal["mlx", "fake"] = "mlx"

    cloud_mode: Literal["canned", "real", "off"] = "canned"  # off: cache, then local only
    cloud_api_base: str = ""  # OpenAI-compatible base URL, e.g. https://api.groq.com/openai/v1
    cloud_api_key: SecretStr = SecretStr("")
    cloud_model: str = ""
    cloud_timeout_s: float = 2.0
    cloud_cost_per_request_usd: float = 0.0005  # estimate used for "cost saved"

    cache_default_threshold: float = 1.0
    cache_ttl_hours: float = 24
    request_log_days: int = Field(30, ge=1)  # older rows are deleted with the next request
    breaker_failures: int = 3
    breaker_window_s: float = 30
    breaker_cooldown_s: float = 15
    queue_max_depth: int = 8
    # The longest silence of the worker: the jobs before this one, then the prompt of this one.
    worker_timeout_s: float = 300

    db_path: Path = Path("data/schemagate.db")
    index_dir: Path = Path("data/index")
    bench_dir: Path = Path("bench/results")
