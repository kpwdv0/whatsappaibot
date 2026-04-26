"""rate-limited broadcast queue.

whatsapp will throttle (or ban) numbers that fan out hundreds of templates per
second. this drips messages at a configurable rate and runs as a background
fastapi task so http callers return immediately.

state lives in-process; if you need durability across restarts, persist the
queue to sqlite (small change to enqueue/dequeue)."""

import asyncio
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

DEFAULT_RATE_PER_SECOND = float(os.environ.get("BROADCAST_RATE_PER_SECOND", "1.0"))


class JobStatus(str, Enum):
    pending = "pending"
    running = "running"
    done = "done"
    failed = "failed"


@dataclass
class BroadcastJob:
    id: str
    total: int
    sent: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)  # [{phone, error}]
    status: JobStatus = JobStatus.pending
    rate_per_second: float = DEFAULT_RATE_PER_SECOND
    started_at: str | None = None
    finished_at: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "status": self.status.value,
            "total": self.total,
            "sent_count": len(self.sent),
            "skipped_count": len(self.skipped),
            "failed_count": len(self.failed),
            "rate_per_second": self.rate_per_second,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "sent": self.sent,
            "skipped": self.skipped,
            "failed": self.failed,
        }


class BroadcastManager:
    def __init__(self):
        self._jobs: dict[str, BroadcastJob] = {}
        self._counter = 0
        self._lock = asyncio.Lock()

    async def enqueue(self, phones: list[str], starter, *, rate_per_second: float | None = None) -> BroadcastJob:
        """starter is a sync callable: phone -> {"status": ...} (raises on fatal error)."""
        async with self._lock:
            self._counter += 1
            job = BroadcastJob(
                id=f"bcast-{self._counter}",
                total=len(phones),
                rate_per_second=rate_per_second or DEFAULT_RATE_PER_SECOND,
            )
            self._jobs[job.id] = job
        asyncio.create_task(self._run(job, phones, starter))
        return job

    async def _run(self, job: BroadcastJob, phones: list[str], starter):
        job.status = JobStatus.running
        job.started_at = datetime.now(timezone.utc).isoformat()
        delay = 1.0 / job.rate_per_second if job.rate_per_second > 0 else 0
        for phone in phones:
            try:
                result = await asyncio.to_thread(starter, phone)
                if result.get("status") == "started":
                    job.sent.append(phone)
                else:
                    job.skipped.append(phone)
            except Exception as exc:
                job.failed.append({"phone": phone, "error": repr(exc)})
            if delay:
                await asyncio.sleep(delay)
        job.status = JobStatus.done
        job.finished_at = datetime.now(timezone.utc).isoformat()

    def get(self, job_id: str) -> BroadcastJob | None:
        return self._jobs.get(job_id)

    def list(self) -> list[BroadcastJob]:
        return list(self._jobs.values())


manager = BroadcastManager()
