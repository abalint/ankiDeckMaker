"""yt-dlp CLI wrapper for downloading YouTube audio and subtitles."""

import json
import re
import subprocess
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_YTDLP_DOWNLOAD_PROGRESS_RE = re.compile(r'\[download\]\s+([\d.]+)%')

from ..bin_paths import ytdlp_path
from ..config import get_elevenlabs_api_key, get_use_transcription
from .transcriber import TranscriptionError, transcribe_audio_to_srt

# Download remote JS extractor components so yt-dlp can solve YouTube's n-challenge.
_YTDLP_EXTRA = ["--remote-components", "ejs:github"]


def fetch_video_metadata(url, cookie_browser=None):
    """Fetch uploader/channel name and video title from a media URL.

    Args:
        url: Media URL (YouTube, stand.fm, or any yt-dlp supported site)
        cookie_browser: Browser name to extract cookies from (e.g. "firefox", "chrome")

    Returns:
        (uploader_name, video_title) tuple of strings

    Raises:
        RuntimeError: If metadata extraction fails
    """
    # Use JSON output to get reliable metadata from any site
    cmd = [
        ytdlp_path(),
        *_YTDLP_EXTRA,
        "--dump-json",
        "--no-playlist",
    ]
    if cookie_browser:
        cmd.extend(["--cookies-from-browser", cookie_browser])
    cmd.append(url)

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        stderr = result.stderr.strip()
        if "Sign in to confirm" in stderr or "LOGIN_REQUIRED" in stderr:
            cookie_hint = ""
            if not cookie_browser:
                cookie_hint = " Try selecting a browser cookie (e.g. Firefox) in the Process tab."
            raise RuntimeError(
                f"YouTube requires authentication for this video.{cookie_hint}"
            )
        if "HTTP Error 413" in stderr or "Failed to extract any player response" in stderr:
            cookie_hint = ""
            if not cookie_browser:
                cookie_hint = " Also try selecting a browser cookie (e.g. Firefox) in the Process tab."
            raise RuntimeError(
                "yt-dlp may be outdated (YouTube returned HTTP 413). "
                f"Go to Settings → Check for Updates to update yt-dlp.{cookie_hint}"
            )
        raise RuntimeError(f"Failed to fetch video metadata: {stderr}")

    try:
        metadata = json.loads(result.stdout.strip())

        # Try multiple fields for uploader/channel name (different sites use different fields)
        uploader = (
            metadata.get("channel") or
            metadata.get("uploader") or
            metadata.get("creator") or
            metadata.get("artist")
        )

        title = metadata.get("title") or metadata.get("fulltitle") or "Unknown"
        domain = metadata.get("webpage_url_domain", "")

        # For sites without uploader info, try to extract from title
        if not uploader:
            # stand.fm format: "#123 Episode Title - Show Name | stand.fm (1)"
            if "stand.fm" in domain or " - " in title and " | " in title:
                # Extract text between " - " and " | "
                parts = title.split(" - ", 1)
                if len(parts) == 2:
                    second_part = parts[1].split(" | ", 1)
                    if len(second_part) >= 1:
                        uploader = second_part[0].strip()

        # Final fallback
        if not uploader:
            uploader = domain.replace("www.", "").title() if domain else "Unknown"

        return uploader, title
    except (json.JSONDecodeError, KeyError) as e:
        raise RuntimeError(f"Failed to parse metadata: {e}")


