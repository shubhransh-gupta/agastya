from __future__ import annotations

import argparse
import asyncio
import shutil
import subprocess
import sys
from typing import Optional

from .agent import AgastyaAgent
from .config import PROVIDER_DEFAULTS, AgastyaConfig
from .connectors import ConnectorRegistry
from .executor import LocalMacExecutor
from .memory import PersonalMemory
from .models import AgentAction, ExecutionMode, SafetyAssessment, ScreenState
from .providers import ModelClient
from .readiness import READINESS_PATH, write_readiness
from .screen import capture_screen
from .server import serve_ws
from .tasks import TaskManager


def _run_doctor(config: AgastyaConfig, ping: bool = False) -> int:
    report = write_readiness(config)
    print("Agastya System Check")
    print("------------------")
    print(f"Provider       : {report.provider}")
    print(f"Model          : {report.model}")
    print(f"Base URL       : {config.resolved_base_url()}")
    print(f"Auth Ready     : {'yes' if report.auth_ready else 'NO (set API key or use --provider demo / ollama)'}")
    print(f"screencapture  : {'found' if report.screencapture_available else 'missing'}")
    print(f"swift          : {'found' if report.swift_available else 'missing'}")
    print(f"Accessibility  : {'trusted' if report.accessibility_trusted else 'not trusted'}")
    print(f"Readiness JSON : {READINESS_PATH}")
    if report.problems:
        print("\nProblems to fix:")
        for p in report.problems:
            print(f"  - {p}")
    else:
        print("\nAll local checks passed.")

    if ping:
        client = ModelClient(config)
        ok, msg = asyncio.run(client.ping())
        asyncio.run(client.aclose())
        print(f"Live Ping      : {'PASS' if ok else 'FAIL'} ({msg})")
        return 0 if ok else 1
    return 0


