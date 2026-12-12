import sqlite3
from pathlib import Path


SCHEMA_VERSION = 2


class Database:
    def __init__(self, path: str):
        self.path = str(Path(path).expanduser())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def init_schema(self) -> None:
        connection = self.connect()
        try:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
                );

                CREATE TABLE IF NOT EXISTS processed_messages (
                    telegram_message_id INTEGER PRIMARY KEY,
                    chat_id INTEGER NOT NULL,
                    sender_id INTEGER,
                    sender_name TEXT,
                    original_text TEXT NOT NULL,
                    analysis_json TEXT NOT NULL DEFAULT '{}',
                    solution_json TEXT NOT NULL DEFAULT '{}',
                    verification_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL,
                    error TEXT,
                    reply_to_message_id INTEGER,
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                );

                CREATE INDEX IF NOT EXISTS idx_processed_chat_created
                ON processed_messages(chat_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS error_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER,
                    telegram_message_id INTEGER,
                    component TEXT NOT NULL,
                    error TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                """
            )
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(error_history)")
            }
            if "chat_id" not in columns:
                connection.execute("ALTER TABLE error_history ADD COLUMN chat_id INTEGER")
            connection.execute(
                "INSERT OR IGNORE INTO schema_migrations(version) VALUES (1)"
            )
            connection.execute(
                "INSERT OR IGNORE INTO schema_migrations(version) VALUES (?)",
                (SCHEMA_VERSION,),
            )
            connection.commit()
        finally:
            connection.close()
