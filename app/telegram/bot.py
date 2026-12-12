import logging

from telegram.ext import (
    Application,
    CommandHandler,
    filters,
    MessageHandler,
)

from app.config import Settings
from app.database.repository import Repository
from app.services.task_processor import TaskProcessor
from app.telegram.handlers import TelegramHandlers

logger = logging.getLogger(__name__)


def build_application(
    settings: Settings,
    repository: Repository,
    processor: TaskProcessor,
) -> Application:
    application = Application.builder().token(settings.telegram_bot_token).build()
    handlers = TelegramHandlers(
        settings.telegram_group_id,
        repository,
        processor,
        settings.authorized_admin_ids,
    )
    application.add_handler(CommandHandler("start", handlers.start))
    application.add_handler(CommandHandler("help", handlers.help))
    application.add_handler(CommandHandler("status", handlers.status))
    application.add_handler(CommandHandler("id", handlers.chat_id))
    application.add_handler(CommandHandler("ask", handlers.ask))
    application.add_handler(CommandHandler("explain", handlers.explain))
    application.add_handler(CommandHandler("retry", handlers.retry))
    application.add_handler(CommandHandler("history", handlers.history))
    application.add_handler(CommandHandler("settings", handlers.settings))
    application.add_handler(
        MessageHandler(
            filters.UpdateType.EDITED_MESSAGE & filters.ALL & ~filters.COMMAND,
            handlers.receive_edited_message,
        )
    )
    application.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handlers.receive_message))
    return application
