from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, Optional

import websockets
from websockets.server import WebSocketServerProtocol

from .agent import AgastyaAgent
from .config import AgastyaConfig
from .connectors import ConnectorRegistry
from .memory import PersonalMemory
from .models import AgentAction, ExecutionMode, SafetyAssessment, ScreenState
from .tasks import TaskManager


class AgastyaSession:
    """Handles a single WebSocket connection from the native Agastya.app."""

    def __init__(self, ws: WebSocketServerProtocol, config: AgastyaConfig) -> None:
        self.ws = ws
        self.config = config
        self.agent = AgastyaAgent(config)
        self.tasks = TaskManager()
        self.memory = PersonalMemory()
        self.connectors = ConnectorRegistry()
        self._task: Optional[asyncio.Task[Any]] = None
        self._pending_screen: Optional[asyncio.Future[ScreenState]] = None
        self._pending_exec: Optional[asyncio.Future[str]] = None
        self._pending_confirm: Optional[asyncio.Future[bool]] = None

    async def send_json(self, payload: Dict[str, Any]) -> None:
        await self.ws.send(json.dumps(payload))

    async def handle(self) -> None:
        await self.send_json({"type": "hello", "version": "0.1.0", "provider": self.config.provider})
        async for raw in self.ws:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            msg_type = msg.get("type")
            if msg_type == "start_task":
                await self._start_task(msg)
            elif msg_type == "stop":
                self.agent.cancel()
                if self._task and not self._task.done():
                    self._task.cancel()
                await self.send_json({"type": "status", "status": "idle", "message": "Stopped by user."})
            elif msg_type == "screen_state" and self._pending_screen and not self._pending_screen.done():
                s = msg.get("screen", {})
                self._pending_screen.set_result(
                    ScreenState(
                        image_base64=s.get("image_base64", ""),
                        width=int(s.get("width", 1440)),
                        height=int(s.get("height", 900)),
                        active_app=s.get("active_app", ""),
                        active_window=s.get("active_window", ""),
                        mime_type=s.get("mime_type", "image/jpeg"),
                    )
                )
            elif msg_type == "action_result" and self._pending_exec and not self._pending_exec.done():
                self._pending_exec.set_result(str(msg.get("outcome", "ok")))
            elif msg_type == "confirm_response" and self._pending_confirm and not self._pending_confirm.done():
                self._pending_confirm.set_result(bool(msg.get("approved", False)))
            elif msg_type == "update_config":
                if "provider" in msg:
                    self.config.provider = str(msg["provider"]).lower()
                if "model" in msg:
                    self.config.model = str(msg["model"])
                self.config.save()
                await self.send_json({"type": "status", "status": "idle", "message": f"Switched to {self.config.provider}"})
            elif msg_type == "queue_task":
                goal = str(msg.get("goal", "")).strip()
                if not goal:
                    await self.send_json({"type": "status", "status": "error", "message": "Empty goal."})
                else:
                    mode_str = str(msg.get("mode", "dry_run")).lower()
                    try:
                        mode = ExecutionMode(mode_str)
                    except ValueError:
                        mode = ExecutionMode.DRY_RUN
                    t = self.tasks.enqueue(
                        goal=goal,
                        mode=mode,
                        delay_seconds=float(msg.get("delay_seconds", 0.0) or 0.0),
                        interval_seconds=(
                            float(msg["interval_seconds"])
                            if msg.get("interval_seconds")
                            else None
                        ),
                    )
                    await self.send_json({"type": "task_queued", "task": t.to_dict()})
            elif msg_type == "list_tasks":
                await self.send_json(
                    {"type": "tasks_list", "tasks": [t.to_dict() for t in self.tasks.list_tasks()]}
                )
            elif msg_type == "cancel_task":
                cancelled = self.tasks.cancel(str(msg.get("task_id", "")))
                await self.send_json(
                    {"type": "task_updated", "task": cancelled.to_dict() if cancelled else None}
                )
            elif msg_type == "list_connectors":
                await self.send_json(
                    {"type": "connectors_list", "connectors": self.connectors.list_connectors()}
                )
            elif msg_type == "run_connector":
                res = self.connectors.execute(
                    name=str(msg.get("connector", "")),
                    operation=str(msg.get("operation", "")),
                    params=msg.get("params") or {},
                    approved=bool(msg.get("approved", False)),
                )
                await self.send_json({"type": "connector_result", "result": res.to_dict()})
            elif msg_type == "remember":
                entry = self.memory.remember(
                    key=str(msg.get("key", "")),
                    value=str(msg.get("value", "")),
                    category=str(msg.get("category", "general")),
                )
                await self.send_json({"type": "memory_saved", "entry": entry.to_dict()})
            elif msg_type == "recall":
                await self.send_json(
                    {
                        "type": "memory_list",
                        "entries": [e.to_dict() for e in self.memory.list_entries(msg.get("category"))],
                    }
                )

    async def _start_task(self, msg: Dict[str, Any]) -> None:
        if self._task and not self._task.done():
            self.agent.cancel()
            self._task.cancel()

        goal = str(msg.get("goal", "")).strip()
        if not goal:
            await self.send_json({"type": "status", "status": "error", "message": "Empty goal."})
            return

        mode_str = str(msg.get("mode", "dry_run")).lower()
        try:
            mode = ExecutionMode(mode_str)
        except ValueError:
            mode = ExecutionMode.DRY_RUN

        self._task = asyncio.create_task(self._run_agent(goal, mode))

    async def _run_agent(self, goal: str, mode: ExecutionMode) -> None:
        loop = asyncio.get_running_loop()

        async def capture_fn() -> ScreenState:
            self._pending_screen = loop.create_future()
            await self.send_json({"type": "request_screen"})
            return await asyncio.wait_for(self._pending_screen, timeout=15.0)

        async def execute_fn(action: AgentAction, exec_mode: ExecutionMode) -> str:
            self._pending_exec = loop.create_future()
            await self.send_json(
                {"type": "execute_action", "mode": exec_mode.value, "action": action.to_dict()}
            )
            return await asyncio.wait_for(self._pending_exec, timeout=15.0)

        async def confirm_fn(action: AgentAction, safety: SafetyAssessment) -> bool:
            self._pending_confirm = loop.create_future()
            await self.send_json(
                {
                    "type": "confirm_request",
                    "action": action.to_dict(),
                    "reason": safety.reason,
                    "risk_level": safety.risk_level,
                }
            )
            return await asyncio.wait_for(self._pending_confirm, timeout=60.0)

        async def on_step(step: int, action: AgentAction, outcome: str) -> None:
            await self.send_json(
                {
                    "type": "step",
                    "step": step,
                    "action": action.to_dict(),
                    "outcome": outcome,
                }
            )

        try:
            await self.send_json({"type": "status", "status": "running", "message": f"Starting: {goal}"})
            await self.agent.run(
                goal=goal,
                mode=mode,
                capture_fn=capture_fn,
                execute_fn=execute_fn,
                confirm_fn=confirm_fn,
                on_step=on_step,
            )
            await self.send_json({"type": "status", "status": "done", "message": "Finished."})
        except asyncio.CancelledError:
            await self.send_json({"type": "status", "status": "idle", "message": "Cancelled."})
        except Exception as exc:
            await self.send_json({"type": "status", "status": "error", "message": str(exc)})


async def serve_ws(config: AgastyaConfig) -> None:
    """Start the local WebSocket server for Agastya.app."""
    async def handler(ws: WebSocketServerProtocol) -> None:
        session = AgastyaSession(ws, config)
        await session.handle()

    async with websockets.serve(handler, config.ws_host, config.ws_port, max_size=10 * 1024 * 1024):
        print(f"Agastya Brain listening on ws://{config.ws_host}:{config.ws_port}")
        await asyncio.Future()
