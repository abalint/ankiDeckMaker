"""ElevenLabs Scribe V2 transcription for videos without subtitles."""

import json
import time
from pathlib import Path
from typing import Callable, Optional

import requests


class TranscriptionError(Exception):
    """Raised when transcription fails."""
    pass


# Map ankiDeckMaker language codes to ElevenLabs ISO-639-3 codes
LANGUAGE_CODE_MAP = {
    "ar": "ara",      # Arabic
    "bn": "ben",      # Bengali
    "yue": "yue",     # Cantonese
    "zh-Hans": "zho", # Chinese (Simplified)
    "zh-Hant": "zho", # Chinese (Traditional)
    "zh-TW": "zho",   # Chinese (Taiwanese)
    "cs": "ces",      # Czech
    "da": "dan",      # Danish
    "nl": "nld",      # Dutch
    "fi": "fin",      # Finnish
    "fr": "fra",      # French
    "de": "deu",      # German
    "el": "ell",      # Greek
    "he": "heb",      # Hebrew
    "hi": "hin",      # Hindi
    "hu": "hun",      # Hungarian
    "id": "ind",      # Indonesian
    "it": "ita",      # Italian
    "ja": "jpn",      # Japanese
    "ko": "kor",      # Korean
    "ms": "msa",      # Malay
    "no": "nor",      # Norwegian
    "pl": "pol",      # Polish
    "pt": "por",      # Portuguese
    "ro": "ron",      # Romanian
    "ru": "rus",      # Russian
    "es": "spa",      # Spanish
    "sv": "swe",      # Swedish
    "th": "tha",      # Thai
    "tr": "tur",      # Turkish
    "uk": "ukr",      # Ukrainian
    "vi": "vie",      # Vietnamese
}


class ElevenLabsTranscriber:
    """Transcribe audio using ElevenLabs Scribe V2 API."""

    API_URL = "https://api.elevenlabs.io/v1/speech-to-text"
    TIMEOUT = 600  # 10 minutes for long videos
    MAX_RETRIES = 3
    RETRY_DELAYS = [2, 5, 10]  # Exponential backoff in seconds

    def __init__(self, api_key: str):
        """Initialize transcriber with API key.

        Args:
            api_key: ElevenLabs API key (starts with 'xi_')
        """
        if not api_key:
            raise ValueError("ElevenLabs API key is required")
        self.api_key = api_key

    def transcribe(
        self,
        audio_path: Path,
        language_code: str,
        progress_callback: Optional[Callable[[str], None]] = None
    ) -> dict:
        """Transcribe audio file using ElevenLabs Scribe V2.

        Args:
            audio_path: Path to audio file (mp3, m4a, wav, etc.)
            language_code: ankiDeckMaker language code (e.g., 'ja', 'ko', 'es')
            progress_callback: Optional callback for progress updates

        Returns:
            API response dict with word-level transcription

        Raises:
            TranscriptionError: If transcription fails after retries
        """
        # Map language code
        elevenlabs_lang = LANGUAGE_CODE_MAP.get(language_code)
        if not elevenlabs_lang:
            raise TranscriptionError(
                f"Unsupported language code: {language_code}. "
                f"Supported codes: {', '.join(LANGUAGE_CODE_MAP.keys())}"
            )

        if progress_callback:
            progress_callback(f"Transcribing audio (language: {elevenlabs_lang})...")

        # Prepare request
        headers = {"xi-api-key": self.api_key}
        data = {"model_id": "scribe_v2", "language": elevenlabs_lang}

        # Open audio file
        if not audio_path.exists():
            raise TranscriptionError(f"Audio file not found: {audio_path}")

        # Retry logic
        last_error = None
        for attempt in range(self.MAX_RETRIES):
            try:
                with open(audio_path, "rb") as audio_file:
                    files = {"file": (audio_path.name, audio_file, "audio/mpeg")}

                    if attempt > 0 and progress_callback:
                        progress_callback(
                            f"Retrying transcription (attempt {attempt + 1}/{self.MAX_RETRIES})..."
                        )

                    response = requests.post(
                        self.API_URL,
                        headers=headers,
                        data=data,
                        files=files,
                        timeout=self.TIMEOUT
                    )

                    # Handle response
                    if response.status_code == 200:
                        if progress_callback:
                            progress_callback("Transcription successful")
                        return response.json()

                    # Handle errors
                    error_msg = self._parse_error(response)

                    # Retry on transient errors
                    if response.status_code in [429, 500, 502, 503, 504]:
                        last_error = TranscriptionError(error_msg)
                        if attempt < self.MAX_RETRIES - 1:
                            delay = self.RETRY_DELAYS[attempt]
                            if progress_callback:
                                progress_callback(
                                    f"Transient error, retrying in {delay}s: {error_msg}"
                                )
                            time.sleep(delay)
                            continue

                    # Don't retry on permanent errors
                    raise TranscriptionError(error_msg)

            except requests.Timeout:
                last_error = TranscriptionError(
                    f"Transcription timed out after {self.TIMEOUT}s. "
                    "The audio file may be too long. Try a shorter video."
                )
                if attempt < self.MAX_RETRIES - 1:
                    if progress_callback:
                        progress_callback(f"Timeout, retrying...")
                    time.sleep(self.RETRY_DELAYS[attempt])
                    continue

            except requests.RequestException as e:
                last_error = TranscriptionError(f"Network error: {e}")
                if attempt < self.MAX_RETRIES - 1:
                    if progress_callback:
                        progress_callback(f"Network error, retrying...")
                    time.sleep(self.RETRY_DELAYS[attempt])
                    continue

        # All retries exhausted
        raise last_error

    def _parse_error(self, response: requests.Response) -> str:
        """Parse error message from API response."""
        try:
            error_data = response.json()
            error_detail = error_data.get("detail", {})

            if isinstance(error_detail, dict):
                message = error_detail.get("message", str(error_detail))
            else:
                message = str(error_detail)
        except:
            message = response.text or f"HTTP {response.status_code}"

        # Add helpful context for common errors
        if response.status_code == 401:
            return (
                "Invalid ElevenLabs API key. "
                "Check your API key in Settings. "
                f"Details: {message}"
            )
        elif response.status_code == 402:
            return (
                "Insufficient ElevenLabs credits. "
                "Add credits at https://elevenlabs.io/app/credits "
                f"Details: {message}"
            )
        elif response.status_code == 413:
            return (
                "Audio file too large (max 3GB). "
                "Try a shorter video. "
                f"Details: {message}"
            )
        elif response.status_code == 429:
            return f"Rate limit exceeded. Retrying... Details: {message}"
        else:
            return f"API error (HTTP {response.status_code}): {message}"


