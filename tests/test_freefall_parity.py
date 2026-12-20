import asyncio
import json

from agastya.agent import AgastyaAgent
from agastya.config import AgastyaConfig
from agastya.models import AgentAction, ExecutionMode, ScreenState
from agastya.providers import ModelClient
from agastya.readiness import write_readiness


def test_demo_provider_works_without_api_key():
    cfg = AgastyaConfig(provider="demo", require_confirmation=False)
    agent = AgastyaAgent(cfg)
    screen = ScreenState(image_base64="", width=1440, height=900, active_window="Test")
    steps = []

    async def cap():
        return screen

    async def exe(action: AgentAction, mode: ExecutionMode) -> str:
        return f"dry:{action.type.value}"

    async def on_step(step: int, action: AgentAction, outcome: str) -> None:
        steps.append((step, action.type.value, outcome))

    asyncio.run(
        agent.run(
            goal="scroll down",
            mode=ExecutionMode.DRY_RUN,
            capture_fn=cap,
            execute_fn=exe,
            on_step=on_step,
        )
    )
    assert len(steps) >= 2
    assert steps[0][1] == "scroll"
    assert steps[-1][1] == "done"


def test_readiness_json_written(tmp_path):
    out = tmp_path / "readiness.json"
    cfg = AgastyaConfig(provider="demo")
    report = write_readiness(cfg, path=out)
    assert out.is_file()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["provider"] == "demo"
    assert data["auth_ready"] is True
    assert report.talk_shortcut == "Option+Space"


def test_demo_ping():
    cfg = AgastyaConfig(provider="demo")
    client = ModelClient(cfg)
    ok, msg = asyncio.run(client.ping())
    assert ok is True
    assert "demo" in msg.lower()
