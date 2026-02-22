#!/usr/bin/env python3
"""ankiDeckMaker — Lightweight CLI for creating Anki decks from YouTube videos."""

import os
import subprocess
import sys
import venv
from pathlib import Path

# Determine project root and venv path
PROJECT_ROOT = Path(__file__).resolve().parent
VENV_PATH = PROJECT_ROOT / ".venv"


def _bootstrap_venv():
    """Create and activate venv, install requirements."""
    if not VENV_PATH.exists():
        print("Creating virtual environment...")
        venv.create(VENV_PATH, with_pip=True)

    # Get pip path
    if sys.platform == "win32":
        pip_path = VENV_PATH / "Scripts" / "pip"
    else:
        pip_path = VENV_PATH / "bin" / "pip"

    # Install requirements
    print("Installing dependencies...")
    subprocess.run(
        [str(pip_path), "install", "-q", "-r", str(PROJECT_ROOT / "requirements.txt")],
        check=True,
    )

    # Activate venv by modifying sys.path and os.environ
    if sys.platform == "win32":
        activate_script = VENV_PATH / "Scripts" / "activate.bat"
    else:
        activate_script = VENV_PATH / "bin" / "activate"

    # Add venv site-packages to sys.path
    site_packages = (
        VENV_PATH / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
        if sys.platform != "win32"
        else VENV_PATH / "Lib" / "site-packages"
    )
    if site_packages.exists():
        sys.path.insert(0, str(site_packages))

    # Update environment
    if sys.platform != "win32":
        os.environ["PATH"] = str(VENV_PATH / "bin") + ":" + os.environ.get("PATH", "")
        os.environ["VIRTUAL_ENV"] = str(VENV_PATH)


# Bootstrap before any imports that depend on packages
_bootstrap_venv()

# Now we can import the project modules
import re as _re

from src.config import (
    LANGUAGE_REGISTRY,
    get_api_key,
    get_cookie_browser,
    get_elevenlabs_api_key,
    get_force_transcription,
    get_last_language,
    get_punctuation_model,
    get_punctuation_prompt_raw,
    get_skip_punctuation,
    get_use_transcription,
    reset_punctuation_prompt,
    set_api_key,
    set_cookie_browser,
    set_custom_punctuation_prompt,
    set_elevenlabs_api_key,
    set_force_transcription,
    set_last_language,
    set_punctuation_model,
    set_skip_punctuation,
    set_use_transcription,
)
from src.core.downloader import download_youtube, fetch_video_metadata
from src.core.srt_parser import (
    deduplicate_scrolling_subs,
    has_good_punctuation,
    merge_to_sentences,
    parse_srt,
    write_srt,
)
from src.core.anki import create_anki_deck
from src.core.punctuation import punctuate_subs
from src.config import OUTPUT_DIR, WORK_DIR, get_language_config

# ANSI color helpers
_R = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_ITALIC = "\033[3m"
_CYAN = "\033[96m"
_BOLD_CYAN = "\033[1;96m"
_GREEN = "\033[92m"
_RED = "\033[91m"
_YELLOW = "\033[93m"


def _print(text=""):
    print(text)

def _info(text):
    print(f"{_DIM}{text}{_R}")

def _label(text):
    print(f"{_BOLD_CYAN}{text}{_R}")

def _ok(text):
    print(f"{_GREEN}{text}{_R}")

def _err(text):
    print(f"{_RED}{_BOLD}{text}{_R}", file=sys.stderr)

def _warn(text):
    print(f"{_YELLOW}{text}{_R}")

def _cancelled():
    print(f"{_DIM}Cancelled.{_R}")

def _press_enter():
    input(f"\n{_DIM}Press Enter to continue...{_R}")


