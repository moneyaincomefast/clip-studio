"""Project: one imported source video and everything derived from it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UuidPkMixin

if TYPE_CHECKING:
    from app.models.clip import Clip
    from app.models.job import Job
    from app.models.media import SourceVideo


class Project(Base, UuidPkMixin, TimestampMixin):
    __tablename__ = "projects"

    title: Mapped[str] = mapped_column(String(500), nullable=False)

    source_videos: Mapped[list[SourceVideo]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    clips: Mapped[list[Clip]] = relationship(back_populates="project", cascade="all, delete-orphan")
    jobs: Mapped[list[Job]] = relationship(back_populates="project", cascade="all, delete-orphan")
