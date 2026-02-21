"""Audio slicing utilities."""

import subprocess

from ..bin_paths import ffmpeg_path

MIN_SLICE_DURATION = 0.08  # seconds — below this, ffmpeg produces invalid MP3s


def slice_audio(input_path, start, end, output_path):
    """Extract a segment from an audio file using ffmpeg."""
    duration = end - start
    if duration < MIN_SLICE_DURATION:
        raise ValueError(
            f"slice_audio called with duration {duration:.3f}s < MIN_SLICE_DURATION "
            f"({MIN_SLICE_DURATION}s). Caller must skip or merge this interval."
        )
    result = subprocess.run([
        ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", input_path,
        "-ss", f"{start:.3f}",
        "-t", f"{duration:.3f}",
        "-af", "aresample=async=1",
        "-acodec", "libmp3lame", "-q:a", "2",
        output_path,
    ], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg slice failed (exit {result.returncode}) for "
            f"{input_path} [{start:.3f}s → {end:.3f}s]: {result.stderr.strip()}"
        )
