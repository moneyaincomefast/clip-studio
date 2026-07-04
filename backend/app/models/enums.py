"""Shared enum types used across models and schemas."""

from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ImportOrigin(StrEnum):
    UPLOAD = "upload"
    YOUTUBE = "youtube"
    DROPBOX = "dropbox"  # adapter slot — deferred (requires OAuth)
    GOOGLE_DRIVE = "google_drive"  # adapter slot — deferred (requires OAuth)


class ClipCategory(StrEnum):
    HOOK = "hook"
    STORY = "story"
    EDUCATIONAL = "educational"
    FUNNY = "funny"
    EMOTIONAL = "emotional"
    MOTIVATIONAL = "motivational"
    SURPRISING = "surprising"
    CONTROVERSIAL = "controversial"
    QA = "qa"
    STRONG_ENDING = "strong_ending"


class ClipStatus(StrEnum):
    CANDIDATE = "candidate"
    RENDERING = "rendering"
    READY = "ready"
    FAILED = "failed"
    REJECTED = "rejected"


class CaptionSource(StrEnum):
    ORIGINAL = "original"
    TRANSLATED = "translated"
