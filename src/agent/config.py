import os
from dataclasses import dataclass
from typing import Optional

DEFAULT_LOCAL_MODEL = "ollama_chat/llama3.2:3b"
DEFAULT_OLLAMA_API_BASE = "http://127.0.0.1:11434"


def is_local_model(model: Optional[str]) -> bool:
    return bool(model) and model.split("/", 1)[0] in ("ollama", "ollama_chat")


def ollama_api_base() -> str:
    return os.getenv("OLLAMA_API_BASE") or DEFAULT_OLLAMA_API_BASE


def usable_model(model: str) -> str:
    if is_local_model(model) or os.getenv("LITELLM_API_KEY"):
        return model
    return DEFAULT_LOCAL_MODEL


def default_model() -> str:
    return os.getenv("MODEL") or (DEFAULT_LOCAL_MODEL if not os.getenv("LITELLM_API_KEY") else "gpt-4o-mini")


@dataclass
class AgentConfig:
    """Configuration for the GPT Home agent using Builder pattern."""

    model: str = DEFAULT_LOCAL_MODEL
    temperature: float = 0.7
    max_tokens: int = 1024
    custom_instructions: str = ""
    embedding_model: str = "openai:text-embedding-3-small"
    embedding_dims: int = 1536
    database_url: Optional[str] = None

    @classmethod
    def from_settings(cls) -> "AgentConfig":
        from src.common import load_settings

        config_data = {}
        settings = load_settings()
        if settings:
            config_data = {
                "model": usable_model(os.getenv("MODEL") or settings.get("model") or default_model()),
                "temperature": settings.get("temperature", 0.7),
                "max_tokens": settings.get("max_tokens", 1024),
                "custom_instructions": settings.get("custom_instructions", ""),
            }

        config_data["database_url"] = os.getenv(
            "DATABASE_URL",
            "postgresql://gpt_home:gpt_home_secret@localhost:5432/gpt_home",
        )

        return cls(**config_data)

    @classmethod
    def builder(cls) -> "AgentConfigBuilder":
        """Returns a builder for fluent configuration."""
        return AgentConfigBuilder()


class AgentConfigBuilder:
    """Builder pattern implementation for AgentConfig."""

    def __init__(self):
        self._config = {}

    def with_model(self, model: str) -> "AgentConfigBuilder":
        self._config["model"] = model
        return self

    def with_temperature(self, temperature: float) -> "AgentConfigBuilder":
        self._config["temperature"] = temperature
        return self

    def with_max_tokens(self, max_tokens: int) -> "AgentConfigBuilder":
        self._config["max_tokens"] = max_tokens
        return self

    def with_custom_instructions(self, instructions: str) -> "AgentConfigBuilder":
        self._config["custom_instructions"] = instructions
        return self

    def with_database_url(self, url: str) -> "AgentConfigBuilder":
        self._config["database_url"] = url
        return self

    def with_embedding(self, model: str, dims: int) -> "AgentConfigBuilder":
        self._config["embedding_model"] = model
        self._config["embedding_dims"] = dims
        return self

    def build(self) -> AgentConfig:
        return AgentConfig(**self._config)
