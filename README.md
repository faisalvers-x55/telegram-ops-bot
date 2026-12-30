# Telegram Ops Bot

**Faisal Ahmed**  
Batch PY12, Arena Web Security  
Project 07: Event-Driven Telegram Ops Bot with RBAC & Concurrency Lock

This is my Telegram bot for an infrastructure operations team. From a Telegram chat, an authorized admin can check the server's health, start a data pipeline and get the finished CSV report back as a file. Anyone who is not on the admin list is refused, and the attempt is logged.

I wrote it in Python with the async version of `python-telegram-bot` (v22). I ran and tested it in GitHub Codespaces on Python 3.14, and it should work on 3.10 or later.

## Setup

These are the steps I used to run it.

1. I created the bot with `/newbot` in @BotFather, which gives the token.
2. I got my numeric Telegram ID from @userinfobot.
3. Installed the packages:

   ```
   pip install -r requirements.txt
   ```

4. Created the `.env` file. I added a small script for this. It hides the token while it is pasted, so it can't show up in a screen recording:

   ```
   python setup_env.py
   ```

   Copying `.env.example` to `.env` and filling it in by hand works too.

5. Started the bot:

   ```
   python bot/bot_controller.py
   ```

When `Application started` appears in the terminal, the bot is ready for `/start`. Ctrl+C stops it.

## Environment variables

| Variable | Required | Use |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | yes | token from @BotFather |
| `WHITELISTED_ADMINS` | yes | admin user IDs, separated by commas |
| `SCRAPE_PAGES` | no | how many pages to collect (default 10) |
| `SCRAPE_DELAY` | no | seconds to wait between pages (default 1.5) |

My real `.env` is not in this repository. It is listed in `.gitignore`, and only `.env.example` is committed. If a required variable is missing, the bot prints its name and exits instead of crashing with a traceback.

## Commands

- `/start` confirms that the user is an admin and shows the button menu
- `/sysinfo` shows the OS, architecture, Python version, memory, disk and pipeline state (IDLE or RUNNING)
- `/run_pipeline` starts the pipeline in the background and sends the CSV when it is done
- `/help` lists the commands

The menu buttons call the same functions as the commands and go through the same admin check. An unknown command gets the help text.

A user who is not an admin gets `403 Forbidden: Access Denied`. Starting a second pipeline while one is running gives `409 Conflict: Pipeline already running`.

## The pipeline

The project brief does not name a data source, so I used books.toscrape.com, a site made for practising scraping.

**Stage 1, scraping.** The bot downloads the book listings page by page. It also picks up any files in `inbox/`.

**Stage 2, vault sorting.** Every file gets a SHA-256 checksum and is moved into the vault. Empty files, duplicates, broken JSON and file types that are not allowed go to quarantine instead.

**Stage 3, report.** The accepted records are written to a CSV, which is sent to the admin with a receipt in the caption.

For the bonus part, the bot edits one message as the stages progress instead of sending a new message each time.

I put three bad files in `inbox/` on purpose (a broken JSON, an empty CSV and a `.bin` file) so that the quarantine step has something to catch. This is the receipt from one of my test runs:

```
Total records: 200
Duration: 25.3 seconds
Quarantined files: 3
```

The checksum in the caption can be compared with the downloaded file using `sha256sum` on Linux or `certutil -hashfile <file> SHA256` on Windows.

## How the main parts work

**RBAC (`bot/auth.py`).** I used a decorator, `@admin_only`, on every command and on the button handler. It checks the sender's Telegram ID against `WHITELISTED_ADMINS` before the handler runs. If the ID is not there, the handler never starts, the user gets the 403 reply, and the user ID, username, command and UTC time are written to `runtime/logs/security_audit.log`.

**Lock (`bot/pipeline_runner.py`).** The pipeline holds an `asyncio.Lock` for the whole run. Normally a second task would wait for a lock, but here that would queue another run. So I check whether the lock is taken first and send the 409 reply immediately. The lock is released in a `finally` block, so it is freed even if the run fails.

**Non-blocking run (`bot/bot_controller.py`).** `/run_pipeline` starts the job with `create_task` and returns, which is why `/sysinfo` still answers during a run. Hashing and moving files would block the event loop, so those run in a thread with `asyncio.to_thread`.

**Sending the file.** The CSV is opened and passed to `send_document` with `read_file_handle=False`. This uploads it in small blocks rather than reading the whole file into memory. If the upload times out, the bot tries again, up to three times in total.

**Errors.** Telegram timeouts are logged and the bot keeps running. If Telegram can't be reached at start-up, it keeps retrying. The token is removed from all log output.

## Tests

```
python -m unittest
```

There are 11 tests. They run the bot against a small fake Telegram server (`tests/fake_servers.py`), so no token is needed. They cover the 403 refusals and audit log, `/sysinfo` during a run, the 409 lock, the CSV and its checksum, and recovery after errors.

## Folders

- `bot/` has the commands, admin check, lock, system info and settings
- `pipeline/` has the three stages
- `inbox/` has the sample files for the vault stage
- `tests/` has the tests
- `runtime/` is created when the bot runs and holds the logs, vault, quarantine and reports (not in Git)

---

Faisal Ahmed, PY12
