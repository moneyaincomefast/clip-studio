from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.api import LinkImportRequest, ProcessRequest, RerenderRequest


def test_process_defaults_are_professional() -> None:
    request = ProcessRequest()
    assert request.discovery_mode == "generous"
    assert request.audio_cleanup == "standard"
    assert request.background_blur == 50
    assert request.clip_style == "viral"
    assert request.target_clip_count is None
    assert request.captions is True
    assert request.metadata is True


def test_fast_preset_keeps_discovery_and_cleanup_options() -> None:
    request = ProcessRequest.fast_preset(
        "9:16",
        "blur",
        background_blur=80,
        audio_cleanup="strong",
        discovery_mode="balanced",
        target_clip_count=25,
        clip_style="podcast",
    )
    assert request.captions is False
    assert request.metadata is False
    assert request.background_blur == 80
    assert request.audio_cleanup == "strong"
    assert request.discovery_mode == "balanced"
    assert request.target_clip_count == 25
    assert request.clip_style == "podcast"


def test_import_and_rerender_validate_new_controls() -> None:
    link = LinkImportRequest(url="https://example.com/video", target_clip_count=50)
    rerender = RerenderRequest(background_blur=0, audio_cleanup="off")
    # Uploads default to fast mode: clips first, packaging is opt-in per import.
    assert link.fast is True
    assert link.target_clip_count == 50
    assert rerender.background_blur == 0
    assert rerender.audio_cleanup == "off"

    with pytest.raises(ValidationError):
        ProcessRequest(background_blur=101)
    with pytest.raises(ValidationError):
        ProcessRequest(audio_cleanup="robotic")


def test_voice_cleanup_accepted_and_rerender_preserves_by_default() -> None:
    assert ProcessRequest(audio_cleanup="voice").audio_cleanup == "voice"
    # Unset captions/zooms are omitted from the job params, so re-renders
    # keep whatever the clip was originally rendered with.
    rerender = RerenderRequest(background_blur=30, audio_cleanup="voice")
    assert rerender.captions is None and rerender.zooms is None
    assert rerender.model_dump(exclude_none=True) == {
        "background_blur": 30,
        "audio_cleanup": "voice",
        "enhance_audio": True,
    }