def _show_menu_with_desc(prompt: str, choices: list, descriptions: dict):
    """Show menu with dynamic description at bottom.

    Returns selected choice or None if cancelled.
    """
    if sys.platform == "win32":
        import questionary
        return questionary.select(prompt, choices=choices, use_arrow_keys=True, use_shortcuts=False, qmark="").ask()

    selected = 0
    while True:
        os.system("clear")
        print(f"{_BOLD_CYAN}{prompt}{_R}")
        print()

        # Display menu items
        for i, choice in enumerate(choices):
            if i == selected:
                print(f"{_CYAN}» {_BOLD_CYAN}{choice}{_R}")
            else:
                print(f"{_DIM}  {choice}{_R}")

        # Show description of currently selected item
        print()
        base = _re.sub(r'\033\[[0-9;]*m', '', choices[selected])
        base = base.split(" [")[0].split(" ✓")[0].split(" ✗")[0].replace("(locked", "").strip()
        desc = descriptions.get(base, "")
        if desc:
            print(f"{_ITALIC}{_YELLOW}{desc}{_R}")

        # Get input
        import termios, tty
        sys.stdout.write("\033[?25l")  # hide cursor
        sys.stdout.flush()
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            key = sys.stdin.read(1)
            if key == '\x1b':
                sys.stdin.read(1)
                key = sys.stdin.read(1)
                if key == 'A': selected = (selected - 1) % len(choices)
                elif key == 'B': selected = (selected + 1) % len(choices)
            elif key in ('\r', '\n'): return choices[selected]
            elif key.lower() == 'q': return None
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            sys.stdout.write("\033[?25h")  # restore cursor
            sys.stdout.flush()


def _get_input(prompt: str, allow_empty: bool = False):
    """Get user input with cancel option.

    User can type 'q' or just press Enter to cancel (unless allow_empty=True).
    Returns None if user cancels, otherwise returns the input string.
    """
    user_input = input(f"{_BOLD_CYAN}{prompt}{_R}").strip()

    if user_input.lower() == 'q':
        return None

    if not user_input and not allow_empty:
        return None

    return user_input


def _progress_callback(current_or_message, total=None, message=""):
    """Simple progress callback for printing status."""
    if isinstance(current_or_message, str):
        print(f"  {_DIM}{current_or_message:<50}{_R}")
    else:
        pct = int((current_or_message / total) * 100) if total and total > 0 else 0
        end = "\n" if pct >= 100 else "\r"
        print(f"  {_DIM}{message:<50}{_R} {_CYAN}{pct:3d}%{_R}", end=end, flush=True)


