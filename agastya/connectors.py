from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


@dataclass
class ConnectorResult:
    """Standard result returned by modular personal-agent connectors."""

    connector: str
    operation: str
    ok: bool
    data: Any = None
    requires_approval: bool = False
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "connector": self.connector,
            "operation": self.operation,
            "ok": self.ok,
            "data": self.data,
            "requires_approval": self.requires_approval,
            "error": self.error,
        }


@dataclass
class ConnectorSpec:
    """Describes a connector and its available operations & risk metadata."""

    name: str
    description: str
    operations: List[str]
    approval_required_ops: List[str]
    handler: Callable[[str, Dict[str, Any]], ConnectorResult]


def _run_osascript(script: str) -> ConnectorResult:
    proc = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0:
        return ConnectorResult(
            connector="osascript",
            operation="run",
            ok=False,
            error=proc.stderr.strip() or "osascript failed",
        )
    return ConnectorResult(
        connector="osascript",
        operation="run",
        ok=True,
        data=proc.stdout.strip(),
    )


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


class WorkspaceSandbox:
    """Isolated sandbox directory (analogous to a Secure VM workspace) for safe file ops."""

    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = (root or (Path.home() / ".agastya" / "sandbox")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, rel_path: str) -> Path:
        candidate = (self.root / rel_path).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise PermissionError(f"Path escapes sandbox: {rel_path}")
        return candidate

    def handle(self, operation: str, params: Dict[str, Any]) -> ConnectorResult:
        try:
            if operation == "list":
                target = self._safe_path(str(params.get("path", "")))
                items = sorted(p.name for p in target.iterdir()) if target.exists() else []
                return ConnectorResult("sandbox", operation, True, data=items)
            if operation == "read":
                target = self._safe_path(str(params["path"]))
                return ConnectorResult("sandbox", operation, True, data=target.read_text(encoding="utf-8"))
            if operation == "write":
                target = self._safe_path(str(params["path"]))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(str(params.get("content", "")), encoding="utf-8")
                return ConnectorResult("sandbox", operation, True, data=str(target.relative_to(self.root)))
            if operation == "delete":
                target = self._safe_path(str(params["path"]))
                if target.exists() and target.is_file():
                    target.unlink()
                    return ConnectorResult("sandbox", operation, True, data="deleted")
                return ConnectorResult("sandbox", operation, False, error="File not found")
            return ConnectorResult("sandbox", operation, False, error=f"Unsupported operation: {operation}")
        except PermissionError as exc:
            return ConnectorResult("sandbox", operation, False, error=str(exc))
        except Exception as exc:
            return ConnectorResult("sandbox", operation, False, error=str(exc))


def _mac_notes_handler(operation: str, params: Dict[str, Any]) -> ConnectorResult:
    if operation == "list":
        res = _run_osascript('tell application "Notes" to get name of notes')
        items = [s.strip() for s in str(res.data).split(",") if s.strip()] if res.ok and res.data else []
        return ConnectorResult("mac_notes", operation, res.ok, data=items, error=res.error)
    if operation == "create":
        title = _escape_applescript(str(params.get("title", "Agastya Note")))
        body = _escape_applescript(str(params.get("body", "")))
        script = f'tell application "Notes" to make new note at folder "Notes" with properties {{name:"{title}", body:"{body}"}}'
        res = _run_osascript(script)
        return ConnectorResult("mac_notes", operation, res.ok, data=title if res.ok else None, error=res.error)
    return ConnectorResult("mac_notes", operation, False, error=f"Unsupported operation: {operation}")


def _mac_reminders_handler(operation: str, params: Dict[str, Any]) -> ConnectorResult:
    if operation == "list":
        res = _run_osascript('tell application "Reminders" to get name of reminders whose completed is false')
        items = [s.strip() for s in str(res.data).split(",") if s.strip()] if res.ok and res.data else []
        return ConnectorResult("mac_reminders", operation, res.ok, data=items, error=res.error)
    if operation == "create":
        title = _escape_applescript(str(params.get("title", "")))
        if not title:
            return ConnectorResult("mac_reminders", operation, False, error="Missing reminder title")
        script = f'tell application "Reminders" to make new reminder with properties {{name:"{title}"}}'
        res = _run_osascript(script)
        return ConnectorResult("mac_reminders", operation, res.ok, data=title if res.ok else None, error=res.error)
    return ConnectorResult("mac_reminders", operation, False, error=f"Unsupported operation: {operation}")


def _mac_calendar_handler(operation: str, params: Dict[str, Any]) -> ConnectorResult:
    if operation == "upcoming":
        script = (
            'tell application "Calendar"\n'
            'set outList to {}\n'
            'repeat with c in calendars\n'
            'set evs to (events of c whose start date >= (current date))\n'
            'repeat with e in evs\n'
            'set end of outList to (summary of e as string)\n'
            'end repeat\n'
            'end repeat\n'
            'return outList\n'
            'end tell'
        )
        res = _run_osascript(script)
        items = [s.strip() for s in str(res.data).split(",") if s.strip()] if res.ok and res.data else []
        return ConnectorResult("mac_calendar", operation, res.ok, data=items[:20], error=res.error)
    return ConnectorResult("mac_calendar", operation, False, error=f"Unsupported operation: {operation}")


class ConnectorRegistry:
    """Registry of modular, permission-gated connectors for Agastya."""

    def __init__(self, sandbox_root: Optional[Path] = None) -> None:
        self.sandbox = WorkspaceSandbox(sandbox_root)
        self._connectors: Dict[str, ConnectorSpec] = {
            "sandbox": ConnectorSpec(
                name="sandbox",
                description="Isolated local workspace (~/.agastya/sandbox) for safe file operations",
                operations=["list", "read", "write", "delete"],
                approval_required_ops=["delete"],
                handler=self.sandbox.handle,
            ),
            "mac_notes": ConnectorSpec(
                name="mac_notes",
                description="Apple Notes connector (read list & create notes)",
                operations=["list", "create"],
                approval_required_ops=[],
                handler=_mac_notes_handler,
            ),
            "mac_reminders": ConnectorSpec(
                name="mac_reminders",
                description="Apple Reminders connector (list open & create reminders)",
                operations=["list", "create"],
                approval_required_ops=[],
                handler=_mac_reminders_handler,
            ),
            "mac_calendar": ConnectorSpec(
                name="mac_calendar",
                description="Apple Calendar connector (inspect upcoming events)",
                operations=["upcoming"],
                approval_required_ops=[],
                handler=_mac_calendar_handler,
            ),
        }

    def list_connectors(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "operations": spec.operations,
                "approval_required_ops": spec.approval_required_ops,
            }
            for spec in self._connectors.values()
        ]

    def execute(
        self,
        name: str,
        operation: str,
        params: Optional[Dict[str, Any]] = None,
        approved: bool = False,
    ) -> ConnectorResult:
        spec = self._connectors.get(name)
        if not spec:
            return ConnectorResult(name, operation, False, error=f"Unknown connector: {name}")
        if operation not in spec.operations:
            return ConnectorResult(name, operation, False, error=f"Unsupported operation: {operation}")
        if operation in spec.approval_required_ops and not approved:
            return ConnectorResult(
                connector=name,
                operation=operation,
                ok=False,
                requires_approval=True,
                error=f"Operation '{name}.{operation}' requires explicit user approval.",
            )
        return spec.handler(operation, params or {})
