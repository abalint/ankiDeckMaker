"""Resolve paths for ffmpeg, ffprobe, and yt-dlp tools.

Uses shutil.which() to find tools on PATH. yt-dlp is installed via pip
into the venv, so shutil.which("yt-dlp") finds it automatically.
"""

import shutil
from functools import lru_cache


def _resolve(name: str) -> str:
    """Return path to binary if found, else bare name."""
    found = shutil.which(name)
    if found:
        return found
    return name  # bare name — will fail at subprocess.run with FileNotFoundError


@lru_cache(maxsize=1)
def ffmpeg_path() -> str:
    return _resolve("ffmpeg")


@lru_cache(maxsize=1)
def ffprobe_path() -> str:
    return _resolve("ffprobe")


@lru_cache(maxsize=1)
def ytdlp_path() -> str:
    return _resolve("yt-dlp")
