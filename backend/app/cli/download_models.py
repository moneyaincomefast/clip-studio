"""Download open-source model weights listed in config/models.yaml.

Usage:
    python -m app.cli.download_models [--phase core] [--all]

Idempotent: existing downloads are verified and skipped. Everything lands in
$DATA_DIR/models. All models are free and non-gated — no tokens or accounts.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

from app.config import ModelDownload, get_settings


def _download_url(entry: ModelDownload, dest_dir: Path) -> Path:
    assert entry.url and entry.filename
    target = dest_dir / entry.filename
    if target.exists() and target.stat().st_size > 0:
        return target
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    print(f"  downloading {entry.url}")
    try:
        with httpx.stream("GET", entry.url, follow_redirects=True, timeout=120) as resp:
            resp.raise_for_status()
            with tmp.open("wb") as f:
                for chunk in resp.iter_bytes():
                    f.write(chunk)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def _download_hf_snapshot(entry: ModelDownload, dest_dir: Path) -> Path:
    from huggingface_hub import snapshot_download

    assert entry.repo
    return Path(
        snapshot_download(
            repo_id=entry.repo,
            local_dir=dest_dir / entry.name,
        )
    )


def download(entry: ModelDownload, models_dir: Path) -> Path:
    if entry.kind == "url":
        return _download_url(entry, models_dir)
    return _download_hf_snapshot(entry, models_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", default="core", help="download models tagged with this phase")
    parser.add_argument("--all", action="store_true", help="download every registered model")
    args = parser.parse_args(argv)

    settings = get_settings()
    models_dir = settings.models_dir
    models_dir.mkdir(parents=True, exist_ok=True)

    entries = settings.models.downloads
    if not args.all:
        entries = [e for e in entries if e.phase == args.phase]

    if not entries:
        print(f"No models registered for phase '{args.phase}'.")
        return 0

    failures = 0
    for entry in entries:
        print(f"• {entry.name}")
        try:
            path = download(entry, models_dir)
            print(f"  ✓ ready at {path}")
        except Exception as exc:
            failures += 1
            print(f"  ✗ failed: {exc}", file=sys.stderr)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
