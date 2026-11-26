from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CITRUS_", env_file=BACKEND_ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://citrus:citrus@127.0.0.1:5432/citrus"
    test_database_url: str = "postgresql+psycopg://citrus:citrus@127.0.0.1:5432/citrus_test"

    rpc_url: str = "http://127.0.0.1:8545"
    chain_id: int = 31337
    deployments_file: Path = REPO_ROOT / "contracts" / "deployments" / "31337.json"
    contracts_out_dir: Path = REPO_ROOT / "contracts" / "out"
    confirmations: int = 0
    log_chunk_size: int = 2_000
    poll_interval_seconds: float = 2.0

    siwe_domain: str = "localhost:5173"
    siwe_uri: str = "http://localhost:5173"
    nonce_ttl_seconds: int = 300
    session_ttl_seconds: int = 24 * 3600
    cookie_secure: bool = False

    scenario_file: Path = REPO_ROOT / "scenarios" / "kumluca-2026.yaml"
    public_base_url: str = "http://localhost:8000"

    # M7.4 spot exchange: the Rust matching engine (engine/, loopback only). The taker fee in force
    # is projected from the contract's `FeeSet` (`spot_fee`); this is only the fallback before the
    # indexer has seen one (1%, DeployLocal's rate).
    engine_url: str = "http://127.0.0.1:8100"
    engine_timeout_seconds: float = 2.0
    exchange_fee_bps: int = 100
    # M7.6 bots are ordinary API clients: the API they send orders to.
    bot_api_url: str = "http://127.0.0.1:8000"

    # M5 real data (ADR-0003). Raw downloads and built datasets stay out of git.
    data_dir: Path = REPO_ROOT / "data"
    http_delay_seconds: float = 1.0  # politeness delay between requests to a data source
    http_timeout_seconds: float = 60.0
    http_user_agent: str = "citrus-sim/0.2 (hobby research project; non-commercial)"


@lru_cache
def get_settings() -> Settings:
    return Settings()
