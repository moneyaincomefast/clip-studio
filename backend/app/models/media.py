"""Source videos and transcripts."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UuidPkMixin
from app.models.enums import ImportOrigin

if TYPE_CHECKING:
    from app.models.project import Project


class SourceVideo(Base, UuidPkMixin, TimestampMixin):
    __tablename__ = "source_videos"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    origin: Mapped[ImportOrigin] = mapped_column(
        Enum(ImportOrigin, native_enum=False, length=20), nullable=False
    )
    source_url: Mapped[str | None] = mapped_column(Text)
    file_path: Mapped[str | None] = mapped_column(Text)
    original_filename: Mapped[str | None] = mapped_column(String(500))

    duration_s: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column(Float)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)

    project: Mapped[Project] = relationship(back_populates="source_videos")
    transcript: Mapped[Transcript | None] = relationship(
        back_populates="source_video", cascade="all, delete-orphan", uselist=False
    )


class Transcript(Base, UuidPkMixin, TimestampMixin):
    __tablename__ = "transcripts"

    source_video_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_videos.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    language: Mapped[str | None] = mapped_column(String(10))
    text: Mapped[str | None] = mapped_column(Text)
    # Full segments/words JSON lives on disk (can be MBs for 3-hour videos).
    artifact_path: Mapped[str] = mapped_column(Text, nullable=False)

    source_video: Mapped[SourceVideo] = relationship(back_populates="transcript")
