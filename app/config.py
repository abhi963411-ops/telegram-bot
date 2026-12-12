import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    telegram_group_id: int
    gemini_api_key: str
    gemini_model: str
    database_path: str
    log_level: str
    max_concurrent_tasks: int
    health_host: str
    health_port: int
    authorized_admin_ids: tuple[int, ...]

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        group_raw = os.getenv("TELEGRAM_GROUP_ID", "").strip()
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN is required")
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required")
        if not group_raw:
            raise ValueError("TELEGRAM_GROUP_ID is required")
        try:
            group_id = int(group_raw)
        except ValueError as exc:
            raise ValueError(
                "TELEGRAM_GROUP_ID must be a numeric Telegram chat ID, not a bot username"
            ) from exc

        admins = tuple(
            int(value.strip())
            for value in os.getenv("AUTHORIZED_ADMIN_IDS", "").split(",")
            if value.strip()
        )
        return cls(
            telegram_bot_token=token,
            telegram_group_id=group_id,
            gemini_api_key=api_key,
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip(),
            database_path=os.getenv("DATABASE_PATH", "./data/assistant.db").strip(),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
            max_concurrent_tasks=int(os.getenv("MAX_CONCURRENT_TASKS", "3")),
            health_host=os.getenv("HEALTH_HOST", "127.0.0.1").strip(),
            health_port=int(os.getenv("HEALTH_PORT", "8765")),
            authorized_admin_ids=admins,
        )

    def ensure_directories(self) -> None:
        Path(self.database_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
