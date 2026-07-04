"""Application configuration.

Two sources, merged into one immutable Settings object:
- `.env` at the project root (runtime endpoints, paths) via pydantic-settings.
- `config/models.yaml` (AI model registry) so models can be swapped without
  touching code.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class LlmConfig(BaseModel):
    provider: str = "ollama"
    model: str = "qwen3:8b"
    temperature: float = 0.4


class TranscriberConfig(BaseModel):
    provider: str = "mlx-whisper"
    model: str = "mlx-community/whisper-large-v3-turbo"


class VadConfig(BaseModel):
    provider: str = "silero"
    model_file: str = "silero_vad.onnx"


class DiarizerConfig(BaseModel):
    provider: str = "campplus"
    model: str = "iic/speech_campplus_sv_en_voxceleb_16k"


class FaceTrackerConfig(BaseModel):
    provider: str = "mediapipe"


class TranslatorConfig(BaseModel):
    provider: str = "nllb"
    model: str = "facebook/nllb-200-distilled-600M"


class TtsConfig(BaseModel):
    provider: str = "piper"
    voice: str = "en_US-lessac-medium"


class ModelDownload(BaseModel):
    name: str
    kind: Literal["hf_snapshot", "url"]
    repo: str | None = None
    url: str | None = None
    filename: str | None = None
    phase: str = "core"


class ModelsConfig(BaseModel):
    llm: LlmConfig = Field(default_factory=LlmConfig)
    transcriber: TranscriberConfig = Field(default_factory=TranscriberConfig)
    vad: VadConfig = Field(default_factory=VadConfig)
    diarizer: DiarizerConfig = Field(default_factory=DiarizerConfig)
    face_tracker: FaceTrackerConfig = Field(default_factory=FaceTrackerConfig)
    translator: TranslatorConfig = Field(default_factory=TranslatorConfig)
    tts: TtsConfig = Field(default_factory=TtsConfig)
    downloads: list[ModelDownload] = Field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> ModelsConfig:
        if not path.exists():
            return cls()
        with path.open() as f:
            raw = yaml.safe_load(f) or {}
        return cls.model_validate(raw)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://clipstudio:clipstudio@127.0.0.1:5432/clipstudio"
    redis_url: str = "redis://127.0.0.1:6379/0"
    data_dir: Path = PROJECT_ROOT / "data"
    ollama_base_url: str = "http://127.0.0.1:11434"

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    frontend_port: int = 5173

    log_level: str = "INFO"
    environment: Literal["production", "development", "test"] = "production"

    models_config_path: Path = PROJECT_ROOT / "config" / "models.yaml"

    @property
    def sync_database_url(self) -> str:
        """Database URL for sync tooling (Alembic, Celery-side sessions)."""
        return self.database_url.replace("+asyncpg", "+psycopg")

    @property
    def models(self) -> ModelsConfig:
        return _load_models_config(self.models_config_path)

    def resolve_data_dir(self) -> Path:
        path = self.data_dir
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path.resolve()

    @property
    def models_dir(self) -> Path:
        return self.resolve_data_dir() / "models"

    @property
    def uploads_dir(self) -> Path:
        return self.resolve_data_dir() / "uploads"

    @property
    def work_dir(self) -> Path:
        return self.resolve_data_dir() / "work"

    @property
    def exports_dir(self) -> Path:
        return self.resolve_data_dir() / "exports"


@lru_cache
def _load_models_config(path: Path) -> ModelsConfig:
    return ModelsConfig.load(path)


@lru_cache
def get_settings() -> Settings:
    return Settings()
