import logging

from telegram import Update
from telegram.ext import ContextTypes

from app.database.repository import Repository
from app.services.task_processor import TaskProcessor

logger = logging.getLogger(__name__)


class TelegramHandlers:
    def __init__(
        self,
        group_id: int,
        repository: Repository,
        processor: TaskProcessor,
        authorized_admin_ids: tuple[int, ...],
    ):
        self.group_id = group_id
        self.repository = repository
        self.processor = processor
        self.authorized_admin_ids = authorized_admin_ids

    def is_authorized_admin(self, user_id: int | None) -> bool:
        return bool(user_id and (not self.authorized_admin_ids or user_id in self.authorized_admin_ids))

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(
            "I monitor the configured Telegram group and help with authorized practice and study questions. "
            "I do not automatically submit assessments or act as a student."
        )

    async def help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(
            "/ask Ask a direct question\n/status Check bot health\n/id Show this chat ID\n"
            "/explain Explain the previous answer\n"
            "/retry Retry the last failed task\n/history Show recent questions\n/settings Show safe configuration"
        )

    async def status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text("Operational: message workers and SQLite database are active.")

    async def chat_id(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat = update.effective_chat
        await update.effective_message.reply_text(
            f"Chat ID: {chat.id}\nChat type: {chat.type}"
        )

    async def settings(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self.is_authorized_admin(update.effective_user.id):
            await update.effective_message.reply_text("Administrative settings are restricted.")
            return
        await update.effective_message.reply_text(
            "Safe settings: the Gemini model and database path are environment-controlled. "
            "Bot and API secrets are never shown."
        )

    async def history(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        rows = self.repository.recent_history(chat_id, limit=10)
        if not rows:
            await update.effective_message.reply_text("No processed questions in this chat.")
            return
        lines = [f"{row['telegram_message_id']}: {row['original_text'][:120]} [{row['status']}]" for row in rows]
        await update.effective_message.reply_text("\n".join(lines))

    async def ask(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        text = " ".join(context.args).strip()
        if not text:
            await update.effective_message.reply_text("Usage: /ask your study or practice question")
            return
        await self._accept_message(update, text)

    async def explain(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        text = "Explain the previous answer in simpler language."
        await self._accept_message(update, text)

    async def retry(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat_id = update.effective_chat.id
        failed = self.repository.last_failed(chat_id)
        if not failed:
            await update.effective_message.reply_text("No failed task is available to retry.")
            return
        message_id = failed["telegram_message_id"]
        if not self.repository.reset_for_reprocessing(chat_id, message_id):
            await update.effective_message.reply_text("The failed task could not be reset.")
            return
        await self.processor.enqueue(
            chat_id,
            message_id,
            failed["original_text"],
            None,
        )
        await update.effective_message.reply_text("Retrying the last failed task.")

    async def receive_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        message = update.effective_message
        if not message or message.chat_id != self.group_id:
            return
        if message.from_user and message.from_user.is_bot:
            return
        if not message.text:
            await message.reply_text(
                "I received an attachment, but this first-version response pipeline requires text or a link. "
                "Please include the question and key instructions in text."
            )
            return
        await self._accept_message(update, message.text)

    async def receive_edited_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        message = update.edited_message
        if not message or message.chat_id != self.group_id or not message.text:
            return
        if message.from_user and message.from_user.is_bot:
            return
        chat_id = message.chat_id
        if not self.repository.update_for_edit(chat_id, message.message_id, message.text):
            return
        await self.processor.enqueue(
            chat_id,
            message.message_id,
            message.text,
            message.reply_to_message.message_id if message.reply_to_message else None,
        )

    async def _accept_message(self, update: Update, text: str) -> None:
        message = update.effective_message
        chat_id = update.effective_chat.id
        if chat_id != self.group_id and update.effective_chat.type != "private":
            return
        sender = update.effective_user
        if sender and sender.is_bot:
            return
        if not self.repository.mark_received(
            chat_id,
            message.message_id,
            sender.id if sender else None,
            sender.full_name if sender else None,
            text,
            message.reply_to_message.message_id if message.reply_to_message else None,
        ):
            return
        await self.processor.enqueue(
            chat_id,
            message.message_id,
            text,
            message.reply_to_message.message_id if message.reply_to_message else None,
        )
        await message.reply_text("Question received. Processing...")