def download_youtube(url, output_dir, progress_callback=None, cookie_browser=None, sub_lang="ja",
                     force_transcription=False):
    """Download audio (mp3) and subtitles (srt) from a media URL.

    This function supports YouTube and other yt-dlp compatible sites (e.g., stand.fm, Vimeo, etc.).

    Args:
        url: Media URL (YouTube, stand.fm, or any yt-dlp supported site)
        output_dir: Directory to save files to
        progress_callback: Optional callable(status_string) for progress updates
        cookie_browser: Browser name to extract cookies from (e.g. "firefox", "chrome")
        sub_lang: Subtitle language code (e.g. "ja", "ko", "es")
        force_transcription: If True, skip subtitle download and always transcribe

    Returns:
        (mp3_path, srt_path) tuple of Path objects

    Raises:
        ValueError: If URL is invalid, video is private, or no subtitles found
        RuntimeError: If download fails
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Extract video ID from URL for predictable output filenames
    # For YouTube, this extracts the video ID. For other sites, falls back to yt-dlp's ID.
    video_id = _extract_video_id(url)
    if not video_id:
        # Fallback: use yt-dlp to get the video ID
        if progress_callback:
            progress_callback("Extracting video ID...")
        try:
            video_id = _fetch_video_id_from_ytdlp(url, cookie_browser)
        except RuntimeError as e:
            raise ValueError(f"Could not extract video ID from URL: {url}. Error: {e}")

    if not video_id:
        raise ValueError(f"Could not extract video ID from URL: {url}")

    outtmpl = str(output_dir / f"{video_id}.%(ext)s")

    cmd = [
        ytdlp_path(),
        *_YTDLP_EXTRA,
        "--format", "bestaudio/best",
        "--extract-audio", "--audio-format", "mp3",
        "--output", outtmpl,
        "--no-playlist",
        "--no-overwrites",  # Don't re-download files that already exist
    ]

    # Only request subtitles if not forcing transcription
    if not force_transcription:
        cmd.extend([
            "--write-auto-sub", "--write-sub",
            "--sub-langs", sub_lang,
            "--convert-subs", "srt",
        ])

    if cookie_browser:
        cmd.extend(["--cookies-from-browser", cookie_browser])

    cmd.append(url)

    # Check if audio already exists
    mp3_path = output_dir / f"{video_id}.mp3"
    audio_already_exists = mp3_path.exists()

    if progress_callback:
        if audio_already_exists:
            progress_callback("Checking for subtitles (audio already cached)...")
        else:
            progress_callback("Downloading audio...")

    # Stream stdout so we can forward download progress to the callback.
    cmd_with_progress = cmd + (["--newline"] if not audio_already_exists else [])
    proc = subprocess.Popen(cmd_with_progress, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)

    stderr_lines = []

    def _read_stderr():
        for line in proc.stderr:
            stderr_lines.append(line)

    stderr_thread = threading.Thread(target=_read_stderr, daemon=True)
    stderr_thread.start()

    for line in proc.stdout:
        if progress_callback and not audio_already_exists:
            m = _YTDLP_DOWNLOAD_PROGRESS_RE.search(line)
            if m:
                pct = float(m.group(1))
                progress_callback(pct, 100, "Downloading audio...")

    stderr_thread.join()
    proc.wait()
    returncode = proc.returncode
    stderr = ''.join(stderr_lines).strip()

    if returncode != 0:
        if "is not available" in stderr or "Private video" in stderr:
            raise ValueError(f"Could not access video: {stderr}")
        if "Sign in to confirm" in stderr or "LOGIN_REQUIRED" in stderr:
            cookie_hint = ""
            if not cookie_browser:
                cookie_hint = " Try selecting a browser cookie (e.g. Firefox) in the Process tab."
            raise RuntimeError(
                f"YouTube requires authentication for this video.{cookie_hint}"
            )
        if "HTTP Error 413" in stderr or "Failed to extract any player response" in stderr:
            cookie_hint = ""
            if not cookie_browser:
                cookie_hint = " Also try selecting a browser cookie (e.g. Firefox) in the Process tab."
            raise RuntimeError(
                "yt-dlp may be outdated (YouTube returned HTTP 413). "
                f"Go to Settings → Check for Updates to update yt-dlp.{cookie_hint}"
            )
        raise RuntimeError(f"Download failed: {stderr}")

    # Find the output files
    srt_path = output_dir / f"{video_id}.{sub_lang}.srt"

    if not mp3_path.exists():
        raise RuntimeError(f"MP3 file not found after download: {mp3_path}")

    if progress_callback and audio_already_exists:
        progress_callback("Audio cache verified")

    # Check if subtitles exist, fallback to transcription if enabled
    if not srt_path.exists():
        # Check if force transcription or transcription fallback is enabled
        if force_transcription or get_use_transcription():
            api_key = get_elevenlabs_api_key()
            if not api_key:
                raise RuntimeError(
                    f"No {sub_lang} subtitles found and transcription is enabled but no API key provided. "
                    "Add your ElevenLabs API key in the Settings."
                )

            # Attempt transcription
            if progress_callback:
                label = "Force transcribing audio with ElevenLabs..." if force_transcription else f"No subtitles found, transcribing audio with ElevenLabs..."
                progress_callback(label)

            try:
                transcribe_audio_to_srt(
                    audio_path=mp3_path,
                    output_srt_path=srt_path,
                    language_code=sub_lang,
                    api_key=api_key,
                    progress_callback=progress_callback
                )
                if progress_callback:
                    progress_callback("Transcription complete")
            except TranscriptionError as e:
                raise RuntimeError(
                    f"Transcription failed: {e}"
                )

            if progress_callback:
                progress_callback("Download complete")
            return mp3_path, srt_path, True
        else:
            raise RuntimeError(
                f"No {sub_lang} subtitles found. This video may not have {sub_lang} captions. "
                "Enable 'Use Transcription Fallback' or 'Force Transcription' in Settings."
            )

    if progress_callback:
        progress_callback("Download complete")

    return mp3_path, srt_path, False


def _extract_video_id(url):
    """Extract YouTube video ID from various URL formats.

    Returns None for non-YouTube URLs.
    """
    patterns = [
        r'(?:v=|/v/|youtu\.be/)([a-zA-Z0-9_-]{11})',
        r'(?:embed/)([a-zA-Z0-9_-]{11})',
        r'^([a-zA-Z0-9_-]{11})$',
    ]
    for pattern in patterns:
        m = re.search(pattern, url)
        if m:
            return m.group(1)
    return None


def _fetch_video_id_from_ytdlp(url, cookie_browser=None):
    """Fetch video ID from any yt-dlp supported site.

    Args:
        url: Media URL
        cookie_browser: Optional browser name for cookies

    Returns:
        Video ID string (never None or empty)

    Raises:
        RuntimeError: If ID extraction fails or returns empty
    """
    cmd = [ytdlp_path(), *_YTDLP_EXTRA, "--print", "id", "--no-playlist"]
    if cookie_browser:
        cmd.extend(["--cookies-from-browser", cookie_browser])
    cmd.append(url)

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Failed to extract video ID: {result.stderr.strip()}")

    video_id = result.stdout.strip()
    if not video_id:
        raise RuntimeError("Empty video ID returned from yt-dlp")

    # Sanitize video ID to ensure it's safe for filenames
    # Remove any characters that could cause issues
    video_id = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', video_id)
    if not video_id:
        raise RuntimeError("Video ID became empty after sanitization")

    return video_id


def _is_single_video_url(url):
    """Return True if the URL points to a single video (not a playlist/channel).

    For YouTube URLs, checks for video ID and absence of playlist parameter.
    For non-YouTube URLs, returns True (assumes single video, yt-dlp will handle playlists).
    """
    video_id = _extract_video_id(url)
    if not video_id:
        # Non-YouTube URL - assume single video, let yt-dlp handle playlist detection
        return True
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    # If it has a list= param, it's a YouTube playlist link
    if "list" in params:
        return False
    return True


def resolve_urls(raw_urls, cookie_browser=None, progress_callback=None):
    """Expand a list of URLs into individual video URLs.

    Single video URLs pass through directly. Playlist and channel URLs
    are expanded via yt-dlp --flat-playlist.

    Supports YouTube and other yt-dlp compatible sites.

    Args:
        raw_urls: List of URL strings
        cookie_browser: Browser name to extract cookies from
        progress_callback: Optional callable(current_index, total, message)

    Returns:
        List of individual video URL strings (deduplicated, order preserved)

    Raises:
        ValueError: If yt-dlp fails to resolve a URL
    """
    seen_ids = set()
    resolved = []
    total = len(raw_urls)

    for i, url in enumerate(raw_urls):
        if progress_callback:
            progress_callback(i, total, f"Resolving URL {i + 1}/{total}...")

        # Try to extract YouTube video ID for efficiency
        yt_video_id = _extract_video_id(url)
        if yt_video_id and _is_single_video_url(url):
            # YouTube single video - add directly
            if yt_video_id not in seen_ids:
                seen_ids.add(yt_video_id)
                resolved.append(f"https://www.youtube.com/watch?v={yt_video_id}")
        else:
            # For non-YouTube URLs or playlists, try to detect if it's a single video first
            is_youtube = "youtube.com" in url or "youtu.be" in url

            if not is_youtube:
                # Non-YouTube URL - check if it's a single video or playlist
                # Try fetching the video ID to confirm it's accessible
                try:
                    vid_id = _fetch_video_id_from_ytdlp(url, cookie_browser)
                    if vid_id and vid_id not in seen_ids:
                        seen_ids.add(vid_id)
                        resolved.append(url)
                        continue
                except RuntimeError:
                    # Could not get ID, try as playlist
                    pass

            # Playlist, channel, or multi-video URL
            # Use yt-dlp to resolve and get canonical URLs
            cmd = [
                ytdlp_path(),
                *_YTDLP_EXTRA,
                "--flat-playlist",
                "--dump-json",
            ]
            if cookie_browser:
                cmd.extend(["--cookies-from-browser", cookie_browser])
            cmd.append(url)

            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                raise ValueError(
                    f"Failed to resolve URL: {url}\n{result.stderr.strip()}"
                )

            # Process playlist/multi-video output
            output = result.stdout.strip()
            if not output:
                raise ValueError(f"Could not resolve URL: {url}")

            lines = output.splitlines()
            for line in lines:
                if not line.strip():
                    continue
                entry = json.loads(line)
                vid_id = entry.get("id")
                vid_url = entry.get("webpage_url") or entry.get("url")

                if vid_id and vid_id not in seen_ids:
                    seen_ids.add(vid_id)
                    # Use webpage_url for canonical URLs when available
                    if vid_url and vid_url.startswith("http"):
                        resolved.append(vid_url)
                    elif yt_video_id:
                        # YouTube URL - reconstruct
                        resolved.append(f"https://www.youtube.com/watch?v={vid_id}")
                    else:
                        # Fallback to original URL for non-YouTube
                        resolved.append(url)

    if progress_callback:
        progress_callback(total, total, f"Resolved {len(resolved)} videos")

    return resolved