def process_url():
    """Interactive URL processing pipeline."""
    os.system("clear" if sys.platform != "win32" else "cls")

    print(f"\n{_BOLD_CYAN}{'=' * 60}{_R}")
    print(f"{_BOLD}Process URL{_R}")
    print(f"{_BOLD_CYAN}{'=' * 60}{_R}")
    _info("Press Enter with no input or type 'q' to cancel at any time")

    url = _get_input("\nEnter YouTube/media URL (or 'q' to cancel): ")
    if url is None:
        _cancelled()
        return

    lang_name = get_last_language()
    lang_config = get_language_config(lang_name)
    lang_code = lang_config["code"]

    os.system("clear" if sys.platform != "win32" else "cls")
    print(f"\n{_BOLD_CYAN}{'=' * 60}{_R}")
    print(f"{_BOLD}Processing{_R}")
    print(f"{_BOLD_CYAN}{'=' * 60}{_R}")
    print(f"  {_DIM}URL:{_R}      {url}")
    print(f"  {_DIM}Language:{_R} {lang_name}")
    print()

    WORK_DIR.mkdir(parents=True, exist_ok=True)

    try:
        # Step 1: Download
        print(f"{_BOLD_CYAN}[1/5]{_R} {_BOLD}Downloading audio...{_R}")
        force_transcode = get_force_transcription()
        cookie_browser = get_cookie_browser()

        _progress_callback("Fetching video info...")
        try:
            channel_name, video_title = fetch_video_metadata(url, cookie_browser)
        except Exception:
            channel_name, video_title = "Unknown", "Unknown"

        safe_channel = _re.sub(r'[\\/:*?"<>|]', '_', channel_name).strip() or "Unknown"
        safe_title   = _re.sub(r'[\\/:*?"<>|]', '_', video_title).strip() or "Unknown"

        mp3_path, srt_path, transcribed = download_youtube(
            url,
            WORK_DIR / "downloads",
            progress_callback=_progress_callback,
            sub_lang=lang_code,
            force_transcription=force_transcode,
            cookie_browser=cookie_browser,
        )
        _info(f"      Downloaded: {mp3_path.name}, {srt_path.name}")

        # Step 2: Parse and deduplicate
        print(f"\n{_BOLD_CYAN}[2/5]{_R} {_BOLD}Checking subtitles...{_R}")
        subs = parse_srt(str(srt_path))
        subs = deduplicate_scrolling_subs(subs)
        _info(f"      Found {len(subs)} subtitle blocks")

        # Step 3: Punctuation
        has_punct = has_good_punctuation(subs, lang_config["sentence_punct"])
        skip_punct = get_skip_punctuation()
        if has_punct:
            print(f"\n{_BOLD_CYAN}[3/5]{_R} {_DIM}Punctuation already good, skipping{_R}")
        elif skip_punct:
            print(f"\n{_BOLD_CYAN}[3/5]{_R} {_DIM}Skipping punctuation (disabled in settings){_R}")
        else:
            print(f"\n{_BOLD_CYAN}[3/5]{_R} {_BOLD}Adding punctuation...{_R}")
            api_key = get_api_key()
            if not api_key:
                _err("      ERROR: No OpenAI API key. Set it in Settings first.")
                _press_enter()
                os.system("clear" if sys.platform != "win32" else "cls")
                return
            model = get_punctuation_model()
            subs = punctuate_subs(
                api_key,
                subs,
                source_language=lang_name,
                progress_callback=_progress_callback,
                model=model,
            )
            _info("      Punctuation added")
            has_punct = True

        # Step 4: Merge to sentences
        print(f"\n{_BOLD_CYAN}[4/5]{_R} {_BOLD}Merging sentences...{_R}")
        if has_punct:
            sentences = merge_to_sentences(subs, lang_config["sentence_enders"])
        else:
            sentences = subs
        _info(f"      Merged into {len(sentences)} sentences")

        merged_srt_path = WORK_DIR / f"{srt_path.stem}_merged.srt"
        write_srt(sentences, str(merged_srt_path))

        # Step 5: Create Anki deck
        print(f"\n{_BOLD_CYAN}[5/5]{_R} {_BOLD}Building Anki deck...{_R}")
        channel_dir = OUTPUT_DIR / safe_channel
        channel_dir.mkdir(parents=True, exist_ok=True)
        apkg_path = channel_dir / f"{safe_title}.apkg"

        if transcribed:
            import shutil
            transcription_dir = channel_dir / "transcription"
            transcription_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(srt_path, transcription_dir / f"{safe_title}.srt")

        create_anki_deck(
            merged_srt_path,
            mp3_path,
            apkg_path,
            safe_title,
            WORK_DIR,
            video_id=mp3_path.stem,
            progress_callback=_progress_callback,
        )
        _info(f"      Created: {apkg_path.name}")

        print(f"\n{_GREEN}{'=' * 60}{_R}")
        print(f"{_BOLD}{_GREEN}SUCCESS! Deck saved to:{_R}")
        print(f"  {apkg_path}")
        print(f"{_GREEN}{'=' * 60}{_R}")
        _press_enter()
        os.system("clear" if sys.platform != "win32" else "cls")

    except Exception as e:
        _err(f"\nERROR: {e}")
        import traceback
        traceback.print_exc()
        _press_enter()
        os.system("clear" if sys.platform != "win32" else "cls")


