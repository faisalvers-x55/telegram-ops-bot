"""Role-Based Access Control (RBAC) for every bot handler.

Author: Faisal Ahmed
"""

import asyncio
import functools
import json
import logging
from datetime import datetime, timezone

from telegram.error import TelegramError

FORBIDDEN_MESSAGE = "403 Forbidden: Access Denied"

logger = logging.getLogger(__name__)


def is_admin(user_id, whitelisted_admins):
    return user_id is not None and user_id in whitelisted_admins


def attempted_command(update):
    """Describe what the user tried to do, for the audit log."""
    if update.callback_query:
        return f"button:{update.callback_query.data}"
    message = update.effective_message
    text = (message.text or message.caption or "") if message else ""
    if text.startswith("/"):
        return text.split()[0][:100]
    return "(message without a command)"


def write_audit_entry(path, user_id, username, command):
    """Add one JSON line per denied attempt.

    json.dumps escapes line breaks, so nobody can forge an extra log entry.
    """
    entry = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "event": "ACCESS_DENIED",
        "user_id": user_id,
        "username": username,
        "command": command,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")


def admin_only(handler):
    """Decorator: run the handler only if the sender is a whitelisted admin."""

    @functools.wraps(handler)
    async def wrapper(update, context):
        settings = context.bot_data["settings"]
        user = update.effective_user
        user_id = user.id if user else None

        if is_admin(user_id, settings.whitelisted_admins):
            return await handler(update, context)

        command = attempted_command(update)
        username = user.username if user else None
        logger.warning("Access denied: user_id=%s command=%r", user_id, command)
        try:
            await asyncio.to_thread(
                write_audit_entry, settings.audit_log, user_id, username, command
            )
        except OSError:
            # The user must still be refused when the log cannot be written.
            logger.exception("Could not write to the security audit log")

        try:
            if update.callback_query:
                await update.callback_query.answer(FORBIDDEN_MESSAGE, show_alert=True)
            elif update.effective_message:
                await update.effective_message.reply_text(FORBIDDEN_MESSAGE)
        except TelegramError as error:
            logger.warning("Could not deliver the 403 reply: %s", error)
        return None

    wrapper.rbac_protected = True
    return wrapper
