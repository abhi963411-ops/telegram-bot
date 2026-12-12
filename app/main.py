import asyncio
import logging
import signal

from aiohttp import web

from app.ai.gemini_client import GeminiClient
from app.agents.instruction_analyzer import InstructionAnalyzer
from app.agents.solver import Solver
from app.agents.verifier import Verifier
from app.config import Settings
from app.database.database import Database
from app.database.repository import Repository
from app.services.task_processor import ProcessingResult, TaskProcessor
from app.telegram.bot import build_application
from app.telegram.formatter import format_response, split_message


async def health_server(settings: Settings) -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/health", lambda request: web.json_response({"status": "ok"}))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, settings.health_host, settings.health_port)
    await site.start()
    return runner


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


async def async_main() -> None:
    settings = Settings.from_env()
    configure_logging(settings.log_level)
    settings.ensure_directories()
    logger = logging.getLogger(__name__)

    database = Database(settings.database_path)
    repository = Repository(database)
    gemini = GeminiClient(settings.gemini_api_key, settings.gemini_model)

    logger.info("Verifying configured Gemini model")
    await gemini.verify_model()

    analyzer = InstructionAnalyzer(gemini)
    solver = Solver(gemini)
    verifier = Verifier(gemini)

    health_runner = await health_server(settings)
    application = None

    async def send_result(
        chat_id: int, message_id: int, result: ProcessingResult
    ) -> None:
        if application is None:
            return
        analysis, solution, verification = result
        if analysis is None:
            await application.bot.send_message(
                chat_id=chat_id,
                text="Processing failed. Please use /retry after checking the logs.",
                reply_to_message_id=message_id,
            )
            return
        if solution is None:
            missing_text = "\n".join(
                f"- {item}" for item in (analysis.missing_information or [])
            )
            await application.bot.send_message(
                chat_id=chat_id,
                text="🧠 NEW QUESTION ANALYZED\n\n"
                     "Missing information:\n" + missing_text +
                     "\n\nPlease reply with the missing details.",
                reply_to_message_id=message_id,
            )
            return
        understanding = (
            f"Task: {analysis.task}\n"
            f"Instructions: {', '.join(analysis.instructions) or 'None listed'}\n"
            f"Output: {analysis.output_format or 'Clear explanation'}"
        )
        if verification is None:
            verification_text = "Not verified: no verification result was returned."
        else:
            verification_text = (
                f"{'Passed' if verification.passed else 'Not verified'}: "
                f"{verification.summary}"
            )
            if verification.checks_performed:
                verification_text += "\nChecks: " + "; ".join(verification.checks_performed)
            if verification.issues:
                verification_text += "\nIssues: " + "; ".join(verification.issues)
        text = format_response(
            analysis.question or "Original question unavailable",
            understanding,
            solution.work,
            solution.explanation,
            solution.final_answer,
            verification_text,
            analysis.missing_information,
        )
        for chunk in split_message(text):
            await application.bot.send_message(
                chat_id=chat_id,
                text=chunk,
                reply_to_message_id=message_id,
            )

    processor = TaskProcessor(
        repository,
        analyzer,
        solver,
        verifier,
        settings.max_concurrent_tasks,
        send_result,
    )
    application = build_application(settings, repository, processor)

    logger.info("Starting Telegram assistant for group %s", settings.telegram_group_id)

    await application.initialize()
    await application.start()
    await processor.start(settings.max_concurrent_tasks)
    for pending in repository.pending_messages():
        await processor.enqueue(
            pending["chat_id"],
            pending["telegram_message_id"],
            pending["original_text"],
            pending["reply_to_message_id"],
        )
    await application.updater.start_polling(drop_pending_updates=False)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await stop_event.wait()
    logger.info("Stopping Telegram assistant")
    await application.updater.stop()
    await processor.stop()
    await application.stop()
    await application.shutdown()
    await health_runner.cleanup()


def main() -> None:
    asyncio.run(async_main())
