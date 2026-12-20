from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from .config import AgastyaConfig


READINESS_PATH = Path.home() / "Library" / "Application Support" / "Agastya" / "readiness.json"


@dataclass
class ReadinessReport:
    updated_at: str
    provider: str
    model: str
    auth_ready: bool
    accessibility_trusted: bool
    screencapture_available: bool
    swift_available: bool
    talk_shortcut: str = "Option+Space"
    problems: List[str] = field(default_factory=list)


def check_accessibility_trusted() -> bool:
    if not shutil.which("swift"):
        return False
    res = subprocess.run(
        ["swift", "-e", "import ApplicationServices; print(AXIsProcessTrusted())"],
        capture_output=True,
        text=True,
    )
    return res.stdout.strip() == "true"


def collect_readiness(config: AgastyaConfig) -> ReadinessReport:
    has_key = bool(config.resolved_api_key()) or config.provider in {"ollama", "lmstudio", "demo"}
    ax_trusted = check_accessibility_trusted()
    sc_ok = bool(shutil.which("screencapture"))
    swift_ok = bool(shutil.which("swift"))

    problems: List[str] = []
    if not has_key:
        problems.append(
            f"Missing API key for provider '{config.provider}'. Run: agastya config --provider {config.provider} --api-key YOUR_KEY (or use --provider demo / ollama)."
        )
    if not ax_trusted:
        problems.append(
            "Accessibility permission not granted. Turn on Agastya (or Terminal) in System Settings > Privacy & Security > Accessibility."
        )
    if not sc_ok:
        problems.append("macOS `screencapture` CLI not found.")

    return ReadinessReport(
        updated_at=datetime.now(timezone.utc).isoformat(),
        provider=config.provider,
        model=config.resolved_model(),
        auth_ready=has_key,
        accessibility_trusted=ax_trusted,
        screencapture_available=sc_ok,
        swift_available=swift_ok,
        problems=problems,
    )


def write_readiness(config: AgastyaConfig, path: Path = READINESS_PATH) -> ReadinessReport:
    report = collect_readiness(config)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(report), indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return report
