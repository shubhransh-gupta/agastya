from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class MemoryEntry:
    """A persistent user preference, routine, or context fact for Agastya."""

    key: str
    value: str
    category: str = "general"
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MemoryEntry":
        return cls(
            key=str(data["key"]),
            value=str(data["value"]),
            category=str(data.get("category", "general")),
            updated_at=float(data.get("updated_at", time.time())),
        )


class PersonalMemory:
    """Lightweight local memory store so Agastya remembers preferences & routines."""

    def __init__(self, store_path: Optional[Path] = None) -> None:
        self.store_path = store_path or (Path.home() / ".agastya" / "memory.json")
        self._entries: Dict[str, MemoryEntry] = {}
        self._load()

    def _load(self) -> None:
        if not self.store_path.exists():
            self._entries = {}
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                self._entries = {
                    str(item["key"]): MemoryEntry.from_dict(item)
                    for item in raw
                    if isinstance(item, dict) and "key" in item and "value" in item
                }
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            self._entries = {}

    def _save(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [e.to_dict() for e in self.list_entries()]
        self.store_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def remember(self, key: str, value: str, category: str = "general") -> MemoryEntry:
        clean_key = key.strip()
        if not clean_key:
            raise ValueError("Memory key cannot be empty.")
        entry = MemoryEntry(
            key=clean_key,
            value=value.strip(),
            category=category.strip() or "general",
            updated_at=time.time(),
        )
        self._entries[clean_key] = entry
        self._save()
        return entry

    def recall(self, key: str) -> Optional[MemoryEntry]:
        return self._entries.get(key.strip())

    def forget(self, key: str) -> bool:
        existed = self._entries.pop(key.strip(), None) is not None
        if existed:
            self._save()
        return existed

    def list_entries(self, category: Optional[str] = None) -> List[MemoryEntry]:
        items = list(self._entries.values())
        if category:
            cat = category.strip().lower()
            items = [e for e in items if e.category.lower() == cat]
        items.sort(key=lambda e: e.updated_at, reverse=True)
        return items

    def prompt_context(self, limit: int = 12) -> str:
        """Format recent personal facts for injection into planner prompts."""
        entries = self.list_entries()[:limit]
        if not entries:
            return ""
        lines = ["User preferences & memory:"]
        for e in entries:
            lines.append(f"- [{e.category}] {e.key}: {e.value}")
        return "\n".join(lines)
