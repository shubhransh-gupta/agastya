from __future__ import annotations

import asyncio
from pathlib import Path

from agastya.connectors import ConnectorRegistry
from agastya.memory import PersonalMemory
from agastya.models import ActionType, AgentAction, ExecutionMode
from agastya.safety import assess_action_safety
from agastya.tasks import TaskManager, TaskStatus


def test_task_manager_lifecycle_and_recurrence(tmp_path: Path) -> None:
    store = tmp_path / "tasks.json"
    tm = TaskManager(store_path=store)

    one_shot = tm.enqueue("Summarize inbox", mode=ExecutionMode.DRY_RUN)
    recurring = tm.enqueue("Check calendar conflicts", interval_seconds=300)
    assert len(tm.list_tasks()) == 2

    # Persistence reload check
    reloaded = TaskManager(store_path=store)
    assert reloaded.get(one_shot.id) is not None
    assert reloaded.get(recurring.id) is not None

    # Approval pause & resume
    reloaded.mark_awaiting_approval(one_shot.id, "Confirm sending summary")
    assert reloaded.get(one_shot.id).status == TaskStatus.AWAITING_APPROVAL.value
    reloaded.resolve_approval(one_shot.id, approved=True)
    assert reloaded.get(one_shot.id).status == TaskStatus.QUEUED.value

    async def runner(task):
        return f"done:{task.goal}"

    asyncio.run(reloaded.run_due(runner))
    assert reloaded.get(one_shot.id).status == TaskStatus.COMPLETED.value
    assert reloaded.get(one_shot.id).summary == "done:Summarize inbox"
    assert reloaded.get(recurring.id).status == TaskStatus.QUEUED.value
    assert reloaded.get(recurring.id).runs_completed == 1


def test_personal_memory_persistence(tmp_path: Path) -> None:
    store = tmp_path / "memory.json"
    mem = PersonalMemory(store_path=store)
    mem.remember("briefing_time", "08:30", category="routine")
    mem.remember("preferred_browser", "Arc", category="preference")

    reloaded = PersonalMemory(store_path=store)
    assert reloaded.recall("briefing_time").value == "08:30"
    ctx = reloaded.prompt_context()
    assert "briefing_time: 08:30" in ctx
    assert reloaded.forget("preferred_browser") is True
    assert reloaded.recall("preferred_browser") is None


def test_sandbox_connector_isolation_and_approval_gate(tmp_path: Path) -> None:
    reg = ConnectorRegistry(sandbox_root=tmp_path / "sandbox")

    write_res = reg.execute("sandbox", "write", {"path": "notes/todo.txt", "content": "Ship v2"})
    assert write_res.ok is True

    read_res = reg.execute("sandbox", "read", {"path": "notes/todo.txt"})
    assert read_res.ok is True
    assert read_res.data == "Ship v2"

    # Path escape must be blocked
    escape_res = reg.execute("sandbox", "read", {"path": "../../etc/passwd"})
    assert escape_res.ok is False
    assert "escapes sandbox" in escape_res.error

    # Destructive op requires explicit approval
    denied = reg.execute("sandbox", "delete", {"path": "notes/todo.txt"}, approved=False)
    assert denied.ok is False
    assert denied.requires_approval is True

    allowed = reg.execute("sandbox", "delete", {"path": "notes/todo.txt"}, approved=True)
    assert allowed.ok is True


def test_safety_guardrails_for_muse_style_actions() -> None:
    sub = AgentAction(type=ActionType.CLICK, reason="Click cancel subscription button")
    res_sub = assess_action_safety(sub)
    assert res_sub.requires_confirmation is True
    assert res_sub.risk_level == "high"

    fin = AgentAction(type=ActionType.TYPE, text="bank account login", reason="Check balance")
    res_fin = assess_action_safety(fin)
    assert res_fin.requires_confirmation is True
    assert res_fin.risk_level == "high"
