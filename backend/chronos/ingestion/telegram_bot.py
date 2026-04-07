from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, filters, MessageHandler

from chronos.config import settings
from chronos.db import queries
from chronos.indexer.responder import generate_reply
from chronos.indexer.vision import describe_image
from chronos.ingestion.pipeline import save_chat_exchange
from chronos.ingestion.session import session_manager

logger = logging.getLogger(__name__)

# chat_ids currently waiting to provide their name during first-run onboarding
_awaiting_name: set[int] = set()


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

    await queries.upsert_bot_session(chat_id)

    # --- First-run onboarding: capture name response ---
    if chat_id in _awaiting_name:
        name = text.strip()
        if name:
            await queries.set_setting("owner_name", name)
            _awaiting_name.discard(chat_id)
            await update.message.reply_text(
                f"Got it, {name}! I'll use your name to track you in the journal graph. "
                "Now, what's on your mind?"
            )
        else:
            await update.message.reply_text("I didn't catch that — what's your name?")
        return

    # --- First-run onboarding: prompt if no owner name configured ---
    if not settings.owner_name and not await queries.get_setting("owner_name"):
        _awaiting_name.add(chat_id)
        await update.message.reply_text(
            "Hey! Quick one-time setup — what's your name? "
            "I'll use it to track you as the author in the journal graph."
        )
        return

    # --- Normal flow ---
    await session_manager.add_message(chat_id, text)
    await _respond_and_save(update, chat_id, text, now)


async def _handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_chat:
        return
    chat_id = update.effective_chat.id
    now = datetime.now(timezone.utc)

    await queries.upsert_bot_session(chat_id)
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

    await queries.upsert_bot_session(chat_id)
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


# ---------------------------------------------------------------------------
# Clarification inbox — inline keyboard callbacks
# ---------------------------------------------------------------------------

async def _resolve_and_link(clar: dict[str, Any], resolved_to: str) -> None:
    """Apply a resolved clarification: link the source entry to the correct entity."""
    entry_id = clar["source_entry_id"]
    entity_string = clar["entity_string"]

    if resolved_to == "__new__":
        # Treat as a genuinely new entity — start the normal candidate flow.
        # We don't have the vault_path here, so fetch it from the entry.
        entry = await queries.get_entry(entry_id)
        vault_path = entry["vault_path"] if entry else ""
        await queries.upsert_candidate(entity_string, "Person", vault_path)
    else:
        # Link entry to the chosen existing entity (promote if needed).
        entity = await queries.get_candidate(resolved_to, "Person")
        if entity and entity["status"] == "promoted":
            entity_id = await queries.upsert_entity(resolved_to, "Person", "")
        else:
            # Entity not yet promoted — just bump the candidate count so the
            # resolved mention is counted toward the promotion threshold.
            entry = await queries.get_entry(entry_id)
            vault_path = entry["vault_path"] if entry else ""
            await queries.upsert_candidate(resolved_to, "Person", vault_path)
            return  # will link once it gets promoted

        await queries.link_entry_entity(entry_id, entity_id, f"resolved from '{entity_string}'")

    await queries.resolve_clarification(clar["id"], resolved_to)


async def _handle_clarification_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle inline keyboard taps for clarification questions."""
    cb = update.callback_query
    if not cb:
        return
    await cb.answer()

    # callback_data: "clar:<clar_id>:<choice_index>"
    parts = (cb.data or "").split(":", 2)
    if len(parts) != 3:
        return
    _, clar_id, choice_idx_str = parts

    clar = await queries.get_clarification(clar_id)
    if not clar or clar["status"] != "pending":
        await cb.edit_message_text("Already resolved.")
        return

    options: list[str] = json.loads(clar["options"])
    try:
        resolved_to = options[int(choice_idx_str)]
    except (IndexError, ValueError):
        await cb.edit_message_text("Invalid choice — please try again.")
        return

    await _resolve_and_link(clar, resolved_to)
    label = resolved_to if resolved_to != "__new__" else f"new entity '{clar['entity_string']}'"
    await cb.edit_message_text(f"Got it — linked to {label}.")


def build_nudge_message(clar: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    """Build the text and inline keyboard for a clarification nudge."""
    options: list[str] = json.loads(clar["options"])
    name = clar["entity_string"]
    buttons = []
    for i, opt in enumerate(options):
        label = opt if opt != "__new__" else f"New person '{name}'"
        buttons.append(InlineKeyboardButton(label, callback_data=f"clar:{clar['id']}:{i}"))
    # Put at most 2 buttons per row so they're readable on mobile.
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    text = f"Quick question — who is *{name}*? Tap to clarify:"
    return text, InlineKeyboardMarkup(rows)


# ---------------------------------------------------------------------------
# App builder + runner
# ---------------------------------------------------------------------------

def build_app() -> Application:
    app = (
        Application.builder()
        .token(settings.telegram_bot_token)
        .build()
    )
    app.add_handler(CommandHandler("start", _cmd_start))
    app.add_handler(CallbackQueryHandler(_handle_clarification_callback, pattern=r"^clar:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, _handle_text))
    app.add_handler(MessageHandler(filters.PHOTO, _handle_photo))
    app.add_handler(MessageHandler(filters.VOICE, _handle_voice))
    return app


async def run_bot_async(app: Application | None = None) -> None:
    """Run the bot inside an existing event loop (used when starting alongside the API)."""
    if app is None:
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
