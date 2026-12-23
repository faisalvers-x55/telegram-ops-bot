# Telegram Ops Bot with RBAC and Concurrency Lock

**Name:** Faisal Ahmed

**Batch:** PY12, Arena Web Security

**Assignment:** Project 07

A Telegram bot for an infrastructure team. Authorized administrators can check server health and start a data pipeline from Telegram. The pipeline runs in the background, so the bot keeps answering, and the finished CSV report arrives in the chat with a SHA-256 checksum.

Built with `python-telegram-bot` 22 (async).

## Bot setup

You need Python 3.10 or newer.

1. In Telegram, open **@BotFather**, send `/newbot` and follow the steps. It gives you a bot token.
2. Find your numeric Telegram user ID, for example with **@userinfobot**.
3. Install the packages:

   ```
   pip install -r requirements.txt
   ```

4. Create your `.env` file:

   ```
   python setup_env.py
   ```

   Or copy `.env.example` to `.env` and fill it in by hand.

5. Start the bot:

   ```
   python bot/bot_controller.py
   ```

6. Open your bot in Telegram and send `/start`. Press Ctrl+C in the terminal to stop the bot.

## Environment variables

| Variable | Required | Meaning |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | Yes | Token from @BotFather |
| `WHITELISTED_ADMINS` | Yes | Numeric user IDs separated by commas, such as `111111,222222` |
| `SCRAPE_PAGES` | No | Pages to collect, 10 by default |
| `SCRAPE_DELAY` | No | Seconds between pages, 1.5 by default |

`.env` is in `.gitignore` and must never be committed. If a required variable is missing, the program explains which one and stops without a traceback.

## Commands

| Command | What it does |
| --- | --- |
| `/start` | Confirms that you are authorized and shows the button menu |
| `/sysinfo` | Shows operating system, architecture, Python version, memory, disk and pipeline state (IDLE or RUNNING) |
| `/run_pipeline` | Starts the pipeline in the background and sends the CSV report when it is ready |
| `/help` | Lists the commands |

The menu buttons do the same as the commands and have the same protection. Any other input gets a short help message.

| Situation | Reply |
| --- | --- |
| The sender is not an administrator | `403 Forbidden: Access Denied` |
| A pipeline is already running | `409 Conflict: Pipeline already running` |

Use the bot in a private chat, because replies in a group are visible to all its members.

## What the pipeline does

1. **Scraping:** downloads book listings from books.toscrape.com, a website made for scraping practice, and copies the files waiting in `inbox/`.
2. **Vault sorting:** calculates a SHA-256 checksum for each file and moves it into the vault. Empty files, duplicates, invalid JSON and file types that are not allowed go to quarantine.
3. **Report:** builds the CSV and sends it with a receipt: total records, duration, quarantined files and SHA-256.

One Telegram message is edited through the stages to show live progress.

The `inbox/` folder contains three faulty demo files on purpose, so a normal run reports three quarantined files.

To verify a downloaded report, compare the checksum in the receipt with `sha256sum report-....csv` (Linux) or `certutil -hashfile report-....csv SHA256` (Windows).

## How it works

### RBAC decorator (`bot/auth.py`)

`@admin_only` wraps every handler. It compares the sender's ID with `WHITELISTED_ADMINS` before the handler runs. A stranger gets the 403 reply, the handler never starts, and one line is added to `runtime/logs/security_audit.log`:

```
{"timestamp_utc": "2026-12-23T10:15:00+00:00", "event": "ACCESS_DENIED", "user_id": 6666, "username": "mallory", "command": "/run_pipeline"}
```

### Concurrency lock (`bot/pipeline_runner.py`)

An `asyncio.Lock` is held for the whole run. A second request sees that the lock is taken and gets the 409 reply at once instead of waiting in a queue. The lock is released in a `finally` block, so a failed run cannot leave the bot stuck in RUNNING.

### Why the bot stays responsive (`bot/bot_controller.py`)

`/run_pipeline` starts the work with `create_task` and returns immediately. Downloads use `await`, which gives control back to the event loop while waiting. Work that would block, such as hashing and moving files, runs in a separate thread with `asyncio.to_thread`.

### File streaming

`send_document` receives an open file with `read_file_handle=False`, so the report is uploaded in small blocks instead of being loaded into memory first. The checksum is also calculated in blocks. If the upload fails because of a timeout or connection problem, it is tried up to three times.

### Error handling

- Telegram timeouts and connection errors are logged, and the bot continues.
- If Telegram is unreachable at start-up, the bot keeps trying to connect.
- The bot token is removed from all log output.

## Tests

```
python -m unittest
```

The tests start the real bot against a local stand-in for Telegram, so they need no token or internet connection. They cover refused users on every command and button, the audit log, `/sysinfo` during a run, the lock, the report and its checksum, and recovery from errors.

## Project structure

```
bot/
  bot_controller.py    commands, buttons, background job, report delivery
  auth.py              RBAC decorator and security audit log
  pipeline_runner.py   lock and pipeline state
  sysinfo.py           server information
  config.py            environment variables and logging
pipeline/
  workflow.py          runs the three stages
  collector.py         stage 1, scraping
  vault.py             stage 2, checking and sorting files
  report.py            stage 3, CSV report
inbox/                 demo files for the vault stage
tests/                 automated tests
setup_env.py           creates .env
runtime/               created while running, not in Git
```
