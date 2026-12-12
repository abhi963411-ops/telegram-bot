import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.agents.instruction_analyzer import InstructionAnalyzer
from app.agents.solver import Solver
from app.agents.verifier import Verifier
from app.database.models import Analysis, Solution, Verification
from app.database.repository import Repository

logger = logging.getLogger(__name__)

ProcessingResult = tuple[Analysis | None, Solution | None, Verification | None]
ResultCallback = Callable[[int, int, ProcessingResult], Awaitable[None]]


class TaskProcessor:
    def __init__(
        self,
        repository: Repository,
        analyzer: InstructionAnalyzer,
        solver: Solver,
        verifier: Verifier,
        max_concurrency: int = 3,
        result_callback: ResultCallback | None = None,
    ):
        self.repository = repository
        self.analyzer = analyzer
        self.solver = solver
        self.verifier = verifier
        self.queue: asyncio.Queue[tuple[int, int, str, int | None]] = asyncio.Queue()
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.workers: list[asyncio.Task] = []
        self.result_callback = result_callback

    async def start(self, workers: int = 3) -> None:
        self.workers = [
            asyncio.create_task(self._worker(), name=f"question-worker-{index}")
            for index in range(workers)
        ]

    async def stop(self) -> None:
        await self.queue.join()
        for worker in self.workers:
            worker.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)

    async def enqueue(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_to_message_id: int | None,
    ) -> None:
        await self.queue.put((chat_id, message_id, text, reply_to_message_id))

    async def _worker(self) -> None:
        while True:
            chat_id, message_id, text, reply_to = await self.queue.get()
            try:
                async with self.semaphore:
                    await self._process(chat_id, message_id, text, reply_to)
            finally:
                self.queue.task_done()

    async def _notify(
        self,
        chat_id: int,
        message_id: int,
        result: ProcessingResult,
    ) -> None:
        if not self.result_callback:
            return
        try:
            await self.result_callback(chat_id, message_id, result)
        except Exception as exc:
            logger.exception(
                "Could not send result for Telegram message %s", message_id
            )
            try:
                self.repository.log_error(
                    chat_id, message_id, "telegram_response", str(exc)
                )
            except Exception:
                logger.exception(
                    "Could not persist response error for Telegram message %s",
                    message_id,
                )

    async def _process(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_to_message_id: int | None = None,
    ) -> Analysis | None:
        try:
            context = self.repository.relevant_context(
                chat_id, reply_to_message_id=reply_to_message_id
            )
            analysis = await self.analyzer.analyze(text, context)
            if not analysis.is_question:
                self.repository.update_result(
                    chat_id, message_id, "ignored", analysis=analysis
                )
                return analysis

            if analysis.missing_information:
                self.repository.update_result(
                    chat_id, message_id, "needs_info", analysis=analysis
                )
                await self._notify(chat_id, message_id, (analysis, None, None))
                return analysis

            solution = await self.solver.solve(analysis, context)
            verification = await self.verifier.verify(analysis, solution)
            for _ in range(2):
                if verification.passed:
                    break
                solution = await self.solver.solve(
                    analysis,
                    context,
                    previous_solution=solution,
                    verification=verification,
                )
                verification = await self.verifier.verify(analysis, solution)

            self.repository.update_result(
                chat_id,
                message_id,
                "answered",
                analysis=analysis,
                solution=solution,
                verification=verification,
            )
            await self._notify(
                chat_id, message_id, (analysis, solution, verification)
            )
            return analysis
        except Exception as exc:
            logger.exception("Task failed for Telegram message %s", message_id)
            self.repository.log_error(chat_id, message_id, "task_processor", str(exc))
            self.repository.update_result(
                chat_id, message_id, "failed", error=str(exc)[:4000]
            )
            await self._notify(chat_id, message_id, (None, None, None))
            return None
