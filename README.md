# ankiDeckMaker

CLI tool that turns YouTube videos into Anki decks — downloads audio, splits it into sentence-level clips, and packages them as a `.apkg` file ready to import.

## Running

```bash
python3 main.py
```

On first run this creates a `.venv` and installs all Python dependencies automatically.

**Requirement:** `ffmpeg` must be on your PATH.

```bash
# macOS
brew install ffmpeg

# Ubuntu/Debian
apt install ffmpeg
```

## Main Menu

### Process URL

Enter a YouTube URL. The pipeline runs in five steps:

1. **Download** — fetches audio and subtitles via yt-dlp
2. **Deduplicate** — strips YouTube's rolling auto-subtitle format into clean blocks
3. **Punctuation** — if subtitles lack sentence-ending punctuation, OpenAI adds it; if they already have it, this step is skipped; if punctuation is disabled in Settings, blocks are used as-is
4. **Merge** — splits punctuated text into individual sentences
5. **Build deck** — slices the audio at each sentence boundary and packages everything as an Anki `.apkg`

Output is saved to `output/ChannelName/VideoTitle.apkg`.
If ElevenLabs transcription was used, the SRT is also copied to `output/ChannelName/transcription/VideoTitle.srt`.

### Settings

| Option | Description |
|---|---|
| OpenAI API key | Required for punctuation restoration |
| ElevenLabs API key | Required for transcription fallback |
| Language | Source language of the video |
| Punctuation model | OpenAI model used for punctuation (default: gpt-4o-mini) |
| Edit punctuation prompt | Customise the prompt per language |
| Skip punctuation | Use raw subtitle blocks without any punctuation step |
| Transcription fallback | Transcribe audio when subtitles are unavailable |
| Force transcription | Always transcribe, ignore downloaded subtitles |
| YouTube cookies | Browser to pull cookies from for age-restricted videos |

### Clear Cache

Deletes everything in `.work/` (downloaded audio, clipped segments, punctuation cache). The `output/` directory is not affected.

## API Keys

- **OpenAI** — https://platform.openai.com/api-keys (needed for punctuation)
- **ElevenLabs** — https://elevenlabs.io/app/api-keys (needed for transcription)

Keys are encrypted locally. Config is stored at `~/.ankiDeckMaker.json`, encryption key at `~/.ankiDeckMaker.key`.

## Supported Languages

Arabic, Bengali, Cantonese, Chinese (Simplified/Traditional/Taiwanese), Czech, Danish, Dutch, Finnish, French, German, Greek, Hebrew, Hindi, Hungarian, Indonesian, Italian, Japanese, Korean, Malay, Norwegian, Polish, Portuguese, Romanian, Russian, Spanish, Swedish, Thai, Turkish, Ukrainian, Vietnamese

## Troubleshooting

**ffmpeg not found** — install via Homebrew or your package manager.

**No subtitles found** — enable Transcription fallback in Settings (requires ElevenLabs key), or use a video that has captions in the target language.

**YouTube authentication error** — set a browser cookie source in Settings → YouTube cookies.

**Only a few cards generated** — if punctuation is skipped and the video has no subtitle punctuation, each raw subtitle block becomes one card. Enable punctuation (requires OpenAI key) for proper sentence-level splitting.
