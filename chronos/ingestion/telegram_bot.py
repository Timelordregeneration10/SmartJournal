from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, filters, MessageHandler

from chronos.config import settings
from chronos.indexer.responder import generate_reply
from chronos.indexer.vision import describe_image
from chronos.ingestion.pipeline import save_chat_exchange
from chronos.ingestion.session import session_manager

logger = logging.getLogger(__name__)


def _is_conversational() -> bool:
    return settings.bot_mode == "conversational"


async def _respond_and_save(
    update: Update,
    chat_id: int,
    user_text: str,
    now: datetime,
) -> None:
    """Generate a reply (if conversational) and persist the exchange."""
    if _is_conversational():
        conversation = session_manager.get_context(chat_id)
        reply = await generate_reply(conversation)
        await update.message.reply_text(reply)  # type: ignore[union-attr]
    else:
        reply = ""

    await save_chat_exchange(user_text, reply, now)


async def _handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat:
        return
    chat_id = update.effective_chat.id
    text = update.message.text or ""
    now = datetime.now(timezone.utc)

    await session_manager.add_message(chat_id, text)
    await _respond_and_save(update, chat_id, text, now)


async def _handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat:
        return
    chat_id = update.effective_chat.id
    now = datetime.now(timezone.utc)

    caption = update.message.caption or ""
    photo = update.message.photo[-1]
    file = await context.bot.get_file(photo.file_id)

    try:
        vision_desc = await describe_image(file.file_path)
        description = f"[Photo] {vision_desc}"
        if caption:
            description += f" Caption: {caption}"
    except Exception:
        logger.exception("Vision description failed for photo, falling back to metadata")
        description = f"[Photo] {caption}" if caption else "[Photo attached]"
        description += f" (file_id={photo.file_id})"

    await session_manager.add_message(chat_id, description)
    await _respond_and_save(update, chat_id, description, now)


async def _handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat:
        return
    chat_id = update.effective_chat.id
    now = datetime.now(timezone.utc)

    voice = update.message.voice
    description = f"[Voice note, duration={voice.duration}s, file_id={voice.file_id}]"

    await session_manager.add_message(chat_id, description)
    await _respond_and_save(update, chat_id, description, now)


async def _cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(
            "Hey! I'm Chronos. Just share whatever's on your mind — "
            "I'm here to listen and I'll organise everything for you in the background."
        )


def build_app() -> Application:
    app = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .build()
    )
    app.add_handler(CommandHandler("start", _cmd_start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, _handle_text))
    app.add_handler(MessageHandler(filters.PHOTO, _handle_photo))
    app.add_handler(MessageHandler(filters.VOICE, _handle_voice))
    return app


async def run_bot_async() -> None:
    """Run the bot inside an existing event loop (used when starting alongside the API)."""
    app = build_app()
    async with app:
        await app.updater.start_polling(drop_pending_updates=True)
        await app.start()
        logger.info("Telegram bot started.")
        await asyncio.get_running_loop().create_future()  # run forever


def run_bot() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info("Starting Chronos Telegram bot...")
    asyncio.run(run_bot_async())
