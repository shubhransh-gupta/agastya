from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .models import ExecutionMode


class TaskStatus(str, Enum):
    """Lifecycle states for persistent background personal-agent tasks."""

    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class BackgroundTask:
    """A one-shot or recurring personal assistant task persisted on disk."""

    id: str
    goal: str
    mode: str = ExecutionMode.DRY_RUN.value
    status: str = TaskStatus.QUEUED.value
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    run_at: float = field(default_factory=time.time)
    interval_seconds: Optional[float] = None
    summary: str = ""
    pending_reason: str = ""
    error: str = ""
    runs_completed: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BackgroundTask":
        return cls(
            id=str(data["id"]),
            goal=str(data["goal"]),
            mode=str(data.get("mode", ExecutionMode.DRY_RUN.value)),
            status=str(data.get("status", TaskStatus.QUEUED.value)),
            created_at=float(data.get("created_at", time.time())),
            updated_at=float(data.get("updated_at", time.time())),
            run_at=float(data.get("run_at", time.time())),
            interval_seconds=(
                float(data["interval_seconds"])
                if data.get("interval_seconds") is not None
                else None
            ),
            summary=str(data.get("summary", "")),
            pending_reason=str(data.get("pending_reason", "")),
            error=str(data.get("error", "")),
            runs_completed=int(data.get("runs_completed", 0)),
        )


TaskRunnerFn = Callable[[BackgroundTask], Awaitable[str]]


class TaskManager:
    """Persistent queue and scheduler for Muse-style background agent tasks."""

    def __init__(self, store_path: Optional[Path] = None) -> None:
        self.store_path = store_path or (Path.home() / ".agastya" / "tasks.json")
        self._tasks: Dict[str, BackgroundTask] = {}
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            self._tasks = {}
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                self._tasks = {
                    str(item["id"]): BackgroundTask.from_dict(item)
                    for item in raw
                    if isinstance(item, dict) and "id" in item and "goal" in item
                }
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            self._tasks = {}

    def _save(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [t.to_dict() for t in self.list_tasks()]
        self.store_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def enqueue(
        self,
        goal: str,
        mode: ExecutionMode = ExecutionMode.DRY_RUN,
        delay_seconds: float = 0.0,
        interval_seconds: Optional[float] = None,
    ) -> BackgroundTask:
        clean_goal = goal.strip()
        if not clean_goal:
            raise ValueError("Task goal cannot be empty.")
        now = time.time()
        task = BackgroundTask(
            id=uuid.uuid4().hex[:8],
            goal=clean_goal,
            mode=mode.value if isinstance(mode, ExecutionMode) else str(mode),
            status=TaskStatus.QUEUED.value,
            created_at=now,
            updated_at=now,
            run_at=now + max(0.0, float(delay_seconds)),
            interval_seconds=float(interval_seconds) if interval_seconds else None,
        )
        self._tasks[task.id] = task
        self._save()
        return task

    def get(self, task_id: str) -> Optional[BackgroundTask]:
        return self._tasks.get(task_id)

    def list_tasks(self, status: Optional[TaskStatus] = None) -> List[BackgroundTask]:
        items = list(self._tasks.values())
        if status is not None:
            items = [t for t in items if t.status == status.value]
        items.sort(key=lambda t: t.created_at, reverse=True)
        return items

    def cancel(self, task_id: str) -> Optional[BackgroundTask]:
        task = self._tasks.get(task_id)
        if not task:
            return None
        task.status = TaskStatus.CANCELLED.value
        task.updated_at = time.time()
        self._save()
        return task

    def mark_awaiting_approval(self, task_id: str, reason: str) -> Optional[BackgroundTask]:
        task = self._tasks.get(task_id)
        if not task:
            return None
        task.status = TaskStatus.AWAITING_APPROVAL.value
        task.pending_reason = reason
        task.updated_at = time.time()
        self._save()
        return task

    def resolve_approval(self, task_id: str, approved: bool) -> Optional[BackgroundTask]:
        task = self._tasks.get(task_id)
        if not task:
            return None
        task.pending_reason = ""
        task.status = TaskStatus.QUEUED.value if approved else TaskStatus.CANCELLED.value
        task.updated_at = time.time()
        self._save()
        return task

    def due_tasks(self, now: Optional[float] = None) -> List[BackgroundTask]:
        ts = time.time() if now is None else now
        return [
            t
            for t in self.list_tasks(TaskStatus.QUEUED)
            if t.run_at <= ts
        ]

    async def run_due(self, runner_fn: TaskRunnerFn, now: Optional[float] = None) -> List[BackgroundTask]:
        """Execute all due queued tasks, rescheduling recurring ones on success."""
        processed: List[BackgroundTask] = []
        for task in self.due_tasks(now=now):
            task.status = TaskStatus.RUNNING.value
            task.updated_at = time.time()
            self._save()
            try:
                summary = await runner_fn(task)
                task.runs_completed += 1
                task.summary = summary
                task.error = ""
                if task.interval_seconds and task.interval_seconds > 0:
                    task.status = TaskStatus.QUEUED.value
                    task.run_at = time.time() + task.interval_seconds
                else:
                    task.status = TaskStatus.COMPLETED.value
            except asyncio.CancelledError:
                task.status = TaskStatus.CANCELLED.value
                self._save()
                raise
            except Exception as exc:
                task.status = TaskStatus.FAILED.value
                task.error = str(exc)
            task.updated_at = time.time()
            self._save()
            processed.append(task)
        return processed
