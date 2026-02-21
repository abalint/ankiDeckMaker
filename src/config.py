"""Configuration and API key storage for ankiDeckMaker."""

import json
from pathlib import Path

VERSION = "0.1"

from .keystore import DecryptionError, decrypt, encrypt

_BUNDLE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = _BUNDLE_DIR

OUTPUT_DIR = APP_DIR / "output"
WORK_DIR = APP_DIR / ".work"
CONFIG_FILE = Path.home() / ".ankiDeckMaker.json"

AI_MODEL_OPTIONS = [
    "gpt-4o-mini",
    "gpt-4o",
    "gpt-4-turbo",
    "gpt-5-mini",
    "gpt-5",
    "o3-mini",
]

DEFAULT_AI_MODEL = "gpt-4o-mini"


def _make_language_config(code, name, cjk=False):
    """Build a language configuration entry."""
    if cjk:
        sentence_enders = r'[。！？.!?」]\s*$'
        sentence_punct = r'[。！？.!?」]'
        punct_chars = set('。！？.!?')
        punct_marks = (
            "prefer Japanese punctuation: 。at the end of declarative sentences, "
            "？ after questions, ！ after exclamations. ASCII . ? ! are also allowed"
        )
        comma_note = "commas 、, existing punctuation, etc."
    else:
        sentence_enders = r'[.!?]\s*$'
        sentence_punct = r'[.!?]'
        punct_chars = set('.!?')
        punct_marks = ". at the end of declarative sentences, ? after questions, ! after exclamations"
        comma_note = "commas, existing punctuation, etc."

    if cjk:
        punctuation_prompt = (
            "You are a {LANGUAGE} punctuation engine.\n\n"
            "Task:\n"
            "You will receive unpunctuated {LANGUAGE} text from speech transcripts.\n"
            "Insert sentence-ending punctuation to restore natural sentence boundaries.\n\n"
            "Allowed insertions only:\n"
            "- CJK punctuation: 。 ？ ！\n"
            "- ASCII fallback: . ? !\n\n"
            "Critical rules:\n"
            "- Preserve all original characters and all line breaks exactly\n"
            "- Do NOT rewrite, delete, reorder, or replace any words\n"
            "- Only INSERT punctuation from the allowed list\n"
            "- Sentence boundaries may occur anywhere, including mid-line\n"
            "- If a boundary is uncertain, prefer inserting 。 rather than leaving long run-on text\n"
            f"- Do NOT remove any existing punctuation ({comma_note})\n"
            "- Return only the punctuated text, nothing else\n\n"
            "Output quality target:\n"
            "- Add enough sentence boundaries to avoid long run-ons\n"
            "- Aim for frequent natural sentence endings in spoken style"
        )
    else:
        punctuation_prompt = (
            "You are a {LANGUAGE} punctuation engine.\n\n"
            "Task:\n"
            "You will receive unpunctuated {LANGUAGE} text from speech transcripts.\n"
            "Insert sentence-ending punctuation to restore natural sentence boundaries.\n\n"
            "Allowed insertions only:\n"
            f"- {punct_marks}\n\n"
            "Critical rules:\n"
            "- Preserve all original characters and all line breaks exactly\n"
            "- Do NOT rewrite, delete, reorder, or replace any words\n"
            "- Only INSERT punctuation from the allowed list\n"
            "- Sentence boundaries may occur anywhere, including mid-line\n"
            "- If a boundary is uncertain, prefer inserting . rather than leaving long run-on text\n"
            f"- Do NOT remove any existing punctuation ({comma_note})\n"
            "- Return only the punctuated text, nothing else\n\n"
            "Output quality target:\n"
            "- Add enough sentence boundaries to avoid long run-ons\n"
            "- Aim for frequent natural sentence endings in spoken style"
        )

    return {
        "code": code,
        "sentence_enders": sentence_enders,
        "sentence_punct": sentence_punct,
        "punct_chars": punct_chars,
        "punctuation_prompt": punctuation_prompt,
    }


LANGUAGE_REGISTRY = {
    "Arabic": _make_language_config("ar", "Arabic"),
    "Bengali": _make_language_config("bn", "Bengali"),
    "Cantonese": _make_language_config("yue", "Cantonese", cjk=True),
    "Chinese (Simplified)": _make_language_config("zh-Hans", "Chinese", cjk=True),
    "Chinese (Traditional)": _make_language_config("zh-Hant", "Chinese", cjk=True),
    "Chinese (Taiwanese)": _make_language_config("zh-TW", "Taiwanese Chinese", cjk=True),
    "Czech": _make_language_config("cs", "Czech"),
    "Danish": _make_language_config("da", "Danish"),
    "Dutch": _make_language_config("nl", "Dutch"),
    "Finnish": _make_language_config("fi", "Finnish"),
    "French": _make_language_config("fr", "French"),
    "German": _make_language_config("de", "German"),
    "Greek": _make_language_config("el", "Greek"),
    "Hebrew": _make_language_config("he", "Hebrew"),
    "Hindi": _make_language_config("hi", "Hindi"),
    "Hungarian": _make_language_config("hu", "Hungarian"),
    "Indonesian": _make_language_config("id", "Indonesian"),
    "Italian": _make_language_config("it", "Italian"),
    "Japanese": _make_language_config("ja", "Japanese", cjk=True),
    "Korean": _make_language_config("ko", "Korean"),
    "Malay": _make_language_config("ms", "Malay"),
    "Norwegian": _make_language_config("no", "Norwegian"),
    "Polish": _make_language_config("pl", "Polish"),
    "Portuguese": _make_language_config("pt", "Portuguese"),
    "Romanian": _make_language_config("ro", "Romanian"),
    "Russian": _make_language_config("ru", "Russian"),
    "Spanish": _make_language_config("es", "Spanish"),
    "Swedish": _make_language_config("sv", "Swedish"),
    "Thai": _make_language_config("th", "Thai"),
    "Turkish": _make_language_config("tr", "Turkish"),
    "Ukrainian": _make_language_config("uk", "Ukrainian"),
    "Vietnamese": _make_language_config("vi", "Vietnamese"),
}


