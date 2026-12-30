"""Telegram ops bot: commands, buttons and background pipeline runs.

Start it from the project folder with:  python bot/bot_controller.py

Author: Faisal Ahmed
"""

import asyncio
import logging
import sys
from pathlib import Path

if __package__ in (None, ""):
    # Lets "python bot/bot_controller.py" find the bot and pipeline packages.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.constants import ParseMode
from telegram.error import BadRequest, InvalidToken, NetworkError, RetryAfter, TelegramError
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from bot.auth import admin_only
from bot.config import PROJECT_DIR, ConfigError, configure_logging, load_settings
from bot.pipeline_runner import PipelineRunner
from bot.sysinfo import collect_sysinfo
from pipeline.collector import CollectionError

logger = logging.getLogger("bot")

CONFLICT_MESSAGE = "409 Conflict: Pipeline already running"
HELP_TEXT = (
    "Available commands:\n"
    "/start - open the menu\n"
    "/sysinfo - server health and pipeline state\n"
    "/run_pipeline - collect data and receive a CSV report\n"
    "/help - show this list"
)
MENU = InlineKeyboardMarkup(
    [
        [InlineKeyboardButton("System info", callback_data="sysinfo")],
        [InlineKeyboardButton("Run pipeline", callback_data="run_pipeline")],
        [InlineKeyboardButton("Help", callback_data="help")],
    ]
)


# --- Actions, shared by the commands and the menu buttons ---


async def send_sysinfo(update, context):
    settings = context.bot_data["settings"]
    runner = context.bot_data["runner"]
    info = await asyncio.to_thread(collect_sysinfo, PROJECT_DIR)
    lines = ["System information"]
    lines += [f"{name}: {value}" for name, value in info.items()]
    lines.append(f"Pipeline state: {runner.state}")
    if runner.stage:
        lines.append(f"Current step: {runner.stage}")
    await update.effective_message.reply_text("\n".join(lines))


async def start_pipeline(update, context):
    runner = context.bot_data["runner"]
    if not await runner.try_acquire():
        await update.effective_message.reply_text(CONFLICT_MESSAGE)
        return

    # create_task returns at once. The pipeline continues in the background
    # while this handler finishes and the bot answers other commands.
    context.application.create_task(
        pipeline_job(context.bot, update.effective_chat.id, runner), update=update
    )


async def pipeline_job(bot, chat_id, runner):
    """Run the pipeline, show progress and deliver the report."""
    progress = ProgressMessage(bot, chat_id)
    try:
        await progress.show("Pipeline started")
        result = await runner.execute(progress.show)
        await progress.show("Stage 3/3 Complete: sending the report")
        await send_report(bot, chat_id, result)
        await progress.show("Stage 3/3 Complete: report delivered")
    except CollectionError as error:
        logger.error("Pipeline failed: %s", error)
        await progress.show(f"Pipeline failed: {error}")
    except TelegramError as error:
        logger.error("Report delivery failed: %s", error)
        await progress.show("The report is ready, but Telegram did not accept it. Try again later.")
    except Exception:
        logger.exception("Pipeline failed unexpectedly")
        await progress.show("Pipeline failed. See the server log for details.")
    finally:
        # Always released, so an error can never leave the bot stuck in RUNNING.
        runner.release()


class ProgressMessage:
    """One Telegram message that is edited as the pipeline moves forward."""

    def __init__(self, bot, chat_id):
        self.bot = bot
        self.chat_id = chat_id
        self.message_id = None

    async def show(self, text):
        try:
            if self.message_id is None:
                message = await self.bot.send_message(self.chat_id, text)
                self.message_id = message.message_id
            else:
                await self.bot.edit_message_text(
                    text, chat_id=self.chat_id, message_id=self.message_id
                )
        except TelegramError as error:
            # A missed progress update must not stop the pipeline.
            logger.warning("Could not update the progress message: %s", error)


