"""Pipeline foundation: typed stages with persisted, resumable artifacts.

Every processing step (transcribe, analyze, reframe, …) is a `Stage`. A stage:
- declares a unique `name`,
- consumes a typed input model and produces a typed output model,
- persists its output as JSON under the job's work directory, so a pipeline
  can resume after a failure without redoing completed stages,
- reports progress through a callback (wired to Redis pub/sub → WebSocket).

Model-backed stages resolve their concrete adapter (e.g. which Whisper
implementation) from config/models.yaml, keeping models swappable.
"""

from __future__ import annotations

import abc
import json
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel

from app.core.logging import get_logger

ProgressCallback = Callable[[float, str], None]
"""(progress_0_to_1, human_readable_message) -> None"""


class StageContext(BaseModel):
    """Everything a stage needs besides its typed input."""

    job_id: str
    work_dir: Path

    model_config = {"arbitrary_types_allowed": True}


class Stage[InputT: BaseModel, OutputT: BaseModel](abc.ABC):
    """Base class for all pipeline stages."""

    name: ClassVar[str]
    input_model: ClassVar[type[BaseModel]]
    output_model: ClassVar[type[BaseModel]]

    def __init__(self) -> None:
        self.logger = get_logger(f"pipeline.{self.name}")

    @abc.abstractmethod
    def run(
        self,
        ctx: StageContext,
        payload: InputT,
        progress: ProgressCallback,
    ) -> OutputT:
        """Execute the stage. Must be idempotent for the same inputs."""

    # ------------------------------------------------------------ persistence
    def artifact_path(self, ctx: StageContext) -> Path:
        return ctx.work_dir / f"{self.name}.json"

    def load_cached(self, ctx: StageContext) -> OutputT | None:
        """Return the persisted output of a previous successful run, if any."""
        path = self.artifact_path(ctx)
        if not path.exists():
            return None
        try:
            return self.output_model.model_validate_json(path.read_text())  # type: ignore[return-value]
        except Exception:
            self.logger.warning("artifact_cache_invalid", path=str(path))
            return None

    def save(self, ctx: StageContext, output: OutputT) -> None:
        path = self.artifact_path(ctx)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(output.model_dump_json(indent=2))

    def execute(
        self,
        ctx: StageContext,
        payload: InputT,
        progress: ProgressCallback,
        *,
        use_cache: bool = True,
    ) -> OutputT:
        """Run with caching: skip work when a valid artifact already exists."""
        if use_cache and (cached := self.load_cached(ctx)) is not None:
            self.logger.info("stage_cached", job_id=ctx.job_id)
            progress(1.0, f"{self.name}: reused previous result")
            return cached
        self.logger.info("stage_start", job_id=ctx.job_id)
        output = self.run(ctx, payload, progress)
        self.save(ctx, output)
        self.logger.info("stage_done", job_id=ctx.job_id)
        return output


class StageRegistry:
    """Name → stage class lookup used by the pipeline orchestrator."""

    def __init__(self) -> None:
        self._stages: dict[str, type[Stage]] = {}

    def register(self, stage_cls: type[Stage]) -> type[Stage]:
        if stage_cls.name in self._stages:
            raise ValueError(f"stage '{stage_cls.name}' already registered")
        self._stages[stage_cls.name] = stage_cls
        return stage_cls

    def get(self, name: str) -> type[Stage]:
        try:
            return self._stages[name]
        except KeyError:
            raise KeyError(f"unknown pipeline stage '{name}'") from None

    def names(self) -> list[str]:
        return sorted(self._stages)


registry = StageRegistry()


def load_artifact(work_dir: Path, stage_name: str) -> dict | None:
    """Read a raw stage artifact without needing the stage class."""
    path = work_dir / f"{stage_name}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())
