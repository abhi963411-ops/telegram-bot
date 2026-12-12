import json
import sqlite3
from contextlib import closing

from app.database.database import Database
from app.database.models import Analysis, Solution, Verification


class Repository:
    def __init__(self, database: Database):
        self.db = database

    def is_processed(self, chat_id: int, message_id: int) -> bool:
        with closing(self.db.connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM processed_messages WHERE chat_id=? AND telegram_message_id=?",
                (chat_id, message_id),
            ).fetchone()
        return row is not None

    def mark_received(
        self,
        chat_id: int,
        message_id: int,
        sender_id: int | None,
        sender_name: str | None,
        text: str,
        reply_to: int | None,
        status: str = "processing",
    ) -> bool:
        with closing(self.db.connect()) as connection:
            try:
                connection.execute(
                    """
                    INSERT INTO processed_messages(
                        telegram_message_id, chat_id, sender_id, sender_name,
                        original_text, reply_to_message_id, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (message_id, chat_id, sender_id, sender_name, text, reply_to, status),
                )
                connection.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def update_result(
        self,
        chat_id: int,
        message_id: int,
        status: str,
        analysis: Analysis | None = None,
        solution: Solution | None = None,
        verification: Verification | None = None,
        error: str | None = None,
    ) -> None:
        with closing(self.db.connect()) as connection:
            connection.execute(
                """
                UPDATE processed_messages
                SET analysis_json=?, solution_json=?, verification_json=?,
                    status=?, error=?, updated_at=datetime('now')
                WHERE chat_id=? AND telegram_message_id=?
                """,
                (
                    json.dumps(analysis.model_dump()) if analysis else "{}",
                    json.dumps(solution.model_dump()) if solution else "{}",
                    json.dumps(verification.model_dump()) if verification else "{}",
                    status,
                    error,
                    chat_id,
                    message_id,
                ),
            )
            connection.commit()

    def log_error(self, chat_id: int, message_id: int, component: str, error: str) -> None:
        with closing(self.db.connect()) as connection:
            connection.execute(
                """
                INSERT INTO error_history(chat_id, telegram_message_id, component, error)
                VALUES (?, ?, ?, ?)
                """,
                (chat_id, message_id, component, error[:4000]),
            )
            connection.commit()

    def relevant_context(
        self,
        chat_id: int,
        limit: int = 5,
        reply_to_message_id: int | None = None,
    ) -> list[dict]:
        with closing(self.db.connect()) as connection:
            rows = connection.execute(
                """
                SELECT telegram_message_id, original_text, solution_json, status
                FROM processed_messages
                WHERE chat_id=? AND status IN ('answered','needs_info')
                ORDER BY created_at DESC LIMIT ?
                """,
                (chat_id, limit),
            ).fetchall()
            context = [dict(row) for row in reversed(rows)]
            if reply_to_message_id is not None and all(
                row["telegram_message_id"] != reply_to_message_id for row in context
            ):
                parent = connection.execute(
                    """
                    SELECT telegram_message_id, original_text, solution_json, status
                    FROM processed_messages
                    WHERE chat_id=? AND telegram_message_id=?
                    """,
                    (chat_id, reply_to_message_id),
                ).fetchone()
                if parent:
                    context.append(dict(parent))
        return context

    def recent_history(self, chat_id: int, limit: int = 10) -> list[dict]:
        with closing(self.db.connect()) as connection:
            rows = connection.execute(
                """
                SELECT telegram_message_id, original_text, status, created_at
                FROM processed_messages
                WHERE chat_id=? ORDER BY created_at DESC LIMIT ?
                """,
                (chat_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def pending_messages(self) -> list[dict]:
        with closing(self.db.connect()) as connection:
            rows = connection.execute(
                """
                SELECT chat_id, telegram_message_id, original_text,
                       reply_to_message_id
                FROM processed_messages
                WHERE status='processing'
                ORDER BY created_at
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def reset_for_reprocessing(self, chat_id: int, message_id: int) -> bool:
        with closing(self.db.connect()) as connection:
            cursor = connection.execute(
                """
                UPDATE processed_messages
                SET status='processing', error=NULL, updated_at=datetime('now')
                WHERE chat_id=? AND telegram_message_id=? AND status='failed'
                """,
                (chat_id, message_id),
            )
            connection.commit()
            return cursor.rowcount > 0

    def last_failed(self, chat_id: int) -> dict | None:
        with closing(self.db.connect()) as connection:
            row = connection.execute(
                """
                SELECT telegram_message_id, original_text
                FROM processed_messages
                WHERE chat_id=? AND status='failed'
                ORDER BY updated_at DESC LIMIT 1
                """,
                (chat_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_for_edit(self, chat_id: int, message_id: int, text: str) -> bool:
        with closing(self.db.connect()) as connection:
            cursor = connection.execute(
                """
                UPDATE processed_messages
                SET original_text=?, status='processing', error=NULL,
                    updated_at=datetime('now')
                WHERE chat_id=? AND telegram_message_id=?
                """,
                (text, chat_id, message_id),
            )
            connection.commit()
            return cursor.rowcount > 0
