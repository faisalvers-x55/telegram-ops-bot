"""Run with:  python -m unittest

Author: Faisal Ahmed
"""

import asyncio
import csv
import hashlib
import json
import logging
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from telegram.ext import ApplicationBuilder

from bot.auth import FORBIDDEN_MESSAGE
from bot.bot_controller import CONFLICT_MESSAGE, build_application, main
from bot.config import ConfigError, RedactingFormatter, Settings, load_settings
from pipeline.vault import sort_into_vault

from .fake_servers import FakeBookSite, FakeTelegram

ADMIN = 1001
STRANGER = 6666


class BotTests(unittest.IsolatedAsyncioTestCase):
    """The real bot, connected to a local stand-in for Telegram."""

    async def asyncSetUp(self):
        logging.disable(logging.CRITICAL)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.telegram = FakeTelegram()
        self.site = FakeBookSite()
        self.settings = Settings(
            token="123:TEST",
            whitelisted_admins=frozenset({ADMIN}),
            scrape_url=self.site.url + "/",
            scrape_pages=3,
            scrape_delay=0.3,
            data_dir=self.data,
        )
        builder = ApplicationBuilder().token("123:TEST").base_url(self.telegram.url + "/bot")
        self.app = build_application(self.settings, builder)
        self.runner = self.app.bot_data["runner"]
        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling()

    async def asyncTearDown(self):
        await self.app.updater.stop()
        await self.app.stop()
        await self.app.shutdown()
        await asyncio.to_thread(self.telegram.close)
        await asyncio.to_thread(self.site.close)
        logging.disable(logging.NOTSET)

    async def wait_for(self, condition, timeout=8):
        deadline = asyncio.get_running_loop().time() + timeout
        while not condition():
            if asyncio.get_running_loop().time() > deadline:
                self.fail("Timed out waiting for the bot")
            await asyncio.sleep(0.01)

    def audit_entries(self):
        if not self.settings.audit_log.exists():
            return []
        lines = self.settings.audit_log.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def test_every_handler_is_protected(self):
        handlers = [h for group in self.app.handlers.values() for h in group]
        self.assertEqual(len(handlers), 6)
        for handler in handlers:
            self.assertTrue(getattr(handler.callback, "rbac_protected", False))

    async def test_stranger_is_refused_everywhere_and_logged(self):
        commands = ["/start", "/help", "/sysinfo", "/run_pipeline", "/other", "hello"]
        for command in commands:
            self.telegram.send_text(STRANGER, command, username="mallory")
        self.telegram.press_button(STRANGER, "run_pipeline")

        await self.wait_for(
            lambda: len(self.telegram.sent("sendMessage", FORBIDDEN_MESSAGE)) == 6
            and self.telegram.sent("answerCallbackQuery")
        )
        self.assertEqual(len(self.telegram.sent("sendMessage")), 6)
        self.assertEqual(self.telegram.sent("answerCallbackQuery")[0][1]["text"], FORBIDDEN_MESSAGE)
        self.assertEqual(self.runner.state, "IDLE")

        entries = self.audit_entries()
        self.assertEqual(len(entries), 7)
        logged = {entry["command"] for entry in entries}
        self.assertLessEqual({"/start", "/run_pipeline", "button:run_pipeline"}, logged)
        first = next(e for e in entries if e["command"] == "/start")
        self.assertEqual((first["user_id"], first["username"]), (STRANGER, "mallory"))
        self.assertEqual(datetime.fromisoformat(first["timestamp_utc"]).utcoffset(), timedelta(0))

    async def test_start_shows_menu_and_unknown_command_shows_help(self):
        self.telegram.send_text(ADMIN, "/start")
        self.telegram.send_text(ADMIN, "/nonsense")
        await self.wait_for(lambda: len(self.telegram.sent("sendMessage")) == 2)
        menu = self.telegram.sent("sendMessage", "authorized administrator")[0][1]
        self.assertIn("run_pipeline", menu["reply_markup"])
        self.assertTrue(self.telegram.sent("sendMessage", "Command not recognised"))
        self.assertEqual(self.audit_entries(), [])

    async def test_full_run_with_sysinfo_and_second_run_during_it(self):
        self.telegram.send_text(ADMIN, "/run_pipeline")
        await self.wait_for(lambda: self.telegram.sent("editMessageText", "Stage 1/3"))

        self.telegram.send_text(ADMIN, "/sysinfo")
        self.telegram.send_text(ADMIN, "/run_pipeline")
        self.telegram.press_button(ADMIN, "run_pipeline")
        await self.wait_for(lambda: len(self.telegram.sent("sendMessage", CONFLICT_MESSAGE)) == 2)
        await self.wait_for(lambda: self.telegram.sent("sendMessage", "System information"))

        info = self.telegram.sent("sendMessage", "System information")[0]
        for text in ["Operating system", "Architecture", "Python", "Memory", "Disk", "RUNNING"]:
            self.assertIn(text, info[1]["text"])

        await self.wait_for(lambda: self.runner.state == "IDLE")
        # Exactly one report, and /sysinfo was answered before it was ready.
        reports = self.telegram.sent("sendDocument")
        self.assertEqual(len(reports), 1)
        self.assertLess(info[2], reports[0][2])

        csv_path = next((self.data / "reports").glob("*.csv"))
        content = csv_path.read_bytes()
        with csv_path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["price_gbp"], "51.77")
        self.assertIn("Café", rows[0]["title"])

        upload = reports[0][1]
        self.assertIn(content, upload)
        self.assertIn(b"Total records: 6", upload)
        self.assertIn(b"Quarantined files: 3", upload)
        self.assertRegex(upload, rb"Duration: \d+\.\d seconds")
        self.assertIn(hashlib.sha256(content).hexdigest().encode(), upload)

        # Progress is one message that is edited, stage by stage.
        edits = [call[1] for call in self.telegram.sent("editMessageText")]
        self.assertEqual(len({edit["message_id"] for edit in edits}), 1)
        stages = re.findall(r"Stage (\d)/3", " ".join(edit["text"] for edit in edits))
        self.assertEqual(stages, sorted(stages))
        self.assertIn("Complete", edits[-1]["text"])

    async def test_two_runs_at_the_same_instant(self):
        results = await asyncio.gather(*(self.runner.try_acquire() for _ in range(20)))
        self.assertEqual(results.count(True), 1)
        self.runner.release()

    async def test_failed_run_releases_the_lock(self):
        self.site.status = 404
        self.telegram.send_text(ADMIN, "/run_pipeline")
        await self.wait_for(
            lambda: self.telegram.sent("editMessageText", "Pipeline failed: Could not download")
        )
        await self.wait_for(lambda: self.runner.state == "IDLE")
        self.telegram.send_text(ADMIN, "/sysinfo")
        await self.wait_for(lambda: self.telegram.sent("sendMessage", "state: IDLE"))

    async def test_bot_survives_telegram_errors(self):
        self.telegram.failures = {"sendMessage": 1, "sendDocument": 1, "editMessageText": 2}
        self.telegram.send_text(ADMIN, "/sysinfo")  # This reply is lost.
        await self.wait_for(lambda: self.telegram.failures["sendMessage"] == 0)
        self.telegram.send_text(ADMIN, "/run_pipeline")  # The upload is retried.
        await self.wait_for(lambda: self.telegram.sent("sendDocument"))