def get_language_config(display_name):
    """Return the language configuration dict for a display name."""
    config = LANGUAGE_REGISTRY.get(display_name)
    if not config:
        raise ValueError(f"Unknown language: {display_name}")
    return config


def load_config() -> dict:
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text())
    return {}


def save_config(config: dict):
    CONFIG_FILE.write_text(json.dumps(config, indent=2))


def _migrate_key(config: dict, plain_field: str, enc_field: str) -> bool:
    """Migrate a plain-text key to encrypted storage. Returns True if config was changed."""
    plain = config.get(plain_field, "")
    if plain and enc_field not in config:
        config[enc_field] = encrypt(plain)
        del config[plain_field]
        return True
    return False


def get_api_key() -> str:
    config = load_config()
    enc = config.get("api_key_enc", "")
    if enc:
        try:
            return decrypt(enc)
        except DecryptionError:
            config.pop("api_key_enc", None)
            save_config(config)
            return ""
    if _migrate_key(config, "api_key", "api_key_enc"):
        save_config(config)
        return decrypt(config["api_key_enc"])
    return ""


def set_api_key(key: str):
    config = load_config()
    config.pop("api_key", None)
    config["api_key_enc"] = encrypt(key) if key else ""
    save_config(config)


def get_elevenlabs_api_key() -> str:
    config = load_config()
    enc = config.get("elevenlabs_api_key_enc", "")
    if enc:
        try:
            return decrypt(enc)
        except DecryptionError:
            config.pop("elevenlabs_api_key_enc", None)
            save_config(config)
            return ""
    if _migrate_key(config, "elevenlabs_api_key", "elevenlabs_api_key_enc"):
        save_config(config)
        return decrypt(config["elevenlabs_api_key_enc"])
    return ""


def set_elevenlabs_api_key(key: str):
    config = load_config()
    config.pop("elevenlabs_api_key", None)
    config["elevenlabs_api_key_enc"] = encrypt(key) if key else ""
    save_config(config)


def get_use_transcription() -> bool:
    return load_config().get("use_transcription", False)


def set_use_transcription(enabled: bool):
    config = load_config()
    config["use_transcription"] = enabled
    save_config(config)


def get_punctuation_prompt_raw(language_name: str) -> str:
    """Get the raw punctuation prompt template (custom or default) without substitution."""
    config = load_config()
    custom_prompts = config.get("custom_punctuation_prompts", {})
    if language_name in custom_prompts:
        return custom_prompts[language_name]
    lang_config = get_language_config(language_name)
    return lang_config["punctuation_prompt"]


def get_punctuation_prompt(language_name: str) -> str:
    """Get the effective punctuation prompt (custom or default) with {LANGUAGE} substituted."""
    prompt = get_punctuation_prompt_raw(language_name)
    return prompt.replace("{LANGUAGE}", language_name)


def set_custom_punctuation_prompt(language_name: str, prompt: str):
    """Save a custom punctuation prompt for a language."""
    config = load_config()
    if "custom_punctuation_prompts" not in config:
        config["custom_punctuation_prompts"] = {}
    config["custom_punctuation_prompts"][language_name] = prompt
    save_config(config)


def reset_punctuation_prompt(language_name: str):
    """Remove custom punctuation prompt, reverting to default."""
    config = load_config()
    custom_prompts = config.get("custom_punctuation_prompts", {})
    if language_name in custom_prompts:
        del custom_prompts[language_name]
        config["custom_punctuation_prompts"] = custom_prompts
        save_config(config)


def get_punctuation_model() -> str:
    """Get the AI model used for punctuation."""
    return load_config().get("punctuation_model", DEFAULT_AI_MODEL)


def set_punctuation_model(model: str):
    """Set the AI model used for punctuation."""
    config = load_config()
    config["punctuation_model"] = model
    save_config(config)


def get_skip_punctuation() -> bool:
    """Get whether to skip punctuation entirely."""
    return load_config().get("skip_punctuation", False)


def set_skip_punctuation(enabled: bool):
    """Set whether to skip punctuation entirely."""
    config = load_config()
    config["skip_punctuation"] = enabled
    save_config(config)


def get_force_transcription() -> bool:
    """Get whether to force transcription (skip subtitle download)."""
    return load_config().get("force_transcription", False)


def set_force_transcription(enabled: bool):
    """Set whether to force transcription (skip subtitle download)."""
    config = load_config()
    config["force_transcription"] = enabled
    save_config(config)


def get_last_language() -> str:
    """Get the last selected language."""
    return load_config().get("last_language", "Japanese")


def set_last_language(language: str):
    """Store the last selected language."""
    config = load_config()
    config["last_language"] = language
    save_config(config)


def get_cookie_browser() -> str | None:
    """Get the browser to use for YouTube cookies (None means no cookies)."""
    return load_config().get("cookie_browser", None) or None


def set_cookie_browser(browser: str | None):
    """Set the browser to use for YouTube cookies."""
    config = load_config()
    config["cookie_browser"] = browser or ""
    save_config(config)