def settings_menu():
    """Settings menu."""
    while True:
        has_openai = bool(get_api_key())
        has_elevenlabs = bool(get_elevenlabs_api_key())

        openai_status = f"{_GREEN}[SET]{_R}" if has_openai else f"{_RED}[NOT SET]{_R}"
        elevenlabs_status = f"{_GREEN}[SET]{_R}" if has_elevenlabs else f"{_RED}[NOT SET]{_R}"

        # Force locked states
        if not has_openai:
            set_skip_punctuation(True)
        if not has_elevenlabs:
            set_use_transcription(False)
            set_force_transcription(False)

        skip_punct_mark = f"{_GREEN}✓{_R}" if get_skip_punctuation() else f"{_RED}✗{_R}"
        transcription_mark = f"{_GREEN}✓{_R}" if get_use_transcription() else f"{_RED}✗{_R}"
        force_transcription_mark = f"{_GREEN}✓{_R}" if get_force_transcription() else f"{_RED}✗{_R}"

        skip_punct_label = f"Skip punctuation {skip_punct_mark}"
        if not has_openai:
            skip_punct_label += " (locked: no OpenAI key)"

        transcription_label = f"Transcription fallback {transcription_mark}"
        if not has_elevenlabs:
            transcription_label += " (locked: no ElevenLabs key)"

        force_transc_label = f"Force transcription {force_transcription_mark}"
        if not has_elevenlabs:
            force_transc_label += " (locked: no ElevenLabs key)"

        current_lang = get_last_language()
        current_browser = get_cookie_browser() or "None"
        cookie_label = f"YouTube cookies  [{current_browser}]"

        descriptions = {
            "Set OpenAI API key": "Store your OpenAI API key for punctuation restoration",
            "Set ElevenLabs API key": "Store your ElevenLabs API key for transcription fallback",
            "Language": f"Currently: {current_lang}",
            "Punctuation model": "Choose which AI model to use for adding punctuation",
            "Edit punctuation prompt": f"Customize the punctuation prompt for {current_lang}",
            "Skip punctuation": "When enabled, use raw subtitles without punctuation enhancement",
            "Transcription fallback": "Automatically transcribe audio when subtitles are unavailable",
            "Force transcription": "Always transcribe audio, ignore downloaded subtitles",
            cookie_label: "Browser to pull cookies from for age-restricted or private YouTube videos",
            "Back": "Return to the main menu",
        }

        choices = [
            f"Set OpenAI API key {openai_status}",
            f"Set ElevenLabs API key {elevenlabs_status}",
            "Language",
            "Punctuation model",
            "Edit punctuation prompt",
            skip_punct_label,
            transcription_label,
            force_transc_label,
            cookie_label,
            "Back",
        ]

        choice = _show_menu_with_desc("Settings", choices, descriptions)

        if choice is None or "Back" in choice:
            os.system("clear" if sys.platform != "win32" else "cls")
            break

        if "Set OpenAI API key" in choice:
            os.system("clear" if sys.platform != "win32" else "cls")
            api_key = _get_input("Enter OpenAI API key (empty to clear, or 'q' to cancel): ", allow_empty=True)
            if api_key is None:
                _cancelled()
            else:
                set_api_key(api_key)
                _ok("OpenAI API key saved." if api_key else "OpenAI API key cleared.")
            _press_enter()

        elif "Set ElevenLabs API key" in choice:
            os.system("clear" if sys.platform != "win32" else "cls")
            api_key = _get_input("Enter ElevenLabs API key (empty to clear, or 'q' to cancel): ", allow_empty=True)
            if api_key is None:
                _cancelled()
            else:
                set_elevenlabs_api_key(api_key)
                _ok("ElevenLabs API key saved." if api_key else "ElevenLabs API key cleared.")
            _press_enter()

        elif choice == "Language":
            lang_names = list(LANGUAGE_REGISTRY.keys())
            lang_name = _show_menu_with_desc("Select language:", lang_names, {})
            if lang_name is not None:
                set_last_language(lang_name)
                _ok(f"Language set to: {lang_name}")
                _press_enter()
            # No _cancelled() / _press_enter() needed if they just quit the picker

        elif "Punctuation model" in choice:
            from src.config import AI_MODEL_OPTIONS
            current_model = get_punctuation_model()
            model_choices = [
                f"{m}  {_GREEN}← current{_R}" if m == current_model else m
                for m in AI_MODEL_OPTIONS
            ]
            model_choice = _show_menu_with_desc("Select model:", model_choices, {})
            if model_choice is not None:
                # Strip the "← current" annotation if present
                model_choice = _re.sub(r'\s+\033\[[0-9;]*m← current\033\[[0-9;]*m', '', model_choice).strip()
                set_punctuation_model(model_choice)
                _ok(f"Punctuation model set to: {model_choice}")
            else:
                _cancelled()
            _press_enter()

        elif "Edit punctuation prompt" in choice:
            lang_name = get_last_language()

            os.system("clear" if sys.platform != "win32" else "cls")
            print(f"{_BOLD_CYAN}Current prompt for {lang_name}:{_R}\n")
            current = get_punctuation_prompt_raw(lang_name)
            print(f"{_DIM}{current}{_R}")

            opt = _show_menu_with_desc("Choose action:", ["Use default", "Edit", "Cancel"], {
                "Use default": "Reset to the built-in punctuation prompt",
                "Edit": "Replace with a custom prompt",
                "Cancel": "Go back without making changes",
            })

            if opt == "Use default":
                reset_punctuation_prompt(lang_name)
                _ok("Reset to default prompt.")
            elif opt == "Edit":
                os.system("clear" if sys.platform != "win32" else "cls")
                new_prompt = input(f"{_BOLD_CYAN}Enter new prompt (type 'q' on first line to cancel):\n{_R}").strip()
                if new_prompt.lower() == 'q':
                    _cancelled()
                elif new_prompt:
                    set_custom_punctuation_prompt(lang_name, new_prompt)
                    _ok("Prompt saved.")
            else:
                _cancelled()
            _press_enter()

        elif "Skip punctuation" in choice:
            os.system("clear" if sys.platform != "win32" else "cls")
            if not has_openai:
                _warn("Skip punctuation is locked ON — set your OpenAI API key first.")
            else:
                current = get_skip_punctuation()
                set_skip_punctuation(not current)
                _ok(f"Skip punctuation {'enabled' if not current else 'disabled'}.")
            _press_enter()

        elif "Transcription fallback" in choice:
            os.system("clear" if sys.platform != "win32" else "cls")
            if not has_elevenlabs:
                _warn("Transcription fallback is locked OFF — set your ElevenLabs API key first.")
            else:
                current = get_use_transcription()
                set_use_transcription(not current)
                _ok(f"Transcription fallback {'enabled' if not current else 'disabled'}.")
            _press_enter()

        elif "Force transcription" in choice:
            os.system("clear" if sys.platform != "win32" else "cls")
            if not has_elevenlabs:
                _warn("Force transcription is locked OFF — set your ElevenLabs API key first.")
            else:
                current = get_force_transcription()
                set_force_transcription(not current)
                _ok(f"Force transcription {'enabled' if not current else 'disabled'}.")
            _press_enter()

        elif "YouTube cookies" in choice:
            browsers = ["None", "safari", "chrome", "firefox", "brave", "edge"]
            browser_choice = _show_menu_with_desc("Select browser for YouTube cookies:", browsers, {
                "None": "No cookies — works for public videos",
                "safari": "Use cookies from Safari",
                "chrome": "Use cookies from Chrome",
                "firefox": "Use cookies from Firefox",
                "brave": "Use cookies from Brave",
                "edge": "Use cookies from Edge",
            })
            if browser_choice is not None:
                set_cookie_browser(None if browser_choice == "None" else browser_choice)
                _ok(f"YouTube cookies set to: {browser_choice}")
                _press_enter()