async def _run_cli_task(
    config: AgastyaConfig,
    goal: str,
    mode: ExecutionMode,
) -> int:
    agent = AgastyaAgent(config)
    executor = LocalMacExecutor()

    async def capture_fn():
        state = capture_screen()
        executor.screen_width = state.width
        executor.screen_height = state.height
        return state

    async def execute_fn(action: AgentAction, exec_mode: ExecutionMode) -> str:
        return await executor.execute(action, exec_mode)

    async def confirm_fn(action: AgentAction, safety: SafetyAssessment) -> bool:
        print(f"\n[SAFETY GATE - {safety.risk_level.upper()}] {safety.reason}")
        print(f"Action: {action.type.value} | text={action.text} | keys={action.keys}")
        ans = input("Allow this action? [y/N]: ").strip().lower()
        return ans in {"y", "yes"}

    async def on_step(step: int, action: AgentAction, outcome: str) -> None:
        print(f"[Step {step}] {action.type.value} -> {outcome}")
        if action.reason:
            print(f"         reason: {action.reason}")

    print(f"Agastya ({mode.value}) | provider={config.provider} | model={config.resolved_model()}")
    print(f"Goal: {goal}\n")
    await agent.run(
        goal=goal,
        mode=mode,
        capture_fn=capture_fn,
        execute_fn=execute_fn,
        confirm_fn=confirm_fn,
        on_step=on_step,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agastya",
        description="Agastya — Open-source voice & screen AI agent for macOS",
    )
    sub = parser.add_subparsers(dest="command")

    run_p = sub.add_parser("run", help="Run a single goal from the terminal")
    run_p.add_argument("goal", help="Natural-language instruction for Agastya")
    run_p.add_argument("--live", action="store_true", help="Execute real clicks/typing (Drive mode)")
    run_p.add_argument("--guide", action="store_true", help="Show target coordinates without clicking")
    run_p.add_argument("--provider", choices=sorted(PROVIDER_DEFAULTS.keys()), help="Override AI provider")
    run_p.add_argument("--model", help="Override AI model name")

    serve_p = sub.add_parser("serve", help="Start the local WebSocket brain for Agastya.app")
    serve_p.add_argument("--host", help="Bind host (default 127.0.0.1)")
    serve_p.add_argument("--port", type=int, help="Bind port (default 8765)")
    serve_p.add_argument("--provider", choices=sorted(PROVIDER_DEFAULTS.keys()), help="Override AI provider")
    serve_p.add_argument("--model", help="Override AI model name")

    cfg_p = sub.add_parser("config", help="View or update ~/.agastya/config.json")
    cfg_p.add_argument("--provider", choices=sorted(PROVIDER_DEFAULTS.keys()))
    cfg_p.add_argument("--model")
    cfg_p.add_argument("--api-key")
    cfg_p.add_argument("--base-url")

    doc_p = sub.add_parser("doctor", help="Check macOS permissions, tools, and model configuration")
    doc_p.add_argument("--ping", action="store_true", help="Send a minimal live test request to verify model connectivity")

    demo_p = sub.add_parser("demo", help="Run offline scripted dry-run demo (no API key required)")
    demo_p.add_argument("--goal", default="scroll down", help="Demo goal (default: scroll down)")

    tasks_p = sub.add_parser("tasks", help="Manage persistent background assistant tasks")
    tasks_sub = tasks_p.add_subparsers(dest="tasks_action")
    tasks_sub.add_parser("list", help="List queued, running, and completed tasks")
    t_add = tasks_sub.add_parser("add", help="Enqueue a one-shot or recurring task")
    t_add.add_argument("goal", help="Goal description")
    t_add.add_argument("--delay", type=float, default=0.0, help="Delay in seconds before running")
    t_add.add_argument("--interval", type=float, default=None, help="Recurring interval in seconds")
    t_add.add_argument("--live", action="store_true", help="Queue in Drive mode (default Dry-Run)")
    t_cancel = tasks_sub.add_parser("cancel", help="Cancel a queued task")
    t_cancel.add_argument("task_id", help="Task ID")

    conn_p = sub.add_parser("connectors", help="Inspect and invoke modular Mac/sandbox connectors")
    conn_sub = conn_p.add_subparsers(dest="conn_action")
    conn_sub.add_parser("list", help="List available connectors")

    mem_p = sub.add_parser("memory", help="Manage personal preferences and routines")
    mem_sub = mem_p.add_subparsers(dest="mem_action")
    mem_sub.add_parser("list", help="List remembered entries")
    m_set = mem_sub.add_parser("set", help="Save a preference or fact")
    m_set.add_argument("key")
    m_set.add_argument("value")
    m_set.add_argument("--category", default="general")
    m_del = mem_sub.add_parser("forget", help="Delete a memory entry")
    m_del.add_argument("key")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = AgastyaConfig.load()

    if args.command == "doctor":
        return _run_doctor(config, ping=bool(args.ping))

    if args.command == "demo":
        demo_cfg = AgastyaConfig(provider="demo", require_confirmation=False)
        agent = AgastyaAgent(demo_cfg)
        fake_screen = ScreenState(
            image_base64="",
            width=1440,
            height=900,
            active_window="DemoDesktop",
        )

        async def _demo_capture():
            return fake_screen

        async def _demo_exec(action: AgentAction, exec_mode: ExecutionMode) -> str:
            return f"demo-dry-run:{action.type.value}"

        async def _demo_step(step: int, action: AgentAction, outcome: str) -> None:
            print(f"[Demo Step {step}] {action.type.value} -> {outcome} ({action.reason})")

        print(f"Agastya Offline Demo | provider=demo | goal={args.goal}")
        asyncio.run(
            agent.run(
                goal=args.goal,
                mode=ExecutionMode.DRY_RUN,
                capture_fn=_demo_capture,
                execute_fn=_demo_exec,
                on_step=_demo_step,
            )
        )
        return 0

    if args.command == "config":
        changed = False
        if args.provider:
            config.provider = args.provider
            changed = True
        if args.model is not None:
            config.model = args.model
            changed = True
        if args.api_key is not None:
            config.api_key = args.api_key
            changed = True
        if args.base_url is not None:
            config.base_url = args.base_url
            changed = True
        if changed:
            path = config.save()
            print(f"Saved config to {path}")
        else:
            print(f"provider={config.provider} model={config.resolved_model()} base_url={config.resolved_base_url()}")
        return 0

    if args.command == "serve":
        if args.provider:
            config.provider = args.provider
        if args.model:
            config.model = args.model
        if args.host:
            config.ws_host = args.host
        if args.port:
            config.ws_port = args.port
        write_readiness(config)
        try:
            asyncio.run(serve_ws(config))
        except KeyboardInterrupt:
            pass
        return 0

    if args.command == "run":
        if args.provider:
            config.provider = args.provider
        if args.model:
            config.model = args.model
        mode = ExecutionMode.DRY_RUN
        if args.live:
            mode = ExecutionMode.DRIVE
        elif args.guide:
            mode = ExecutionMode.GUIDE
        return asyncio.run(_run_cli_task(config, args.goal, mode))

    if args.command == "tasks":
        tm = TaskManager()
        if args.tasks_action == "add":
            mode = ExecutionMode.DRIVE if args.live else ExecutionMode.DRY_RUN
            t = tm.enqueue(args.goal, mode=mode, delay_seconds=args.delay, interval_seconds=args.interval)
            print(f"Queued task {t.id} [{t.mode}] -> {t.goal}")
            return 0
        if args.tasks_action == "cancel":
            t = tm.cancel(args.task_id)
            print(f"Cancelled {t.id}" if t else f"Task not found: {args.task_id}")
            return 0 if t else 1
        for t in tm.list_tasks():
            rec = f" every {int(t.interval_seconds)}s" if t.interval_seconds else ""
            print(f"[{t.status}] {t.id} ({t.mode}{rec}) :: {t.goal}")
        return 0

    if args.command == "connectors":
        reg = ConnectorRegistry()
        for c in reg.list_connectors():
            ops = ", ".join(c["operations"])
            print(f"{c['name']}: {c['description']} (ops: {ops})")
        return 0

    if args.command == "memory":
        mem = PersonalMemory()
        if args.mem_action == "set":
            e = mem.remember(args.key, args.value, category=args.category)
            print(f"Saved [{e.category}] {e.key}: {e.value}")
            return 0
        if args.mem_action == "forget":
            ok = mem.forget(args.key)
            print("Deleted." if ok else f"Not found: {args.key}")
            return 0 if ok else 1
        for e in mem.list_entries():
            print(f"[{e.category}] {e.key}: {e.value}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
