import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    db_path: str
    llm_base_url: str
    llm_api_key: str
    translator_model: str
    reviewer_model: str
    translator_reasoning: str
    reviewer_reasoning: str
    llm_timeout: float
    llm_max_tokens: int = 4096


def load() -> Config:
    env = os.environ.get
    return Config(
        db_path=env("DB_PATH", "data/app.db"),
        llm_base_url=env("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/"),
        llm_api_key=env("LLM_API_KEY", "local"),
        translator_model=env("TRANSLATOR_MODEL", "qwen3.8:27b"),
        reviewer_model=env("REVIEWER_MODEL", "inkling-2-mini"),
        translator_reasoning=env("TRANSLATOR_REASONING", "none"),
        reviewer_reasoning=env("REVIEWER_REASONING", "low"),
        llm_timeout=float(env("LLM_TIMEOUT_SECONDS", "900")),
        llm_max_tokens=int(env("LLM_MAX_TOKENS", "4096")),
    )