def clear_cache():
    """Delete all cached downloads, clips, and work files."""
    import shutil

    os.system("clear" if sys.platform != "win32" else "cls")
    print(f"\n{_BOLD_CYAN}{'=' * 60}{_R}")
    print(f"  Clear Cache")
    print(f"{_BOLD_CYAN}{'=' * 60}{_R}\n")

    subdirs = [WORK_DIR / "downloads", WORK_DIR / "anki_clips", WORK_DIR / "punctuation_cache"]
    existing = [d for d in subdirs if d.exists()]

    if not existing:
        _info("Cache is already empty.")
        _press_enter()
        return

    # Show what will be deleted
    total_bytes = 0
    for d in existing:
        for f in d.rglob("*"):
            if f.is_file():
                try:
                    total_bytes += f.stat().st_size
                except OSError:
                    pass
    total_mb = total_bytes / (1024 * 1024)
    _warn(f"This will delete {total_mb:.1f} MB of cached files (downloads, clips, punctuation).")

    confirm = _show_menu_with_desc("Are you sure?", ["Yes, clear cache", "Cancel"], {
        "Yes, clear cache": "Permanently delete all cached files",
        "Cancel": "Go back without deleting anything",
    })

    if confirm != "Yes, clear cache":
        _cancelled()
        _press_enter()
        return

    freed = 0
    for d in existing:
        for f in d.rglob("*"):
            if f.is_file():
                try:
                    freed += f.stat().st_size
                except OSError:
                    pass
        shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    _ok(f"Cache cleared. Freed {freed / (1024 * 1024):.1f} MB.")
    _press_enter()


def main():
    """Main menu loop."""
    descriptions = {
        "Process URL": "Download a YouTube video and generate an Anki deck",
        "Settings": "Configure API keys, models, and processing options",
        "Clear Cache": "Delete cached downloads, audio clips, and work files",
        "Quit": "Exit ankiDeckMaker",
    }
    while True:
        choice = _show_menu_with_desc(
            "ankiDeckMaker v0.2",
            ["Process URL", "Settings", "Clear Cache", "Quit"],
            descriptions,
        )

        if choice is None or choice == "Quit":
            print(f"\n{_DIM}Goodbye!{_R}\n")
            break
        elif choice == "Process URL":
            process_url()
        elif choice == "Settings":
            settings_menu()
        elif choice == "Clear Cache":
            clear_cache()


if __name__ == "__main__":
    main()
