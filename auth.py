"""One-time interactive Telegram login script to generate TELEGRAM_SESSION."""

import os
import sys

from dotenv import load_dotenv
from telethon.sessions import StringSession
from telethon.sync import TelegramClient

load_dotenv()


def main() -> None:
    api_id_raw = os.getenv("TELEGRAM_API_ID", "").strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()

    if not api_id_raw.isdigit() or not api_hash or api_hash == "your_api_hash_here":
        print(
            "ERROR: Set valid TELEGRAM_API_ID and TELEGRAM_API_HASH in .env first "
            "(get them from https://my.telegram.org).",
            file=sys.stderr,
        )
        sys.exit(1)

    with TelegramClient(StringSession(), int(api_id_raw), api_hash) as client:
        session_str = client.session.save()
        print("\n=== Copy this line into your .env ===")
        print(f"TELEGRAM_SESSION={session_str}\n")


if __name__ == "__main__":
    main()