def words_to_srt(words: list[dict], max_duration: float = 5.0) -> str:
    """Convert word-level timestamps to SRT format.

    Groups words into subtitle blocks with max duration to avoid
    one-word-per-line subtitles.

    Args:
        words: List of word dicts with 'text', 'start', 'end' keys
        max_duration: Maximum duration per subtitle block (seconds)

    Returns:
        SRT formatted string
    """
    if not words:
        return ""

    srt_lines = []
    subtitle_index = 1

    current_block = []
    block_start = None
    block_end = None

    for word in words:
        word_text = word.get("text", "")
        word_start = word.get("start", 0.0)
        word_end = word.get("end", 0.0)

        if not word_text.strip():
            continue

        # Start new block
        if not current_block:
            current_block = [word_text]
            block_start = word_start
            block_end = word_end
        # Check if adding this word exceeds max duration
        elif (word_end - block_start) > max_duration:
            # Write current block
            srt_lines.append(_format_srt_block(subtitle_index, block_start, block_end, current_block))
            subtitle_index += 1

            # Start new block with this word
            current_block = [word_text]
            block_start = word_start
            block_end = word_end
        else:
            # Add to current block
            current_block.append(word_text)
            block_end = word_end

    # Write final block
    if current_block:
        srt_lines.append(_format_srt_block(subtitle_index, block_start, block_end, current_block))

    return "\n".join(srt_lines)


def _format_srt_block(index: int, start: float, end: float, words: list[str]) -> str:
    """Format a single SRT subtitle block."""
    text = " ".join(words)
    start_time = _seconds_to_srt_time(start)
    end_time = _seconds_to_srt_time(end)
    return f"{index}\n{start_time} --> {end_time}\n{text}\n"


def _seconds_to_srt_time(seconds: float) -> str:
    """Convert seconds to SRT timestamp format (HH:MM:SS,mmm)."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def transcribe_audio_to_srt(
    audio_path: Path,
    output_srt_path: Path,
    language_code: str,
    api_key: str,
    progress_callback: Optional[Callable[[str], None]] = None
) -> None:
    """Transcribe audio file to SRT subtitle file.

    Convenience function that handles the full transcription workflow.

    Args:
        audio_path: Path to audio file
        output_srt_path: Path where SRT file should be saved
        language_code: ankiDeckMaker language code (e.g., 'ja', 'ko', 'es')
        api_key: ElevenLabs API key
        progress_callback: Optional callback for progress updates

    Raises:
        TranscriptionError: If transcription fails
    """
    # Initialize transcriber
    transcriber = ElevenLabsTranscriber(api_key)

    # Transcribe
    response = transcriber.transcribe(audio_path, language_code, progress_callback)

    # Extract words from response
    words = response.get("words", [])
    if not words:
        raise TranscriptionError("No transcription data returned from API")

    # Convert to SRT
    if progress_callback:
        progress_callback("Converting transcription to SRT format...")

    srt_content = words_to_srt(words)

    # Write to file
    output_srt_path.parent.mkdir(parents=True, exist_ok=True)
    output_srt_path.write_text(srt_content, encoding="utf-8")

    if progress_callback:
        progress_callback(f"Transcription saved to {output_srt_path.name}")
