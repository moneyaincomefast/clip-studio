from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel

from app.pipeline.base import Stage, StageContext, StageRegistry


class EchoInput(BaseModel):
    text: str


class EchoOutput(BaseModel):
    text: str
    length: int


class EchoStage(Stage[EchoInput, EchoOutput]):
    name = "echo"
    input_model = EchoInput
    output_model = EchoOutput

    def __init__(self) -> None:
        super().__init__()
        self.run_count = 0

    def run(self, ctx: StageContext, payload: EchoInput, progress) -> EchoOutput:
        self.run_count += 1
        progress(1.0, "done")
        return EchoOutput(text=payload.text, length=len(payload.text))


def _ctx(tmp_path: Path) -> StageContext:
    return StageContext(job_id="job-1", work_dir=tmp_path)


def test_stage_executes_and_persists(tmp_path: Path) -> None:
    stage = EchoStage()
    events: list[tuple[float, str]] = []
    out = stage.execute(_ctx(tmp_path), EchoInput(text="hello"), lambda p, m: events.append((p, m)))

    assert out == EchoOutput(text="hello", length=5)
    assert (tmp_path / "echo.json").exists()
    assert events[-1][0] == 1.0


def test_stage_uses_cache_on_second_run(tmp_path: Path) -> None:
    stage = EchoStage()
    ctx = _ctx(tmp_path)
    stage.execute(ctx, EchoInput(text="hello"), lambda p, m: None)
    out = stage.execute(ctx, EchoInput(text="hello"), lambda p, m: None)

    assert stage.run_count == 1  # second call served from the artifact cache
    assert out.length == 5


def test_stage_cache_can_be_bypassed(tmp_path: Path) -> None:
    stage = EchoStage()
    ctx = _ctx(tmp_path)
    stage.execute(ctx, EchoInput(text="hello"), lambda p, m: None)
    stage.execute(ctx, EchoInput(text="hello"), lambda p, m: None, use_cache=False)
    assert stage.run_count == 2


def test_corrupt_artifact_is_ignored(tmp_path: Path) -> None:
    stage = EchoStage()
    ctx = _ctx(tmp_path)
    (tmp_path / "echo.json").write_text("{not valid json")
    out = stage.execute(ctx, EchoInput(text="hi"), lambda p, m: None)
    assert out.length == 2
    assert stage.run_count == 1


def test_registry_rejects_duplicates() -> None:
    registry = StageRegistry()
    registry.register(EchoStage)
    with pytest.raises(ValueError):
        registry.register(EchoStage)
    assert registry.get("echo") is EchoStage
    with pytest.raises(KeyError):
        registry.get("missing")
