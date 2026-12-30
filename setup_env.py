"""Create the .env file by answering two questions.

The token stays hidden while you paste it, so it cannot appear in a screen recording.

Author: Faisal Ahmed
"""

import re
import sys
from getpass import getpass
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent / ".env"


def main():
    if ENV_FILE.exists():
        print(".env already exists. Delete it first if you want to start again.")
        return 1

    token = getpass("Bot token from @BotFather (hidden while you paste): ").strip()
    if not re.fullmatch(r"\d+:[\w-]{30,}", token):
        print("That does not look like a complete bot token. Nothing was saved.")
        return 1

    admins = input("Admin user IDs, separated by commas: ").strip()
    if not re.fullmatch(r"\d+(\s*,\s*\d+)*", admins):
        print("User IDs must be numbers, not usernames. Nothing was saved.")
        return 1

    ENV_FILE.write_text(
        f"TELEGRAM_BOT_TOKEN={token}\nWHITELISTED_ADMINS={admins}\n", encoding="utf-8"
    )
    print("Saved. Start the bot with: python bot/bot_controller.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
