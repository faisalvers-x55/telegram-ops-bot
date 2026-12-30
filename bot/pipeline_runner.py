"""Make sure only one pipeline runs at a time, and remember its state.

Author: Faisal Ahmed
"""

import asyncio

from pipeline.workflow import run_pipeline


class PipelineRunner:
    def __init__(self, settings):
        self.settings = settings
        self.stage = None
        self._lock = asyncio.Lock()

    @property
    def state(self):
        return "RUNNING" if self._lock.locked() else "IDLE"

    async def try_acquire(self):
        """Take the lock, or return False straight away if it is taken.

        There is no pause between the check and acquire(), because acquire()
        on a free lock returns without giving control back to the event loop.
        Two /run_pipeline commands therefore cannot both succeed.
        """
        if self._lock.locked():
            return False
        await self._lock.acquire()
        return True

    def release(self):
        self.stage = None
        self._lock.release()

    async def execute(self, on_progress):
        """Run the pipeline. The caller must hold the lock."""

        async def track(text):
            self.stage = text
            await on_progress(text)

        return await run_pipeline(self.settings, track)
