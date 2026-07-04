"""Pluggable video importers.

`YtDlpImporter` handles YouTube (and other yt-dlp-supported) URLs for
personal use. Dropbox / Google Drive importer slots stay open — they require
OAuth credentials, deferred by user decision.

Two-track downloads: `fetch_audio` grabs the small audio-only stream first so
transcription/analysis can start within seconds, while `fetch` pulls the full
video in parallel. Both write an `info.json` sidecar (title, duration, …)
used to name the project and pre-fill duration before probing.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from app.core.errors import ValidationFailedError

ProgressFn = Callable[[float, str], None]

INFO_FIELDS = ("id", "title", "uploader", "channel", "duration", "webpage_url", "thumbnail")


class Importer(Protocol):
    """Downloads a remote video into `dest_dir`, returns the file path."""

    def supports(self, url: str) -> bool: ...

    def fetch(self, url: str, dest_dir: Path, progress: ProgressFn) -> Path: ...

    def fetch_audio(self, url: str, dest_dir: Path, progress: ProgressFn) -> Path: ...


def write_info_sidecar(dest_dir: Path, info: dict) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    slim = {key: info.get(key) for key in INFO_FIELDS}
    (dest_dir / "info.json").write_text(json.dumps(slim))


def read_info_sidecar(dest_dir: Path) -> dict:
    path = dest_dir / "info.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


class YtDlpImporter:
    # 1080p mp4 max — output canvases top out at 1080/1920, so higher
    # source resolutions only waste download time and disk.
    VIDEO_FORMAT = "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b"
    # Audio-only stream; if the site only offers muxed formats, take the
    # smallest video instead — still far quicker than the 1080p download.
    AUDIO_FORMAT = "ba[ext=m4a]/ba/b[height<=480]/b"

    def supports(self, url: str) -> bool:
        return url.startswith(("http://", "https://"))

    def fetch(self, url: str, dest_dir: Path, progress: ProgressFn) -> Path:
        return self._download(url, dest_dir, self.VIDEO_FORMAT, "%(id)s.%(ext)s", progress)

    def fetch_audio(self, url: str, dest_dir: Path, progress: ProgressFn) -> Path:
        return self._download(url, dest_dir, self.AUDIO_FORMAT, "%(id)s.audio.%(ext)s", progress)

    def _download(
        self, url: str, dest_dir: Path, fmt: str, outtmpl: str, progress: ProgressFn
    ) -> Path:
        import yt_dlp

        dest_dir.mkdir(parents=True, exist_ok=True)
        result: dict = {}

        def hook(d: dict) -> None:
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                if total:
                    progress(done / total, f"downloading {done * 100 // total}%")
            elif d["status"] == "finished":
                progress(1.0, "download finished")

        options = {
            "format": fmt,
            "merge_output_format": "mp4",
            "outtmpl": str(dest_dir / outtmpl),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "concurrent_fragment_downloads": 4,
            "progress_hooks": [hook],
        }
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=True)
                result = ydl.sanitize_info(info)
        except yt_dlp.utils.DownloadError as exc:
            raise ValidationFailedError(f"Could not download video: {exc}") from exc

        write_info_sidecar(dest_dir, result)
        path = Path(result.get("filepath") or result["requested_downloads"][0]["filepath"])
        if not path.exists():
            raise ValidationFailedError("Download reported success but file is missing")
        return path

    @staticmethod
    def probe_info(url: str) -> dict:
        """Metadata only (no download) — link previews and project naming."""
        import yt_dlp

        options = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 10}
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
                return ydl.sanitize_info(info)
        except yt_dlp.utils.DownloadError as exc:
            raise ValidationFailedError(f"Could not read link metadata: {exc}") from exc


IMPORTERS: list[Importer] = [YtDlpImporter()]


def importer_for(url: str) -> Importer:
    for imp in IMPORTERS:
        if imp.supports(url):
            return imp
    raise ValidationFailedError(f"No importer supports URL: {url}")
