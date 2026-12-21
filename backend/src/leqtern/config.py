from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The backend folder. .env and the data folder are found from here, not from the folder the
# backend happens to be started in, so starting it from elsewhere still finds your topics.
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Settings read from the environment or backend/.env."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # How the backend reaches Claude: "api" with the key below, billed per token, or
    # "subscription" through Claude Code signed in with your own Claude plan (see llm/).
    llm_mode: Literal["api", "subscription"] = "api"
    anthropic_api_key: str | None = None
    # Where uploaded PDFs, their indexes and the usage log are kept. A relative path is taken
    # from the backend folder.
    data_dir: Path = Path("data")
    # The model that answers questions when the chat names none. claude-opus-5-6 writes
    # slightly better maths and costs over twice as much.
    answer_model: str = "claude-sonnet-5-6"
    # Whether answers may run Python in Anthropic's sandbox (api mode only). Off by default: it
    # was hardly used, and the tool's own instructions add to every question's prompt.
    code_execution: bool = False
    # Whether flashcard duplicates are also found by meaning, with a local embedding model
    # (needs the optional "embeddings" extra: uv sync --extra embeddings).
    embeddings: bool = True
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    @field_validator("data_dir")
    @classmethod
    def _from_backend_dir(cls, path: Path) -> Path:
        return path if path.is_absolute() else BACKEND_DIR / path


def get_settings() -> Settings:
    return Settings()