class VaultTests(unittest.TestCase):
    def test_bad_files_are_quarantined(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            incoming = root / "incoming"
            incoming.mkdir()
            files = {
                "a.txt": "same",
                "b.txt": "same",
                "bad.json": "{",
                "empty.csv": "",
                "good.json": "[]",
                "tool.bin": "x",
            }
            for name, text in files.items():
                (incoming / name).write_text(text)
            manifest = sort_into_vault(incoming, root / "vault", root / "quarantine")
            rejected = {m["file"] for m in manifest if m["quarantine_reason"]}
            self.assertEqual(rejected, {"b.txt", "bad.json", "empty.csv", "tool.bin"})
            self.assertEqual({p.name for p in (root / "quarantine").iterdir()}, rejected)


class ConfigTests(unittest.TestCase):
    def load(self, **variables):
        with patch.dict(os.environ, variables, clear=True):
            return load_settings(env_file="/no/such/file")

    def test_missing_and_invalid_settings(self):
        with self.assertRaisesRegex(ConfigError, "TELEGRAM_BOT_TOKEN, WHITELISTED_ADMINS"):
            self.load()
        for admins in ["abc", ","]:
            with self.assertRaises(ConfigError):
                self.load(TELEGRAM_BOT_TOKEN="1:x", WHITELISTED_ADMINS=admins)

    def test_missing_settings_stop_the_program_cleanly(self):
        with patch("bot.bot_controller.load_settings", side_effect=ConfigError("Missing")):
            with patch("sys.stderr"):
                self.assertEqual(main(), 1)

    def test_admin_list_and_hidden_token(self):
        settings = self.load(TELEGRAM_BOT_TOKEN="1:secret", WHITELISTED_ADMINS="1, 2,")
        self.assertEqual(settings.whitelisted_admins, {1, 2})
        self.assertNotIn("secret", repr(settings))
        record = logging.LogRecord("x", 20, "", 1, "url/bot1:secret/getMe", None, None)
        formatted = RedactingFormatter("%(message)s", "1:secret").format(record)
        self.assertEqual(formatted, "url/bot[token hidden]/getMe")


if __name__ == "__main__":
    unittest.main()
