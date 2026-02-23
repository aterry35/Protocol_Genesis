DEFAULT_PROVIDER = "gemini"

DEFAULT_MODELS = {
    "gemini": "gemini-2.0-flash-001",
    "openai": "gpt-4o-mini",
    "openai-codex": "gpt-4o-mini",
    "codex-cli": "gpt-5",
    "anthropic": "claude-3-5-sonnet-20241022",
}

MEMORY_SCHEMA_VERSION = 2
MAX_MEMORY_ITEMS_PER_LIST = 300

CHAT_HISTORY_MAX_BYTES = 2_000_000
SHADOW_INPUT_MAX_CHARS = 12_000
ROLLING_SUMMARY_MAX_CHARS = 4_000
SHADOW_LOOP_INTERVAL_SECONDS = 60

FILE_SEND_CONFIRM_TTL_SECONDS = 300
MAX_FILE_RESULTS = 3
