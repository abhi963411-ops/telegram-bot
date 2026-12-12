import asyncio

from app.database.models import Analysis, Solution, Verification
from app.services.task_processor import TaskProcessor


class FakeRepository:
    def __init__(self):
        self.status = None
        self.errors = []

    def relevant_context(self, chat_id, reply_to_message_id=None):
        return []

    def update_result(self, chat_id, message_id, status, **kwargs):
        self.status = status

    def log_error(self, chat_id, message_id, component, error):
        self.errors.append((chat_id, message_id, component, error))


class FakeAnalyzer:
    async def analyze(self, text, context):
        return Analysis(is_question=True, question=text)


class FakeSolver:
    async def solve(
        self,
        analysis,
        context,
        previous_solution=None,
        verification=None,
    ):
        return Solution(final_answer="42")


class FakeVerifier:
    async def verify(self, analysis, solution):
        return Verification(passed=True, summary="Checked")


def test_telegram_send_failure_does_not_change_successful_task_status():
    async def fail_to_send(chat_id, message_id, result):
        raise RuntimeError("Telegram API temporarily unavailable")

    repository = FakeRepository()
    processor = TaskProcessor(
        repository,
        FakeAnalyzer(),
        FakeSolver(),
        FakeVerifier(),
        result_callback=fail_to_send,
    )

    result = asyncio.run(processor._process(-100, 12, "What is 6 times 7?"))

    assert result is not None
    assert repository.status == "answered"
    assert repository.errors[0][2] == "telegram_response"


def test_failed_verification_gets_two_correction_attempts():
    class RetryingSolver(FakeSolver):
        def __init__(self):
            self.attempts = 0

        async def solve(
            self,
            analysis,
            context,
            previous_solution=None,
            verification=None,
        ):
            self.attempts += 1
            return Solution(final_answer=f"attempt {self.attempts}")

    class RetryingVerifier(FakeVerifier):
        def __init__(self):
            self.attempts = 0

        async def verify(self, analysis, solution):
            self.attempts += 1
            return Verification(
                passed=self.attempts == 3,
                summary="Checked",
                issues=[] if self.attempts == 3 else ["Needs correction"],
            )

    solver = RetryingSolver()
    verifier = RetryingVerifier()
    repository = FakeRepository()
    processor = TaskProcessor(
        repository,
        FakeAnalyzer(),
        solver,
        verifier,
    )

    result = asyncio.run(processor._process(-100, 13, "What is 6 times 7?"))

    assert result is not None
    assert solver.attempts == 3
    assert verifier.attempts == 3
    assert repository.status == "answered"
