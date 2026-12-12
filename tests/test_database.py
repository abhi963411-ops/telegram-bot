import tempfile
from contextlib import closing

from app.database.database import Database
from app.database.models import Analysis
from app.database.repository import Repository


def test_duplicate_message_is_rejected():
    with tempfile.TemporaryDirectory() as directory:
        repository = Repository(Database(directory + "/test.db"))
        assert repository.mark_received(-100, 42, 7, "User", "Question?", None)
        assert not repository.mark_received(-100, 42, 7, "User", "Question?", None)


def test_update_and_retrieve_context():
    with tempfile.TemporaryDirectory() as directory:
        repository = Repository(Database(directory + "/test.db"))
        repository.mark_received(-100, 42, 7, "User", "Calculate 2+2", None)
        repository.update_result(
            -100,
            42,
            "needs_info",
            analysis=Analysis(is_question=True, question="Calculate 2+2"),
        )
        assert repository.recent_history(-100)[0]["status"] == "needs_info"


def test_reply_context_includes_replied_message_outside_recent_limit():
    with tempfile.TemporaryDirectory() as directory:
        repository = Repository(Database(directory + "/test.db"))
        repository.mark_received(-100, 1, 7, "User", "Original question", None)
        repository.update_result(-100, 1, "answered")
        for message_id in range(2, 5):
            repository.mark_received(-100, message_id, 7, "User", "Other question", None)
            repository.update_result(-100, message_id, "answered")

        with closing(repository.db.connect()) as connection:
            for message_id in range(1, 5):
                connection.execute(
                    "UPDATE processed_messages SET created_at=? WHERE telegram_message_id=?",
                    (f"2026-01-01 00:00:0{message_id}", message_id),
                )
            connection.commit()

        context = repository.relevant_context(
            -100, limit=1, reply_to_message_id=1
        )
        assert [row["telegram_message_id"] for row in context] == [4, 1]


def test_error_history_keeps_chat_id():
    with tempfile.TemporaryDirectory() as directory:
        repository = Repository(Database(directory + "/test.db"))
        repository.log_error(-100, 42, "solver", "temporary failure")

        with closing(repository.db.connect()) as connection:
            row = connection.execute(
                "SELECT chat_id, component FROM error_history"
            ).fetchone()
        assert row["chat_id"] == -100
        assert row["component"] == "solver"