async def send_report(bot, chat_id, result, attempts=3):
    caption = (
        "<b>Pipeline receipt</b>\n"
        f"Total records: {result.record_count}\n"
        f"Duration: {result.duration_seconds:.1f} seconds\n"
        f"Quarantined files: {result.quarantined_count}\n"
        f"SHA-256: <code>{result.sha256}</code>"
    )
    for attempt in range(1, attempts + 1):
        try:
            with result.report_path.open("rb") as file:
                # read_file_handle=False streams the file in small blocks
                # instead of loading all of it into memory first.
                document = InputFile(
                    file, filename=result.report_path.name, read_file_handle=False
                )
                await bot.send_document(
                    chat_id, document, caption=caption, parse_mode=ParseMode.HTML
                )
            return
        except BadRequest:
            raise  # Sending the same request again cannot help.
        except RetryAfter as error:
            if attempt == attempts:
                raise
            delay = error.retry_after
            await asyncio.sleep(delay if isinstance(delay, (int, float)) else delay.total_seconds())
        except NetworkError as error:  # This includes TimedOut.
            if attempt == attempts:
                raise
            logger.warning("Sending the report failed (%s), trying again", error)
            await asyncio.sleep(2 * attempt)


# --- Handlers: each one is protected by @admin_only ---


@admin_only
async def start_command(update, context):
    name = update.effective_user.first_name
    await update.effective_message.reply_text(
        f"Welcome, {name}. You are an authorized administrator.\nChoose an operation:",
        reply_markup=MENU,
    )


@admin_only
async def help_command(update, context):
    await update.effective_message.reply_text(HELP_TEXT)


@admin_only
async def sysinfo_command(update, context):
    await send_sysinfo(update, context)


@admin_only
async def run_pipeline_command(update, context):
    await start_pipeline(update, context)


@admin_only
async def menu_button(update, context):
    query = update.callback_query
    try:
        await query.answer()  # Stops the loading animation on the button.
    except BadRequest:
        pass  # The button press is too old to answer, but it can still be handled.

    if query.data == "sysinfo":
        await send_sysinfo(update, context)
    elif query.data == "run_pipeline":
        await start_pipeline(update, context)
    elif query.data == "help":
        await update.effective_message.reply_text(HELP_TEXT)
    else:
        await update.effective_message.reply_text("Unknown button. Send /start for a new menu.")


@admin_only
async def unknown_input(update, context):
    await update.effective_message.reply_text(f"Command not recognised.\n\n{HELP_TEXT}")


async def on_error(update, context):
    """Log any error from a handler, so one failure cannot stop the bot."""
    if isinstance(context.error, NetworkError):
        logger.warning("Telegram connection problem: %s", context.error)
    else:
        logger.error("Error while handling an update", exc_info=context.error)


# --- Start-up ---


async def set_command_menu(application):
    try:
        await application.bot.set_my_commands(
            [
                BotCommand("start", "Open the menu"),
                BotCommand("sysinfo", "Server health and pipeline state"),
                BotCommand("run_pipeline", "Collect data and receive a report"),
                BotCommand("help", "List the commands"),
            ]
        )
    except TelegramError as error:
        logger.warning("Could not set the command menu: %s", error)


def build_application(settings, builder=None):
    builder = builder or (
        ApplicationBuilder()
        .token(settings.token)
        .connect_timeout(10)
        .read_timeout(20)
        .write_timeout(20)
        .media_write_timeout(60)
    )
    application = (
        builder.concurrent_updates(True)  # Handle several updates at the same time.
        .post_init(set_command_menu)
        .build()
    )
    application.bot_data["settings"] = settings
    application.bot_data["runner"] = PipelineRunner(settings)

    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("sysinfo", sysinfo_command))
    application.add_handler(CommandHandler("run_pipeline", run_pipeline_command))
    application.add_handler(CallbackQueryHandler(menu_button))
    # Last, so it only receives what no other handler accepted.
    application.add_handler(MessageHandler(filters.ALL, unknown_input))
    application.add_error_handler(on_error)
    return application


def main():
    try:
        settings = load_settings()
    except ConfigError as error:
        print(f"Configuration error: {error}.", file=sys.stderr)
        print("Copy .env.example to .env and fill in your values.", file=sys.stderr)
        return 1

    configure_logging(settings.token)
    application = build_application(settings)
    logger.info("Bot starting with %d authorized admin(s)", len(settings.whitelisted_admins))
    try:
        # bootstrap_retries=-1 keeps trying if Telegram is unreachable at start-up.
        application.run_polling(bootstrap_retries=-1)
    except InvalidToken:
        logger.error("Telegram rejected the token. Check TELEGRAM_BOT_TOKEN in .env.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
