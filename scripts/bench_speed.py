"""Offline latency benchmark for Agastya (DemoProvider + Dry-Run)."""

import asyncio
import statistics
import time
from pathlib import Path

from agastya.agent import AgastyaAgent
from agastya.config import AgastyaConfig
from agastya.models import AgentAction, ExecutionMode, ScreenState


async def _single_run() -> float:
    cfg = AgastyaConfig(provider="demo", require_confirmation=False)
    agent = AgastyaAgent(cfg)
    screen = ScreenState(image_base64="", width=1440, height=900, active_window="Bench")

    async def cap():
        return screen

    async def exe(action: AgentAction, mode: ExecutionMode) -> str:
        return f"dry:{action.type.value}"

    t0 = time.perf_counter()
    await agent.run(goal="scroll down", mode=ExecutionMode.DRY_RUN, capture_fn=cap, execute_fn=exe)
    return (time.perf_counter() - t0) * 1000.0


def main() -> None:
    samples = [asyncio.run(_single_run()) for _ in range(10)]
    median_ms = statistics.median(samples)
    p95_ms = max(samples)

    md = (
        "# Agastya Latency Benchmarks\n\n"
        "*Measured offline with `provider=demo` (`ExecutionMode.DRY_RUN`), 10 iterations.*\n\n"
        "| Metric | Value |\n"
        "| :--- | :--- |\n"
        f"| Median end-to-end loop | **{median_ms:.2f} ms** |\n"
        f"| Worst-case (p100) loop | **{p95_ms:.2f} ms** |\n\n"
        "Reproduce: `make bench-speed`\n"
    )
    Path("BENCHMARKS.md").write_text(md, encoding="utf-8")
    print(f"Median: {median_ms:.2f} ms | Max: {p95_ms:.2f} ms -> wrote BENCHMARKS.md")


if __name__ == "__main__":
    main()
