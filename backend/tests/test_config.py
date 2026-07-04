from __future__ import annotations

from pathlib import Path

from app.config import ModelsConfig, Settings


def test_settings_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.database_url.startswith("postgresql+asyncpg://")
    assert settings.sync_database_url.startswith("postgresql+psycopg://")
    assert settings.models_dir.name == "models"


def test_models_config_loads_from_yaml(tmp_path: Path) -> None:
    yaml_file = tmp_path / "models.yaml"
    yaml_file.write_text(
        """
llm:
  model: llama3.1:8b
  temperature: 0.2
downloads:
  - name: test-model
    kind: url
    url: https://example.com/model.onnx
    filename: model.onnx
"""
    )
    cfg = ModelsConfig.load(yaml_file)
    assert cfg.llm.model == "llama3.1:8b"
    assert cfg.llm.temperature == 0.2
    assert cfg.downloads[0].kind == "url"
    # Unspecified sections keep defaults.
    assert cfg.transcriber.provider == "mlx-whisper"


def test_models_config_missing_file_uses_defaults(tmp_path: Path) -> None:
    cfg = ModelsConfig.load(tmp_path / "does-not-exist.yaml")
    assert cfg.llm.provider == "ollama"


def test_repo_models_yaml_is_valid() -> None:
    settings = Settings(_env_file=None)
    cfg = ModelsConfig.load(settings.models_config_path)
    names = [d.name for d in cfg.downloads]
    assert "whisper-large-v3-turbo" in names
    assert "silero-vad" in names
