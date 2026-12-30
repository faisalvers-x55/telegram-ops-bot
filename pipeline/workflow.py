"""Run the three stages in order and return a receipt.

Author: Faisal Ahmed
"""

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .collector import CollectionError, collect
from .report import build_report
from .vault import sha256_of, sort_into_vault


@dataclass(frozen=True)
class PipelineResult:
    report_path: Path
    record_count: int
    duration_seconds: float
    quarantined_count: int
    sha256: str


async def run_pipeline(settings, on_progress):
    started = time.perf_counter()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    incoming = settings.data_dir / "incoming" / run_id
    vault = settings.data_dir / "vault" / run_id
    quarantine = settings.data_dir / "quarantine" / run_id
    report_path = settings.data_dir / "reports" / f"report-{run_id}.csv"
    incoming.mkdir(parents=True)

    await collect(settings, incoming, on_progress)

    await on_progress("Stage 2/3 Vault sorting: checking files")
    # File work would block the event loop, so it runs in a worker thread.
    manifest = await asyncio.to_thread(sort_into_vault, incoming, vault, quarantine)
    incoming.rmdir()

    await on_progress("Stage 3/3 Building the CSV report")
    record_count = await asyncio.to_thread(build_report, vault, report_path)
    if record_count == 0:
        raise CollectionError("The website returned no records")
    checksum = await asyncio.to_thread(sha256_of, report_path)

    return PipelineResult(
        report_path=report_path,
        record_count=record_count,
        duration_seconds=time.perf_counter() - started,
        quarantined_count=sum(1 for item in manifest if item["quarantine_reason"]),
        sha256=checksum,
    )
